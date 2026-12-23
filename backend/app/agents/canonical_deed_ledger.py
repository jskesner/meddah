"""Canonical Deed Ledger & hierarchical episodic digests for 50+ session memory (ADR-0079)."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType

from app.agents.contracts import DeedFact, EpisodicMemorySummary, MemoryTier
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.vm import VmEvent
from app.storage.event_store import utc_now_iso

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="canonical_deed_ledger",
    spec_section="1.3.1",
    label="Canonical Deed Ledger & Rolling Episodic Campaign Memory",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("memory", "deeds"),
        ui_panels=("CampaignMemoryViewer",),
        schema_blocks=("DeedFact", "EpisodicMemorySummary"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_NOTABLE_EVENTS: frozenset[str] = frozenset(
    {
        "ACTION_EXECUTED",
        "CONDITION_CHANGED",
        "CLOCK_ADVANCED",
        "ITEM_TRANSFERRED",
        "FORM_CHANGED",
        "DISGUISE_CHANGED",
        "SHEET_OVERRIDE",
    }
)


def _fts_query_from_text(query: str) -> str | None:
    tokens = [tok.lower() for tok in _TOKEN_RE.findall(query)]
    if not tokens:
        return None
    return " OR ".join(f"{tok}*" for tok in tokens)


def _summarize_vm_event(
    campaign_id: str,
    session_id: str,
    scene_id: str,
    seq: int,
    event: VmEvent,
    *,
    location_id: str | None,
    faction_ids: tuple[str, ...],
    base_tags: tuple[str, ...],
) -> DeedFact | None:
    etype = event.event_type
    if etype not in _NOTABLE_EVENTS:
        return None
    payload = event.payload
    actor_id = event.actor_id
    target_id: str | None = None
    importance = 5
    tags = list(base_tags)
    summary = f"{actor_id} triggered {etype}."

    if etype == "ACTION_EXECUTED":
        action_id = str(payload.get("action_id", "action"))
        raw_tgt = payload.get("target_id")
        target_id = str(raw_tgt) if raw_tgt is not None else None
        tier_id = payload.get("tier_id")
        total = payload.get("total")
        tags.extend(["action", action_id])
        if tier_id is not None:
            tags.append(str(tier_id))
        tgt_part = f" against {target_id}" if target_id else ""
        tier_part = f" ({tier_id}, total={total})" if tier_id is not None else ""
        summary = f"{actor_id} executed {action_id}{tgt_part}{tier_part}."
        importance = 6
    elif etype == "CONDITION_CHANGED":
        entity_id = str(payload.get("entity_id", actor_id))
        op = str(payload.get("op", "update"))
        cond_id = str(payload.get("condition_id", "condition"))
        target_id = entity_id
        tags.extend(["condition", op, cond_id])
        summary = f"Condition '{cond_id}' was {op}ed on {entity_id}."
        importance = 6
    elif etype == "CLOCK_ADVANCED":
        clock_id = str(payload.get("clock_id", "clock"))
        new_val = payload.get("new_value", 0)
        tags.extend(["clock", clock_id])
        summary = f"Clock '{clock_id}' advanced to {new_val}."
        importance = 7
    elif etype == "ITEM_TRANSFERRED":
        item_id = str(payload.get("item_id", "item"))
        to_ent = payload.get("to_entity_id")
        target_id = str(to_ent) if to_ent is not None else None
        tags.extend(["item_transfer", item_id])
        summary = f"{actor_id} transferred '{item_id}' to {target_id or 'container'}."
    elif etype == "FORM_CHANGED":
        entity_id = str(payload.get("entity_id", actor_id))
        op = str(payload.get("op", "shift"))
        form_id = payload.get("form_id")
        target_id = entity_id
        tags.append("transformation")
        if form_id:
            tags.append(str(form_id))
        summary = f"{entity_id} form state changed ({op})."
        importance = 7
    elif etype == "DISGUISE_CHANGED":
        entity_id = str(payload.get("entity_id", actor_id))
        op = str(payload.get("op", "update"))
        target_id = entity_id
        tags.extend(["disguise", op])
        summary = f"{entity_id} disguise changed ({op})."
        importance = 6
    elif etype == "SHEET_OVERRIDE":
        entity_id = str(payload.get("entity_id", actor_id))
        reason = str(payload.get("reason", "")).strip()
        target_id = entity_id
        tags.append("sheet_override")
        summary = f"Override on {entity_id}: {reason or 'sheet adjusted'}."

    deed_id = f"deed_{session_id}_{scene_id}_{seq:04d}"
    return DeedFact(
        deed_id=deed_id,
        campaign_id=campaign_id,
        session_id=session_id,
        scene_id=scene_id,
        event_seq=seq,
        actor_id=actor_id,
        target_id=target_id,
        location_id=location_id,
        faction_ids=faction_ids,
        tags=tuple(dict.fromkeys(tags)),
        importance=importance,
        summary=summary,
        provenance="deterministic_digest",
        created_at_iso=utc_now_iso(seq=seq),
    )


class CanonicalDeedLedger:
    """SQLite WAL + FTS5 store for permanent structured deeds & hierarchical summaries."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        raw_path = str(db_path)
        self._is_memory = raw_path == ":memory:"
        if not self._is_memory:
            Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(raw_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def __enter__(self) -> CanonicalDeedLedger:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection cleanly."""
        self._conn.close()

    def _init_schema(self) -> None:
        if not self._is_memory:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=FULL")
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS deed_facts (
                    deed_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    scene_id TEXT NOT NULL,
                    event_seq INTEGER NOT NULL,
                    actor_id TEXT,
                    target_id TEXT,
                    location_id TEXT,
                    tags_json TEXT NOT NULL,
                    faction_ids_json TEXT NOT NULL,
                    importance INTEGER NOT NULL,
                    pinned INTEGER NOT NULL,
                    soft_deleted INTEGER NOT NULL,
                    deed_json TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS deed_facts_fts
                USING fts5(deed_id UNINDEXED, tags, summary)
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS episodic_summaries (
                    summary_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    importance INTEGER NOT NULL,
                    decay_score REAL NOT NULL,
                    pinned INTEGER NOT NULL,
                    summary_json TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                )
                """
            )

    def _upsert_deed_conn(self, conn: sqlite3.Connection, deed: DeedFact) -> None:
        conn.execute(
            """
            INSERT INTO deed_facts (
                deed_id, campaign_id, session_id, scene_id, event_seq,
                actor_id, target_id, location_id, tags_json, faction_ids_json,
                importance, pinned, soft_deleted, deed_json, created_at_iso
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(deed_id) DO UPDATE SET
                campaign_id = excluded.campaign_id,
                session_id = excluded.session_id,
                scene_id = excluded.scene_id,
                event_seq = excluded.event_seq,
                actor_id = excluded.actor_id,
                target_id = excluded.target_id,
                location_id = excluded.location_id,
                tags_json = excluded.tags_json,
                faction_ids_json = excluded.faction_ids_json,
                importance = excluded.importance,
                pinned = excluded.pinned,
                soft_deleted = excluded.soft_deleted,
                deed_json = excluded.deed_json,
                created_at_iso = excluded.created_at_iso
            """,
            (
                deed.deed_id,
                deed.campaign_id,
                deed.session_id,
                deed.scene_id,
                deed.event_seq,
                deed.actor_id,
                deed.target_id,
                deed.location_id,
                json.dumps(list(deed.tags)),
                json.dumps(list(deed.faction_ids)),
                deed.importance,
                1 if deed.pinned else 0,
                1 if deed.soft_deleted else 0,
                deed.model_dump_json(),
                deed.created_at_iso,
            ),
        )
        conn.execute("DELETE FROM deed_facts_fts WHERE deed_id = ?", (deed.deed_id,))
        if not deed.soft_deleted:
            conn.execute(
                "INSERT INTO deed_facts_fts (deed_id, tags, summary) VALUES (?, ?, ?)",
                (deed.deed_id, " ".join(deed.tags), deed.summary),
            )

    def record_deed(self, deed: DeedFact) -> DeedFact:
        """Persist or update one structured DeedFact and refresh its FTS5 row."""
        with self._conn:
            self._upsert_deed_conn(self._conn, deed)
        return deed

    def get_deed(self, deed_id: str) -> DeedFact | None:
        """Fetch a single DeedFact by exact ID (including soft-deleted records)."""
        row = self._conn.execute(
            "SELECT deed_json FROM deed_facts WHERE deed_id = ?",
            (deed_id,),
        ).fetchone()
        if row is None:
            return None
        return DeedFact.model_validate_json(str(row["deed_json"]))

    def pin_deed(self, deed_id: str, *, pinned: bool = True) -> DeedFact:
        """Toggle pin protection on a DeedFact so campaign rollups preserve it permanently."""
        existing = self.get_deed(deed_id)
        if existing is None:
            raise KeyError(f"Unknown deed '{deed_id}'")
        updated = existing.model_copy(update={"pinned": pinned})
        return self.record_deed(updated)

    def edit_deed_summary(self, deed_id: str, new_summary: str) -> DeedFact:
        """Allow players/GMs to curate memory summary text cleanly."""
        existing = self.get_deed(deed_id)
        if existing is None:
            raise KeyError(f"Unknown deed '{deed_id}'")
        updated = existing.model_copy(update={"summary": new_summary, "provenance": "user_edit"})
        return self.record_deed(updated)

    def delete_deed(self, deed_id: str) -> DeedFact:
        """Soft-delete a DeedFact and remove it from active FTS search."""
        existing = self.get_deed(deed_id)
        if existing is None:
            raise KeyError(f"Unknown deed '{deed_id}'")
        updated = existing.model_copy(update={"soft_deleted": True})
        return self.record_deed(updated)

    def rewind_deeds(
        self,
        campaign_id: str,
        *,
        after_event_seq: int | None = None,
        delete_last: int = 0,
    ) -> int:
        """Soft-delete deed facts above `after_event_seq` or newest `delete_last` rows."""
        target_ids: list[str] = []
        with self._conn:
            if after_event_seq is not None:
                rows = self._conn.execute(
                    "SELECT deed_id FROM deed_facts "
                    "WHERE campaign_id = ? AND soft_deleted = 0 AND event_seq > ?",
                    (campaign_id, after_event_seq),
                ).fetchall()
                target_ids.extend(str(r[0]) for r in rows)
            if not target_ids and delete_last > 0:
                rows = self._conn.execute(
                    """
                    SELECT deed_id FROM deed_facts
                    WHERE campaign_id = ? AND soft_deleted = 0
                    ORDER BY event_seq DESC, deed_id DESC
                    LIMIT ?
                    """,
                    (campaign_id, delete_last),
                ).fetchall()
                target_ids.extend(str(r[0]) for r in rows)
            for did in target_ids:
                self._conn.execute(
                    "UPDATE deed_facts SET soft_deleted = 1 WHERE deed_id = ?", (did,)
                )
                self._conn.execute("DELETE FROM deed_facts_fts WHERE deed_id = ?", (did,))
        return len(target_ids)

    def record_summary(self, summary: EpisodicMemorySummary) -> EpisodicMemorySummary:
        """Store or update an episodic memory summary in SQLite."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO episodic_summaries (
                    summary_id, campaign_id, tier, scope_id,
                    importance, decay_score, pinned, summary_json, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(summary_id) DO UPDATE SET
                    importance = excluded.importance,
                    decay_score = excluded.decay_score,
                    pinned = excluded.pinned,
                    summary_json = excluded.summary_json
                """,
                (
                    summary.summary_id,
                    summary.campaign_id,
                    summary.tier,
                    summary.scope_id,
                    summary.importance,
                    summary.decay_score,
                    1 if summary.pinned else 0,
                    summary.model_dump_json(),
                    summary.created_at_iso,
                ),
            )
        return summary

    def record_scene_digest_from_events(
        self,
        campaign_id: str,
        session_id: str,
        scene_id: str,
        events: Sequence[VmEvent],
        *,
        location_id: str | None = None,
        faction_ids: Sequence[str] = (),
        base_tags: Sequence[str] = (),
    ) -> tuple[tuple[DeedFact, ...], EpisodicMemorySummary]:
        """Compile notable VM events into DeedFacts + a scene EpisodicMemorySummary in <5ms."""
        factions = tuple(faction_ids)
        b_tags = tuple(base_tags)
        deeds: list[DeedFact] = []
        for idx, evt in enumerate(events, start=1):
            fact = _summarize_vm_event(
                campaign_id,
                session_id,
                scene_id,
                idx,
                evt,
                location_id=location_id,
                faction_ids=factions,
                base_tags=b_tags,
            )
            if fact is not None:
                deeds.append(fact)

        digest_text = (
            " | ".join(d.summary for d in deeds[:6])
            if deeds
            else f"Scene '{scene_id}' concluded with no major rule transitions."
        )
        max_imp = max((d.importance for d in deeds), default=3)
        scene_summary = EpisodicMemorySummary(
            summary_id=f"sum_scene_{session_id}_{scene_id}",
            campaign_id=campaign_id,
            tier="scene",
            scope_id=scene_id,
            text=digest_text,
            importance=max_imp,
            source_deed_ids=tuple(d.deed_id for d in deeds),
            provenance="deterministic_digest",
            created_at_iso=utc_now_iso(seq=len(events)),
        )
        with self._conn:
            for fact in deeds:
                self._upsert_deed_conn(self._conn, fact)
            self._conn.execute(
                """
                INSERT INTO episodic_summaries (
                    summary_id, campaign_id, tier, scope_id,
                    importance, decay_score, pinned, summary_json, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(summary_id) DO UPDATE SET
                    importance = excluded.importance,
                    decay_score = excluded.decay_score,
                    pinned = excluded.pinned,
                    summary_json = excluded.summary_json
                """,
                (
                    scene_summary.summary_id,
                    scene_summary.campaign_id,
                    scene_summary.tier,
                    scene_summary.scope_id,
                    scene_summary.importance,
                    scene_summary.decay_score,
                    1 if scene_summary.pinned else 0,
                    scene_summary.model_dump_json(),
                    scene_summary.created_at_iso,
                ),
            )
        return tuple(deeds), scene_summary

    def query_deeds(
        self,
        *,
        campaign_id: str | None = None,
        query: str | None = None,
        actor_id: str | None = None,
        target_id: str | None = None,
        location_id: str | None = None,
        faction_id: str | None = None,
        tag: str | None = None,
        include_deleted: bool = False,
        limit: int = 50,
    ) -> list[DeedFact]:
        """Search structured DeedFacts via FTS5 BM25 + exact ID/tag/faction predicates."""
        fts_expr = _fts_query_from_text(query) if query else None
        clauses: list[str] = []
        params: list[object] = []

        if not include_deleted:
            clauses.append("d.soft_deleted = 0")
        if campaign_id is not None:
            clauses.append("d.campaign_id = ?")
            params.append(campaign_id)
        if actor_id is not None:
            clauses.append("d.actor_id = ?")
            params.append(actor_id)
        if target_id is not None:
            clauses.append("d.target_id = ?")
            params.append(target_id)
        if location_id is not None:
            clauses.append("d.location_id = ?")
            params.append(location_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        if fts_expr is not None:
            sql = (
                "SELECT d.deed_json FROM deed_facts_fts f "
                "JOIN deed_facts d ON d.deed_id = f.deed_id "
                f"{where_sql} {'AND' if where_sql else 'WHERE'} deed_facts_fts MATCH ? "
                "ORDER BY d.pinned DESC, bm25(deed_facts_fts), d.event_seq DESC LIMIT ?"
            )
            params.extend([fts_expr, max(limit * 4, 50)])
        else:
            sql = (
                f"SELECT d.deed_json FROM deed_facts d {where_sql} "
                "ORDER BY d.pinned DESC, d.importance DESC, d.event_seq DESC LIMIT ?"
            )
            params.append(max(limit * 4, 50))

        rows = self._conn.execute(sql, tuple(params)).fetchall()
        results: list[DeedFact] = []
        for row in rows:
            deed = DeedFact.model_validate_json(str(row["deed_json"]))
            if tag is not None and tag not in deed.tags:
                continue
            if faction_id is not None and faction_id not in deed.faction_ids:
                continue
            results.append(deed)
            if len(results) >= limit:
                break
        return results

    def list_summaries(
        self,
        campaign_id: str,
        *,
        tier: MemoryTier | None = None,
    ) -> list[EpisodicMemorySummary]:
        """List stored episodic summaries for a campaign sorted by importance & decay."""
        if tier is not None:
            rows = self._conn.execute(
                "SELECT summary_json FROM episodic_summaries WHERE campaign_id = ? AND tier = ? "
                "ORDER BY pinned DESC, decay_score DESC, rowid DESC",
                (campaign_id, tier),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT summary_json FROM episodic_summaries "
                "WHERE campaign_id = ? ORDER BY pinned DESC, decay_score DESC, rowid DESC",
                (campaign_id,),
            ).fetchall()
        return [EpisodicMemorySummary.model_validate_json(str(r["summary_json"])) for r in rows]

    def roll_up_summaries(
        self,
        campaign_id: str,
        *,
        source_tier: MemoryTier,
        target_tier: MemoryTier,
        scope_id: str,
        decay_factor: float = 0.85,
    ) -> EpisodicMemorySummary:
        """Roll scene -> session or session -> arc summaries while decaying non-pinned rows."""
        sources = self.list_summaries(campaign_id, tier=source_tier)
        if not sources:
            rolled = EpisodicMemorySummary(
                summary_id=f"sum_{target_tier}_{scope_id}",
                campaign_id=campaign_id,
                tier=target_tier,
                scope_id=scope_id,
                text=f"{target_tier.title()} '{scope_id}' recorded cleanly.",
                importance=3,
                provenance="deterministic_digest",
            )
            return self.record_summary(rolled)

        combined_deeds: list[str] = []
        snippets: list[str] = []
        max_imp = 1
        with self._conn:
            for src in sources:
                max_imp = max(max_imp, src.importance)
                snippets.append(src.text)
                combined_deeds.extend(src.source_deed_ids)
                if not src.pinned:
                    decayed = round(max(0.05, src.decay_score * decay_factor), 4)
                    updated_src = src.model_copy(update={"decay_score": decayed})
                    self._conn.execute(
                        "UPDATE episodic_summaries SET decay_score = ?, summary_json = ? "
                        "WHERE summary_id = ?",
                        (decayed, updated_src.model_dump_json(), src.summary_id),
                    )

        rolled = EpisodicMemorySummary(
            summary_id=f"sum_{target_tier}_{scope_id}",
            campaign_id=campaign_id,
            tier=target_tier,
            scope_id=scope_id,
            text=" || ".join(snippets[:8]),
            importance=max_imp,
            source_deed_ids=tuple(dict.fromkeys(combined_deeds)),
            provenance="deterministic_digest",
            created_at_iso=utc_now_iso(seq=len(sources)),
        )
        return self.record_summary(rolled)

    def export_hot_swap_context(
        self,
        campaign_id: str,
        *,
        max_deeds: int = 20,
        max_summaries: int = 8,
    ) -> dict[str, object]:
        """Build bounded canonical memory payload for instant Tier A <-> Tier B/C hot-swap."""
        deeds = self.query_deeds(campaign_id=campaign_id, limit=max_deeds)
        summaries = self.list_summaries(campaign_id)[:max_summaries]
        return {
            "campaign_id": campaign_id,
            "canonical_deeds": [d.model_dump(mode="json") for d in deeds],
            "episodic_summaries": [s.model_dump(mode="json") for s in summaries],
        }

    def max_deed_counter(self, campaign_id: str) -> int:
        """Return the highest numeric counter parsed from `deed_<N>_*` rows for a campaign."""
        rows = self._conn.execute(
            "SELECT deed_id FROM deed_facts WHERE campaign_id = ?",
            (campaign_id,),
        ).fetchall()
        max_num = len(rows)
        pat = re.compile(r"^deed_(\d+)_")
        for r in rows:
            m = pat.match(str(r["deed_id"]))
            if m:
                max_num = max(max_num, int(m.group(1)))
        return max_num
