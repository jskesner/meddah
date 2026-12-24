"""Multi-campaign disk library, hot-swappable active session, seats, backups & tokens."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import stat
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

from app.cli.adventure_studio_service import AdventureStudioService
from app.cli.models import (
    AdventureModuleSpec,
    AiProviderChoice,
    CampaignMetadata,
    CheckpointSummary,
    HeadlessSeatRole,
    RoomNodeSpec,
    SeatRecord,
    ServerMode,
    SessionStatusSnapshot,
    resolve_headless_secret,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_runtime import SessionRuntime
from app.cli.starter_adventure import (
    build_neutral_sandbox_adventure,
    load_adventure_for_ruleset,
    resolve_sample_rulesets_dir,
)
from app.cli.studio_service import RulesetStudioService
from app.cli.tunnel_manager import TunnelProcessManager
from app.ingestion import import_ruleset_data, import_ruleset_file, lint_ruleset_schema
from app.multiplayer import (
    ConnectionTier,
    ConnectionTierConfig,
    HandshakeRequest,
    InviteTokenSpec,
    LobbyManager,
    SpectatorAudienceMode,
    SpectatorDelayBuffer,
    TablePolicyConfig,
    TunnelProvider,
    WaitingRoomRequest,
    build_connection_descriptor,
    resolve_seat_permissions,
)
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    PackageManifest,
    PvpCovertPolicy,
    RulesetSchema,
    SeatRole,
    VmEvent,
    replay_events,
    state_hash,
)
from app.storage import (
    CampaignEventStore,
    CampaignPins,
    export_campaign_package,
    export_ruleset_package,
    export_world_package,
    import_campaign_package,
    import_ruleset_package,
    import_world_package,
    safe_read_zip_entries,
)
from app.storage.package_manager import extract_ruleset_sidecars
from app.world_gen import WorldOverlayEngine, WorldTemplate

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _safe_id(raw_id: str, label: str = "identifier") -> str:
    cleaned = raw_id.strip()
    if (
        not cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or cleaned.startswith(".")
    ):
        raise ValueError(f"Unsafe {label}: {raw_id!r}")
    return cleaned


def _safe_extract_campaign_zip(archive_path: Path) -> dict[str, dict[str, object]]:
    """Safely extract JSON files from a .rpgcampaign zip preventing Zip-Slip & symlinks."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"Campaign archive not found: {archive_path}")
    extracted: dict[str, dict[str, object]] = {}
    with zipfile.ZipFile(archive_path, "r") as zf:
        total_uncompressed = 0
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(
                    f"Symlink entries are forbidden in campaign archive: {info.filename}"
                )
            member = info.filename
            if member.startswith("/") or member.startswith("\\") or ".." in Path(member).parts:
                raise ValueError(f"Unsafe path in campaign archive: {member!r}")
            total_uncompressed += info.file_size
            if total_uncompressed > 50 * 1024 * 1024:
                raise ValueError("Campaign archive exceeds 50 MB uncompressed limit.")
            if not info.is_dir() and member.endswith(".json"):
                raw_obj = json.loads(zf.read(info).decode("utf-8"))
                if not isinstance(raw_obj, dict):
                    raise ValueError(f"Expected JSON object in '{member}'.")
                extracted[member] = cast(dict[str, object], raw_obj)
    return extracted


