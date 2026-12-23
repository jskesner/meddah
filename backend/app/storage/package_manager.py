"""Portable `.rpgrules`, `.rpgworld`, `.rpgcampaign`, `.rpgcharacter` & offline sheets."""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import shutil
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

import yaml

from app.ruleset_vm import (
    EntityState,
    InventoryGraphState,
    RulesetSchema,
    compute_entity_view,
    remove_item,
    total_carried_slots,
    total_carried_weight,
)
from app.storage.chronicle_exporter import ChronicleStore
from app.storage.event_store import (
    CampaignEventStore,
    open_campaign_sqlite,
    safe_read_zip_entries,
    utc_now_iso,
)
from app.storage.handout_store import HandoutJournalCodexStore
from app.storage.models import (
    CampaignPins,
    CharacterImportReport,
    PackageArchiveManifest,
    PortableCharacterPayload,
    RecoveryReport,
    SheetExportVariant,
)
from app.storage.pdf_writer import render_text_as_pdf

SECRET_NAME_TOKENS = (".secret", "_secret", "token", ".env", "api_key")


def _is_forbidden_export_path(rel_path: str) -> bool:
    low = rel_path.lower()
    if any(tok in low for tok in SECRET_NAME_TOKENS):
        return True
    return low.endswith(("-wal", "-shm"))


def _scrub_gm_secrets(obj: object) -> object:
    if isinstance(obj, dict):
        return {
            str(k): _scrub_gm_secrets(v)
            for k, v in obj.items()
            if str(k) not in {"gm_secrets", "gm_notes", "hidden_secrets"}
        }
    if isinstance(obj, list):
        return [_scrub_gm_secrets(item) for item in obj]
    return obj


