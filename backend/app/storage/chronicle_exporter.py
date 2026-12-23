"""MUD log indexing, FTS5 search, moment bookmarks & Fog-of-War Chronicle export."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from app.mud_parser import strip_hypertext_markup
from app.storage.event_store import open_campaign_sqlite, utc_now_iso, validate_safe_id
from app.storage.models import ChronicleLogEntry, LogChannel, MomentBookmark
from app.storage.pdf_writer import render_text_as_pdf

FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class ChronicleStore:
    """FTS5-indexed campaign log, bookmark store & Fog-of-War Chronicle exporter."""

    def __init__(self, campaign_dir: Path) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.db_path = self.campaign_dir / "campaign.sqlite"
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
                CREATE TABLE IF NOT EXISTS chronicle_logs (
                    log_id TEXT PRIMARY KEY,
                    campaign_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    branch_id TEXT NOT NULL,
                    event_seq INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    speaker_name TEXT NOT NULL,
                    room_id TEXT NOT NULL,
                    gm_only INTEGER NOT NULL,
                    entry_json TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS chronicle_logs_fts USING fts5(
                    log_id UNINDEXED,
                    speaker_name,
                    room_id,
                    text,
                    roll_detail
                );

                CREATE TABLE IF NOT EXISTS moment_bookmarks (
                    bookmark_id TEXT PRIMARY KEY,
                    log_id TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    seat_id TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );
                """
            )

    def append_log(self, entry: ChronicleLogEntry) -> ChronicleLogEntry:
        """Append a structured log entry and update the SQLite FTS5 search index."""
        validate_safe_id(entry.log_id, "log_id")
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO chronicle_logs (
                    log_id, campaign_id, session_id, branch_id, event_seq,
                    channel, speaker_name, room_id, gm_only, entry_json, created_at_iso
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.log_id,
                    entry.campaign_id,
                    entry.session_id,
                    entry.branch_id,
                    entry.event_seq,
                    entry.channel,
                    entry.speaker_name,
                    entry.room_id,
                    1 if entry.gm_only else 0,
                    entry.model_dump_json(),
                    entry.created_at_iso,
                ),
            )
            conn.execute("DELETE FROM chronicle_logs_fts WHERE log_id = ?", (entry.log_id,))
            conn.execute(
                """
                INSERT INTO chronicle_logs_fts (log_id, speaker_name, room_id, text, roll_detail)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    entry.log_id,
                    entry.speaker_name,
                    entry.room_id,
                    strip_hypertext_markup(entry.text),
                    entry.roll_detail,
                ),
            )
        return entry

    @staticmethod
    def _is_visible_to_seat(entry: ChronicleLogEntry, *, seat_id: str, is_gm: bool) -> bool:
        if is_gm:
            return True
        if entry.gm_only:
            return False
        return not (entry.visible_to_seats and seat_id not in entry.visible_to_seats)

    def search_logs(
        self,
        *,
        query: str | None = None,
        channel: LogChannel | None = None,
        session_id: str | None = None,
        branch_id: str | None = None,
        speaker: str | None = None,
        room_id: str | None = None,
        seat_id: str = "seat_host",
        is_gm: bool = True,
        limit: int = 200,
    ) -> list[ChronicleLogEntry]:
        """Search MUD logs via FTS5 + channel/speaker/room filters respecting Fog-of-War."""
        matched_ids: set[str] | None = None
        if query and query.strip():
            tokens = FTS_TOKEN_RE.findall(query.strip())
            if not tokens:
                return []
            fts_expr = " AND ".join(f'"{tok}"' for tok in tokens)
            with self._transaction(immediate=False) as conn:
                fts_rows = conn.execute(
                    "SELECT log_id FROM chronicle_logs_fts WHERE chronicle_logs_fts MATCH ?",
                    (fts_expr,),
                ).fetchall()
                matched_ids = {str(r["log_id"]) for r in fts_rows}
            if not matched_ids:
                return []

        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT entry_json FROM chronicle_logs ORDER BY event_seq ASC, rowid ASC"
            ).fetchall()

        results: list[ChronicleLogEntry] = []
        for r in rows:
            entry = ChronicleLogEntry.model_validate_json(str(r["entry_json"]))
            if matched_ids is not None and entry.log_id not in matched_ids:
                continue
            if channel is not None and entry.channel != channel:
                continue
            if session_id is not None and entry.session_id != session_id:
                continue
            if branch_id is not None and entry.branch_id != branch_id:
                continue
            if speaker is not None and speaker.lower() not in entry.speaker_name.lower():
                continue
            if room_id is not None and entry.room_id != room_id:
                continue
            if not self._is_visible_to_seat(entry, seat_id=seat_id, is_gm=is_gm):
                continue
            results.append(entry)
            if len(results) >= limit:
                break
        return results

    def add_bookmark(self, bookmark_id: str, log_id: str, tag: str, seat_id: str) -> MomentBookmark:
        """Pin a notable session moment into `moment_bookmarks`."""
        validate_safe_id(bookmark_id, "bookmark_id")
        now_iso = utc_now_iso()
        bm = MomentBookmark(
            bookmark_id=bookmark_id,
            log_id=log_id,
            tag=tag,
            seat_id=seat_id,
            created_at_iso=now_iso,
        )
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO moment_bookmarks (
                    bookmark_id, log_id, tag, seat_id, created_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (bm.bookmark_id, bm.log_id, bm.tag, bm.seat_id, bm.created_at_iso),
            )
        return bm

    def remove_bookmark(self, *, log_id: str, seat_id: str) -> bool:
        """Delete pinned moment bookmark matching log_id + seat_id."""
        with self._transaction(immediate=True) as conn:
            cur = conn.execute(
                "DELETE FROM moment_bookmarks WHERE log_id = ? AND seat_id = ?",
                (log_id, seat_id),
            )
        return cur.rowcount > 0

    def list_bookmarks(self, *, seat_id: str | None = None) -> list[MomentBookmark]:
        """List pinned moment bookmarks ordered chronologically."""
        with self._transaction(immediate=False) as conn:
            if seat_id is not None:
                rows = conn.execute(
                    "SELECT bookmark_id, log_id, tag, seat_id, created_at_iso "
                    "FROM moment_bookmarks WHERE seat_id = ? ORDER BY rowid ASC",
                    (seat_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT bookmark_id, log_id, tag, seat_id, created_at_iso "
                    "FROM moment_bookmarks ORDER BY rowid ASC"
                ).fetchall()
        return [
            MomentBookmark(
                bookmark_id=str(r["bookmark_id"]),
                log_id=str(r["log_id"]),
                tag=str(r["tag"]),
                seat_id=str(r["seat_id"]),
                created_at_iso=str(r["created_at_iso"]),
            )
            for r in rows
        ]

    def export_chronicle(
        self,
        fmt: Literal["markdown", "html", "pdf", "jsonl"],
        *,
        style: Literal["narrative", "transcript"] | None = None,
        title: str = "Campaign Chronicle",
        seat_id: str = "seat_host",
        is_gm: bool = False,
        session_id: str | None = None,
        branch_id: str | None = None,
        handout_titles: Mapping[str, str] | None = None,
    ) -> bytes:
        """Export Fog-of-War-filtered Chronicle in Markdown, HTML, PDF, or JSONL."""
        eff_style = style or ("transcript" if fmt == "jsonl" else "narrative")
        entries = self.search_logs(
            session_id=session_id,
            branch_id=branch_id,
            seat_id=seat_id,
            is_gm=is_gm,
            limit=10_000,
        )
        if eff_style == "narrative":
            entries = [e for e in entries if e.channel != "ooc_system"]

        if fmt == "jsonl":
            payload = "\n".join(
                e.model_copy(update={"text": strip_hypertext_markup(e.text)}).model_dump_json()
                for e in entries
            )
            return (payload + ("\n" if payload else "")).encode("utf-8")

        footnotes: list[str] = []
        body_lines: list[str] = []
        for idx, entry in enumerate(entries, start=1):
            prefix = f"{entry.speaker_name}: " if entry.speaker_name else ""
            clean_text = strip_hypertext_markup(entry.text)
            handout_note = ""
            if entry.handout_id:
                h_title = (
                    handout_titles.get(entry.handout_id, entry.handout_id)
                    if handout_titles
                    else entry.handout_id
                )
                handout_note = f" [Handout: {h_title}]"
            if eff_style == "narrative":
                fn_mark = ""
                if entry.roll_detail:
                    footnotes.append(f"[{len(footnotes) + 1}] {entry.roll_detail}")
                    fn_mark = f" [{len(footnotes)}]"
                body_lines.append(f"{idx}. {prefix}{clean_text}{handout_note}{fn_mark}")
            else:
                roll_part = f" | Roll: {entry.roll_detail}" if entry.roll_detail else ""
                body_lines.append(
                    f"- [{entry.channel}] (seq={entry.event_seq}) {prefix}{clean_text}"
                    f"{handout_note}{roll_part}"
                )

        if fmt == "markdown":
            md_parts = [f"# {title}", "", *body_lines]
            if footnotes:
                md_parts.extend(["", "## Roll Notes", "", *footnotes])
            return ("\n".join(md_parts) + "\n").encode("utf-8")

        if fmt == "html":
            items_html = "\n".join(f"  <li>{html.escape(line)}</li>" for line in body_lines)
            notes_html = ""
            if footnotes:
                fn_items = "\n".join(f"  <li>{html.escape(fn)}</li>" for fn in footnotes)
                notes_html = f"\n<h2>Roll Notes</h2>\n<ol>\n{fn_items}\n</ol>"
            doc = (
                "<!DOCTYPE html>\n<html><head><meta charset='utf-8'>"
                f"<title>{html.escape(title)}</title></head><body>\n"
                f"<h1>{html.escape(title)}</h1>\n<ul>\n{items_html}\n</ul>"
                f"{notes_html}\n</body></html>\n"
            )
            return doc.encode("utf-8")

        sections: list[tuple[str, list[str]]] = [("Chronicle", body_lines or ["(No entries)"])]
        if footnotes:
            sections.append(("Roll Notes", footnotes))
        return render_text_as_pdf(title, sections)

    @staticmethod
    def strip_gm_logs(conn: sqlite3.Connection) -> None:
        """Delete GM-only logs cleanly when building a player-safe `.rpgcampaign` archive."""
        gm_rows = conn.execute("SELECT log_id FROM chronicle_logs WHERE gm_only = 1").fetchall()
        for r in gm_rows:
            conn.execute("DELETE FROM chronicle_logs_fts WHERE log_id = ?", (str(r["log_id"]),))
        conn.execute("DELETE FROM chronicle_logs WHERE gm_only = 1")
        _ = json.dumps

    def rewind_logs(
        self,
        campaign_id: str,
        *,
        after_event_seq: int | None = None,
        delete_last: int = 0,
    ) -> int:
        """Delete chronicle entries above `after_event_seq` or the newest `delete_last` rows."""
        deleted_ids: list[str] = []
        with self._transaction(immediate=True) as conn:
            if after_event_seq is not None:
                rows = conn.execute(
                    "SELECT log_id FROM chronicle_logs WHERE campaign_id = ? AND event_seq > ?",
                    (campaign_id, after_event_seq),
                ).fetchall()
                deleted_ids.extend(str(r["log_id"]) for r in rows)
            if not deleted_ids and delete_last > 0:
                rows = conn.execute(
                    """
                    SELECT log_id FROM chronicle_logs
                    WHERE campaign_id = ?
                    ORDER BY event_seq DESC, log_id DESC
                    LIMIT ?
                    """,
                    (campaign_id, delete_last),
                ).fetchall()
                deleted_ids.extend(str(r["log_id"]) for r in rows)
            for lid in deleted_ids:
                conn.execute("DELETE FROM chronicle_logs WHERE log_id = ?", (lid,))
                conn.execute("DELETE FROM chronicle_logs_fts WHERE log_id = ?", (lid,))
                conn.execute("DELETE FROM moment_bookmarks WHERE log_id = ?", (lid,))
        return len(deleted_ids)

    def max_log_counter(self, campaign_id: str) -> int:
        """Return the highest numeric counter parsed from `log_<N>_*` rows for a campaign."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT log_id FROM chronicle_logs WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchall()
        max_num = len(rows)
        pat = re.compile(r"^log_(\d+)_")
        for r in rows:
            m = pat.match(str(r["log_id"]))
            if m:
                max_num = max(max_num, int(m.group(1)))
        return max_num
