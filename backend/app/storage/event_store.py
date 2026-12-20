"""Event-sourced SQLite WAL campaign store, checkpoints, timeline forks & backups."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import stat
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from app.ruleset_vm import (
    RulesetSchema,
    SceneState,
    VmEvent,
    replay_events,
    state_hash,
)
from app.storage.models import (
    BackupManifest,
    CampaignPins,
    CheckpointRecord,
    RecoveryReport,
    TimelineBranch,
)

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
DEFAULT_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024


def utc_now_iso(timestamp_iso: str | None = None, *, seq: int = 0) -> str:
    """Return an explicit ISO-8601 UTC timestamp or deterministic logical timestamp."""
    if timestamp_iso is not None:
        return timestamp_iso
    mins, secs = divmod(max(0, seq), 60)
    hours, mins = divmod(mins, 60)
    return f"2026-01-01T{hours % 24:02d}:{mins:02d}:{secs:02d}+00:00"


def validate_safe_id(value: str, label: str = "id") -> str:
    """Validate path-safe identifiers preventing traversal and injection."""
    if not SAFE_ID_RE.fullmatch(value):
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def safe_read_zip_entries(
    archive_path: Path,
    *,
    max_total_bytes: int = DEFAULT_MAX_ARCHIVE_BYTES,
) -> dict[str, bytes]:
    """Read zip entries safely while blocking Zip-Slip, symlinks & decompression bombs."""
    src = Path(archive_path)
    if not src.is_file():
        raise FileNotFoundError(f"Archive not found: {src}")
    entries: dict[str, bytes] = {}
    total_size = 0
    with zipfile.ZipFile(src, "r") as zf:
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"Symlink entries are forbidden in archive: {info.filename!r}")
            member = info.filename
            if member.startswith("/") or member.startswith("\\") or ".." in Path(member).parts:
                raise ValueError(f"Unsafe path in archive: {member!r}")
            total_size += info.file_size
            if total_size > max_total_bytes:
                raise ValueError("Archive exceeds maximum uncompressed size limit.")
            if not info.is_dir():
                entries[member] = zf.read(info)
    return entries


def open_campaign_sqlite(db_path: Path) -> sqlite3.Connection:
    """Open `campaign.sqlite` configured with WAL journaling, full fsync & foreign keys."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