def export_ruleset_package(
    ruleset: RulesetSchema,
    output_path: Path,
    *,
    redacted_compendium: bool = True,
    attribution: str = "",
    sidecars: Mapping[str, bytes | str] | None = None,
) -> PackageArchiveManifest:
    """Export a `.rpgrules` archive with manifest, hand-editable YAML blocks & redaction."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exported_rs = ruleset
    if redacted_compendium:
        redacted_desc = (
            "[Compendium text redacted for portable distribution]"
            if ruleset.manifest.description
            else ""
        )
        exported_rs = ruleset.model_copy(
            update={"manifest": ruleset.manifest.model_copy(update={"description": redacted_desc})}
        )

    rs_hash = exported_rs.content_hash()
    manifest = PackageArchiveManifest(
        package_type="ruleset",
        package_id=exported_rs.manifest.package_id,
        name=exported_rs.manifest.name,
        version=exported_rs.manifest.version,
        content_hash=rs_hash,
        license=exported_rs.manifest.license,
        attribution=attribution or ", ".join(exported_rs.manifest.authors),
        redacted_compendium=redacted_compendium,
        created_at_iso=utc_now_iso(),
    )

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest.model_dump_json(indent=2) + "\n")
        zf.writestr("ruleset.json", exported_rs.model_dump_json(indent=2) + "\n")
        block_maps: dict[str, Mapping[str, object]] = {
            "properties": {k: v.model_dump(mode="json") for k, v in exported_rs.properties.items()},
            "pools": {k: v.model_dump(mode="json") for k, v in exported_rs.resource_pools.items()},
            "resolutions": {
                k: v.model_dump(mode="json") for k, v in exported_rs.resolutions.items()
            },
            "conditions": {k: v.model_dump(mode="json") for k, v in exported_rs.conditions.items()},
            "actions": {k: v.model_dump(mode="json") for k, v in exported_rs.actions.items()},
            "forms": {k: v.model_dump(mode="json") for k, v in exported_rs.forms.items()},
        }
        for folder, items in block_maps.items():
            for key, payload in sorted(items.items()):
                zf.writestr(
                    f"blocks/{folder}/{key}.yaml",
                    yaml.safe_dump(payload, sort_keys=False),
                )
        if sidecars:
            for sidecar_name, raw_content in sorted(sidecars.items()):
                safe_name = Path(sidecar_name).name
                if not safe_name:
                    continue
                payload_bytes = (
                    raw_content.encode("utf-8") if isinstance(raw_content, str) else raw_content
                )
                zf.writestr(f"sidecars/{safe_name}", payload_bytes)
        if redacted_compendium:
            zf.writestr(
                "REDACTION_NOTICE.txt",
                "Copyrighted compendium prose is redacted by default on export (ADR-0063).\n",
            )
    return manifest


def extract_ruleset_sidecars(archive_path: Path) -> dict[str, bytes]:
    """Extract optional `sidecars/*.json` payloads bundled inside a `.rpgrules` archive."""
    entries = safe_read_zip_entries(archive_path)
    out: dict[str, bytes] = {}
    for entry_name, raw_bytes in entries.items():
        if entry_name.startswith("sidecars/") and "/" not in entry_name.removeprefix("sidecars/"):
            fname = entry_name.removeprefix("sidecars/")
            if fname:
                out[fname] = raw_bytes
    return out


def import_ruleset_package(archive_path: Path) -> tuple[RulesetSchema, PackageArchiveManifest]:
    """Safely validate and import a `.rpgrules` package verifying schema & content hash."""
    entries = safe_read_zip_entries(archive_path)
    if "manifest.json" not in entries or "ruleset.json" not in entries:
        raise ValueError("Invalid .rpgrules archive: missing manifest.json or ruleset.json.")
    manifest = PackageArchiveManifest.model_validate_json(entries["manifest.json"].decode("utf-8"))
    if manifest.package_type != "ruleset":
        raise ValueError(f"Expected package_type='ruleset', got {manifest.package_type!r}.")
    ruleset = RulesetSchema.model_validate_json(entries["ruleset.json"].decode("utf-8"))
    actual_hash = ruleset.content_hash()
    if actual_hash != manifest.content_hash:
        raise ValueError(
            f"Ruleset content hash mismatch ({actual_hash} != {manifest.content_hash})."
        )
    return ruleset, manifest


def export_world_package(
    world_payload: Mapping[str, object],
    output_path: Path,
    *,
    package_id: str,
    name: str,
    version: str = "0.1.0",
    assets: Mapping[str, bytes] | None = None,
    bundled_ruleset: RulesetSchema | None = None,
    player_safe: bool = False,
) -> PackageArchiveManifest:
    """Export a `.rpgworld` archive with YAML blocks, `assets/<sha256>`, and optional ruleset."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    clean_world = cast(
        dict[str, object],
        _scrub_gm_secrets(dict(world_payload)) if player_safe else dict(world_payload),
    )
    world_bytes = json.dumps(clean_world, sort_keys=True, indent=2).encode("utf-8")
    world_hash = hashlib.sha256(world_bytes).hexdigest()
    dep_hashes: dict[str, str] = {}
    if bundled_ruleset is not None:
        dep_hashes["ruleset"] = bundled_ruleset.content_hash()

    manifest = PackageArchiveManifest(
        package_type="world",
        package_id=package_id,
        name=name,
        version=version,
        content_hash=world_hash,
        dependency_hashes=dep_hashes,
        player_safe=player_safe,
        created_at_iso=utc_now_iso(),
    )

    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest.model_dump_json(indent=2) + "\n")
        zf.writestr("world.json", world_bytes)
        for section, value in sorted(clean_world.items()):
            zf.writestr(
                f"blocks/{section}.yaml",
                yaml.safe_dump({section: value}, sort_keys=False),
            )
        if assets:
            for _label, blob in sorted(assets.items()):
                sha = hashlib.sha256(blob).hexdigest()
                zf.writestr(f"assets/{sha}", blob)
        if bundled_ruleset is not None:
            zf.writestr(
                "bundled_ruleset/ruleset.json",
                bundled_ruleset.model_dump_json(indent=2) + "\n",
            )
    return manifest


def import_world_package(
    archive_path: Path,
) -> tuple[dict[str, object], PackageArchiveManifest, RulesetSchema | None]:
    """Safely validate and import a `.rpgworld` archive and optional bundled ruleset."""
    entries = safe_read_zip_entries(archive_path)
    if "manifest.json" not in entries or "world.json" not in entries:
        raise ValueError("Invalid .rpgworld archive: missing manifest.json or world.json.")
    manifest = PackageArchiveManifest.model_validate_json(entries["manifest.json"].decode("utf-8"))
    if manifest.package_type != "world":
        raise ValueError(f"Expected package_type='world', got {manifest.package_type!r}.")
    world_raw = entries["world.json"]
    actual_hash = hashlib.sha256(world_raw).hexdigest()
    if actual_hash != manifest.content_hash:
        raise ValueError(f"World hash mismatch ({actual_hash} != {manifest.content_hash}).")
    world_data = cast(dict[str, object], json.loads(world_raw.decode("utf-8")))
    bundled: RulesetSchema | None = None
    if "bundled_ruleset/ruleset.json" in entries:
        bundled = RulesetSchema.model_validate_json(
            entries["bundled_ruleset/ruleset.json"].decode("utf-8")
        )
    return world_data, manifest, bundled


