"""Headless HTTP/UNIX/WebSocket server daemon and RPC/WS transport clients (Phase 2.5)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import http.client
import json
import secrets
import signal
import socket
import struct
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import MudTurnResult
from app.cli.runtime_multiplayer_and_media_ops import build_live_gpu_inventory
from app.cli.runtime_world_and_lifecycle_ops import (
    build_sanitized_diagnostics_bundle,
    set_usage_price,
)
from app.media import GpuInventorySpec, plan_gpu_allocation
from app.mud_parser import ListenerLanguageProfile, filter_message_for_listener
from app.multiplayer import check_protocol_compatibility, find_forbidden_guest_fields
from app.ruleset_vm import SeatRole
from app.safety import AccessibilityProfile
from app.storage import export_ruleset_package

_DEFAULT_WEB_DIST_DIR: Path = Path(__file__).resolve().parents[3] / "desktop" / "dist"
_WEB_CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}
_BUILTIN_THEMES: tuple[str, ...] = (
    "obsidian_grimdark",
    "arcane_grimoire",
    "classic_phosphor_mud",
    "cyberpunk_neon_hud",
    "astral_sci_fi_glass",
    "clean_daylight_tabletop",
)


def _resolve_web_static_asset(dist_dir: Path, request_path: str) -> tuple[bytes, str] | None:
    root = dist_dir.resolve()
    if not root.is_dir():
        return None
    clean = urllib.parse.unquote(request_path.split("?", 1)[0].split("#", 1)[0]).lstrip("/")
    if not clean:
        clean = "index.html"
    if ".." in [seg for seg in clean.split("/") if seg]:
        return None
    candidate = (root / clean).resolve()
    if not candidate.is_relative_to(root):
        return None
    if candidate.is_file():
        mime = _WEB_CONTENT_TYPES.get(candidate.suffix.lower(), "application/octet-stream")
        return candidate.read_bytes(), mime
    if "." not in Path(clean).name:
        index_file = (root / "index.html").resolve()
        if index_file.is_file() and index_file.is_relative_to(root):
            return index_file.read_bytes(), _WEB_CONTENT_TYPES[".html"]
    return None


def _default_bootstrap_payload(store: HeadlessLibraryStore) -> dict[str, object]:
    st = store.session_status()
    inv = build_live_gpu_inventory() if store.ai_provider != "none" else GpuInventorySpec()
    gpu_plan = plan_gpu_allocation(
        inv,
        prefer_tier_c_cloud=(store.ai_provider in {"openai", "anthropic", "gemini"}),
        ai_provider_configured=(store.ai_provider != "none"),
    )
    return {
        "protocol_version": "1.0",
        "server_mode": store.server_mode,
        "ai_provider": store.ai_provider,
        "active_campaign_id": st.active_campaign_id,
        "themes": list(_BUILTIN_THEMES),
        "default_theme": "obsidian_grimdark",
        "hardware_tier": gpu_plan.hardware_tier,
        "default_image_backend": gpu_plan.default_image_backend,
        "default_tts_backend": gpu_plan.default_tts_backend,
        "accessibility": AccessibilityProfile().model_dump(mode="json"),
    }


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _ws_accept_key(client_key: str) -> str:
    digest = hashlib.sha1((client_key.strip() + _WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _encode_ws_frame(payload: bytes, *, opcode: int = 0x1, mask: bool = False) -> bytes:
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload)
    mask_bit = 0x80 if mask else 0x00
    if length < 126:
        header.append(mask_bit | length)
    elif length <= 0xFFFF:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))

    if mask:
        mask_key = secrets.token_bytes(4)
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[idx % 4] for idx, b in enumerate(payload))
        return bytes(header) + masked
    return bytes(header) + payload


async def _read_ws_frame_async(reader: asyncio.StreamReader) -> tuple[int, bytes] | None:
    try:
        first_two = await reader.readexactly(2)
    except asyncio.IncompleteReadError:
        return None
    b1, b2 = first_two[0], first_two[1]
    opcode = b1 & 0x0F
    is_masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask_key = await reader.readexactly(4) if is_masked else b""
    data = await reader.readexactly(length) if length > 0 else b""
    if is_masked:
        data = bytes(b ^ mask_key[idx % 4] for idx, b in enumerate(data))
    return opcode, data


def _read_ws_frame_sync(sock: socket.socket) -> tuple[int, bytes] | None:
    def _recv_exact(n: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < n:
            part = sock.recv(n - len(chunks))
            if not part:
                raise EOFError("WebSocket connection closed")
            chunks.extend(part)
        return bytes(chunks)

    try:
        first_two = _recv_exact(2)
    except EOFError:
        return None
    b1, b2 = first_two[0], first_two[1]
    opcode = b1 & 0x0F
    is_masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(8))[0]
    mask_key = _recv_exact(4) if is_masked else b""
    data = _recv_exact(length) if length > 0 else b""
    if is_masked:
        data = bytes(b ^ mask_key[idx % 4] for idx, b in enumerate(data))
    return opcode, data


def _require_not_xcard_paused(rt: object, *, is_gm_view: bool) -> None:
    """Raise PermissionError when an X-Card safety pause blocks a non-GM action."""
    pause = getattr(rt, "active_xcard_pause", None)
    if isinstance(pause, Mapping) and bool(pause.get("paused")) and not is_gm_view:
        raise PermissionError("Action is paused while an X-Card safety pause is active.")


def _validate_rpc_file_path(
    store: HeadlessLibraryStore,
    raw_path: str,
    *,
    seat_id: str,
) -> Path:
    """Validate an RPC file path against emptiness, traversal, and non-host sandboxing."""
    cleaned = raw_path.strip()
    if not cleaned:
        raise ValueError("File path must not be empty.")
    candidate = Path(cleaned)
    if ".." in candidate.parts:
        raise PermissionError("Path traversal ('..') is not allowed.")
    resolved = candidate.expanduser().resolve()
    if seat_id != "seat_host":
        base_dir = store.data_dir.resolve()
        if not resolved.is_relative_to(base_dir):
            raise PermissionError(
                f"Seat '{seat_id}' may only access archive paths inside the server data directory."
            )
    return resolved


def dispatch_rpc_method(
    store: HeadlessLibraryStore,
    method: str,
    params: Mapping[str, object] | None = None,
    *,
    seat_id: str = "seat_host",
    seat_role: SeatRole = "gm",
) -> object:
    """Execute one local or remote JSON-RPC operation against HeadlessLibraryStore."""
    args = dict(params or {})

    if method == "campaign.list":
        return [c.model_dump(mode="json") for c in store.list_campaigns()]
    if method == "campaign.create":
        raw_rs = args.get("ruleset")
        ruleset_arg = str(raw_rs) if isinstance(raw_rs, str) and raw_rs.strip() else None
        raw_adv_id = args.get("adventure_id")
        adv_id_arg = (
            str(raw_adv_id).strip() if isinstance(raw_adv_id, str) and raw_adv_id.strip() else None
        )
        meta = store.create_campaign(
            str(args["campaign_id"]),
            str(args.get("name", args["campaign_id"])),
            ruleset_arg,
            adventure_id=adv_id_arg,
            scene_seed=str(args["scene_seed"]) if args.get("scene_seed") else None,
            description=str(args.get("description", "")),
        )
        return meta.model_dump(mode="json")
    if method == "campaign.info":
        return store.get_campaign_info(str(args["campaign_id"]))
    if method == "campaign.delete":
        store.delete_campaign(str(args["campaign_id"]))
        return {"deleted": str(args["campaign_id"])}
    if method == "campaign.export":
        out_path = _validate_rpc_file_path(
            store, str(args.get("output_path") or ""), seat_id=seat_id
        )
        out = store.export_campaign(str(args["campaign_id"]), out_path)
        return {"archive_path": str(out)}
    if method == "campaign.import":
        arc_path = _validate_rpc_file_path(
            store, str(args.get("archive_path") or ""), seat_id=seat_id
        )
        meta = store.import_campaign(
            arc_path,
            override_campaign_id=str(args["campaign_id"]) if args.get("campaign_id") else None,
        )
        return meta.model_dump(mode="json")

    if method == "session.status":
        return store.session_status().model_dump(mode="json")
    if method == "session.start":
        return store.start_session(str(args["campaign_id"])).model_dump(mode="json")
    if method == "session.switch":
        return store.switch_session(str(args["campaign_id"])).model_dump(mode="json")
    if method == "session.wrap_up":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'session.wrap_up' requires Host/GM/Co-GM permission.")
        snap = store.wrap_up_session().model_dump(mode="json")
        rt = store.ensure_active_runtime()
        rec_dump = (
            rt.active_session_record.model_dump(mode="json")
            if rt.active_session_record is not None
            else None
        )
        return {**snap, "recap": rt.last_wrap_up_recap, "session_record": rec_dump}
    if method == "session.end":
        return store.end_session().model_dump(mode="json")
    if method == "session.list_reports":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'session.list_reports' requires Host/GM/Co-GM permission.")
        return store.ensure_active_runtime().list_session_reports()
    if method == "session.list_backups":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'session.list_backups' requires Host/GM permission.")
        return {"backups": store.list_rolling_backups()}
    if method == "session.restore_backup":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'session.restore_backup' requires Host/GM permission.")
        raw_path = str(args.get("backup_path") or "").strip()
        if not raw_path:
            raise ValueError("Missing 'backup_path'.")
        return store.restore_session_backup(Path(raw_path))
    if method == "session.resume_interrupted":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(
                "RPC 'session.resume_interrupted' requires Host/GM/Co-GM permission."
            )
        rt = store.ensure_active_runtime()
        rec = rt.lifecycle_manager.resume_interrupted_session(
            rt.event_store, str(args["session_id"])
        )
        rt.active_session_record = rec
        rt.interrupted_sessions = [
            s for s in rt.interrupted_sessions if s.session_id != rec.session_id
        ]
        return {"session_record": rec.model_dump(mode="json")}
    if method == "session.checkpoint":
        return store.checkpoint_session(str(args.get("label", "manual"))).model_dump(mode="json")
    if method == "session.rewind":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'session.rewind' requires Host/GM/Co-GM permission.")
        return store.rewind_session(int(str(args["event_seq"]))).model_dump(mode="json")
    if method == "session.backup":
        cid = str(args["campaign_id"]) if args.get("campaign_id") else None
        out_dir = Path(str(args["out_dir"])) if args.get("out_dir") else None
        path = store.backup_session(cid, out_dir=out_dir)
        return {"backup_path": str(path)}

    if method in {"timeline.list", "timeline.fork", "timeline.switch", "timeline.verify_recovery"}:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(f"RPC '{method}' requires Host/GM/Co-GM permission.")
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
            m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
        )
        if method == "timeline.list":
            return rt.list_timeline_state()
        if method == "timeline.fork":
            _require_not_xcard_paused(rt, is_gm_view=is_gm_view)
            fork_seq = (
                int(str(args["fork_event_seq"])) if args.get("fork_event_seq") is not None else None
            )
            return rt.fork_timeline_branch(
                str(args["branch_id"]),
                str(args.get("label", args["branch_id"])),
                fork_event_seq=fork_seq,
            )
        if method == "timeline.switch":
            _require_not_xcard_paused(rt, is_gm_view=is_gm_view)
            out = rt.switch_timeline_branch(str(args["branch_id"]))
            store._persist_active_engine()
            return out
        return rt.verify_crash_recovery()

    if method in {"usage.summary", "usage.set_budget", "usage.set_price"}:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(f"RPC '{method}' requires Host/GM/Co-GM permission.")
        rt = store.ensure_active_runtime()
        if method == "usage.summary":
            sid = str(args["session_id"]) if args.get("session_id") else None
            return rt.get_usage_summary(session_id=sid)
        if method == "usage.set_price":
            return set_usage_price(rt, args)
        return rt.set_usage_budget(args)

    if method == "system.diagnostics":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("RPC 'system.diagnostics' requires Host/GM permission.")
        rt = store.ensure_active_runtime()
        return build_sanitized_diagnostics_bundle(rt, server_mode=store.server_mode)

    if method in {
        "package.export_campaign",
        "package.import_campaign",
        "package.export_world",
        "package.import_world",
        "package.export_ruleset",
        "package.import_ruleset",
        "package.stage_import_ruleset",
    }:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(f"RPC '{method}' requires Host/GM/Co-GM permission.")
        if method == "package.export_campaign":
            cid = str(
                args.get("campaign_id")
                or (
                    store.active_engine.campaign.campaign_id
                    if store.active_engine is not None
                    else ""
                )
            )
            default_out = store.backups_dir / f"{cid}.rpgcampaign"
            out_path = (
                _validate_rpc_file_path(store, str(args["output_path"]), seat_id=seat_id)
                if args.get("output_path")
                else default_out
            )
            out = store.export_campaign(
                cid,
                out_path,
                player_safe=bool(args.get("player_safe", False)),
            )
            return {"archive_path": str(out)}
        if method == "package.import_campaign":
            arc_path = _validate_rpc_file_path(
                store, str(args.get("archive_path") or ""), seat_id=seat_id
            )
            meta = store.import_campaign(
                arc_path,
                override_campaign_id=str(args["campaign_id"]) if args.get("campaign_id") else None,
            )
            return meta.model_dump(mode="json")
        if method == "package.export_world":
            default_out = store.backups_dir / "active_world.rpgworld"
            out_path = (
                _validate_rpc_file_path(store, str(args["output_path"]), seat_id=seat_id)
                if args.get("output_path")
                else default_out
            )
            return store.export_world_archive(
                out_path,
                include_overlay=bool(args.get("include_overlay", True)),
                player_safe=bool(args.get("player_safe", False)),
            )
        if method == "package.import_world":
            arc_path = _validate_rpc_file_path(
                store, str(args.get("archive_path") or ""), seat_id=seat_id
            )
            return store.import_world_archive(arc_path)
        if method == "package.export_ruleset":
            rs_id = str(args["ruleset_id"])
            default_out = store.backups_dir / f"{rs_id}.rpgrules"
            out_path = (
                _validate_rpc_file_path(store, str(args["output_path"]), seat_id=seat_id)
                if args.get("output_path")
                else default_out
            )
            return store.export_ruleset_archive(
                rs_id,
                out_path,
                redacted_compendium=bool(args.get("redacted_compendium", True)),
            )
        if method == "package.stage_import_ruleset":
            target_id = str(args["target_ruleset_id"]) if args.get("target_ruleset_id") else None
            arc_path = _validate_rpc_file_path(
                store, str(args.get("archive_path") or ""), seat_id=seat_id
            )
            return store.studio_service.stage_ruleset_archive_import(
                arc_path,
                target_ruleset_id=target_id,
            )
        arc_path = _validate_rpc_file_path(
            store, str(args.get("archive_path") or ""), seat_id=seat_id
        )
        return store.import_ruleset_archive(arc_path)

    if method == "seat.list":
        return [s.model_dump(mode="json") for s in store.list_seats()]
    if method == "seat.invite":
        rec, token = store.invite_seat(
            role=str(args.get("role", "player")),
            label=str(args.get("label", "Guest")),
            auto_approve=bool(args.get("auto_approve", False)),
        )
        return {"seat": rec.model_dump(mode="json"), "token": token}
    if method == "seat.approve":
        return store.approve_seat(str(args["seat_id"])).model_dump(mode="json")
    if method == "seat.kick":
        return store.kick_seat(str(args["seat_id"])).model_dump(mode="json")
    if method == "seat.revoke":
        return store.revoke_token(str(args["target"])).model_dump(mode="json")

    if method == "ruleset.list":
        return store.list_rulesets()
    if method == "adventure.list":
        raw_rs_filter = args.get("ruleset_id")
        rs_filter = str(raw_rs_filter).strip() if isinstance(raw_rs_filter, str) else None
        return store.adventure_studio_service.list_adventures(rs_filter or None)
    if method == "ruleset.import":
        rs_path = _validate_rpc_file_path(store, str(args.get("path") or ""), seat_id=seat_id)
        return store.import_ruleset(rs_path)
    if method == "ruleset.validate":
        return store.validate_ruleset(str(args["path"]))

    gm_studio_methods = {
        "ruleset.get",
        "ruleset.save",
        "ruleset.wizard",
        "ruleset.ingest_document",
        "ruleset.discover_url",
        "ruleset.ingest_url",
        "ruleset.url_resume_browser_capture",
        "ruleset.url_submit_manual",
        "ruleset.url_skip_subpage",
        "ruleset.workbench_get",
        "ruleset.workbench_review",
        "ruleset.workbench_bulk_accept",
        "ruleset.workbench_confirm_absence",
        "ruleset.workbench_run_tier_b_probes",
        "ruleset.workbench_preview",
        "ruleset.workbench_commit",
        "ruleset.jit_compile_entry",
        "ruleset.jit_batch_compile",
        "ruleset.list_patterns",
        "ruleset.inject_pattern",
        "ruleset.ai_architect",
        "ruleset.build_formula",
        "ruleset.run_monte_carlo",
        "ruleset.hot_reload_campaign",
        "ruleset.analyze_dependencies",
        "ruleset.rename_property",
        "ruleset.list_paradigm_examples",
        "ruleset.evaluate_formula",
        "ruleset.simulate_balance",
        "adventure.get",
        "adventure.save",
        "adventure.delete",
        "adventure.lint",
        "adventure.ruleset_context",
        "adventure.estimate_threat",
        "adventure.export",
        "adventure.import",
    }
    if method in gm_studio_methods:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(f"RPC '{method}' requires Host/GM/Co-GM permission.")
        if method == "ruleset.get":
            return store.studio_service.get_ruleset(str(args["ruleset_id"]))
        if method == "adventure.get":
            return store.adventure_studio_service.get_adventure(
                str(args.get("module_id") or "") or None,
                from_active_session=bool(args.get("from_active_session", False)),
            )
        if method == "adventure.save":
            raw_adv = args.get("adventure")
            if not isinstance(raw_adv, Mapping):
                raise ValueError("Missing 'adventure' mapping payload.")
            return store.adventure_studio_service.save_adventure(
                cast(Mapping[str, object], raw_adv),
                apply_to_active_session=bool(args.get("apply_to_active_session", False)),
            )
        if method == "adventure.delete":
            return store.adventure_studio_service.delete_adventure(str(args["module_id"]))
        if method == "adventure.lint":
            raw_adv = args.get("adventure")
            if not isinstance(raw_adv, Mapping):
                raise ValueError("Missing 'adventure' mapping payload.")
            return store.adventure_studio_service.lint_adventure(
                cast(Mapping[str, object], raw_adv)
            )
        if method == "adventure.ruleset_context":
            raw_cat = args.get("category")
            cat_val = str(raw_cat).strip() if isinstance(raw_cat, str) and raw_cat.strip() else None
            return store.adventure_studio_service.get_ruleset_context(
                str(args["ruleset_id"]),
                compendium_query=str(args.get("compendium_query") or ""),
                category=cat_val,
                limit=int(str(args.get("limit", 30))),
            )
        if method == "adventure.estimate_threat":
            raw_specs = args.get("adversaries", ())
            adv_specs: list[Mapping[str, object]] = (
                [
                    cast(Mapping[str, object], item)
                    for item in cast(Sequence[object], raw_specs)
                    if isinstance(item, Mapping)
                ]
                if isinstance(raw_specs, Sequence) and not isinstance(raw_specs, str)
                else []
            )
            return store.adventure_studio_service.estimate_module_encounter_threat(
                str(args["ruleset_id"]),
                adv_specs,
                party_size=int(str(args.get("party_size", 2))),
            )
        if method == "adventure.export":
            out_path = _validate_rpc_file_path(
                store, str(args.get("output_path") or ""), seat_id=seat_id
            )
            return store.adventure_studio_service.export_adventure(str(args["module_id"]), out_path)
        if method == "adventure.import":
            src_path = _validate_rpc_file_path(
                store, str(args.get("source_path") or ""), seat_id=seat_id
            )
            raw_ovr = args.get("module_id")
            return store.adventure_studio_service.import_adventure(
                src_path,
                module_id_override=(
                    str(raw_ovr).strip() if isinstance(raw_ovr, str) and raw_ovr.strip() else None
                ),
            )
        if method == "ruleset.save":
            raw_rs = args.get("ruleset")
            if not isinstance(raw_rs, Mapping):
                raise ValueError("Missing 'ruleset' mapping payload.")
            return store.studio_service.save_ruleset(cast(Mapping[str, object], raw_rs))
        if method == "ruleset.wizard":
            return store.studio_service.run_wizard(args)
        if method == "ruleset.ingest_document":
            return store.studio_service.ingest_document(args)
        if method == "ruleset.discover_url":
            return store.studio_service.discover_url(args)
        if method == "ruleset.ingest_url":
            return store.studio_service.ingest_url(args)
        if method == "ruleset.url_resume_browser_capture":
            return store.studio_service.url_resume_browser_capture(args)
        if method == "ruleset.url_submit_manual":
            return store.studio_service.url_submit_manual(args)
        if method == "ruleset.url_skip_subpage":
            return store.studio_service.url_skip_subpage(args)
        if method == "ruleset.workbench_get":
            return store.studio_service.workbench_get(str(args["job_id"]))
        if method == "ruleset.workbench_review":
            return store.studio_service.workbench_review(args)
        if method == "ruleset.workbench_bulk_accept":
            return store.studio_service.workbench_bulk_accept(args)
        if method == "ruleset.workbench_confirm_absence":
            return store.studio_service.workbench_confirm_absence(args)
        if method == "ruleset.workbench_run_tier_b_probes":
            return store.studio_service.workbench_run_tier_b_probes(args)
        if method == "ruleset.workbench_preview":
            return store.studio_service.workbench_preview(args)
        if method == "ruleset.workbench_commit":
            return store.studio_service.workbench_commit(args)
        if method == "ruleset.jit_compile_entry":
            return store.studio_service.jit_compile_entry(args)
        if method == "ruleset.jit_batch_compile":
            return store.studio_service.jit_batch_compile(args)
        if method == "ruleset.list_patterns":
            return store.studio_service.list_patterns()
        if method == "ruleset.inject_pattern":
            return store.studio_service.inject_pattern(args)
        if method == "ruleset.ai_architect":
            router = store.active_runtime.llm_router if store.active_runtime is not None else None
            return store.studio_service.run_ai_architect(args, llm_router=router)
        if method == "ruleset.build_formula":
            return store.studio_service.build_formula(args)
        if method == "ruleset.run_monte_carlo":
            return store.studio_service.run_monte_carlo(args)
        if method == "ruleset.hot_reload_campaign":
            return store.studio_service.hot_reload_campaign(args)
        if method == "ruleset.analyze_dependencies":
            return store.studio_service.analyze_dependencies(args)
        if method == "ruleset.rename_property":
            return store.studio_service.rename_property(args)
        if method == "ruleset.list_paradigm_examples":
            return store.studio_service.list_paradigm_examples()
        if method == "ruleset.evaluate_formula":
            rs_id = str(args.get("ruleset_id") or "").strip()
            if rs_id:
                target_rs, _ = store.load_ruleset(rs_id)
                return store.studio_service.evaluate_formula_sandbox(target_rs, args)
            rt = store.ensure_active_runtime()
            return rt.handle_studio_action("evaluate_formula", args, seat_role=seat_role)
        if method == "ruleset.simulate_balance":
            rs_id = str(args.get("ruleset_id") or "").strip()
            if rs_id:
                target_rs, _ = store.load_ruleset(rs_id)
                return store.studio_service.simulate_balance(target_rs, args)
            rt = store.ensure_active_runtime()
            return rt.handle_studio_action("simulate_balance", args, seat_role=seat_role)

    if method == "admin.rotate_token":
        return {"admin_token": store.rotate_admin_token()}

    if method == "system.gpu_check":
        from app.cli.gpu_and_service import run_gpu_check

        report = run_gpu_check()
        inv = build_live_gpu_inventory()
        plan = plan_gpu_allocation(
            inv,
            ai_provider_configured=(store.ai_provider != "none"),
        )
        return {
            "gpu_report": report.model_dump(mode="json"),
            "allocation_plan": plan.model_dump(mode="json"),
        }

    if method == "lobby.status":
        return store.lobby_status()
    if method == "lobby.configure":
        return store.configure_lobby(args)
    if method == "lobby.start_tunnel":
        return store.start_lobby_tunnel(args)
    if method == "lobby.stop_tunnel":
        return store.stop_lobby_tunnel()
    if method == "lobby.create_invite":
        return store.create_lobby_invite(args)
    if method == "lobby.revoke_invite":
        return store.revoke_lobby_invite(str(args["invite_code"]))
    if method == "lobby.handshake":
        return store.process_lobby_handshake(args)
    if method == "lobby.waiting_status":
        return store.poll_waiting_request(str(args.get("request_id", "")))
    if method == "lobby.approve_request":
        return store.approve_waiting_request(args)
    if method == "lobby.reject_request":
        return store.reject_waiting_request(
            str(args["request_id"]),
            reason=str(args.get("reason", "")),
        )
    if method == "lobby.kick_seat":
        return store.kick_lobby_seat(str(args["seat_id"]))
    if method == "lobby.ban_seat":
        return store.ban_lobby_seat(str(args["seat_id"]))
    if method == "lobby.update_seat":
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_host_admin = (
            seat_role in {"host", "gm", "co_gm"} or m_seat.is_server_admin or seat_id == "seat_host"
        )
        if not is_host_admin:
            mutable_keys = {k for k in args if k != "seat_id"}
            if (
                seat_role == "host_player"
                and str(args.get("seat_id", "")) == seat_id
                and mutable_keys == {"spoiler_peek_enabled"}
            ):
                return store.update_lobby_seat(seat_id, args)
            raise PermissionError(
                "RPC 'lobby.update_seat' requires Host/GM/Co-GM permission "
                "(or host_player toggling own spoiler_peek_enabled)."
            )
        return store.update_lobby_seat(str(args["seat_id"]), args)

    if method == "multiplayer.status":
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
            m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
        )
        viewer_room = m_seat.room_id
        if not viewer_room and m_seat.controlled_entity_ids:
            viewer_room = rt.engine.entity_rooms.get(m_seat.controlled_entity_ids[0])
        if not viewer_room:
            viewer_room = rt.engine.entity_rooms.get(rt.engine.active_entity_id)
        return rt.multiplayer_status(
            is_gm_view=is_gm_view,
            viewer_room_id=viewer_room,
            viewer_seat_id=seat_id,
        )

    if method in {
        "multiplayer.bind_seat_entity",
        "multiplayer.disconnect_seat",
        "multiplayer.reconnect_seat",
    }:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(f"RPC '{method}' requires Host/GM/Co-GM permission.")
        rt = store.ensure_active_runtime()
        target_seat = str(args["seat_id"])
        if method == "multiplayer.bind_seat_entity":
            out = rt.bind_seat_entity(
                target_seat,
                entity_id=str(args["entity_id"]) if args.get("entity_id") else None,
                entity_name=str(args["entity_name"]) if args.get("entity_name") else None,
                room_id=str(args["room_id"]) if args.get("room_id") else None,
            )
            store._save_lobby_state()
            store._persist_active_engine()
            return out
        if method == "multiplayer.disconnect_seat":
            handoff = rt.multiplayer_gateway.disconnect_client(target_seat)
            return handoff.model_dump(mode="json")
        return rt.multiplayer_gateway.reconnect_client(
            target_seat,
            last_seen_event_seq=(
                int(str(args["last_seen_event_seq"]))
                if args.get("last_seen_event_seq") is not None
                else None
            ),
        )

    if method == "session.snapshot":
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        buf = store.get_spectator_buffer(seat_id, seat_role=m_seat.seat_role)
        now_ms_raw = args.get("now_ms")
        now_ms = int(str(now_ms_raw)) if now_ms_raw is not None else None
        return rt.build_snapshot(
            seat=m_seat,
            policy=store.lobby.policy,
            spectator_buffer=buf,
            now_ms=now_ms,
        )

    if method == "vtt.action":
        if seat_role == "spectator":
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
            m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
        )
        out = rt.handle_vtt_action(
            str(args["action"]),
            args,
            seat_id=seat_id,
            is_gm_view=is_gm_view,
        )
        store._persist_active_engine()
        return out

    if method == "sheet.action":
        if seat_role == "spectator":
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        out = rt.handle_sheet_action(
            str(args["action"]),
            args,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        store._persist_active_engine()
        return out

    if method == "handout.action":
        action_name = str(args["action"])
        read_only_handout_actions = {
            "list",
            "get_handout_media",
            "search_chronicle",
            "export_chronicle",
            "list_bookmarks",
        }
        if seat_role == "spectator" and action_name not in read_only_handout_actions:
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
            m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
        )
        return rt.handle_handout_action(
            action_name,
            args,
            seat_id=seat_id,
            is_gm_view=is_gm_view,
        )

    if method == "director.action":
        rt = store.ensure_active_runtime()
        out = rt.handle_director_action(
            str(args["action"]),
            args,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        store._persist_active_engine()
        return out

    if method == "studio.action":
        rt = store.ensure_active_runtime()
        m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
        is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
            m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
        )
        _require_not_xcard_paused(rt, is_gm_view=is_gm_view)
        out = rt.handle_studio_action(str(args["action"]), args, seat_role=seat_role)
        store._persist_active_engine()
        return out

    if method == "safety.action":
        action_name = str(args["action"])
        if seat_role == "spectator" and action_name != "status":
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        out = rt.handle_safety_action(
            action_name,
            args,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        store._persist_active_engine()
        return out

    if method == "media.action":
        action_name = str(args["action"])
        if seat_role == "spectator" and action_name != "status":
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        if action_name != "status":
            m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
            is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
                m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
            )
            _require_not_xcard_paused(rt, is_gm_view=is_gm_view)
        return rt.handle_media_action(
            action_name,
            args,
            seat_id=seat_id,
            seat_role=seat_role,
        )

    if method == "module.action":
        action_name = str(args["action"])
        if seat_role == "spectator" and action_name not in {"list", "sandbox_preview"}:
            raise PermissionError("Spectator seats are read-only.")
        rt = store.ensure_active_runtime()
        if action_name not in {"list", "sandbox_preview", "export_profile"}:
            m_seat = store.resolve_multiplayer_seat(seat_id, seat_role)
            is_gm_view = m_seat.seat_role in {"host", "gm", "co_gm"} or (
                m_seat.seat_role == "host_player" and m_seat.spoiler_peek_enabled
            )
            _require_not_xcard_paused(rt, is_gm_view=is_gm_view)
        out = rt.handle_module_action(
            action_name,
            args,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        store._persist_active_engine()
        return out

    if method == "mud.attach_info":
        return store.session_status().model_dump(mode="json")

    if method == "mud.command":
        if seat_role == "spectator":
            raise PermissionError("Spectator seats are read-only.")
        eng = store.active_engine
        if eng is None:
            cid = str(args["campaign_id"]) if args.get("campaign_id") else None
            if cid is None:
                camps = store.list_campaigns()
                if not camps:
                    raise RuntimeError("No active campaign session and library is empty.")
                cid = camps[0].campaign_id
            store.start_session(cid)
        rt = store.ensure_active_runtime()
        channel = str(args["channel"]) if args.get("channel") else None
        language = str(args["language"]) if args.get("language") else None
        expected_seq = (
            int(str(args["expected_event_seq"]))
            if args.get("expected_event_seq") is not None
            else None
        )
        now_ms = int(str(args["now_ms"])) if args.get("now_ms") is not None else None
        res = rt.execute_mud_command(
            str(args.get("command", "look")),
            seat_id=seat_id,
            seat_role=seat_role,
            channel=channel,
            language=language,
            expected_event_seq=expected_seq,
            now_ms=now_ms,
        )
        store._persist_active_engine()
        return res.model_dump(mode="json")

    raise KeyError(f"Unknown RPC method '{method}'.")


class MeddahHeadlessServer:
    """Authoritative Python asyncio HTTP + WebSocket + UNIX-Socket daemon (`meddah serve`)."""

    def __init__(
        self,
        store: HeadlessLibraryStore,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        admin_sock: Path | None = None,
        serve_web_client: bool = False,
        web_client_dir: Path | None = None,
    ) -> None:
        self.store = store
        self.host = host
        self.requested_port = port
        self.bound_port: int = port
        self.admin_sock = admin_sock
        self.serve_web_client = serve_web_client
        self.web_client_dir = web_client_dir
        self._tcp_server: asyncio.AbstractServer | None = None
        self._unix_server: asyncio.AbstractServer | None = None
        self._ws_clients: dict[asyncio.StreamWriter, tuple[str, SeatRole]] = {}
        self._rpc_lock = asyncio.Lock()
        self._shutdown_event = asyncio.Event()
        self.shutdown_checkpoint_written = False

    async def start(self) -> None:
        """Bind TCP listener and optional UNIX domain admin socket."""
        self.store.ensure_admin_token()
        self._shutdown_event.clear()

        async def _tcp_cb(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
            await self._handle_client(r, w, is_unix=False)

        self._tcp_server = await asyncio.start_server(_tcp_cb, self.host, self.requested_port)
        if self._tcp_server.sockets:
            sock_port = self._tcp_server.sockets[0].getsockname()[1]
            self.bound_port = int(sock_port)

        if self.admin_sock is not None:
            sock_path = Path(self.admin_sock)
            sock_path.parent.mkdir(parents=True, exist_ok=True)
            if sock_path.exists():
                sock_path.unlink()

            async def _unix_cb(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
                await self._handle_client(r, w, is_unix=True)

            self._unix_server = await asyncio.start_unix_server(_unix_cb, path=str(sock_path))

    async def shutdown(self) -> None:
        """Broadcast shutdown notice, write atomic checkpoint, and close listeners."""
        notice = json.dumps(
            {
                "type": "server_shutdown",
                "notice": "Meddah server shutting down gracefully; saving checkpoint.",
            }
        ).encode("utf-8")
        frame = _encode_ws_frame(notice, opcode=0x1, mask=False)
        for ws in list(self._ws_clients):
            try:
                ws.write(frame)
                ws.write(_encode_ws_frame(b"", opcode=0x8, mask=False))
                await ws.drain()
                ws.close()
            except Exception:
                pass
        self._ws_clients.clear()

        if self.store.active_engine is not None and not self.shutdown_checkpoint_written:
            self.store.checkpoint_session(label="shutdown_checkpoint")
            self.shutdown_checkpoint_written = True
        elif self.store.active_engine is not None:
            self.store._persist_active_engine()
        self.store.tunnel_manager.stop()
        self.store._close_active_runtime()

        if self._tcp_server is not None:
            self._tcp_server.close()
            await self._tcp_server.wait_closed()
            self._tcp_server = None
        if self._unix_server is not None:
            self._unix_server.close()
            await self._unix_server.wait_closed()
            self._unix_server = None
        if self.admin_sock is not None and Path(self.admin_sock).exists():
            with contextlib.suppress(OSError):
                Path(self.admin_sock).unlink()
        self._shutdown_event.set()

    async def serve_forever(self) -> None:
        """Run server loop with SIGTERM/SIGINT graceful checkpoint handlers until shutdown."""
        if self._tcp_server is None:
            await self.start()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, lambda: asyncio.create_task(self.shutdown()))
        await self._shutdown_event.wait()

    def _host_seat_role(self) -> SeatRole:
        host_seat = self.store.lobby.seats.get("seat_host")
        if host_seat is not None:
            return host_seat.seat_role
        return "gm"

    def _authenticate_tcp(
        self,
        headers: Mapping[str, str],
        query_token: str | None,
        *,
        allow_seat: bool,
    ) -> tuple[bool, str, SeatRole]:
        auth_hdr = headers.get("authorization", "")
        bearer = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else None
        token = bearer or query_token
        if self.store.verify_admin_token(token):
            return True, "seat_host", self._host_seat_role()
        if allow_seat and token:
            seat = self.store.authenticate_seat_token(token)
            if seat is not None:
                role_map: dict[str, SeatRole] = {
                    "host": "host",
                    "gm": "gm",
                    "co_gm": "co_gm",
                    "host_player": "host_player",
                    "player": "player",
                    "spectator": "spectator",
                }
                return True, seat.seat_id, role_map.get(seat.role, "player")
        return False, "", "player"

    async def _send_http(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        reason: str,
        body: bytes,
        *,
        content_type: str = "application/json",
    ) -> None:
        hdr = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            f"Content-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Access-Control-Allow-Origin: *\r\n"
            "Access-Control-Allow-Headers: Authorization, Content-Type\r\n"
            "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        writer.write(hdr + body)
        await writer.drain()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        is_unix: bool,
    ) -> None:
        try:
            raw_hdr = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError):
            writer.close()
            return

        hdr_text = raw_hdr.decode("utf-8", errors="replace")
        lines = hdr_text.split("\r\n")
        if not lines or " " not in lines[0]:
            await self._send_http(writer, 400, "Bad Request", b'{"error":"Malformed HTTP"}')
            writer.close()
            return

        req_parts = lines[0].split()
        method = req_parts[0].upper()
        target = req_parts[1] if len(req_parts) > 1 else "/"
        parsed_url = urllib.parse.urlsplit(target)
        path = parsed_url.path
        query = urllib.parse.parse_qs(parsed_url.query)
        q_token = query.get("token", [None])[0]

        headers: dict[str, str] = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        if method == "OPTIONS":
            await self._send_http(writer, 204, "No Content", b"")
            writer.close()
            return

        if method == "GET" and path == "/api/health":
            payload = json.dumps(
                {
                    "status": "ok",
                    "version": "0.6.0",
                    "mode": self.store.server_mode,
                    "ai_provider": self.store.ai_provider,
                }
            ).encode("utf-8")
            await self._send_http(writer, 200, "OK", payload)
            writer.close()
            return

        if method == "GET" and path == "/api/ready":
            st = self.store.session_status()
            payload = json.dumps(
                {
                    "ready": True,
                    "active_campaign_id": st.active_campaign_id,
                    "ruleset_hash": st.ruleset_hash,
                }
            ).encode("utf-8")
            await self._send_http(writer, 200, "OK", payload)
            writer.close()
            return

        if method == "GET" and path == "/api/v1/ruleset/active.rpgrules":
            if is_unix:
                authed, _sid, _srole = True, "seat_host", self._host_seat_role()
            else:
                authed, _sid, _srole = self._authenticate_tcp(headers, q_token, allow_seat=True)
            if not authed:
                await self._send_http(writer, 401, "Unauthorized", b'{"error":"Unauthorized"}')
                writer.close()
                return
            eng = self.store.active_engine
            if eng is None:
                await self._send_http(writer, 404, "Not Found", b'{"error":"No active ruleset"}')
                writer.close()
                return
            with tempfile.TemporaryDirectory() as tmp_d:
                zip_path = Path(tmp_d) / f"{eng.ruleset.manifest.package_id}.rpgrules"
                export_ruleset_package(eng.ruleset, zip_path, redacted_compendium=True)
                zip_bytes = zip_path.read_bytes()
            await self._send_http(
                writer,
                200,
                "OK",
                zip_bytes,
                content_type="application/zip",
            )
            writer.close()
            return

        if method == "GET" and path == "/ws/mud":
            ws_key = headers.get("sec-websocket-key")
            if not ws_key or headers.get("upgrade", "").lower() != "websocket":
                await self._send_http(writer, 400, "Bad Request", b'{"error":"Expected WebSocket"}')
                writer.close()
                return
            if is_unix:
                authed, seat_id, seat_role = True, "seat_host", self._host_seat_role()
            else:
                authed, seat_id, seat_role = self._authenticate_tcp(
                    headers, q_token, allow_seat=True
                )
            if not authed:
                await self._send_http(writer, 401, "Unauthorized", b'{"error":"Unauthorized"}')
                writer.close()
                return

            accept = _ws_accept_key(ws_key)
            handshake = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode("ascii")
            writer.write(handshake)
            await writer.drain()
            await self._serve_ws_loop(reader, writer, seat_id=seat_id, seat_role=seat_role)
            return

        if method == "POST" and path == "/api/rpc":
            content_len = int(headers.get("content-length", "0"))
            body_bytes = await reader.readexactly(content_len) if content_len > 0 else b"{}"
            try:
                rpc_req = json.loads(body_bytes.decode("utf-8"))
            except json.JSONDecodeError:
                await self._send_http(writer, 400, "Bad Request", b'{"error":"Invalid JSON"}')
                writer.close()
                return

            rpc_method = str(rpc_req.get("method", ""))
            allow_seat_methods = {
                "mud.command",
                "mud.attach_info",
                "session.snapshot",
                "session.list_reports",
                "session.list_backups",
                "session.restore_backup",
                "session.resume_interrupted",
                "session.rewind",
                "session.wrap_up",
                "timeline.fork",
                "timeline.switch",
                "timeline.list",
                "timeline.verify_recovery",
                "usage.summary",
                "usage.set_budget",
                "usage.set_price",
                "system.diagnostics",
                "package.export_campaign",
                "package.import_campaign",
                "package.export_world",
                "package.import_world",
                "package.export_ruleset",
                "package.import_ruleset",
                "package.stage_import_ruleset",
                "lobby.update_seat",
                "module.action",
                "vtt.action",
                "sheet.action",
                "handout.action",
                "director.action",
                "safety.action",
                "media.action",
                "multiplayer.status",
            }
            if rpc_method in {"lobby.handshake", "lobby.waiting_status"}:
                authed, seat_id, seat_role = True, "guest_handshake", "player"
            elif is_unix:
                authed, seat_id, seat_role = True, "seat_host", self._host_seat_role()
            else:
                host_operational_prefixes = (
                    "campaign.",
                    "lobby.",
                    "session.start",
                    "session.switch",
                    "session.end",
                    "session.checkpoint",
                    "ruleset.",
                    "studio.action",
                    "admin.rotate_token",
                    "multiplayer.",
                    "system.gpu_check",
                )
                authed, seat_id, seat_role = self._authenticate_tcp(
                    headers,
                    q_token,
                    allow_seat=(rpc_method in allow_seat_methods),
                )
                if not authed and any(
                    rpc_method == p or rpc_method.startswith(p) for p in host_operational_prefixes
                ):
                    cand_ok, cand_sid, cand_role = self._authenticate_tcp(
                        headers, q_token, allow_seat=True
                    )
                    if cand_ok:
                        cand_m_seat = self.store.resolve_multiplayer_seat(cand_sid, cand_role)
                        if cand_role == "host_player" or cand_m_seat.is_server_admin:
                            authed, seat_id, seat_role = True, cand_sid, cand_role
            if not authed:
                await self._send_http(writer, 401, "Unauthorized", b'{"error":"Unauthorized"}')
                writer.close()
                return

            rpc_params = rpc_req.get("params")
            m_auth_seat = self.store.resolve_multiplayer_seat(seat_id, seat_role)
            if (
                seat_id != "seat_host"
                and seat_role not in {"host", "gm", "co_gm"}
                and not (seat_role == "host_player" or m_auth_seat.is_server_admin)
                and rpc_params is not None
            ):
                forbidden = find_forbidden_guest_fields(rpc_params)
                if forbidden:
                    err_out = json.dumps(
                        {
                            "ok": False,
                            "error": f"Forbidden guest mutation fields: {', '.join(forbidden)}",
                        }
                    ).encode("utf-8")
                    await self._send_http(writer, 400, "Bad Request", err_out)
                    writer.close()
                    return
            try:
                async with self._rpc_lock:
                    result = await asyncio.to_thread(
                        dispatch_rpc_method,
                        self.store,
                        rpc_method,
                        rpc_params if isinstance(rpc_params, Mapping) else None,
                        seat_id=seat_id,
                        seat_role=seat_role,
                    )
                out = json.dumps({"ok": True, "result": result}).encode("utf-8")
                await self._send_http(writer, 200, "OK", out)
                await self._maybe_broadcast_after_http_rpc(
                    rpc_method,
                    rpc_params if isinstance(rpc_params, Mapping) else {},
                    result,
                    source_seat_id=seat_id,
                )
            except (KeyError, ValueError, RuntimeError, PermissionError, FileNotFoundError) as exc:
                err_out = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                await self._send_http(writer, 400, "Bad Request", err_out)
            writer.close()
            return

        if method == "GET" and path == "/api/v1/bootstrap":
            bootstrap = _default_bootstrap_payload(self.store)
            await self._send_http(writer, 200, "OK", json.dumps(bootstrap).encode("utf-8"))
            writer.close()
            return

        if method == "GET" and self.serve_web_client:
            dist_dir = self.web_client_dir or _DEFAULT_WEB_DIST_DIR
            resolved_asset = _resolve_web_static_asset(dist_dir, path)
            if resolved_asset is not None:
                asset_bytes, asset_mime = resolved_asset
                await self._send_http(writer, 200, "OK", asset_bytes, content_type=asset_mime)
                writer.close()
                return
            html = (
                b"<!doctype html><html><head><title>Meddah Headless Server</title></head>"
                b"<body><h1>Meddah Headless Server</h1>"
                b"<p>Build desktop/dist via <code>npm run build</code> in desktop/ to serve "
                b"the Unified Browser Web Client, or connect via <code>meddah attach</code> "
                b"or WebSocket <code>/ws/mud</code>.</p></body></html>"
            )
            await self._send_http(writer, 200, "OK", html, content_type="text/html; charset=utf-8")
            writer.close()
            return

        await self._send_http(writer, 404, "Not Found", b'{"error":"Not Found"}')
        writer.close()

    def _resolve_seat_room_id(self, seat_id: str) -> str | None:
        rt = self.store.active_runtime
        if rt is None:
            return None
        seat = self.store.lobby.seats.get(seat_id)
        if seat is not None:
            for eid in seat.controlled_entity_ids:
                if eid in rt.engine.entity_rooms:
                    return rt.engine.entity_rooms[eid]
            if seat.room_id:
                return seat.room_id
        return rt.engine.entity_rooms.get(rt.engine.active_entity_id)

    async def _broadcast_ws_event(
        self,
        *,
        event_type: str,
        source_seat_id: str,
        room_id: str | None = None,
        exclude_writer: asyncio.StreamWriter | None = None,
        payload: Mapping[str, object] | None = None,
        ws_meta: Mapping[str, object] | None = None,
    ) -> None:
        base_payload = {
            "type": event_type,
            "source_seat_id": source_seat_id,
            "room_id": room_id,
            **dict(payload or {}),
        }
        frame = _encode_ws_frame(json.dumps(base_payload).encode("utf-8"), opcode=0x1, mask=False)
        dead_writers: list[asyncio.StreamWriter] = []
        delay_s = self.store.lobby.connection.spectator_delay_seconds
        rt = self.store.active_runtime
        priv_raw = ws_meta.get("private_recipient_seats") if ws_meta else None
        priv_seats = (
            {str(s) for s in priv_raw} if isinstance(priv_raw, (list, tuple, set)) else None
        )
        lang_raw = ws_meta.get("language_meta") if ws_meta else None
        lang_meta = lang_raw if isinstance(lang_raw, Mapping) else None

        popup_hid_raw = ws_meta.get("handout_popup_id") if ws_meta else None
        popup_hid = str(popup_hid_raw) if popup_hid_raw else None

        for ws_writer, (dst_seat_id, dst_role) in list(self._ws_clients.items()):
            if exclude_writer is not None and ws_writer is exclude_writer:
                continue
            if (
                dst_role == "spectator"
                and delay_s > 0
                and event_type in {"mud_turn", "snapshot_updated"}
            ):
                continue
            dst_seat = self.store.resolve_multiplayer_seat(dst_seat_id, dst_role)
            is_gm = dst_seat.seat_role in {"host", "gm", "co_gm"} or (
                dst_seat.seat_role == "host_player" and dst_seat.spoiler_peek_enabled
            )
            if priv_seats is not None and not is_gm and dst_seat_id not in priv_seats:
                continue
            if room_id and not is_gm:
                dst_room = self._resolve_seat_room_id(dst_seat_id)
                if dst_room and dst_room != room_id:
                    continue
            out_frame = frame
            if event_type == "handout_popup" and popup_hid is not None and rt is not None:
                filtered_ho = rt.handout_store.get_handout_for_seat(
                    popup_hid,
                    seat_id=dst_seat_id,
                    is_gm=is_gm,
                    languages=rt.languages,
                    reader_profile=rt._reader_language_profile(dst_seat_id),
                )
                if filtered_ho is None:
                    continue
                custom_popup = {
                    **base_payload,
                    "handout": filtered_ho.model_dump(mode="json"),
                }
                out_frame = _encode_ws_frame(
                    json.dumps(custom_popup).encode("utf-8"), opcode=0x1, mask=False
                )
            elif (
                lang_meta is not None
                and not is_gm
                and rt is not None
                and event_type == "mud_turn"
                and isinstance(payload, Mapping)
                and isinstance(payload.get("result"), Mapping)
            ):
                lang_id = str(lang_meta.get("language_id", ""))
                lang_blk = rt.languages.get(lang_id)
                if lang_blk is not None:
                    dst_prof = rt.seat_language_profiles.get(
                        dst_seat_id,
                        ListenerLanguageProfile(
                            seat_id=dst_seat_id,
                            entity_id=dst_seat_id,
                            fluent_languages=("common",),
                        ),
                    )
                    filtered_msg = filter_message_for_listener(
                        str(lang_meta.get("speaker_name", source_seat_id)),
                        str(lang_meta.get("plaintext", "")),
                        lang_blk,
                        dst_prof,
                        all_languages=rt.languages,
                        speech_verb=str(lang_meta.get("speech_verb", "says")),
                    )
                    custom_payload = {
                        **base_payload,
                        "result": {
                            **dict(cast(Mapping[str, object], payload["result"])),
                            "output_lines": [filtered_msg.rendered_text],
                        },
                    }
                    out_frame = _encode_ws_frame(
                        json.dumps(custom_payload).encode("utf-8"), opcode=0x1, mask=False
                    )
            try:
                ws_writer.write(out_frame)
                await ws_writer.drain()
            except OSError:
                dead_writers.append(ws_writer)
        for dead in dead_writers:
            self._ws_clients.pop(dead, None)

    def _is_seat_active(self, seat_id: str, seat_role: str) -> bool:
        if seat_id == "seat_host":
            return True
        if seat_id in self.store.lobby.seats:
            seat = self.store.lobby.seats[seat_id]
            if seat.banned:
                return False
            if seat.device_token and seat.device_token in self.store.lobby.banned_device_tokens:
                return False
            return seat_id in self.store._lobby_seat_tokens.values()
        rec = self.store.list_seats()
        return any(s.seat_id == seat_id and s.status == "approved" for s in rec)

    async def _disconnect_seat_sockets(self, target_seat_id: str) -> None:
        to_close: list[asyncio.StreamWriter] = []
        for ws_writer, (sid, _srole) in list(self._ws_clients.items()):
            if sid == target_seat_id:
                to_close.append(ws_writer)
        for ws_writer in to_close:
            self._ws_clients.pop(ws_writer, None)
            with contextlib.suppress(OSError):
                ws_writer.write(_encode_ws_frame(b"", opcode=0x8, mask=False))
                await ws_writer.drain()
            with contextlib.suppress(OSError):
                ws_writer.close()

    async def _maybe_broadcast_after_http_rpc(
        self,
        method: str,
        params: Mapping[str, object],
        result: object,
        *,
        source_seat_id: str,
    ) -> None:
        if method in {"lobby.kick_seat", "lobby.ban_seat", "seat.kick", "seat.revoke"}:
            target_sid = str(params.get("seat_id") or params.get("target") or "")
            if target_sid:
                await self._disconnect_seat_sockets(target_sid)
        if not self._ws_clients:
            return
        if method == "safety.action" and params.get("action") == "trigger_xcard":
            if isinstance(result, Mapping) and bool(result.get("paused", False)):
                await self._broadcast_ws_event(
                    event_type="xcard_paused",
                    source_seat_id=source_seat_id,
                    room_id=None,
                    payload={"xcard": result},
                )
            else:
                await self._broadcast_ws_event(
                    event_type="snapshot_updated",
                    source_seat_id=source_seat_id,
                    room_id=None,
                    payload={"method": method},
                )
            return
        if (
            method == "handout.action"
            and params.get("action") in {"show_handout", "whisper_handout"}
            and isinstance(result, Mapping)
            and bool(result.get("pop_up", False))
        ):
            ho_obj = result.get("handout")
            ho_id = (
                str(ho_obj["handout_id"])
                if isinstance(ho_obj, Mapping) and ho_obj.get("handout_id")
                else str(params.get("handout_id") or "")
            )
            ws_meta_popup: dict[str, object] = {"handout_popup_id": ho_id}
            if result.get("visibility_mode") == "selected_seats":
                allowed = result.get("allowed_seat_ids")
                ws_meta_popup["private_recipient_seats"] = (
                    list(allowed) if isinstance(allowed, (list, tuple, set)) else []
                )
            await self._broadcast_ws_event(
                event_type="handout_popup",
                source_seat_id=source_seat_id,
                room_id=None,
                payload={"handout_id": ho_id},
                ws_meta=ws_meta_popup,
            )
            return
        mutating_prefixes = (
            "mud.command",
            "vtt.action",
            "sheet.action",
            "handout.action",
            "director.action",
            "studio.action",
            "safety.action",
            "module.action",
            "media.action",
            "multiplayer.bind_seat_entity",
            "multiplayer.disconnect_seat",
            "multiplayer.reconnect_seat",
            "lobby.",
            "timeline.",
            "usage.",
            "session.start",
            "session.switch",
            "session.rewind",
            "session.wrap_up",
            "session.end",
            "session.restore_backup",
            "session.resume_interrupted",
            "package.import_world",
            "ruleset.hot_reload_campaign",
        )
        if not any(method == p or method.startswith(p) for p in mutating_prefixes):
            return
        room_id: str | None = None
        if method == "mud.command" and isinstance(result, Mapping):
            raw_rm = result.get("current_room_id")
            room_id = str(raw_rm) if raw_rm else None
            cmd_txt = str(params.get("command") or "").strip().lower()
            rt = self.store.active_runtime
            if cmd_txt.startswith("/xcard") and rt is not None and rt.active_xcard_pause:
                await self._broadcast_ws_event(
                    event_type="xcard_paused",
                    source_seat_id=source_seat_id,
                    room_id=None,
                    payload={"xcard": rt.active_xcard_pause},
                )
                return
            first_tok = cmd_txt.split()[0] if cmd_txt else ""
            if first_tok in {
                "go",
                "move",
                "walk",
                "enter",
                "n",
                "s",
                "e",
                "w",
                "u",
                "d",
                "north",
                "south",
                "east",
                "west",
                "up",
                "down",
                "ne",
                "nw",
                "se",
                "sw",
                "in",
                "out",
            }:
                room_id = None
        ws_meta: dict[str, object] | None = None
        if method == "mud.command":
            rt = self.store.active_runtime
            if rt is not None and rt.last_turn_ws_meta:
                ws_meta = dict(rt.last_turn_ws_meta)
        await self._broadcast_ws_event(
            event_type="snapshot_updated",
            source_seat_id=source_seat_id,
            room_id=room_id,
            payload={"method": method},
            ws_meta=ws_meta,
        )

    async def _serve_ws_loop(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        seat_id: str,
        seat_role: SeatRole,
    ) -> None:
        self._ws_clients[writer] = (seat_id, seat_role)
        if (
            seat_role in {"player", "host_player"}
            and self.store.active_runtime is not None
            and seat_id in self.store.lobby.seats
        ):
            with contextlib.suppress(KeyError):
                self.store.active_runtime.multiplayer_gateway.reconnect_client(seat_id)
        try:
            while True:
                frame = await _read_ws_frame_async(reader)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    writer.write(_encode_ws_frame(b"", opcode=0x8, mask=False))
                    await writer.drain()
                    break
                if opcode == 0x9:
                    writer.write(_encode_ws_frame(payload, opcode=0xA, mask=False))
                    await writer.drain()
                    continue
                if opcode != 0x1:
                    continue

                if not self._is_seat_active(seat_id, seat_role):
                    err = json.dumps(
                        {"type": "error", "error": "Seat has been disconnected or revoked."}
                    ).encode("utf-8")
                    with contextlib.suppress(OSError):
                        writer.write(_encode_ws_frame(err, opcode=0x1, mask=False))
                        writer.write(_encode_ws_frame(b"", opcode=0x8, mask=False))
                        await writer.drain()
                    break
                try:
                    raw_msg: object = json.loads(payload.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    err = json.dumps({"type": "error", "error": f"Invalid JSON: {exc}"}).encode(
                        "utf-8"
                    )
                    writer.write(_encode_ws_frame(err, opcode=0x1, mask=False))
                    await writer.drain()
                    continue
                if not isinstance(raw_msg, Mapping):
                    err = json.dumps(
                        {"type": "error", "error": "WebSocket message must be a JSON object."}
                    ).encode("utf-8")
                    writer.write(_encode_ws_frame(err, opcode=0x1, mask=False))
                    await writer.drain()
                    continue
                msg = dict(raw_msg)
                if msg.get("type") == "handshake":
                    client_ver = str(msg.get("protocol_version", "1.0"))
                    compat_ok, _minor_drift, compat_reason = check_protocol_compatibility(
                        client_ver, "1.0"
                    )
                    active_hash = (
                        self.store.active_engine.ruleset.content_hash()
                        if self.store.active_engine is not None
                        else None
                    )
                    client_hash = str(msg["ruleset_hash"]) if msg.get("ruleset_hash") else None
                    mismatch = bool(active_hash and client_hash and client_hash != active_hash)
                    ack = json.dumps(
                        {
                            "type": "handshake_ack",
                            "compatible": compat_ok,
                            "reason": compat_reason,
                            "server_protocol_version": "1.0",
                            "ruleset_hash": active_hash,
                            "ruleset_mismatch": mismatch,
                            "ruleset_download_url": "/api/v1/ruleset/active.rpgrules",
                        }
                    ).encode("utf-8")
                    writer.write(_encode_ws_frame(ack, opcode=0x1, mask=False))
                    await writer.drain()
                    continue
                m_ws_seat = self.store.resolve_multiplayer_seat(seat_id, seat_role)
                if (
                    seat_id != "seat_host"
                    and seat_role not in {"host", "gm", "co_gm"}
                    and not (seat_role == "host_player" or m_ws_seat.is_server_admin)
                ):
                    forbidden = find_forbidden_guest_fields(msg)
                    if forbidden:
                        err = json.dumps(
                            {
                                "type": "error",
                                "error": f"Forbidden guest mutation fields: {', '.join(forbidden)}",
                            }
                        ).encode("utf-8")
                        writer.write(_encode_ws_frame(err, opcode=0x1, mask=False))
                        await writer.drain()
                        continue
                cmd_text = str(msg.get("command", "look"))
                cid = str(msg["campaign_id"]) if msg.get("campaign_id") else None
                channel = str(msg["channel"]) if msg.get("channel") else None
                language = str(msg["language"]) if msg.get("language") else None
                expected_seq = msg.get("expected_event_seq")
                now_ms_val = msg.get("now_ms")
                res_room: str | None = None
                turn_payload: object | None = None
                ws_meta: dict[str, object] | None = None
                try:
                    async with self._rpc_lock:
                        res = await asyncio.to_thread(
                            dispatch_rpc_method,
                            self.store,
                            "mud.command",
                            {
                                "command": cmd_text,
                                "campaign_id": cid,
                                "channel": channel,
                                "language": language,
                                "expected_event_seq": expected_seq,
                                "now_ms": now_ms_val,
                            },
                            seat_id=seat_id,
                            seat_role=seat_role,
                        )
                        rt_now = self.store.active_runtime
                        ws_meta = (
                            dict(rt_now.last_turn_ws_meta)
                            if rt_now is not None and rt_now.last_turn_ws_meta
                            else None
                        )
                    turn_payload = res
                    if isinstance(res, Mapping):
                        raw_rm = res.get("current_room_id")
                        res_room = str(raw_rm) if raw_rm else None
                    out = json.dumps({"type": "mud_turn", "result": res}).encode("utf-8")
                except (KeyError, ValueError, RuntimeError, PermissionError) as exc:
                    out = json.dumps({"type": "error", "error": str(exc)}).encode("utf-8")
                except Exception as exc:
                    out = json.dumps({"type": "error", "error": f"Internal error: {exc}"}).encode(
                        "utf-8"
                    )
                writer.write(_encode_ws_frame(out, opcode=0x1, mask=False))
                await writer.drain()
                if turn_payload is not None:
                    cmd_low = cmd_text.strip().lower()
                    rt_now = self.store.active_runtime
                    if (
                        cmd_low.startswith("/xcard")
                        and rt_now is not None
                        and rt_now.active_xcard_pause
                    ):
                        await self._broadcast_ws_event(
                            event_type="xcard_paused",
                            source_seat_id=seat_id,
                            room_id=None,
                            payload={"xcard": rt_now.active_xcard_pause},
                        )
                    else:
                        await self._broadcast_ws_event(
                            event_type="mud_turn",
                            source_seat_id=seat_id,
                            room_id=res_room,
                            exclude_writer=writer,
                            payload={"result": turn_payload},
                            ws_meta=ws_meta,
                        )
        except (OSError, json.JSONDecodeError):
            pass
        finally:
            self._ws_clients.pop(writer, None)
            still_connected = any(s_id == seat_id for s_id, _ in self._ws_clients.values())
            if (
                not still_connected
                and seat_role in {"player", "host_player"}
                and self.store.active_runtime is not None
                and seat_id in self.store.lobby.seats
            ):
                with contextlib.suppress(KeyError):
                    self.store.active_runtime.multiplayer_gateway.disconnect_client(seat_id)
            with contextlib.suppress(OSError):
                writer.close()


class _UnixHttpConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 10.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self.socket_path)
        self.sock = sock


class HeadlessRpcClient:
    """Dispatches admin or MUD RPC calls to local UNIX socket, HTTP server, or local store."""

    def __init__(
        self,
        *,
        store: HeadlessLibraryStore | None = None,
        server_url: str | None = None,
        admin_sock: Path | None = None,
        token: str | None = None,
    ) -> None:
        self.store = store
        self.server_url = server_url.rstrip("/") if server_url else None
        self.admin_sock = admin_sock
        self.token = token

    def call(self, method: str, params: Mapping[str, object] | None = None) -> object:
        """Execute RPC call across configured transport."""
        body = json.dumps({"method": method, "params": dict(params or {})}).encode("utf-8")
        if self.admin_sock is not None and Path(self.admin_sock).exists():
            conn = _UnixHttpConnection(str(self.admin_sock))
            conn.request(
                "POST", "/api/rpc", body=body, headers={"Content-Type": "application/json"}
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            conn.close()
            parsed = json.loads(raw)
            if not parsed.get("ok"):
                raise RuntimeError(str(parsed.get("error", f"HTTP {resp.status}")))
            return parsed["result"]

        if self.server_url is not None:
            headers = {"Content-Type": "application/json"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            req = urllib.request.Request(
                f"{self.server_url}/api/rpc",
                data=body,
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=15.0) as resp:
                    parsed = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"Server error {exc.code}: {err_body}") from exc
            if not parsed.get("ok"):
                raise RuntimeError(str(parsed.get("error", "RPC error")))
            return parsed["result"]

        if self.store is not None:
            return dispatch_rpc_method(self.store, method, params)

        raise RuntimeError("No HeadlessRpcClient transport configured.")


class WsMudClient:
    """Zero-dependency RFC 6455 WebSocket client for `meddah attach --server ...`."""

    def __init__(
        self,
        server_url: str,
        *,
        token: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._sock: socket.socket | None = None

    def connect(self) -> None:
        """Open TCP connection and complete RFC 6455 HTTP 101 WebSocket handshake."""
        parsed = urllib.parse.urlsplit(self.server_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme in {"https", "wss"} else 80)
        sock = socket.create_connection((host, port), timeout=self.timeout)
        ws_key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        lines = [
            "GET /ws/mud HTTP/1.1",
            f"Host: {host}:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
        ]
        if self.token:
            lines.append(f"Authorization: Bearer {self.token}")
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
        sock.sendall(req)

        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                sock.close()
                raise ConnectionError("WebSocket handshake closed before completion.")
            buf.extend(chunk)
        status_line = buf.decode("utf-8", errors="replace").split("\r\n", 1)[0]
        if "101" not in status_line:
            sock.close()
            raise PermissionError(f"WebSocket handshake failed: {status_line}")
        self._sock = sock

    def send_command(self, command: str, *, campaign_id: str | None = None) -> MudTurnResult:
        """Send one MUD command over WebSocket and parse the returned MudTurnResult."""
        if self._sock is None:
            self.connect()
        assert self._sock is not None
        payload = json.dumps({"command": command, "campaign_id": campaign_id}).encode("utf-8")
        self._sock.sendall(_encode_ws_frame(payload, opcode=0x1, mask=True))
        while True:
            frame = _read_ws_frame_sync(self._sock)
            if frame is None:
                raise ConnectionError("WebSocket stream closed unexpectedly.")
            opcode, data = frame
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by server.")
            if opcode == 0x9:
                self._sock.sendall(_encode_ws_frame(data, opcode=0xA, mask=True))
                continue
            if opcode == 0x1:
                parsed = json.loads(data.decode("utf-8"))
                if parsed.get("type") == "error":
                    raise RuntimeError(str(parsed.get("error", "Remote command failed")))
                if parsed.get("type") != "mud_turn":
                    continue
                return MudTurnResult.model_validate(cast(dict[str, object], parsed["result"]))

    def close(self) -> None:
        """Send clean WebSocket close frame and close underlying socket."""
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.sendall(_encode_ws_frame(b"", opcode=0x8, mask=True))
            with contextlib.suppress(OSError):
                self._sock.close()
            self._sock = None