class CampaignEventStore:
    """Authoritative append-only WAL SQLite store for events, projections, forks & backups."""

    def __init__(self, campaign_dir: Path) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.db_path = self.campaign_dir / "campaign.sqlite"
        self.pins_path = self.campaign_dir / "pins.json"
        self.media_dir = self.campaign_dir / "media"
        self.reports_dir = self.campaign_dir / "reports"
        self.campaign_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    @contextmanager
    def _transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = open_campaign_sqlite(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _ensure_schema(self) -> None:
        with self._transaction(immediate=True) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS branches (
                    branch_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    parent_branch_id TEXT,
                    fork_event_seq INTEGER NOT NULL,
                    head_event_seq INTEGER NOT NULL,
                    head_state_hash TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS campaign_events (
                    branch_id TEXT NOT NULL,
                    event_seq INTEGER NOT NULL,
                    event_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    recorded_at_iso TEXT NOT NULL,
                    PRIMARY KEY (branch_id, event_seq)
                );

                CREATE TABLE IF NOT EXISTS campaign_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL,
                    event_seq INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    label TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS campaign_projections (
                    branch_id TEXT PRIMARY KEY,
                    event_seq INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    updated_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_meta (
                    meta_key TEXT PRIMARY KEY,
                    meta_value TEXT NOT NULL
                );
                """
            )

    def get_pins(self) -> CampaignPins:
        """Load `<campaign_dir>/pins.json`."""
        if not self.pins_path.is_file():
            raise FileNotFoundError(f"Campaign pins not found at {self.pins_path}")
        return CampaignPins.model_validate_json(self.pins_path.read_text(encoding="utf-8"))

    def update_pins(self, pins: CampaignPins) -> CampaignPins:
        """Atomically persist updated version/hash/branch pins."""
        tmp = self.pins_path.with_suffix(".json.tmp")
        tmp.write_text(pins.model_dump_json(indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.pins_path)
        return pins

    def initialize_campaign(
        self,
        pins: CampaignPins,
        ruleset: RulesetSchema,
        initial_state: SceneState,
    ) -> CheckpointRecord:
        """Initialize `pins.json`, baseline branch, seq=0 checkpoint & initial projection."""
        if ruleset.content_hash() != pins.ruleset_hash:
            raise ValueError(
                f"Ruleset hash mismatch ({ruleset.content_hash()} != {pins.ruleset_hash})."
            )
        branch_id = validate_safe_id(pins.active_branch_id, "branch_id")
        now_iso = utc_now_iso()
        init_hash = state_hash(initial_state)
        state_json = initial_state.model_dump_json()
        cp_id = f"cp_{branch_id}_000000"

        self.update_pins(pins)
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO branches (
                    branch_id, label, parent_branch_id, fork_event_seq,
                    head_event_seq, head_state_hash, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    branch_id,
                    "Primary Timeline",
                    None,
                    0,
                    initial_state.event_seq,
                    init_hash,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_checkpoints (
                    checkpoint_id, campaign_id, branch_id, event_seq,
                    state_hash, state_json, label, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cp_id,
                    pins.campaign_id,
                    branch_id,
                    0,
                    init_hash,
                    state_json,
                    "initial_bootstrap",
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_projections (
                    branch_id, event_seq, state_hash, state_json, updated_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (branch_id, initial_state.event_seq, init_hash, state_json, now_iso),
            )
        return CheckpointRecord(
            checkpoint_id=cp_id,
            campaign_id=pins.campaign_id,
            branch_id=branch_id,
            event_seq=0,
            state_hash=init_hash,
            label="initial_bootstrap",
            created_at_iso=now_iso,
        )

    def _active_branch_id(self, branch_id: str | None) -> str:
        if branch_id is not None:
            return validate_safe_id(branch_id, "branch_id")
        return validate_safe_id(self.get_pins().active_branch_id, "branch_id")

    def _baseline_state_in_tx(self, conn: sqlite3.Connection, branch_id: str) -> SceneState:
        row = conn.execute(
            """
            SELECT state_json FROM campaign_checkpoints
            WHERE branch_id = ? AND event_seq = 0
            ORDER BY rowid ASC LIMIT 1
            """,
            (branch_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Missing baseline seq=0 checkpoint for branch '{branch_id}'.")
        return SceneState.model_validate_json(str(row["state_json"]))

    def _branch_events_in_tx(
        self,
        conn: sqlite3.Connection,
        branch_id: str,
        *,
        from_seq: int = 1,
        to_seq: int | None = None,
    ) -> list[VmEvent]:
        if to_seq is None:
            rows = conn.execute(
                """
                SELECT event_json FROM campaign_events
                WHERE branch_id = ? AND event_seq >= ?
                ORDER BY event_seq ASC
                """,
                (branch_id, from_seq),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT event_json FROM campaign_events
                WHERE branch_id = ? AND event_seq >= ? AND event_seq <= ?
                ORDER BY event_seq ASC
                """,
                (branch_id, from_seq, to_seq),
            ).fetchall()
        return [VmEvent.model_validate_json(str(r["event_json"])) for r in rows]

    def append_events(
        self,
        ruleset: RulesetSchema,
        events: Sequence[VmEvent],
        *,
        branch_id: str | None = None,
        expected_seq: int | None = None,
    ) -> SceneState:
        """Atomically append VmEvents, update projection with WAL fsync, and return SceneState."""
        eff_branch = self._active_branch_id(branch_id)
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            proj_row = conn.execute(
                "SELECT event_seq, state_json FROM campaign_projections WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()
            if proj_row is not None:
                cur_seq = int(proj_row["event_seq"])
                cur_state = SceneState.model_validate_json(str(proj_row["state_json"]))
            else:
                baseline = self._baseline_state_in_tx(conn, eff_branch)
                prior = self._branch_events_in_tx(conn, eff_branch)
                cur_state = replay_events(ruleset, baseline, prior)
                cur_seq = cur_state.event_seq

            if expected_seq is not None and cur_seq != expected_seq:
                raise ValueError(
                    f"Optimistic concurrency mismatch on branch '{eff_branch}': "
                    f"expected seq {expected_seq}, got {cur_seq}."
                )

            next_state = cur_state
            for idx, evt in enumerate(events, start=1):
                next_seq = cur_seq + idx
                next_state = replay_events(ruleset, next_state, (evt,))
                conn.execute(
                    """
                    INSERT INTO campaign_events (
                        branch_id, event_seq, event_id, event_type,
                        actor_id, event_json, recorded_at_iso
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eff_branch,
                        next_seq,
                        evt.event_id,
                        evt.event_type,
                        evt.actor_id or "",
                        evt.model_dump_json(),
                        now_iso,
                    ),
                )

            new_hash = state_hash(next_state)
            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_projections (
                    branch_id, event_seq, state_hash, state_json, updated_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (eff_branch, next_state.event_seq, new_hash, next_state.model_dump_json(), now_iso),
            )
            conn.execute(
                """
                UPDATE branches SET head_event_seq = ?, head_state_hash = ?
                WHERE branch_id = ?
                """,
                (next_state.event_seq, new_hash, eff_branch),
            )
            return next_state

    def list_events(
        self,
        *,
        branch_id: str | None = None,
        from_seq: int = 1,
        to_seq: int | None = None,
    ) -> list[VmEvent]:
        """Return ordered VmEvents recorded on a branch."""
        eff_branch = self._active_branch_id(branch_id)
        with self._transaction(immediate=False) as conn:
            return self._branch_events_in_tx(conn, eff_branch, from_seq=from_seq, to_seq=to_seq)

    def create_checkpoint(
        self,
        ruleset: RulesetSchema,
        *,
        label: str = "manual",
        branch_id: str | None = None,
    ) -> CheckpointRecord:
        """Persist an immutable state snapshot at the current branch head."""
        pins = self.get_pins()
        eff_branch = self._active_branch_id(branch_id)
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            proj_row = conn.execute(
                "SELECT event_seq, state_hash, state_json FROM campaign_projections "
                "WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()
            if proj_row is not None:
                cur_state = SceneState.model_validate_json(str(proj_row["state_json"]))
            else:
                baseline = self._baseline_state_in_tx(conn, eff_branch)
                cur_state = replay_events(
                    ruleset, baseline, self._branch_events_in_tx(conn, eff_branch)
                )
            cur_hash = state_hash(cur_state)
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaign_checkpoints WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()
            seq_idx = int(cnt_row["cnt"]) + 1 if cnt_row is not None else 1
            cp_id = f"cp_{eff_branch}_{cur_state.event_seq:06d}_{seq_idx}"
            conn.execute(
                """
                INSERT INTO campaign_checkpoints (
                    checkpoint_id, campaign_id, branch_id, event_seq,
                    state_hash, state_json, label, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cp_id,
                    pins.campaign_id,
                    eff_branch,
                    cur_state.event_seq,
                    cur_hash,
                    cur_state.model_dump_json(),
                    label,
                    now_iso,
                ),
            )
            return CheckpointRecord(
                checkpoint_id=cp_id,
                campaign_id=pins.campaign_id,
                branch_id=eff_branch,
                event_seq=cur_state.event_seq,
                state_hash=cur_hash,
                label=label,
                created_at_iso=now_iso,
            )

    def list_checkpoints(self, *, branch_id: str | None = None) -> list[CheckpointRecord]:
        """List stored checkpoints ordered by event sequence and creation order."""
        eff_branch = self._active_branch_id(branch_id)
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                """
                SELECT checkpoint_id, campaign_id, branch_id, event_seq,
                       state_hash, label, created_at_iso
                FROM campaign_checkpoints
                WHERE branch_id = ?
                ORDER BY event_seq ASC, rowid ASC
                """,
                (eff_branch,),
            ).fetchall()
            return [
                CheckpointRecord(
                    checkpoint_id=str(r["checkpoint_id"]),
                    campaign_id=str(r["campaign_id"]),
                    branch_id=str(r["branch_id"]),
                    event_seq=int(r["event_seq"]),
                    state_hash=str(r["state_hash"]),
                    label=str(r["label"]),
                    created_at_iso=str(r["created_at_iso"]),
                )
                for r in rows
            ]

    def load_state(
        self,
        ruleset: RulesetSchema,
        *,
        branch_id: str | None = None,
    ) -> SceneState:
        """Load current branch SceneState, falling back to full replay if projection absent."""
        eff_branch = self._active_branch_id(branch_id)
        with self._transaction(immediate=False) as conn:
            proj_row = conn.execute(
                "SELECT state_json FROM campaign_projections WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()
            if proj_row is not None:
                return SceneState.model_validate_json(str(proj_row["state_json"]))
            baseline = self._baseline_state_in_tx(conn, eff_branch)
            events = self._branch_events_in_tx(conn, eff_branch)
            return replay_events(ruleset, baseline, events)

    def verify_and_repair_projection(
        self,
        ruleset: RulesetSchema,
        *,
        branch_id: str | None = None,
    ) -> RecoveryReport:
        """Replay branch from seq=0 and automatically repair any corrupt projection."""
        pins = self.get_pins()
        eff_branch = self._active_branch_id(branch_id)
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            baseline = self._baseline_state_in_tx(conn, eff_branch)
            events = self._branch_events_in_tx(conn, eff_branch)
            replayed = replay_events(ruleset, baseline, events)
            replayed_hash = state_hash(replayed)

            proj_row = conn.execute(
                "SELECT event_seq, state_hash, state_json FROM campaign_projections "
                "WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()

            stored_hash = ""
            repaired = False
            if proj_row is None:
                repaired = True
                detail = "Missing projection rebuilt cleanly from event log."
            else:
                try:
                    stored_state = SceneState.model_validate_json(str(proj_row["state_json"]))
                    stored_hash = state_hash(stored_state)
                except Exception:
                    stored_hash = "corrupt"
                if (
                    stored_hash != replayed_hash
                    or str(proj_row["state_hash"]) != replayed_hash
                    or int(proj_row["event_seq"]) != replayed.event_seq
                ):
                    repaired = True
                    detail = (
                        f"Repaired corrupt projection (stored={stored_hash[:12]} "
                        f"-> replayed={replayed_hash[:12]})."
                    )
                else:
                    detail = "Projection hash matches full event-log replay."

            if repaired:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO campaign_projections (
                        branch_id, event_seq, state_hash, state_json, updated_at_iso
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        eff_branch,
                        replayed.event_seq,
                        replayed_hash,
                        replayed.model_dump_json(),
                        now_iso,
                    ),
                )
                conn.execute(
                    "UPDATE branches SET head_event_seq = ?, head_state_hash = ? "
                    "WHERE branch_id = ?",
                    (replayed.event_seq, replayed_hash, eff_branch),
                )

            return RecoveryReport(
                campaign_id=pins.campaign_id,
                branch_id=eff_branch,
                verified=True,
                repaired=repaired,
                replayed_events=len(events),
                expected_state_hash=replayed_hash,
                actual_state_hash=stored_hash or replayed_hash,
                detail=detail,
            )

    def rewind_to_event(
        self,
        ruleset: RulesetSchema,
        target_event_seq: int,
        *,
        branch_id: str | None = None,
    ) -> CheckpointRecord:
        """Rewind a timeline branch cleanly to `target_event_seq` by replaying kept events."""
        pins = self.get_pins()
        eff_branch = self._active_branch_id(branch_id)
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            baseline = self._baseline_state_in_tx(conn, eff_branch)
            all_events = self._branch_events_in_tx(conn, eff_branch)
            max_seq = len(all_events)
            if target_event_seq < 0 or target_event_seq > max_seq:
                raise ValueError(
                    f"target_event_seq must be in [0, {max_seq}], got {target_event_seq}."
                )
            kept = all_events[:target_event_seq]
            rewound = replay_events(ruleset, baseline, kept)
            rewound_hash = state_hash(rewound)

            conn.execute(
                "DELETE FROM campaign_events WHERE branch_id = ? AND event_seq > ?",
                (eff_branch, target_event_seq),
            )
            conn.execute(
                "DELETE FROM campaign_checkpoints WHERE branch_id = ? AND event_seq > ?",
                (eff_branch, target_event_seq),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO campaign_projections (
                    branch_id, event_seq, state_hash, state_json, updated_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    eff_branch,
                    rewound.event_seq,
                    rewound_hash,
                    rewound.model_dump_json(),
                    now_iso,
                ),
            )
            conn.execute(
                "UPDATE branches SET head_event_seq = ?, head_state_hash = ? WHERE branch_id = ?",
                (rewound.event_seq, rewound_hash, eff_branch),
            )
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaign_checkpoints WHERE branch_id = ?",
                (eff_branch,),
            ).fetchone()
            cp_idx = (int(cnt_row["cnt"]) + 1) if cnt_row is not None else 1
            cp_id = f"cp_{eff_branch}_rewind_{target_event_seq}_{cp_idx}"
            conn.execute(
                """
                INSERT INTO campaign_checkpoints (
                    checkpoint_id, campaign_id, branch_id, event_seq,
                    state_hash, state_json, label, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cp_id,
                    pins.campaign_id,
                    eff_branch,
                    rewound.event_seq,
                    rewound_hash,
                    rewound.model_dump_json(),
                    f"rewind_seq_{target_event_seq}",
                    now_iso,
                ),
            )
            return CheckpointRecord(
                checkpoint_id=cp_id,
                campaign_id=pins.campaign_id,
                branch_id=eff_branch,
                event_seq=rewound.event_seq,
                state_hash=rewound_hash,
                label=f"rewind_seq_{target_event_seq}",
                created_at_iso=now_iso,
            )

    def undo_last_events(
        self,
        ruleset: RulesetSchema,
        count: int = 1,
        *,
        branch_id: str | None = None,
    ) -> CheckpointRecord:
        """Undo the last `count` events on the target branch."""
        if count < 0:
            raise ValueError("count must be >= 0.")
        eff_branch = self._active_branch_id(branch_id)
        events = self.list_events(branch_id=eff_branch)
        target_seq = max(0, len(events) - count)
        return self.rewind_to_event(ruleset, target_seq, branch_id=eff_branch)

    def fork_timeline(
        self,
        ruleset: RulesetSchema,
        new_branch_id: str,
        label: str,
        *,
        from_branch_id: str | None = None,
        fork_event_seq: int | None = None,
    ) -> TimelineBranch:
        """Fork a parallel 'What-If' timeline branch while leaving the source intact."""
        pins = self.get_pins()
        src_branch = self._active_branch_id(from_branch_id)
        dst_branch = validate_safe_id(new_branch_id, "new_branch_id")
        now_iso = utc_now_iso()

        with self._transaction(immediate=True) as conn:
            exists = conn.execute(
                "SELECT 1 FROM branches WHERE branch_id = ?",
                (dst_branch,),
            ).fetchone()
            if exists is not None:
                raise ValueError(f"Timeline branch '{dst_branch}' already exists.")

            baseline = self._baseline_state_in_tx(conn, src_branch)
            src_events = self._branch_events_in_tx(conn, src_branch)
            cut_seq = len(src_events) if fork_event_seq is None else fork_event_seq
            if cut_seq < 0 or cut_seq > len(src_events):
                raise ValueError(
                    f"fork_event_seq must be in [0, {len(src_events)}], got {cut_seq}."
                )
            kept = src_events[:cut_seq]
            forked_state = replay_events(ruleset, baseline, kept)
            forked_hash = state_hash(forked_state)
            baseline_hash = state_hash(baseline)

            conn.execute(
                """
                INSERT INTO branches (
                    branch_id, label, parent_branch_id, fork_event_seq,
                    head_event_seq, head_state_hash, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dst_branch,
                    label,
                    src_branch,
                    cut_seq,
                    forked_state.event_seq,
                    forked_hash,
                    now_iso,
                ),
            )
            conn.execute(
                """
                INSERT INTO campaign_checkpoints (
                    checkpoint_id, campaign_id, branch_id, event_seq,
                    state_hash, state_json, label, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"cp_{dst_branch}_000000",
                    pins.campaign_id,
                    dst_branch,
                    0,
                    baseline_hash,
                    baseline.model_dump_json(),
                    f"fork_baseline_from_{src_branch}",
                    now_iso,
                ),
            )
            if cut_seq > 0:
                conn.execute(
                    """
                    INSERT INTO campaign_checkpoints (
                        checkpoint_id, campaign_id, branch_id, event_seq,
                        state_hash, state_json, label, created_at_iso
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"cp_{dst_branch}_{forked_state.event_seq:06d}_fork",
                        pins.campaign_id,
                        dst_branch,
                        forked_state.event_seq,
                        forked_hash,
                        forked_state.model_dump_json(),
                        f"fork_head_{label}",
                        now_iso,
                    ),
                )
            for idx, evt in enumerate(kept, start=1):
                conn.execute(
                    """
                    INSERT INTO campaign_events (
                        branch_id, event_seq, event_id, event_type,
                        actor_id, event_json, recorded_at_iso
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dst_branch,
                        idx,
                        evt.event_id,
                        evt.event_type,
                        evt.actor_id or "",
                        evt.model_dump_json(),
                        now_iso,
                    ),
                )
            conn.execute(
                """
                INSERT INTO campaign_projections (
                    branch_id, event_seq, state_hash, state_json, updated_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    dst_branch,
                    forked_state.event_seq,
                    forked_hash,
                    forked_state.model_dump_json(),
                    now_iso,
                ),
            )
            return TimelineBranch(
                branch_id=dst_branch,
                label=label,
                parent_branch_id=src_branch,
                fork_event_seq=cut_seq,
                head_event_seq=forked_state.event_seq,
                head_state_hash=forked_hash,
                created_at_iso=now_iso,
            )

    def list_branches(self) -> list[TimelineBranch]:
        """List all timeline branches in the campaign."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                """
                SELECT branch_id, label, parent_branch_id, fork_event_seq,
                       head_event_seq, head_state_hash, created_at_iso
                FROM branches ORDER BY rowid ASC
                """
            ).fetchall()
            return [
                TimelineBranch(
                    branch_id=str(r["branch_id"]),
                    label=str(r["label"]),
                    parent_branch_id=(
                        str(r["parent_branch_id"]) if r["parent_branch_id"] is not None else None
                    ),
                    fork_event_seq=int(r["fork_event_seq"]),
                    head_event_seq=int(r["head_event_seq"]),
                    head_state_hash=str(r["head_state_hash"]),
                    created_at_iso=str(r["created_at_iso"]),
                )
                for r in rows
            ]

    def switch_branch(self, branch_id: str) -> CampaignPins:
        """Switch active timeline branch recorded in `pins.json`."""
        target = validate_safe_id(branch_id, "branch_id")
        with self._transaction(immediate=False) as conn:
            row = conn.execute(
                "SELECT 1 FROM branches WHERE branch_id = ?",
                (target,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown timeline branch '{target}'.")
        updated = self.get_pins().model_copy(update={"active_branch_id": target})
        return self.update_pins(updated)

    def mark_session_dirty(self, session_id: str) -> None:
        """Record active session marker so unclean crashes can be detected on restart."""
        with self._transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO session_meta (meta_key, meta_value) VALUES (?, ?)",
                ("active_session_id", session_id),
            )

    def mark_session_clean(self) -> None:
        """Clear dirty crash-detection flag on clean session shutdown."""
        with self._transaction(immediate=True) as conn:
            conn.execute("DELETE FROM session_meta WHERE meta_key = 'active_session_id'")

    def has_unclean_shutdown(self) -> bool:
        """Return True if a previous session exited without `mark_session_clean()`."""
        with self._transaction(immediate=False) as conn:
            row = conn.execute(
                "SELECT meta_value FROM session_meta WHERE meta_key = 'active_session_id'"
            ).fetchone()
            return row is not None

    def store_media_bytes(self, data: bytes, *, subdir: str = "assets") -> str:
        """Store raw media bytes content-addressed by SHA-256 and return the digest."""
        safe_sub = validate_safe_id(subdir, "subdir")
        digest = hashlib.sha256(data).hexdigest()
        dest = self.media_dir / safe_sub / digest
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return digest

    def read_media_bytes(self, sha256_hex: str, *, subdir: str = "assets") -> bytes:
        """Read content-addressed bytes from `<campaign_dir>/media/<subdir>/<sha256>`."""
        safe_sub = validate_safe_id(subdir, "subdir")
        safe_hash = validate_safe_id(sha256_hex, "sha256_hex")
        target = self.media_dir / safe_sub / safe_hash
        if not target.is_file():
            raise FileNotFoundError(f"Media object not found: {target}")
        return target.read_bytes()

    def checkpoint_wal(self) -> None:
        """Checkpoint and truncate SQLite WAL frames cleanly before cold backups or exports."""
        conn = open_campaign_sqlite(self.db_path)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()

    def create_rolling_backup(
        self,
        backup_dir: Path,
        *,
        max_backups: int = 5,
        reason: str = "session",
        timestamp_iso: str | None = None,
    ) -> BackupManifest:
        """Create a WAL-checkpointed rolling zip backup and retain only newest `max_backups`."""
        pins = self.get_pins()
        if max_backups < 1:
            raise ValueError("max_backups must be >= 1.")
        bdir = Path(backup_dir).resolve()
        bdir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_wal()

        existing_before = sorted(bdir.glob(f"meddah_backup_{pins.campaign_id}_*.zip"))
        prefix = f"meddah_backup_{pins.campaign_id}_"
        max_seq = 0
        for p in existing_before:
            tail = p.name.removeprefix(prefix)
            head_digits = tail.split("_", 1)[0]
            if head_digits.isdigit():
                max_seq = max(max_seq, int(head_digits))
        next_seq = max_seq + 1
        stamp = f"{next_seq:06d}"
        eff_iso = utc_now_iso(timestamp_iso, seq=next_seq)
        safe_reason = re.sub(r"[^A-Za-z0-9_-]+", "_", reason).strip("_") or "backup"
        zip_name = f"{prefix}{stamp}_{safe_reason}.zip"
        dest = bdir / zip_name

        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if self.pins_path.is_file():
                zf.write(self.pins_path, arcname="pins.json")
            if self.db_path.is_file():
                zf.write(self.db_path, arcname="campaign.sqlite")
            if self.media_dir.is_dir():
                for file_path in sorted(self.media_dir.rglob("*")):
                    if file_path.is_file():
                        rel = file_path.relative_to(self.campaign_dir).as_posix()
                        zf.write(file_path, arcname=rel)

        existing = sorted(bdir.glob(f"meddah_backup_{pins.campaign_id}_*.zip"))
        if len(existing) > max_backups:
            for stale in existing[: len(existing) - max_backups]:
                stale.unlink(missing_ok=True)

        with self._transaction(immediate=False) as conn:
            proj = conn.execute(
                "SELECT event_seq, state_hash FROM campaign_projections WHERE branch_id = ?",
                (pins.active_branch_id,),
            ).fetchone()
            ev_seq = int(proj["event_seq"]) if proj is not None else 0
            st_hash = str(proj["state_hash"]) if proj is not None else ""

        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        return BackupManifest(
            backup_id=zip_name.removesuffix(".zip"),
            campaign_id=pins.campaign_id,
            archive_path=str(dest),
            archive_sha256=digest,
            event_seq=ev_seq,
            state_hash=st_hash,
            reason=reason,
            created_at_iso=eff_iso,
        )

    @classmethod
    def restore_from_backup(
        cls,
        backup_zip_path: Path,
        target_campaign_dir: Path,
        ruleset: RulesetSchema,
    ) -> RecoveryReport:
        """Restore a backup zip safely into `target_campaign_dir` and verify replay parity."""
        entries = safe_read_zip_entries(backup_zip_path)
        if "pins.json" not in entries or "campaign.sqlite" not in entries:
            raise ValueError("Backup archive missing required pins.json or campaign.sqlite.")
        dest_dir = Path(target_campaign_dir).resolve()
        dest_dir.mkdir(parents=True, exist_ok=True)
        for sidecar_name in ("campaign.sqlite-wal", "campaign.sqlite-shm"):
            sidecar_path = dest_dir / sidecar_name
            if sidecar_path.exists():
                sidecar_path.unlink()
        for rel_name, payload in entries.items():
            if not (rel_name in {"pins.json", "campaign.sqlite"} or rel_name.startswith("media/")):
                continue
            target_path = (dest_dir / rel_name).resolve()
            if dest_dir != target_path and dest_dir not in target_path.parents:
                raise ValueError(f"Blocked unsafe backup path: {rel_name!r}")
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_bytes(payload)

        restored_store = cls(dest_dir)
        return restored_store.verify_and_repair_projection(ruleset)