class HeadlessLibraryStore:
    """Manages multi-campaign disk storage, one active session, seats, rulesets & backups."""

    def __init__(
        self,
        data_dir: Path,
        *,
        sample_rulesets_dir: Path | None = None,
        server_mode: ServerMode = "table",
        ai_provider: AiProviderChoice = "none",
    ) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.campaigns_dir = self.data_dir / "campaigns"
        self.rulesets_dir = self.data_dir / "rulesets"
        self.adventures_dir = self.data_dir / "adventures"
        self.backups_dir = self.data_dir / "backups"
        self.config_dir = self.data_dir / "config"
        self.logs_dir = self.data_dir / "logs"
        for sub in (
            self.campaigns_dir,
            self.rulesets_dir,
            self.adventures_dir,
            self.backups_dir,
            self.config_dir,
            self.logs_dir,
        ):
            sub.mkdir(parents=True, exist_ok=True)

        resolved_default = resolve_sample_rulesets_dir()
        self.sample_rulesets_dir: Path | None = (
            sample_rulesets_dir
            if sample_rulesets_dir is not None
            else (resolved_default if resolved_default.is_dir() else None)
        )
        self.server_mode: ServerMode = server_mode
        self.ai_provider: AiProviderChoice = ai_provider
        self._active_engine: MudSessionEngine | None = None
        self._active_runtime: SessionRuntime | None = None
        self.lobby = LobbyManager()
        self.lobby.register_seat(
            MultiplayerSeatRecord(
                seat_id="seat_host",
                display_name="Host GM",
                seat_role="host",
                is_server_admin=True,
                controlled_entity_ids=("pc_lead",),
                connected=True,
            )
        )
        self._lobby_seat_tokens: dict[str, str] = {}
        self._approved_waiting_deliveries: dict[str, dict[str, object]] = {}
        self._waiting_remember_prefs: dict[str, bool] = {}
        self._spectator_buffers: dict[str, SpectatorDelayBuffer] = {}
        self._lobby_seq = 0
        self._seats_file = self.config_dir / "seats.json"
        self._lobby_state_file = self.config_dir / "lobby_state.json"
        self._ensure_default_host_seat()
        self._load_lobby_state()
        self.tunnel_manager = TunnelProcessManager()
        self.studio_service = RulesetStudioService(self)
        self.adventure_studio_service = AdventureStudioService(self)

    def _save_lobby_state(self) -> None:
        payload = {
            "connection": self.lobby.connection.model_dump(mode="json"),
            "policy": self.lobby.policy.model_dump(mode="json"),
            "seats": {k: v.model_dump(mode="json") for k, v in sorted(self.lobby.seats.items())},
            "invites": {
                k: v.model_dump(mode="json") for k, v in sorted(self.lobby.invites.items())
            },
            "waiting_room": {
                k: v.model_dump(mode="json") for k, v in sorted(self.lobby.waiting_room.items())
            },
            "banned_device_tokens": sorted(self.lobby.banned_device_tokens),
            "remembered_devices": dict(sorted(self.lobby.remembered_devices.items())),
            "lobby_seat_tokens": dict(sorted(self._lobby_seat_tokens.items())),
            "lobby_seq": self._lobby_seq,
        }
        tmp_path = self._lobby_state_file.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self._lobby_state_file)

    def _load_lobby_state(self) -> None:
        if not self._lobby_state_file.is_file():
            return
        try:
            raw = json.loads(self._lobby_state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        if isinstance(raw.get("connection"), dict):
            self.lobby.connection = ConnectionTierConfig.model_validate(raw["connection"])
        if isinstance(raw.get("policy"), dict):
            self.lobby.policy = TablePolicyConfig.model_validate(raw["policy"])
        if isinstance(raw.get("seats"), dict):
            loaded_seats = {
                str(k): MultiplayerSeatRecord.model_validate(v)
                for k, v in raw["seats"].items()
                if isinstance(v, dict)
            }
            if loaded_seats:
                self.lobby.seats = loaded_seats
        if isinstance(raw.get("invites"), dict):
            self.lobby.invites = {
                str(k): InviteTokenSpec.model_validate(v)
                for k, v in raw["invites"].items()
                if isinstance(v, dict)
            }
        if isinstance(raw.get("waiting_room"), dict):
            self.lobby.waiting_room = {
                str(k): WaitingRoomRequest.model_validate(v)
                for k, v in raw["waiting_room"].items()
                if isinstance(v, dict)
            }
        if isinstance(raw.get("banned_device_tokens"), list):
            self.lobby.banned_device_tokens = {str(t) for t in raw["banned_device_tokens"] if t}
        if isinstance(raw.get("remembered_devices"), dict):
            self.lobby.remembered_devices = {
                str(k): str(v) for k, v in raw["remembered_devices"].items()
            }
        if isinstance(raw.get("lobby_seat_tokens"), dict):
            self._lobby_seat_tokens = {str(k): str(v) for k, v in raw["lobby_seat_tokens"].items()}
        if isinstance(raw.get("lobby_seq"), int):
            self._lobby_seq = raw["lobby_seq"]

    def _ensure_default_host_seat(self) -> None:
        if not self._seats_file.is_file():
            host = SeatRecord(
                seat_id="seat_host",
                label="Host GM",
                role="host",
                status="approved",
                token_hash=_hash_token("local_unix_socket_host"),
                entity_id="pc_lead",
            )
            self._save_seats({"seat_host": host})

    def _load_seats(self) -> dict[str, SeatRecord]:
        if not self._seats_file.is_file():
            return {}
        raw = json.loads(self._seats_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {str(k): SeatRecord.model_validate(v) for k, v in raw.items()}

    def _save_seats(self, seats: Mapping[str, SeatRecord]) -> None:
        serialized = {k: v.model_dump(mode="json") for k, v in sorted(seats.items())}
        self._seats_file.write_text(json.dumps(serialized, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # Admin Token & Secrets
    # ------------------------------------------------------------------

    def get_configured_admin_token(self) -> str | None:
        """Return currently active admin token from env, Docker secret mount, or local file."""
        return resolve_headless_secret("MEDDAH_ADMIN_TOKEN", config_dir=self.config_dir)

    def ensure_admin_token(self) -> str:
        """Return existing admin token or generate and persist a fresh high-entropy token."""
        existing = self.get_configured_admin_token()
        if existing:
            return existing
        token = f"mdh_adm_{secrets.token_urlsafe(24)}"
        secret_file = self.config_dir / "meddah_admin_token.secret"
        secret_file.write_text(token, encoding="utf-8")
        return token

    def rotate_admin_token(self) -> str:
        """Generate and persist a rotated high-entropy MEDDAH_ADMIN_TOKEN."""
        token = f"mdh_adm_{secrets.token_urlsafe(24)}"
        secret_file = self.config_dir / "meddah_admin_token.secret"
        secret_file.write_text(token, encoding="utf-8")
        if "MEDDAH_ADMIN_TOKEN" in os.environ:
            os.environ["MEDDAH_ADMIN_TOKEN"] = token
        return token

    def verify_admin_token(self, candidate: str | None) -> bool:
        """Constant-time comparison against active admin token."""
        if not candidate:
            return False
        expected = self.get_configured_admin_token()
        if not expected:
            return False
        return hmac.compare_digest(candidate.strip(), expected)

    # ------------------------------------------------------------------
    # Ruleset Library Management
    # ------------------------------------------------------------------

    def _discover_ruleset_files(self) -> dict[str, Path]:
        found: dict[str, Path] = {}
        search_roots: list[Path] = []
        if self.sample_rulesets_dir is not None and self.sample_rulesets_dir.is_dir():
            search_roots.append(self.sample_rulesets_dir)
        search_roots.append(self.rulesets_dir)

        for root in search_roots:
            for path in sorted(root.rglob("*.json")):
                if path.name in {"creation.json", "advancement.json", "scenarios.json"}:
                    continue
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and isinstance(raw.get("manifest"), dict):
                        manifest = PackageManifest.model_validate(raw["manifest"])
                        if manifest.package_type == "ruleset":
                            found[manifest.package_id] = path
                except Exception:
                    continue
        for rp in sorted(self.rulesets_dir.glob("*.rpgrules")):
            try:
                ruleset, _ = import_ruleset_file(rp)
                found[ruleset.manifest.package_id] = rp
            except Exception:
                continue
        return found

    def list_rulesets(self) -> list[dict[str, object]]:
        """List discovered and imported rulesets with package_id, name, version & hash."""
        entries: list[dict[str, object]] = []
        for pkg_id, path in sorted(self._discover_ruleset_files().items()):
            try:
                ruleset, _ = import_ruleset_file(path)
                entries.append(
                    {
                        "package_id": pkg_id,
                        "name": ruleset.manifest.name,
                        "version": ruleset.manifest.version,
                        "ruleset_hash": ruleset.content_hash(),
                        "path": str(path),
                    }
                )
            except Exception:
                continue
        return entries

    def load_ruleset(self, ruleset_id_or_path: str) -> tuple[RulesetSchema, Path]:
        """Resolve a ruleset by package_id or filesystem path."""
        candidate = Path(ruleset_id_or_path)
        if candidate.is_file():
            ruleset, _ = import_ruleset_file(candidate)
            return ruleset, candidate
        discovered = self._discover_ruleset_files()
        if ruleset_id_or_path not in discovered:
            raise KeyError(
                f"Unknown ruleset '{ruleset_id_or_path}'. Available: {sorted(discovered)}"
            )
        path = discovered[ruleset_id_or_path]
        ruleset, _ = import_ruleset_file(path)
        return ruleset, path

    def import_ruleset(self, source_path: Path) -> dict[str, object]:
        """Validate and copy a .rpgrules or ruleset.json file into <data_dir>/rulesets/."""
        ruleset, staging_job = import_ruleset_file(source_path)
        pkg_id = _safe_id(ruleset.manifest.package_id, "package_id")
        dest = self.rulesets_dir / f"{pkg_id}.json"
        dest.write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")
        return {
            "package_id": pkg_id,
            "name": ruleset.manifest.name,
            "ruleset_hash": ruleset.content_hash(),
            "path": str(dest),
            "warnings": list(staging_job.warnings),
        }

    def validate_ruleset(self, target: Path | str) -> dict[str, object]:
        """Run deterministic importer, graph validation, and Phase 2B static linter."""
        path = Path(target)
        if path.is_file():
            ruleset, staging_job = import_ruleset_file(path)
            import_warnings = list(staging_job.warnings)
        else:
            ruleset = self.load_ruleset(str(target))[0]
            import_warnings = []
        graph_errors = ruleset.validate_graph()
        lint_report = lint_ruleset_schema(ruleset)
        return {
            "package_id": ruleset.manifest.package_id,
            "ruleset_hash": ruleset.content_hash(),
            "valid": lint_report.is_valid and not graph_errors,
            "graph_errors": list(graph_errors),
            "lint_diagnostics": [d.model_dump(mode="json") for d in lint_report.diagnostics],
            "import_warnings": import_warnings,
        }

    # ------------------------------------------------------------------
    # Multi-Campaign Library CRUD + Export/Import
    # ------------------------------------------------------------------

    def _campaign_dir(self, campaign_id: str) -> Path:
        cid = _safe_id(campaign_id, "campaign_id")
        return self.campaigns_dir / cid

    def list_campaigns(self) -> list[CampaignMetadata]:
        """Return all stored campaigns sorted by created_order and campaign_id."""
        items: list[CampaignMetadata] = []
        for meta_path in sorted(self.campaigns_dir.glob("*/campaign.json")):
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            items.append(CampaignMetadata.model_validate(raw))
        items.sort(key=lambda c: (c.created_order, c.campaign_id))
        return items

    def get_campaign_info(self, campaign_id: str) -> dict[str, object]:
        """Return stored metadata, snapshot event count, and checkpoints for one campaign."""
        cdir = self._campaign_dir(campaign_id)
        meta_path = cdir / "campaign.json"
        if not meta_path.is_file():
            raise KeyError(f"Unknown campaign '{campaign_id}'.")
        meta = CampaignMetadata.model_validate_json(meta_path.read_text(encoding="utf-8"))
        snap_path = cdir / "session_snapshot.json"
        event_seq = 0
        checkpoints: list[object] = []
        if snap_path.is_file():
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            if isinstance(snap, dict):
                raw_state = snap.get("state")
                if isinstance(raw_state, dict):
                    event_seq = int(raw_state.get("event_seq", 0))
                raw_cps = snap.get("checkpoints")
                if isinstance(raw_cps, list):
                    checkpoints = raw_cps
        return {
            **meta.model_dump(mode="json"),
            "event_seq": event_seq,
            "checkpoint_count": len(checkpoints),
            "active": (
                self._active_engine is not None
                and self._active_engine.campaign.campaign_id == meta.campaign_id
            ),
        }

    def create_campaign(
        self,
        campaign_id: str,
        name: str,
        ruleset_id_or_path: str | None = None,
        *,
        adventure_id: str | None = None,
        scene_seed: str | None = None,
        description: str = "",
    ) -> CampaignMetadata:
        """Create and initialize a playable campaign pinned to a validated ruleset & adventure."""
        cid = _safe_id(campaign_id, "campaign_id")
        cdir = self._campaign_dir(cid)
        if cdir.exists():
            raise ValueError(f"Campaign '{cid}' already exists.")

        resolved_rs = ruleset_id_or_path
        if resolved_rs is None or not str(resolved_rs).strip():
            available = self.list_rulesets()
            if not available:
                raise ValueError("No rulesets installed; import or specify a ruleset.")
            resolved_rs = str(available[0]["path"])

        ruleset, ruleset_path = self.load_ruleset(resolved_rs)
        if adventure_id and adventure_id.strip():
            adv_key = adventure_id.strip()
            if adv_key == "sandbox":
                adventure = build_neutral_sandbox_adventure(ruleset)
            else:
                adventure = self.adventure_studio_service.load_adventure_spec(
                    adv_key, ruleset=ruleset
                )
        else:
            adventure = load_adventure_for_ruleset(
                ruleset,
                ruleset_path=ruleset_path,
                sample_rulesets_dir=self.sample_rulesets_dir,
            )

        existing_count = len(self.list_campaigns())
        adv_file = cdir / "adventure.json"
        meta = CampaignMetadata(
            campaign_id=cid,
            name=name.strip() or cid,
            ruleset_id=ruleset.manifest.package_id,
            ruleset_hash=ruleset.content_hash(),
            ruleset_path=str(ruleset_path),
            adventure_id=adventure.module_id,
            adventure_path=str(adv_file),
            scene_seed=scene_seed or f"seed_{cid}",
            description=description,
            created_order=existing_count + 1,
        )
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "campaign.json").write_text(meta.model_dump_json(indent=2), encoding="utf-8")
        (cdir / "ruleset.json").write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")
        adv_file.write_text(adventure.model_dump_json(indent=2), encoding="utf-8")

        engine = MudSessionEngine(
            meta,
            ruleset,
            adventure=adventure,
            ruleset_path=ruleset_path,
            sample_rulesets_dir=self.sample_rulesets_dir,
        )
        engine.create_checkpoint(label="initial_bootstrap")
        (cdir / "session_snapshot.json").write_text(
            json.dumps(engine.to_snapshot_dict(), indent=2),
            encoding="utf-8",
        )
        return meta

    def delete_campaign(self, campaign_id: str) -> None:
        """Delete a stored campaign folder; detaches active engine first if loaded."""
        cid = _safe_id(campaign_id, "campaign_id")
        cdir = self._campaign_dir(cid)
        if not cdir.is_dir():
            raise KeyError(f"Unknown campaign '{cid}'.")
        if self._active_engine is not None and self._active_engine.campaign.campaign_id == cid:
            self._close_active_runtime()
            self._active_engine = None
        shutil.rmtree(cdir)

    def export_campaign(
        self,
        campaign_id: str,
        output_path: Path,
        *,
        player_safe: bool = False,
    ) -> Path:
        """Export a portable .rpgcampaign archive with WAL SQLite, pins, ruleset & snapshot."""
        cid = _safe_id(campaign_id, "campaign_id")
        cdir = self._campaign_dir(cid)
        if not (cdir / "campaign.json").is_file():
            raise KeyError(f"Unknown campaign '{cid}'.")
        if self._active_engine is not None and self._active_engine.campaign.campaign_id == cid:
            self._persist_active_engine()
        meta = CampaignMetadata.model_validate_json((cdir / "campaign.json").read_text("utf-8"))
        ruleset, _ = import_ruleset_file(cdir / "ruleset.json")
        if (
            self._active_runtime is not None
            and self._active_engine is not None
            and self._active_engine.campaign.campaign_id == cid
        ):
            ev_store = self._active_runtime.event_store
            self._active_runtime.sync_event_store()
        else:
            ev_store = CampaignEventStore(cdir)
            if not (ev_store.pins_path.is_file() and ev_store.db_path.is_file()):
                eng = self._load_engine_from_disk(cid)
                ev_store.initialize_campaign(
                    CampaignPins(
                        campaign_id=meta.campaign_id,
                        name=meta.name,
                        ruleset_id=meta.ruleset_id,
                        ruleset_hash=meta.ruleset_hash,
                        world_id=eng.adventure.module_id,
                        scene_seed=meta.scene_seed,
                    ),
                    ruleset,
                    eng.initial_state,
                )
                if eng.event_log:
                    ev_store.append_events(ruleset, eng.event_log)

        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        export_campaign_package(ev_store, dest, player_safe=player_safe)
        with zipfile.ZipFile(dest, "a", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname in ("campaign.json", "ruleset.json", "session_snapshot.json"):
                fp = cdir / fname
                if fp.is_file():
                    zf.write(fp, arcname=fname)
        return dest

    def import_campaign(
        self,
        archive_path: Path,
        *,
        override_campaign_id: str | None = None,
    ) -> CampaignMetadata:
        """Safely import a .rpgcampaign archive and verify ruleset hash & replay integrity."""
        files = _safe_extract_campaign_zip(Path(archive_path))
        if "campaign.json" not in files or "ruleset.json" not in files:
            raise ValueError("Campaign archive missing required campaign.json or ruleset.json.")
        meta = CampaignMetadata.model_validate(files["campaign.json"])
        ruleset, _ = import_ruleset_data(files["ruleset.json"], source_name=archive_path.name)
        if ruleset.content_hash() != meta.ruleset_hash:
            raise ValueError(
                "Campaign ruleset hash mismatch in archive "
                f"({ruleset.content_hash()} != {meta.ruleset_hash})."
            )
        target_cid = _safe_id(override_campaign_id or meta.campaign_id, "campaign_id")
        cdir = self._campaign_dir(target_cid)
        if cdir.exists():
            raise ValueError(f"Campaign '{target_cid}' already exists.")

        updated_meta = meta.model_copy(update={"campaign_id": target_cid})
        if "session_snapshot.json" in files:
            snap_payload = dict(files["session_snapshot.json"])
            snap_payload["campaign"] = updated_meta.model_dump(mode="json")
            engine = MudSessionEngine.from_snapshot_dict(
                snap_payload,
                ruleset,
                ruleset_path=Path(updated_meta.ruleset_path) if updated_meta.ruleset_path else None,
                sample_rulesets_dir=self.sample_rulesets_dir,
            )
            replayed = replay_events(ruleset, engine.initial_state, engine.event_log)
            if state_hash(replayed) != state_hash(engine.state):
                raise ValueError("Campaign event log failed deterministic replay verification.")
        else:
            engine = MudSessionEngine(
                updated_meta,
                ruleset,
                ruleset_path=Path(updated_meta.ruleset_path) if updated_meta.ruleset_path else None,
                sample_rulesets_dir=self.sample_rulesets_dir,
            )

        with zipfile.ZipFile(archive_path, "r") as zf:
            names = set(zf.namelist())
        if (
            "manifest.json" in names
            and "pins.json" in names
            and "campaign.sqlite" in names
            and files.get("manifest.json", {}).get("package_type") == "campaign"
        ):
            import_campaign_package(Path(archive_path), cdir, ruleset)
            ev_store = CampaignEventStore(cdir)
            pins = ev_store.get_pins()
            if pins.campaign_id != target_cid:
                ev_store.update_pins(pins.model_copy(update={"campaign_id": target_cid}))

        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "campaign.json").write_text(
            updated_meta.model_dump_json(indent=2), encoding="utf-8"
        )
        (cdir / "ruleset.json").write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")
        (cdir / "session_snapshot.json").write_text(
            json.dumps(engine.to_snapshot_dict(), indent=2),
            encoding="utf-8",
        )
        return updated_meta

    def export_world_archive(
        self,
        output_path: Path,
        *,
        include_overlay: bool = False,
        player_safe: bool = False,
    ) -> dict[str, object]:
        """Export active world template (+ optional overlay) as a portable `.rpgworld` zip."""
        rt = self.ensure_active_runtime()
        payload = rt.world_overlay.export_world_payload(
            include_overlay=include_overlay,
            player_safe=player_safe,
        )
        manifest = export_world_package(
            payload,
            Path(output_path),
            package_id=rt.world_template.world_id,
            name=rt.world_template.name,
            version=rt.world_template.version,
            bundled_ruleset=rt.engine.ruleset,
            player_safe=player_safe,
        )
        return {"archive_path": str(output_path), "manifest": manifest.model_dump(mode="json")}

    def import_world_archive(self, archive_path: Path) -> dict[str, object]:
        """Import and verify a `.rpgworld` archive into the active campaign session."""
        rt = self.ensure_active_runtime()
        world_data, manifest, _ = import_world_package(Path(archive_path))
        expected_rs_hash = manifest.dependency_hashes.get("ruleset")
        if expected_rs_hash and expected_rs_hash != rt.engine.ruleset.content_hash():
            raise ValueError(
                f"World archive ruleset hash mismatch "
                f"({expected_rs_hash} != {rt.engine.ruleset.content_hash()})."
            )
        new_world = WorldTemplate.model_validate(world_data)
        rt.world_template = new_world
        rt.world_overlay = WorldOverlayEngine(
            new_world,
            campaign_id=rt.engine.campaign.campaign_id,
        )
        exits_by_node: dict[str, dict[str, str]] = {}
        for edge in new_world.edges.values():
            exits_by_node.setdefault(edge.from_node_id, {})[edge.direction_label] = edge.to_node_id
        for nid, node in new_world.nodes.items():
            existing = rt.engine.rooms.get(nid)
            node_exits = exits_by_node.get(nid, {})
            if existing is not None:
                merged_exits = {**existing.exits, **node_exits}
                rt.engine.rooms[nid] = existing.model_copy(
                    update={
                        "name": node.name,
                        "description": node.description or existing.description,
                        "exits": merged_exits,
                    }
                )
            else:
                rt.engine.rooms[nid] = RoomNodeSpec(
                    room_id=nid,
                    name=node.name,
                    description=node.description or node.name,
                    exits=node_exits,
                    exposure_type=node.exposure_type or "outdoor",
                    z_stratum=node.world_z_stratum or "z0_surface",
                )
        if new_world.nodes:
            fallback_rm = next(iter(sorted(new_world.nodes)))
            stale_rids = [rid for rid in list(rt.engine.rooms) if rid not in new_world.nodes]
            for stale_rid in stale_rids:
                rt.engine.rooms.pop(stale_rid, None)
                rt._room_maps.pop(stale_rid, None)
            if stale_rids:
                for eid, cur_rm in list(rt.engine.entity_rooms.items()):
                    if cur_rm not in new_world.nodes:
                        rt.engine.entity_rooms[eid] = fallback_rm
        rt.dungeon_graph = rt._build_dungeon_graph()
        rt._sync_room_maps_with_engine()
        self._persist_active_engine()
        return {"manifest": manifest.model_dump(mode="json"), "world_id": new_world.world_id}

    def export_ruleset_archive(
        self,
        ruleset_id: str,
        output_path: Path,
        *,
        redacted_compendium: bool = True,
    ) -> dict[str, object]:
        """Export a `.rpgrules` zip archive with block YAML and optional redaction."""
        rs, rs_path = self.load_ruleset(ruleset_id)
        sidecars: dict[str, bytes] = {}
        if rs_path is not None:
            for sidecar_name in ("creation.json", "advancement.json", "compendium.json"):
                cand = rs_path.parent / sidecar_name
                if cand.is_file():
                    sidecars[sidecar_name] = cand.read_bytes()
        manifest = export_ruleset_package(
            rs,
            Path(output_path),
            redacted_compendium=redacted_compendium,
            sidecars=sidecars or None,
        )
        return {"archive_path": str(output_path), "manifest": manifest.model_dump(mode="json")}

    def import_ruleset_archive(self, archive_path: Path) -> dict[str, object]:
        """Import a verified `.rpgrules` archive into the local ruleset library."""
        rs, manifest = import_ruleset_package(Path(archive_path))
        self.rulesets_dir.mkdir(parents=True, exist_ok=True)
        pkg_id = _safe_id(rs.manifest.package_id, "package_id")
        dest = self.rulesets_dir / f"{pkg_id}.json"
        dest.write_text(rs.model_dump_json(indent=2), encoding="utf-8")
        sidecars = extract_ruleset_sidecars(Path(archive_path))
        for fname, raw_bytes in sidecars.items():
            safe_fname = Path(fname).name
            if safe_fname:
                (self.rulesets_dir / f"{pkg_id}.{safe_fname}").write_bytes(raw_bytes)
        return {
            "package_id": rs.manifest.package_id,
            "path": str(dest),
            "sidecars": sorted(sidecars),
            "manifest": manifest.model_dump(mode="json"),
        }

    # ------------------------------------------------------------------
    # Hot-Swappable Active Session Lifecycle & Backups
    # ------------------------------------------------------------------

    def _load_engine_from_disk(self, campaign_id: str) -> MudSessionEngine:
        cid = _safe_id(campaign_id, "campaign_id")
        cdir = self._campaign_dir(cid)
        if not (cdir / "campaign.json").is_file():
            raise KeyError(f"Unknown campaign '{cid}'.")
        meta = CampaignMetadata.model_validate_json((cdir / "campaign.json").read_text("utf-8"))
        ruleset, _ = import_ruleset_file(cdir / "ruleset.json")
        rs_path = Path(meta.ruleset_path) if meta.ruleset_path else None
        adv_override: AdventureModuleSpec | None = None
        adv_file = cdir / "adventure.json"
        if adv_file.is_file():
            adv_override = AdventureModuleSpec.model_validate_json(
                adv_file.read_text(encoding="utf-8")
            )
        snap_path = cdir / "session_snapshot.json"
        if snap_path.is_file():
            snap_raw = json.loads(snap_path.read_text(encoding="utf-8"))
            if isinstance(snap_raw, dict):
                return MudSessionEngine.from_snapshot_dict(
                    cast(Mapping[str, object], snap_raw),
                    ruleset,
                    adventure=adv_override,
                    ruleset_path=rs_path,
                    sample_rulesets_dir=self.sample_rulesets_dir,
                )
        return MudSessionEngine(
            meta,
            ruleset,
            adventure=adv_override,
            ruleset_path=rs_path,
            sample_rulesets_dir=self.sample_rulesets_dir,
        )

    def _persist_active_engine(self) -> None:
        if self._active_engine is None:
            return
        if self._active_runtime is not None and self._active_runtime.engine is self._active_engine:
            self._active_runtime.sync_event_store()
            self._active_runtime._save_runtime_state()
        cid = self._active_engine.campaign.campaign_id
        cdir = self._campaign_dir(cid)
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "session_snapshot.json").write_text(
            json.dumps(self._active_engine.to_snapshot_dict(), indent=2),
            encoding="utf-8",
        )

    def _close_active_runtime(self) -> None:
        if self._active_runtime is not None:
            self._active_runtime.close()
            self._active_runtime = None

    def _rebuild_active_runtime(self) -> SessionRuntime | None:
        self._close_active_runtime()
        if self._active_engine is None:
            return None
        cdir = self._campaign_dir(self._active_engine.campaign.campaign_id)
        self._active_runtime = SessionRuntime(
            self._active_engine,
            cdir,
            ai_provider=self.ai_provider,
            lobby=self.lobby,
            config_dir=self.config_dir,
        )
        if self._active_engine.state.pvp_covert_policy != self.lobby.policy.pvp_covert_policy:
            self._active_engine._apply_new_event(
                VmEvent(
                    event_id=self._active_engine._next_event_id(),
                    event_type="COVERT_POLICY_UPDATED",
                    actor_id="seat_host",
                    payload={"pvp_covert_policy": self.lobby.policy.pvp_covert_policy},
                )
            )
        return self._active_runtime

    @property
    def active_engine(self) -> MudSessionEngine | None:
        """Return currently loaded hot-swappable MudSessionEngine if active."""
        return self._active_engine

    @property
    def active_runtime(self) -> SessionRuntime | None:
        """Return currently active unified SessionRuntime if a campaign session is running."""
        return self._active_runtime

    def ensure_active_runtime(self) -> SessionRuntime:
        """Return active SessionRuntime or initialize it cleanly for the active engine."""
        if self._active_engine is None:
            raise RuntimeError("No active campaign session running.")
        if self._active_runtime is None or self._active_runtime.engine is not self._active_engine:
            rt = self._rebuild_active_runtime()
            assert rt is not None
            return rt
        return self._active_runtime

    def run_mud_command(
        self,
        command: str,
        *,
        seat_id: str = "seat_host",
        seat_role: SeatRole = "gm",
        channel: str | None = None,
        language: str | None = None,
        expected_event_seq: int | None = None,
        now_ms: int | None = None,
    ) -> dict[str, object]:
        """Execute a MUD command through the unified SessionRuntime & persist WAL state."""
        rt = self.ensure_active_runtime()
        res = rt.execute_mud_command(
            command,
            seat_id=seat_id,
            seat_role=seat_role,
            channel=channel,
            language=language,
            expected_event_seq=expected_event_seq,
            now_ms=now_ms,
        )
        self._persist_active_engine()
        return res.model_dump(mode="json")

    def start_session(self, campaign_id: str) -> SessionStatusSnapshot:
        """Start (or resume) the specified campaign as the single active session."""
        if self._active_engine is not None:
            self._persist_active_engine()
        self._active_engine = self._load_engine_from_disk(campaign_id)
        rt = self._rebuild_active_runtime()
        if rt is not None:
            if rt.engine.event_log:
                rt.event_store.create_rolling_backup(self.backups_dir, reason="session_start")
            rt.begin_lifecycle_session()
        self._persist_active_engine()
        return self.session_status()

    def list_rolling_backups(self) -> list[dict[str, object]]:
        """List rolling backup archives (.zip / .rpgcampaign) sorted newest-first."""
        if not self.backups_dir.is_dir():
            return []
        archives = [
            p
            for p in self.backups_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".zip", ".rpgcampaign"}
        ]
        archives.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
        return [
            {
                "filename": p.name,
                "path": str(p),
                "size_bytes": p.stat().st_size,
            }
            for p in archives
        ]

    def restore_session_backup(self, backup_path: Path) -> dict[str, object]:
        """Restore a rolling backup archive safely after verifying path & ruleset pins."""
        rt = self.ensure_active_runtime()
        backups_root = self.backups_dir.resolve()
        candidate = Path(backup_path)
        resolved = (
            (backups_root / candidate).resolve()
            if not candidate.is_absolute()
            else candidate.resolve()
        )
        if backups_root not in resolved.parents:
            raise ValueError("Backup path must reside inside the server backups directory.")
        if not resolved.is_file():
            raise FileNotFoundError(f"Backup archive not found: {resolved.name}")
        entries = safe_read_zip_entries(resolved)
        if "pins.json" in entries:
            pins_obj = json.loads(entries["pins.json"].decode("utf-8"))
            bak_rs = str(pins_obj.get("ruleset_id", ""))
            active_rs = rt.engine.ruleset.manifest.package_id
            if bak_rs and bak_rs != active_rs:
                raise ValueError(
                    f"Backup ruleset '{bak_rs}' does not match active ruleset '{active_rs}'."
                )
        report = CampaignEventStore.restore_from_backup(
            resolved,
            rt.campaign_dir,
            rt.engine.ruleset,
        )
        rt.engine.state = rt.event_store.load_state(rt.engine.ruleset)
        rt.engine.event_log = list(rt.event_store.list_events())
        rt._synced_event_count = len(rt.engine.event_log)
        rt.recovery_report = report
        rt._sync_room_maps_with_engine()
        self._persist_active_engine()
        return {
            "recovery_report": report.model_dump(mode="json"),
            "event_seq": rt.engine.state.event_seq,
        }

    def switch_session(self, campaign_id: str) -> SessionStatusSnapshot:
        """Cleanly end the outgoing session, checkpoint/backup, and swap to target campaign."""
        if self._active_engine is not None:
            self._active_engine.create_checkpoint(label="auto_switch")
            if self._active_runtime is not None:
                self._active_runtime.end_lifecycle_session(backup_dir=self.backups_dir)
            self._persist_active_engine()
            self._close_active_runtime()
        self._active_engine = self._load_engine_from_disk(campaign_id)
        rt = self._rebuild_active_runtime()
        if rt is not None:
            rt.begin_lifecycle_session()
        self._persist_active_engine()
        return self.session_status()

    def wrap_up_session(self) -> SessionStatusSnapshot:
        """Transition lifecycle to wrapping_up, compile recap & persist checkpoint."""
        if self._active_engine is None:
            raise RuntimeError("No active session running.")
        self._active_engine.create_checkpoint(label="wrap_up")
        rt = self.ensure_active_runtime()
        rt.wrap_up_lifecycle_session()
        self._persist_active_engine()
        return self.session_status()

    def end_session(self, *, label: str = "session_end") -> SessionStatusSnapshot:
        """Run end-of-session lifecycle pipeline, checkpoint, persist & unload active session."""
        if self._active_engine is not None:
            self._active_engine.create_checkpoint(label=label)
            if self._active_runtime is not None:
                self._active_runtime.end_lifecycle_session(backup_dir=self.backups_dir)
            self._persist_active_engine()
            self._close_active_runtime()
            self._active_engine = None
        return self.session_status()

    def checkpoint_session(self, label: str = "manual") -> CheckpointSummary:
        """Create and persist a deterministic checkpoint on the active session."""
        if self._active_engine is None:
            raise RuntimeError("No active session running.")
        cp = self._active_engine.create_checkpoint(label=label)
        self._persist_active_engine()
        return cp

    def rewind_session(self, target_event_seq: int) -> CheckpointSummary:
        """Rewind active session to an earlier event_seq via VM + WAL replay and persist."""
        if self._active_engine is None:
            raise RuntimeError("No active session running.")
        if self._active_runtime is not None:
            self._active_runtime.sync_event_store()
            self._active_runtime.event_store.rewind_to_event(
                self._active_engine.ruleset, target_event_seq
            )
            cid = self._active_engine.campaign.campaign_id
            self._active_runtime.chronicle_store.rewind_logs(cid, after_event_seq=target_event_seq)
            self._active_runtime.deed_ledger.rewind_deeds(cid, after_event_seq=target_event_seq)
        cp = self._active_engine.rewind_to_event(target_event_seq)
        rebuilt = self._rebuild_active_runtime()
        if rebuilt is not None:
            from app.cli.session_director_ops import sync_adventure_quest_stages

            sync_adventure_quest_stages(rebuilt)
            rebuilt._save_runtime_state()
        self._persist_active_engine()
        return cp

    def backup_session(
        self,
        campaign_id: str | None = None,
        *,
        out_dir: Path | None = None,
    ) -> Path:
        """Write an archive backup (.rpgcampaign) into <data_dir>/backups/ or out_dir."""
        target_cid = campaign_id or (
            self._active_engine.campaign.campaign_id if self._active_engine is not None else None
        )
        if target_cid is None:
            raise RuntimeError("Specify --campaign or start an active session before backup.")
        dest_dir = Path(out_dir) if out_dir is not None else self.backups_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        existing = list(dest_dir.glob(f"{target_cid}_backup_*.rpgcampaign"))
        dest_file = dest_dir / f"{target_cid}_backup_{len(existing) + 1:04d}.rpgcampaign"
        return self.export_campaign(target_cid, dest_file)

    def session_status(self) -> SessionStatusSnapshot:
        """Return live summary of the active hot-swappable campaign session."""
        seats = self._load_seats()
        approved_count = sum(1 for s in seats.values() if s.status == "approved")
        if self._active_engine is None:
            return SessionStatusSnapshot(
                running=False,
                ai_provider=self.ai_provider,
                server_mode=self.server_mode,
                connected_seats=approved_count,
            )
        eng = self._active_engine
        return SessionStatusSnapshot(
            active_campaign_id=eng.campaign.campaign_id,
            active_campaign_name=eng.campaign.name,
            ruleset_id=eng.ruleset.manifest.package_id,
            ruleset_hash=eng.ruleset.content_hash(),
            running=True,
            event_seq=eng.state.event_seq,
            elapsed_world_seconds=eng.state.elapsed_world_seconds,
            current_room_id=eng.entity_rooms.get(eng.active_entity_id, eng.adventure.start_room_id),
            manual_roll_mode=eng.manual_roll_mode,
            ai_provider=self.ai_provider,
            server_mode=self.server_mode,
            connected_seats=approved_count,
            active_entities=tuple(sorted(eng.state.entities)),
        )

    # ------------------------------------------------------------------
    # Seat & Invite Token RBAC Management
    # ------------------------------------------------------------------

    def list_seats(self) -> list[SeatRecord]:
        """List all registered seats ordered by seat_id."""
        seats = self._load_seats()
        return [seats[k] for k in sorted(seats)]

    def invite_seat(
        self,
        *,
        role: str = "player",
        label: str = "Guest",
        auto_approve: bool = False,
        entity_id: str | None = "pc_lead",
    ) -> tuple[SeatRecord, str]:
        """Create an invite token for a seat role and return (SeatRecord, raw_token)."""
        valid_roles = {"host", "gm", "co_gm", "host_player", "player", "spectator"}
        if role not in valid_roles:
            raise ValueError(f"Unsupported role '{role}'. Expected one of {sorted(valid_roles)}.")
        seats = self._load_seats()
        idx = 1
        while f"seat_{idx:03d}" in seats:
            idx += 1
        seat_id = f"seat_{idx:03d}"
        raw_token = f"mdh_seat_{secrets.token_urlsafe(18)}"
        rec = SeatRecord(
            seat_id=seat_id,
            label=label.strip() or seat_id,
            role=cast(HeadlessSeatRole, role),
            status="approved" if auto_approve else "pending",
            token_hash=_hash_token(raw_token),
            entity_id=entity_id,
        )
        seats[seat_id] = rec
        self._save_seats(seats)
        return rec, raw_token

    def approve_seat(self, seat_id: str) -> SeatRecord:
        """Approve a pending guest seat."""
        seats = self._load_seats()
        rec = seats.get(seat_id)
        if rec is None:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        updated = rec.model_copy(update={"status": "approved"})
        seats[seat_id] = updated
        self._save_seats(seats)
        return updated

    def kick_seat(self, seat_id: str) -> SeatRecord:
        """Kick an active seat while allowing subsequent re-approval or re-invite."""
        seats = self._load_seats()
        rec = seats.get(seat_id)
        if rec is None:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        updated = rec.model_copy(update={"status": "kicked"})
        seats[seat_id] = updated
        self._save_seats(seats)
        return updated

    def revoke_token(self, seat_or_token: str) -> SeatRecord:
        """Permanently revoke a seat credential matching seat_id or raw token."""
        seats = self._load_seats()
        target_hash = _hash_token(seat_or_token)
        for sid, rec in seats.items():
            if sid == seat_or_token or hmac.compare_digest(rec.token_hash, target_hash):
                updated = rec.model_copy(update={"status": "revoked"})
                seats[sid] = updated
                self._save_seats(seats)
                return updated
        raise KeyError(f"No matching seat or token '{seat_or_token}'.")

    def authenticate_seat_token(self, raw_token: str | None) -> SeatRecord | None:
        """Authenticate an approved Phase 2.5 or Phase 5A seat token in constant time."""
        if not raw_token:
            return None
        candidate_hash = _hash_token(raw_token.strip())
        for tok_hash, seat_id in self._lobby_seat_tokens.items():
            if hmac.compare_digest(tok_hash, candidate_hash):
                m_seat = self.lobby.seats.get(seat_id)
                if m_seat is not None and not m_seat.kicked and not m_seat.banned:
                    return SeatRecord(
                        seat_id=m_seat.seat_id,
                        label=m_seat.display_name,
                        role=cast(HeadlessSeatRole, m_seat.seat_role),
                        status="approved",
                        token_hash=tok_hash,
                        entity_id=(
                            m_seat.controlled_entity_ids[0]
                            if m_seat.controlled_entity_ids
                            else "pc_lead"
                        ),
                    )
        for rec in self._load_seats().values():
            if rec.status == "approved" and hmac.compare_digest(rec.token_hash, candidate_hash):
                return rec
        return None

    # ------------------------------------------------------------------
    # Phase 5A Lobby, Connection Tiers, Waiting Room & Table Policies
    # ------------------------------------------------------------------

    def resolve_multiplayer_seat(self, seat_id: str, seat_role: SeatRole) -> MultiplayerSeatRecord:
        """Return Phase 5A MultiplayerSeatRecord for any authenticated seat_id."""
        if seat_id in self.lobby.seats:
            return self.lobby.seats[seat_id]
        return MultiplayerSeatRecord(
            seat_id=seat_id,
            display_name=seat_id,
            seat_role=seat_role,
            is_server_admin=(seat_id == "seat_host" or seat_role == "host"),
            controlled_entity_ids=("pc_lead",),
            connected=True,
        )

    def get_spectator_buffer(
        self,
        seat_id: str,
        *,
        seat_role: SeatRole | None = None,
    ) -> SpectatorDelayBuffer | None:
        """Return per-seat SpectatorDelayBuffer when seat is a spectator."""
        seat = self.lobby.seats.get(seat_id)
        is_spectator = (seat is not None and seat.seat_role == "spectator") or (
            seat_role == "spectator"
        )
        if not is_spectator:
            return None
        target_delay = self.lobby.connection.spectator_delay_seconds
        existing = self._spectator_buffers.get(seat_id)
        if existing is None or existing.delay_seconds != target_delay:
            self._spectator_buffers[seat_id] = SpectatorDelayBuffer(delay_seconds=target_delay)
        return self._spectator_buffers[seat_id]

    def lobby_status(self) -> dict[str, object]:
        """Return serialized Phase 5A lobby state: connection, policy, invites, seats & queue."""
        return {
            "connection": self.lobby.connection.model_dump(mode="json"),
            "policy": self.lobby.policy.model_dump(mode="json"),
            "invites": [inv.model_dump(mode="json") for inv in self.lobby.invites.values()],
            "seats": [
                {
                    **seat.model_dump(mode="json"),
                    "permissions": resolve_seat_permissions(seat, self.lobby.policy).model_dump(
                        mode="json"
                    ),
                }
                for seat in self.lobby.seats.values()
            ],
            "waiting_room": [w.model_dump(mode="json") for w in self.lobby.waiting_room.values()],
            "tunnel": self.tunnel_manager.status(),
        }

    def configure_lobby(self, params: Mapping[str, object]) -> dict[str, object]:
        """Update Phase 5A ConnectionTierConfig and TablePolicyConfig cleanly."""
        conn = self.lobby.connection
        tier_raw = str(params.get("tier", conn.tier))
        tier: ConnectionTier = (
            cast(ConnectionTier, tier_raw)
            if tier_raw in {"lan_direct", "one_click_tunnel", "vpn"}
            else conn.tier
        )
        tun_raw = str(params.get("tunnel_provider", conn.tunnel_provider))
        tunnel: TunnelProvider = (
            cast(TunnelProvider, tun_raw)
            if tun_raw in {"none", "cloudflare_tunnel", "custom"}
            else conn.tunnel_provider
        )
        raw_port = params.get("port", conn.port)
        port_val = int(raw_port) if isinstance(raw_port, (int, float, str)) else conn.port
        spec_cap = params.get("spectator_cap", conn.spectator_cap)
        spec_delay = params.get("spectator_delay_seconds", conn.spectator_delay_seconds)
        self.lobby.connection = ConnectionTierConfig(
            tier=tier,
            bind_host=str(params.get("bind_host", conn.bind_host)),
            port=max(1, min(65535, port_val)),
            tls_enabled=bool(params.get("tls_enabled", conn.tls_enabled)),
            tunnel_provider=tunnel,
            public_url=(str(params["public_url"]) if params.get("public_url") else conn.public_url),
            require_waiting_room=bool(
                params.get("require_waiting_room", conn.require_waiting_room)
            ),
            spectator_cap=max(0, int(str(spec_cap))),
            spectator_delay_seconds=max(0, min(120, int(str(spec_delay)))),
        )

        pol = self.lobby.policy
        cov_raw = str(params.get("pvp_covert_policy", pol.pvp_covert_policy))
        pvp_cov: PvpCovertPolicy = (
            cast(PvpCovertPolicy, cov_raw)
            if cov_raw in {"disabled", "npc_only", "pvp_opt_in", "pvp_full"}
            else pol.pvp_covert_policy
        )
        next_pol = TablePolicyConfig(
            disable_player_facing_rolls=bool(
                params.get("disable_player_facing_rolls", pol.disable_player_facing_rolls)
            ),
            allow_player_sheet_override=bool(
                params.get("allow_player_sheet_override", pol.allow_player_sheet_override)
            ),
            pvp_covert_policy=pvp_cov,
            spectator_can_view_sheets=bool(
                params.get("spectator_can_view_sheets", pol.spectator_can_view_sheets)
            ),
        )
        self.lobby.update_table_policy("seat_host", next_pol)
        if self.active_runtime is not None:
            self.active_runtime.disable_player_facing_rolls = next_pol.disable_player_facing_rolls
            self.active_runtime.engine.disable_player_facing_rolls = (
                next_pol.disable_player_facing_rolls
            )
            if self.active_runtime.engine.state.pvp_covert_policy != next_pol.pvp_covert_policy:
                self.active_runtime.engine._apply_new_event(
                    VmEvent(
                        event_id=self.active_runtime.engine._next_event_id(),
                        event_type="COVERT_POLICY_UPDATED",
                        actor_id="seat_host",
                        payload={"pvp_covert_policy": next_pol.pvp_covert_policy},
                    )
                )
                self.active_runtime.sync_event_store()
        self._save_lobby_state()
        return self.lobby_status()

    def start_lobby_tunnel(self, params: Mapping[str, object]) -> dict[str, object]:
        """Start managed 1-click tunnel subprocess & update lobby ConnectionTierConfig."""
        conn = self.lobby.connection
        raw_prov = str(params.get("tunnel_provider", conn.tunnel_provider or "cloudflare_tunnel"))
        provider: TunnelProvider = (
            cast(TunnelProvider, raw_prov)
            if raw_prov in {"cloudflare_tunnel", "custom"}
            else "cloudflare_tunnel"
        )
        raw_cmd = params.get("custom_command")
        cmd_seq: tuple[str, ...] | None = (
            tuple(str(part) for part in raw_cmd)
            if isinstance(raw_cmd, Sequence) and not isinstance(raw_cmd, (str, bytes))
            else None
        )
        local_port = conn.port
        if "local_port" in params and params["local_port"] is not None:
            local_port = int(str(params["local_port"]))
        local_host = str(params.get("local_host") or conn.bind_host or "127.0.0.1")
        public_override = str(params["public_url"]) if params.get("public_url") else None
        tunnel_res = self.tunnel_manager.start(
            provider,
            local_host=local_host,
            local_port=max(1, min(65535, local_port)),
            custom_command=cmd_seq,
            public_url_override=public_override,
        )
        pub_url = tunnel_res.get("public_url")
        if isinstance(pub_url, str) and pub_url:
            self.lobby.connection = self.lobby.connection.model_copy(
                update={
                    "tier": "one_click_tunnel",
                    "tunnel_provider": provider,
                    "public_url": pub_url,
                }
            )
        self._save_lobby_state()
        return {"tunnel": tunnel_res, "lobby": self.lobby_status()}

    def stop_lobby_tunnel(self) -> dict[str, object]:
        """Stop managed 1-click tunnel subprocess & clear tunnel public_url."""
        prev_url = self.tunnel_manager.status().get("public_url")
        tunnel_res = self.tunnel_manager.stop()
        if prev_url and self.lobby.connection.public_url == prev_url:
            self.lobby.connection = self.lobby.connection.model_copy(
                update={"public_url": None, "tunnel_provider": "none", "tier": "lan_direct"}
            )
        self._save_lobby_state()
        return {"tunnel": tunnel_res, "lobby": self.lobby_status()}

    def create_lobby_invite(self, params: Mapping[str, object]) -> dict[str, object]:
        """Issue an RPG-XXXX-YYYY invite code and connection tier descriptor."""
        role_raw = str(params.get("seat_role", "player"))
        valid_roles = {"host", "gm", "co_gm", "host_player", "player", "spectator"}
        seat_role: SeatRole = cast(SeatRole, role_raw) if role_raw in valid_roles else "player"
        aud_raw = str(params.get("spectator_audience", "public"))
        aud: SpectatorAudienceMode = "party" if aud_raw == "party" else "public"
        max_uses_raw = params.get("max_uses")
        max_uses = int(str(max_uses_raw)) if max_uses_raw is not None else None
        inv = self.lobby.issue_invite(
            "seat_host",
            seat_role=seat_role,
            single_use=bool(params.get("single_use", False)),
            max_uses=max_uses,
            spectator_audience=aud,
        )
        desc = build_connection_descriptor(self.lobby.connection, inv.invite_code)
        self._save_lobby_state()
        return {"invite": inv.model_dump(mode="json"), "connection_descriptor": desc}

    def revoke_lobby_invite(self, invite_code: str) -> dict[str, object]:
        """Revoke an issued invite code immediately."""
        inv = self.lobby.revoke_invite("seat_host", invite_code)
        self._save_lobby_state()
        return {"invite": inv.model_dump(mode="json")}

    def process_lobby_handshake(self, params: Mapping[str, object]) -> dict[str, object]:
        """Run Phase 5A version/hash handshake & waiting-room admission flow."""
        self._lobby_seq += 1
        remember_req = bool(params.get("remember_device", False))
        incoming_dev_tok = str(params["device_token"]) if params.get("device_token") else None
        if remember_req and not incoming_dev_tok:
            incoming_dev_tok = f"mdh_dev_{secrets.token_urlsafe(18)}"
        req = HandshakeRequest(
            protocol_version=str(params.get("protocol_version", "1.0")),
            client_kind="web" if params.get("client_kind") != "desktop" else "desktop",
            invite_code=str(params["invite_code"]) if params.get("invite_code") else None,
            device_token=incoming_dev_tok,
            seat_id=str(params["seat_id"]) if params.get("seat_id") else None,
            display_name=str(params.get("display_name", "Guest")),
            ruleset_hash=str(params["ruleset_hash"]) if params.get("ruleset_hash") else None,
            world_hash=str(params["world_hash"]) if params.get("world_hash") else None,
        )
        if self._active_engine is not None:
            r_hash = self._active_engine.ruleset.content_hash()
            w_hash = (
                self._active_runtime.world_template.content_hash()
                if self._active_runtime is not None
                else "world_default"
            )
            seq = self._active_engine.state.event_seq
        else:
            r_hash = "no_active_ruleset"
            w_hash = "world_default"
            seq = 0
        resp = self.lobby.request_join(
            req,
            ruleset_hash=r_hash,
            world_hash=w_hash,
            current_event_seq=seq,
            now_epoch_seconds=self._lobby_seq,
        )
        out: dict[str, object] = {
            "handshake": resp.model_dump(mode="json"),
            "ruleset_hash": r_hash,
            "ruleset_download_url": "/api/v1/ruleset/active.rpgrules",
        }
        if resp.waiting_request_id is not None:
            self._waiting_remember_prefs[resp.waiting_request_id] = remember_req
        if resp.accepted and resp.status == "connected" and resp.seat_id is not None:
            tok = f"mdh_seat_{secrets.token_urlsafe(18)}"
            self._lobby_seat_tokens[_hash_token(tok)] = resp.seat_id
            seat_rec = self.lobby.seats[resp.seat_id]
            if remember_req and incoming_dev_tok:
                seat_rec = seat_rec.model_copy(
                    update={"remembered_device": True, "device_token": incoming_dev_tok}
                )
                seat_rec = self.lobby.register_seat(seat_rec)
            if (
                resp.seat_role == "player"
                and self._active_runtime is not None
                and not seat_rec.controlled_entity_ids
            ):
                self._active_runtime.bind_seat_entity(
                    resp.seat_id,
                    entity_name=req.display_name,
                )
                self._persist_active_engine()
                seat_rec = self.lobby.seats[resp.seat_id]
            out["seat_token"] = tok
            if seat_rec.device_token:
                out["device_token"] = seat_rec.device_token
        self._save_lobby_state()
        return out

    def approve_waiting_request(self, params: Mapping[str, object]) -> dict[str, object]:
        """Approve a pending waiting-room guest and mint a bearer token for that seat."""
        req_id = str(params["request_id"])
        explicit_entities = "controlled_entity_ids" in params and bool(
            params["controlled_entity_ids"]
        )
        raw_ents = params.get("controlled_entity_ids", ("pc_lead",))
        ents = (
            tuple(str(x) for x in raw_ents) if isinstance(raw_ents, (list, tuple)) else ("pc_lead",)
        )
        remember_default = self._waiting_remember_prefs.pop(req_id, False)
        remember_req = (
            bool(params["remember_device"]) if "remember_device" in params else remember_default
        )
        seat = self.lobby.approve_waiting_request(
            "seat_host",
            req_id,
            controlled_entity_ids=ents,
            remember_device=remember_req,
        )
        if remember_req and not seat.device_token:
            dev_tok = f"mdh_dev_{secrets.token_urlsafe(18)}"
            seat = seat.model_copy(update={"remembered_device": True, "device_token": dev_tok})
            seat = self.lobby.register_seat(seat)
        if (
            not explicit_entities
            and seat.seat_role == "player"
            and self._active_runtime is not None
        ):
            self._active_runtime.bind_seat_entity(
                seat.seat_id,
                entity_name=seat.display_name,
            )
            self._persist_active_engine()
            seat = self.lobby.seats[seat.seat_id]
        tok = f"mdh_seat_{secrets.token_urlsafe(18)}"
        self._lobby_seat_tokens[_hash_token(tok)] = seat.seat_id
        delivery: dict[str, object] = {
            "status": "approved",
            "seat_id": seat.seat_id,
            "seat_token": tok,
        }
        out: dict[str, object] = {"seat": seat.model_dump(mode="json"), "seat_token": tok}
        if seat.device_token:
            out["device_token"] = seat.device_token
            delivery["device_token"] = seat.device_token
        self._approved_waiting_deliveries[req_id] = delivery
        self._save_lobby_state()
        return out

    def reject_waiting_request(self, request_id: str, reason: str = "") -> dict[str, object]:
        """Reject a pending guest in the waiting room."""
        self._waiting_remember_prefs.pop(request_id, None)
        req = self.lobby.reject_waiting_request("seat_host", request_id, reason=reason)
        self._approved_waiting_deliveries[request_id] = {
            "status": "rejected",
            "reason": reason or "Host declined the waiting-room request.",
        }
        self._save_lobby_state()
        return {"waiting_request": req.model_dump(mode="json")}

    def poll_waiting_request(self, request_id: str) -> dict[str, object]:
        """Single-use status poll allowing a queued waiting-room guest to claim admission."""
        rid = request_id.strip()
        if not rid:
            return {"status": "rejected", "reason": "Missing waiting request ID."}
        delivery = self._approved_waiting_deliveries.pop(rid, None)
        if delivery is not None:
            return delivery
        req = self.lobby.waiting_room.get(rid)
        if req is None:
            return {"status": "rejected", "reason": "Waiting request not found or expired."}
        if req.status != "pending":
            return {"status": "rejected", "reason": "Waiting request has already been handled."}
        return {"status": "pending", "request_id": rid}

    def kick_lobby_seat(self, seat_id: str) -> dict[str, object]:
        """Kick a Phase 5A multiplayer seat."""
        seat = self.lobby.kick_seat("seat_host", seat_id)
        self._lobby_seat_tokens = {
            h: sid for h, sid in self._lobby_seat_tokens.items() if sid != seat_id
        }
        self._save_lobby_state()
        return {"seat": seat.model_dump(mode="json")}

    def ban_lobby_seat(self, seat_id: str) -> dict[str, object]:
        """Ban a Phase 5A multiplayer seat and revoke its remembered device."""
        seat = self.lobby.ban_seat("seat_host", seat_id)
        self._lobby_seat_tokens = {
            h: sid for h, sid in self._lobby_seat_tokens.items() if sid != seat_id
        }
        self._save_lobby_state()
        return {"seat": seat.model_dump(mode="json")}

    def update_lobby_seat(self, seat_id: str, params: Mapping[str, object]) -> dict[str, object]:
        """Update per-seat RBAC flags (module toggle, sheet override, or spoiler peek)."""
        if "can_toggle_campaign_modules" in params:
            self.lobby.set_seat_module_toggle_permission(
                "seat_host",
                seat_id,
                bool(params["can_toggle_campaign_modules"]),
            )
        if "can_direct_edit_sheet" in params:
            self.lobby.set_seat_sheet_override_permission(
                "seat_host",
                seat_id,
                bool(params["can_direct_edit_sheet"]),
            )
        if "spoiler_peek_enabled" in params:
            self.lobby.toggle_host_player_spoiler_peek(
                seat_id,
                bool(params["spoiler_peek_enabled"]),
            )
        self._save_lobby_state()
        return {"seat": self.lobby.seats[seat_id].model_dump(mode="json")}