def export_campaign_package(
    event_store: CampaignEventStore,
    output_path: Path,
    *,
    player_safe: bool = False,
    include_media: bool = True,
) -> PackageArchiveManifest:
    """Checkpoint WAL SQLite cleanly and export a `.rpgcampaign` zip (scrubbing keys/secrets)."""
    pins = event_store.get_pins()
    event_store.checkpoint_wal()
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db = Path(tmp_dir) / "campaign.sqlite"
        shutil.copy2(event_store.db_path, tmp_db)
        if player_safe:
            conn = open_campaign_sqlite(tmp_db)
            try:
                conn.execute("BEGIN IMMEDIATE")
                HandoutJournalCodexStore.export_player_safe_strip_tables(
                    HandoutJournalCodexStore(event_store.campaign_dir), conn
                )
                ChronicleStore.strip_gm_logs(conn)
                conn.commit()
            finally:
                conn.close()

        db_hash = hashlib.sha256(tmp_db.read_bytes()).hexdigest()
        manifest = PackageArchiveManifest(
            package_type="campaign",
            package_id=pins.campaign_id,
            name=pins.name,
            version=pins.ruleset_version,
            schema_version=pins.schema_version,
            content_hash=db_hash,
            dependency_hashes={"ruleset": pins.ruleset_hash},
            player_safe=player_safe,
            created_at_iso=utc_now_iso(),
        )

        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", manifest.model_dump_json(indent=2) + "\n")
            zf.write(event_store.pins_path, arcname="pins.json")
            zf.write(tmp_db, arcname="campaign.sqlite")
            if include_media and event_store.media_dir.is_dir():
                for file_path in sorted(event_store.media_dir.rglob("*")):
                    if not file_path.is_file():
                        continue
                    rel = file_path.relative_to(event_store.campaign_dir).as_posix()
                    if _is_forbidden_export_path(rel):
                        continue
                    zf.write(file_path, arcname=rel)
    return manifest


