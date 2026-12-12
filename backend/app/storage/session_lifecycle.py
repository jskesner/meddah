"""Session lifecycle (`Setup->Active->WrappingUp->Ended|Interrupted`) & report pipeline."""

from __future__ import annotations

import html
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.ruleset_vm import RulesetSchema, ScalarValue
from app.storage.chronicle_exporter import ChronicleStore
from app.storage.event_store import (
    CampaignEventStore,
    open_campaign_sqlite,
    utc_now_iso,
    validate_safe_id,
)
from app.storage.handout_store import HandoutJournalCodexStore
from app.storage.models import (
    SessionPipelineStepResult,
    SessionRecord,
    SessionReportBundle,
)
from app.storage.pdf_writer import render_text_as_pdf


class SessionLifecycleManager:
    """Manages crash-safe session state transitions and deterministic End-of-Session reports."""

    def __init__(self, campaign_dir: Path) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.db_path = self.campaign_dir / "campaign.sqlite"
        self.reports_dir = self.campaign_dir / "reports"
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
                CREATE TABLE IF NOT EXISTS session_records (
                    session_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    started_at_iso TEXT NOT NULL
                );
                """
            )

    def get_session(self, session_id: str) -> SessionRecord:
        """Load one persisted SessionRecord by ID."""
        with self._transaction(immediate=False) as conn:
            row = conn.execute(
                "SELECT record_json FROM session_records WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown session '{session_id}'.")
            return SessionRecord.model_validate_json(str(row["record_json"]))

    def list_sessions(self) -> list[SessionRecord]:
        """List all recorded sessions chronologically."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT record_json FROM session_records ORDER BY started_at_iso ASC, rowid ASC"
            ).fetchall()
        return [SessionRecord.model_validate_json(str(r["record_json"])) for r in rows]

    def _save_record(self, rec: SessionRecord) -> SessionRecord:
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO session_records (
                    session_id, campaign_id, branch_id, phase, record_json, started_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.session_id,
                    rec.campaign_id,
                    rec.branch_id,
                    rec.phase,
                    rec.model_dump_json(),
                    rec.started_at_iso,
                ),
            )
        return rec

    def start_session(
        self,
        event_store: CampaignEventStore,
        ruleset: RulesetSchema,
        *,
        session_id: str | None = None,
        branch_id: str | None = None,
    ) -> SessionRecord:
        """Transition a campaign session into `active` and set crash-detection marker."""
        pins = event_store.get_pins()
        eff_branch = branch_id or pins.active_branch_id
        sid = validate_safe_id(session_id or f"sess_{uuid.uuid4().hex[:10]}", "session_id")
        state = event_store.load_state(ruleset, branch_id=eff_branch)
        rec = SessionRecord(
            session_id=sid,
            campaign_id=pins.campaign_id,
            branch_id=eff_branch,
            phase="active",
            started_at_iso=utc_now_iso(),
            start_event_seq=state.event_seq,
            start_world_seconds=state.elapsed_world_seconds,
        )
        self._save_record(rec)
        event_store.mark_session_dirty(sid)
        return rec

    def suggest_wrap_up(
        self,
        session_id: str,
        *,
        reason: str = "natural_scene_boundary",
    ) -> SessionRecord:
        """Record a non-blocking pacing suggestion to wrap up without terminating play."""
        rec = self.get_session(session_id)
        if rec.phase != "active":
            raise ValueError(f"Cannot suggest wrap-up while session phase is '{rec.phase}'.")
        updated = rec.model_copy(update={"wrap_up_suggested": True, "wrap_up_reason": reason})
        return self._save_record(updated)

    def begin_wrap_up(
        self,
        event_store: CampaignEventStore,
        ruleset: RulesetSchema,
        session_id: str,
    ) -> SessionRecord:
        """Transition `active -> wrapping_up` and take an automatic wrap-up checkpoint."""
        rec = self.get_session(session_id)
        if rec.phase not in {"active", "setup", "interrupted"}:
            raise ValueError(f"Cannot begin wrap-up from phase '{rec.phase}'.")
        event_store.create_checkpoint(
            ruleset,
            label=f"wrap_up_{session_id}",
            branch_id=rec.branch_id,
        )
        updated = rec.model_copy(update={"phase": "wrapping_up"})
        return self._save_record(updated)

    def detect_interrupted_sessions(self, event_store: CampaignEventStore) -> list[SessionRecord]:
        """Flag sessions left `active`/`wrapping_up` on an unclean restart as `interrupted`."""
        interrupted: list[SessionRecord] = []
        dirty = event_store.has_unclean_shutdown()
        for rec in self.list_sessions():
            if rec.phase == "interrupted":
                interrupted.append(rec)
            elif dirty and rec.phase in {"active", "wrapping_up"}:
                flagged = rec.model_copy(update={"phase": "interrupted"})
                self._save_record(flagged)
                interrupted.append(flagged)
        return interrupted

    def resume_interrupted_session(
        self,
        event_store: CampaignEventStore,
        session_id: str,
    ) -> SessionRecord:
        """Resume a crashed/interrupted session cleanly into `active`."""
        rec = self.get_session(session_id)
        if rec.phase != "interrupted":
            raise ValueError(f"Session '{session_id}' is not interrupted (phase={rec.phase}).")
        resumed = rec.model_copy(update={"phase": "active"})
        self._save_record(resumed)
        event_store.mark_session_dirty(session_id)
        return resumed

    def end_session(
        self,
        event_store: CampaignEventStore,
        ruleset: RulesetSchema,
        session_id: str,
        *,
        backup_dir: Path,
        chronicle_store: ChronicleStore | None = None,
        handout_store: HandoutJournalCodexStore | None = None,
        tier_a_only: bool = True,
        export_pdf: bool = True,
    ) -> tuple[SessionRecord, SessionReportBundle]:
        """Transition to `ended`, clear crash marker, and execute End-of-Session pipeline."""
        rec = self.get_session(session_id)
        if rec.phase not in {"active", "wrapping_up", "interrupted", "setup"}:
            if rec.phase == "ended":
                bundle = self.run_end_of_session_pipeline(
                    event_store,
                    ruleset,
                    session_id,
                    backup_dir=backup_dir,
                    chronicle_store=chronicle_store,
                    handout_store=handout_store,
                    tier_a_only=tier_a_only,
                    export_pdf=export_pdf,
                )
                return rec, bundle
            raise ValueError(f"Cannot end session from phase '{rec.phase}'.")

        end_state = event_store.load_state(ruleset, branch_id=rec.branch_id)
        ended = rec.model_copy(
            update={
                "phase": "ended",
                "ended_at_iso": utc_now_iso(),
                "end_event_seq": end_state.event_seq,
                "end_world_seconds": end_state.elapsed_world_seconds,
            }
        )
        self._save_record(ended)
        event_store.mark_session_clean()
        bundle = self.run_end_of_session_pipeline(
            event_store,
            ruleset,
            session_id,
            backup_dir=backup_dir,
            chronicle_store=chronicle_store,
            handout_store=handout_store,
            tier_a_only=tier_a_only,
            export_pdf=export_pdf,
        )
        return ended, bundle

    def run_end_of_session_pipeline(
        self,
        event_store: CampaignEventStore,
        ruleset: RulesetSchema,
        session_id: str,
        *,
        backup_dir: Path,
        chronicle_store: ChronicleStore | None = None,
        handout_store: HandoutJournalCodexStore | None = None,
        tier_a_only: bool = True,
        export_pdf: bool = True,
    ) -> SessionReportBundle:
        """Run the ordered idempotent 6-step End-of-Session pipeline (zero AI in Tier A)."""
        rec = self.get_session(session_id)
        pins = event_store.get_pins()
        steps: list[SessionPipelineStepResult] = []

        # Step 1: Final checkpoint & rolling backup
        cp = event_store.create_checkpoint(
            ruleset,
            label=f"session_end_{session_id}",
            branch_id=rec.branch_id,
        )
        backup = event_store.create_rolling_backup(backup_dir, reason=f"session_end_{session_id}")
        steps.append(
            SessionPipelineStepResult(
                step_id="final_checkpoint_backup",
                status="completed",
                detail=f"Checkpoint {cp.checkpoint_id}; backup {backup.backup_id}",
            )
        )

        # Step 2: Deterministic mechanical summary directly from VmEvents
        start_seq = rec.start_event_seq
        end_seq = rec.end_event_seq if rec.end_event_seq is not None else cp.event_seq
        session_events = event_store.list_events(
            branch_id=rec.branch_id,
            from_seq=start_seq + 1,
            to_seq=end_seq,
        )
        end_state = event_store.load_state(ruleset, branch_id=rec.branch_id)
        world_elapsed = max(0, end_state.elapsed_world_seconds - rec.start_world_seconds)
        actions_count = sum(1 for e in session_events if e.event_type == "ACTION_RESOLVED")
        transfers_count = sum(1 for e in session_events if e.event_type == "ITEM_TRANSFERRED")
        overrides_count = sum(1 for e in session_events if e.event_type == "SHEET_OVERRIDE")
        advancements_count = sum(1 for e in session_events if e.event_type == "CHARACTER_ADVANCED")
        mechanical_summary: dict[str, ScalarValue] = {
            "session_events": len(session_events),
            "start_event_seq": start_seq,
            "end_event_seq": end_seq,
            "world_seconds_elapsed": world_elapsed,
            "actions_resolved": actions_count,
            "item_transfers": transfers_count,
            "sheet_overrides": overrides_count,
            "character_advancements": advancements_count,
        }
        steps.append(
            SessionPipelineStepResult(
                step_id="deterministic_summary",
                status="completed",
                detail=f"Compiled {len(session_events)} events deterministically.",
            )
        )

        # Step 3: Episodic / structural digest consolidation
        clocks_fmt = ", ".join(f"{k}={v}" for k, v in sorted(end_state.clocks.items())) or "none"
        actors_seen = sorted(
            {e.actor_id for e in session_events if e.actor_id and not e.actor_id.startswith("__")}
        )
        steps.append(
            SessionPipelineStepResult(
                step_id="memory_consolidation",
                status="completed",
                detail=f"Active actors={len(actors_seen)}, clocks={clocks_fmt}",
            )
        )

        # Step 4: Narrative recap (strictly skipped in Tier A Zero-AI mode)
        if tier_a_only:
            recap_text = ""
            steps.append(
                SessionPipelineStepResult(
                    step_id="narrative_recap",
                    status="skipped",
                    detail="Skipped LLM narrative recap in Tier A Zero-AI mode.",
                )
            )
        else:
            recap_text = (
                f"Previously in {pins.name}: {len(session_events)} recorded developments over "
                f"{world_elapsed}s across {len(actors_seen)} active participants."
            )
            steps.append(
                SessionPipelineStepResult(
                    step_id="narrative_recap",
                    status="completed",
                    detail="Compiled optional narrative recap.",
                )
            )

        # Step 5: Render Player-Safe & GM Reports (Markdown, HTML, pure-Python PDF)
        c_store = chronicle_store or ChronicleStore(self.campaign_dir)
        h_store = handout_store or HandoutJournalCodexStore(self.campaign_dir)
        handout_titles_player = {
            h.handout_id: h.title
            for h in h_store.list_handouts_for_seat(seat_id="party", is_gm=False)
        }
        handout_titles_gm = {
            h.handout_id: h.title
            for h in h_store.list_handouts_for_seat(seat_id="seat_host", is_gm=True)
        }

        summary_lines = [f"- {k}: {v}" for k, v in mechanical_summary.items()]
        summary_lines.append(f"- Clocks: {clocks_fmt}")
        if recap_text:
            summary_lines.append(f"- Recap: {recap_text}")

        player_chron_md = c_store.export_chronicle(
            "markdown",
            style="narrative",
            title=f"Session {session_id} — Player Chronicle",
            seat_id="party",
            is_gm=False,
            session_id=session_id,
            branch_id=rec.branch_id,
            handout_titles=handout_titles_player,
        ).decode("utf-8")
        gm_chron_md = c_store.export_chronicle(
            "markdown",
            style="transcript",
            title=f"Session {session_id} — GM Archive",
            seat_id="seat_host",
            is_gm=True,
            session_id=session_id,
            branch_id=rec.branch_id,
            handout_titles=handout_titles_gm,
        ).decode("utf-8")

        player_md = "\n".join(
            [
                f"# Session Report ({session_id})",
                "",
                "## Summary",
                *summary_lines,
                "",
                player_chron_md,
            ]
        )
        gm_md = "\n".join(
            [
                f"# GM Session Report ({session_id})",
                "",
                "## Summary",
                *summary_lines,
                f"- Actors: {', '.join(actors_seen) or 'none'}",
                "",
                gm_chron_md,
            ]
        )

        p_md_path = self.reports_dir / f"session_{session_id}_player.md"
        g_md_path = self.reports_dir / f"session_{session_id}_gm.md"
        p_md_path.write_text(player_md, encoding="utf-8")
        g_md_path.write_text(gm_md, encoding="utf-8")

        p_html_path = self.reports_dir / f"session_{session_id}_player.html"
        g_html_path = self.reports_dir / f"session_{session_id}_gm.html"
        p_html_path.write_text(
            "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
            f"<pre>{html.escape(player_md)}</pre></body></html>\n",
            encoding="utf-8",
        )
        g_html_path.write_text(
            "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
            f"<pre>{html.escape(gm_md)}</pre></body></html>\n",
            encoding="utf-8",
        )

        player_paths: dict[str, str] = {"markdown": str(p_md_path), "html": str(p_html_path)}
        gm_paths: dict[str, str] = {"markdown": str(g_md_path), "html": str(g_html_path)}

        if export_pdf:
            p_pdf = self.reports_dir / f"session_{session_id}_player.pdf"
            g_pdf = self.reports_dir / f"session_{session_id}_gm.pdf"
            p_pdf.write_bytes(
                render_text_as_pdf(
                    f"{pins.name} - Session {session_id}",
                    [
                        ("Mechanical Summary", summary_lines),
                        ("Player Chronicle", player_chron_md.splitlines()),
                    ],
                )
            )
            g_pdf.write_bytes(
                render_text_as_pdf(
                    f"{pins.name} - GM Session {session_id}",
                    [
                        ("Mechanical Summary", summary_lines),
                        ("GM Transcript", gm_chron_md.splitlines()),
                    ],
                )
            )
            player_paths["pdf"] = str(p_pdf)
            gm_paths["pdf"] = str(g_pdf)

        steps.append(
            SessionPipelineStepResult(
                step_id="render_reports",
                status="completed",
                detail=f"Wrote player & GM reports to {self.reports_dir}",
            )
        )

        # Step 6: Persist report bundle index inside `<campaign_dir>/reports/`
        bundle = SessionReportBundle(
            session_id=session_id,
            campaign_id=pins.campaign_id,
            checkpoint_id=cp.checkpoint_id,
            backup_path=backup.archive_path,
            mechanical_summary=mechanical_summary,
            player_report_paths=player_paths,
            gm_report_paths=gm_paths,
            steps=(
                *steps,
                SessionPipelineStepResult(
                    step_id="export_bundle",
                    status="completed",
                    detail="Persisted session bundle manifest.",
                ),
            ),
        )
        bundle_path = self.reports_dir / f"session_{session_id}_bundle.json"
        bundle_path.write_text(bundle.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return bundle