def import_campaign_package(
    archive_path: Path,
    target_campaign_dir: Path,
    ruleset: RulesetSchema,
) -> tuple[RecoveryReport, PackageArchiveManifest]:
    """Import `.rpgcampaign`, verify ruleset hash, and replay/repair projection cleanly."""
    entries = safe_read_zip_entries(archive_path)
    for req in ("manifest.json", "pins.json", "campaign.sqlite"):
        if req not in entries:
            raise ValueError(f"Invalid .rpgcampaign archive: missing '{req}'.")
    manifest = PackageArchiveManifest.model_validate_json(entries["manifest.json"].decode("utf-8"))
    if manifest.package_type != "campaign":
        raise ValueError(f"Expected package_type='campaign', got {manifest.package_type!r}.")
    pins = CampaignPins.model_validate_json(entries["pins.json"].decode("utf-8"))
    if pins.ruleset_hash != ruleset.content_hash():
        raise ValueError(
            f"Campaign pinned ruleset hash mismatch ({pins.ruleset_hash} != "
            f"{ruleset.content_hash()})."
        )

    dest = Path(target_campaign_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    for rel_name, blob in entries.items():
        if _is_forbidden_export_path(rel_name):
            continue
        if not (rel_name in {"pins.json", "campaign.sqlite"} or rel_name.startswith("media/")):
            continue
        target_file = (dest / rel_name).resolve()
        if dest != target_file and dest not in target_file.parents:
            raise ValueError(f"Blocked unsafe campaign archive path: {rel_name!r}")
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_bytes(blob)

    store = CampaignEventStore(dest)
    report = store.verify_and_repair_projection(ruleset)
    return report, manifest


def export_character_package(
    ruleset: RulesetSchema,
    entity: EntityState,
    output_path: Path,
    *,
    inventory: InventoryGraphState | None = None,
    biography: str = "",
    portrait_bytes: bytes | None = None,
    advancement_history: Sequence[str] = (),
    signing_key: bytes | None = None,
) -> PortableCharacterPayload:
    """Export a portable `.rpgcharacter` archive capturing stats, gear & history."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    portrait_ref = ""
    if portrait_bytes:
        portrait_ref = f"assets/{hashlib.sha256(portrait_bytes).hexdigest()}"

    payload = PortableCharacterPayload(
        character_id=entity.entity_id,
        name=entity.name,
        source_ruleset_id=ruleset.manifest.package_id,
        source_ruleset_hash=ruleset.content_hash(),
        entity=entity,
        inventory=inventory,
        biography=biography,
        portrait_ref=portrait_ref,
        advancement_history=tuple(advancement_history),
        package_manifest=ruleset.manifest,
    )
    payload_bytes = payload.model_dump_json(indent=2).encode("utf-8")
    sig_alg: str | None = None
    sig_hex: str | None = None
    if signing_key:
        sig_alg = "hmac-sha256"
        sig_hex = hmac.new(signing_key, payload_bytes, hashlib.sha256).hexdigest()
    manifest = PackageArchiveManifest(
        package_type="character",
        package_id=entity.entity_id,
        name=entity.name,
        version=ruleset.manifest.version,
        content_hash=hashlib.sha256(payload_bytes).hexdigest(),
        dependency_hashes={"ruleset": ruleset.content_hash()},
        signature_alg=sig_alg,
        signature_hex=sig_hex,
        created_at_iso=utc_now_iso(),
    )
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", manifest.model_dump_json(indent=2) + "\n")
        zf.writestr("character.json", payload_bytes)
        if portrait_bytes and portrait_ref:
            zf.writestr(portrait_ref, portrait_bytes)
    return payload


def import_character_package(
    archive_path: Path,
    target_ruleset: RulesetSchema,
    *,
    require_host_approval: bool = True,
    strip_quest_items: bool = True,
    signing_key: bytes | None = None,
    require_signature: bool = False,
) -> CharacterImportReport:
    """Import `.rpgcharacter`, verify content hash/signature & scrub quest items."""
    entries = safe_read_zip_entries(archive_path)
    if "manifest.json" not in entries or "character.json" not in entries:
        raise ValueError("Invalid .rpgcharacter archive: missing manifest.json or character.json.")
    manifest = PackageArchiveManifest.model_validate_json(entries["manifest.json"].decode("utf-8"))
    if manifest.package_type != "character":
        raise ValueError(f"Expected package_type='character', got {manifest.package_type!r}.")
    raw_char_bytes = entries["character.json"]
    actual_hash = hashlib.sha256(raw_char_bytes).hexdigest()
    if actual_hash != manifest.content_hash:
        raise ValueError(
            f"Character payload hash mismatch ({actual_hash} != {manifest.content_hash})."
        )
    signature_verified: bool | None = None
    if manifest.signature_hex:
        if manifest.signature_alg != "hmac-sha256":
            signature_verified = False
            if require_signature:
                raise ValueError(
                    f"Unsupported character archive signature algorithm: "
                    f"{manifest.signature_alg!r}."
                )
        elif signing_key:
            expected_sig = hmac.new(signing_key, raw_char_bytes, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected_sig, manifest.signature_hex):
                raise ValueError("Character archive signature verification failed.")
            signature_verified = True
        elif require_signature:
            raise ValueError("Signing key required to verify character archive signature.")
    elif require_signature:
        raise ValueError("Signed character archive required.")
    payload = PortableCharacterPayload.model_validate_json(raw_char_bytes.decode("utf-8"))

    target_hash = target_ruleset.content_hash()
    if payload.source_ruleset_hash == target_hash:
        hash_match: Literal["exact", "compatible_minor", "mismatch"] = "exact"
    elif payload.source_ruleset_id == target_ruleset.manifest.package_id:
        hash_match = "compatible_minor"
    else:
        hash_match = "mismatch"

    missing_props = tuple(
        sorted(
            pid for pid in payload.entity.base_properties if pid not in target_ruleset.properties
        )
    )
    missing_pools = tuple(
        sorted(pid for pid in payload.entity.pools if pid not in target_ruleset.resource_pools)
    )

    stripped_items: list[str] = []
    next_inv = payload.inventory
    if strip_quest_items and next_inv is not None:
        to_remove = sorted(iid for iid, node in next_inv.items.items() if "quest" in node.tags)
        for iid in to_remove:
            next_inv = remove_item(next_inv, iid)
            stripped_items.append(iid)

    sanitized_payload = payload.model_copy(update={"inventory": next_inv})
    return CharacterImportReport(
        character_id=payload.character_id,
        name=payload.name,
        hash_match=hash_match,
        missing_properties=missing_props,
        missing_pools=missing_pools,
        stripped_quest_items=tuple(stripped_items),
        pending_host_approval=require_host_approval,
        signature_verified=signature_verified,
        character=sanitized_payload,
    )


def export_character_sheet(
    ruleset: RulesetSchema,
    entity: EntityState,
    *,
    inventory: InventoryGraphState | None = None,
    fmt: Literal["markdown", "html", "pdf"] = "markdown",
    variant: SheetExportVariant = "filled",
) -> bytes:
    """Export a zero-assumption print-friendly character sheet (Markdown/HTML/PDF)."""
    view = compute_entity_view(ruleset, entity)
    is_blank = variant == "blank"
    title = (
        f"Blank Sheet ({ruleset.manifest.name})"
        if is_blank
        else f"{view.presented_name} -- {ruleset.manifest.name}"
    )

    prop_lines: list[str] = []
    for pid in sorted(ruleset.properties):
        pdef = ruleset.properties[pid]
        val_txt = "[ ___ ]" if is_blank else str(view.properties.get(pid, pdef.default_value))
        prop_lines.append(f"- {pdef.label} ({pid}): {val_txt}")
    for pid in sorted(view.properties):
        if pid not in ruleset.properties:
            val_txt = "[ ___ ]" if is_blank else str(view.properties[pid])
            prop_lines.append(f"- {pid}: {val_txt}")

    pool_lines: list[str] = []
    for pid in sorted(ruleset.resource_pools):
        pdef = ruleset.resource_pools[pid]
        if is_blank:
            pool_lines.append(f"- {pdef.label} ({pid}): [ ___ / ___ ]")
        else:
            cur_v = view.pools.get(pid, 0)
            max_v = view.pool_maxes.get(pid)
            pool_lines.append(
                f"- {pdef.label} ({pid}): {cur_v}/{max_v}"
                if max_v is not None
                else f"- {pdef.label} ({pid}): {cur_v}"
            )

    sections: list[tuple[str, list[str]]] = [
        ("Properties", prop_lines or ["(none)"]),
        ("Resource Pools", pool_lines or ["(none)"]),
    ]

    if variant in {"filled", "full"} and not is_blank:
        conds = ", ".join(view.conditions) or "none"
        tags = ", ".join(view.tags) or "none"
        sections.append(
            (
                "Conditions & Tags",
                [
                    f"- Active Conditions: {conds}",
                    f"- Tags: {tags}",
                    f"- Active Form: {view.active_form_id or 'base'}",
                ],
            )
        )
        if inventory is not None:
            inv_lines = [
                f"- Total Weight: {total_carried_weight(inventory):.1f} | "
                f"Total Slots: {total_carried_slots(inventory)}"
            ]
            for iid, node in sorted(inventory.items.items()):
                inv_lines.append(
                    f"- {node.name} ({iid}) "
                    f"[weight={node.unit_weight}, prov={node.provenance_state}]"
                )
            sections.append(("Inventory", inv_lines))
    elif variant == "full" and is_blank:
        sections.append(
            ("Conditions & Notes", ["- [ ] ____________________________" for _ in range(4)])
        )
        sections.append(
            ("Equipment & Inventory", ["- _______________________________" for _ in range(6)])
        )

    if fmt == "markdown":
        md_lines: list[str] = [f"# {title}", ""]
        for heading, lines in sections:
            md_lines.append(f"## {heading}")
            md_lines.extend(lines)
            md_lines.append("")
        return "\n".join(md_lines).encode("utf-8")

    if fmt == "html":
        sec_html: list[str] = []
        for heading, lines in sections:
            lis = "\n".join(f"    <li>{html.escape(line.lstrip('- '))}</li>" for line in lines)
            sec_html.append(
                f"  <section><h2>{html.escape(heading)}</h2>\n  <ul>\n{lis}\n  </ul></section>"
            )
        doc = (
            "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
            f"<title>{html.escape(title)}</title>"
            "<style>"
            "body{font-family:sans-serif;color:#111;background:#fff;margin:24px;}"
            "@media print{body{margin:10mm;} section{break-inside:avoid;}}"
            "</style></head><body>\n"
            f"<h1>{html.escape(title)}</h1>\n" + "\n".join(sec_html) + "\n</body></html>\n"
        )
        return doc.encode("utf-8")

    return render_text_as_pdf(title, sections)
