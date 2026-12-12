"""Campaign Handout library, 3-tier Journals, and Fog-of-War Lore Codex."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from app.mud_parser import (
    LanguageBlock,
    ListenerLanguageProfile,
    determine_listener_fluency,
    generate_phonetic_cipher,
    mask_partial_comprehension,
)
from app.storage.event_store import open_campaign_sqlite, utc_now_iso, validate_safe_id
from app.storage.models import (
    CodexCategory,
    CodexEntry,
    HandoutBlock,
    HandoutVisibilityEvent,
    HandoutVisibilityMode,
    JournalEntry,
    JournalTier,
)

DEFAULT_HANDOUT_MAX_BYTES = 5 * 1024 * 1024
MAX_IMAGE_DIMENSION = 10_000
MAX_IMAGE_PIXELS = 40_000_000
BACKLINK_RE = re.compile(r"@[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
SVG_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
SVG_ON_HANDLER_RE = re.compile(r"\son[a-z]+\s*=\s*(['\"]).*?\1", re.IGNORECASE | re.DOTALL)
SVG_JS_URI_RE = re.compile(r"javascript\s*:", re.IGNORECASE)


def _strip_jpeg_exif(data: bytes) -> bytes:
    """Strip JPEG APP1 (EXIF/XMP) segments while preserving compressed scan bytes."""
    if not data.startswith(b"\xff\xd8"):
        return data
    out = bytearray(data[:2])
    pos = 2
    n = len(data)
    while pos + 1 < n:
        if data[pos] != 0xFF:
            out.extend(data[pos:])
            break
        marker = data[pos + 1]
        if marker in {0xD8, 0xD9} or (0xD0 <= marker <= 0xD7):
            out.extend(data[pos : pos + 2])
            pos += 2
            continue
        if marker == 0xDA:
            # Start of Scan runs to EOI
            out.extend(data[pos:])
            break
        if pos + 4 > n:
            out.extend(data[pos:])
            break
        seg_len = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if seg_len < 2 or pos + 2 + seg_len > n:
            out.extend(data[pos:])
            break
        if marker != 0xE1:
            out.extend(data[pos : pos + 2 + seg_len])
        pos += 2 + seg_len
    return bytes(out)


def _check_jpeg_dimensions(data: bytes) -> None:
    """Check SOF0/SOF2 dimensions in JPEG header against decompression bombs."""
    pos = 2
    n = len(data)
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker == 0xDA or marker == 0xD9:
            break
        if marker in {0xD8} or (0xD0 <= marker <= 0xD7):
            pos += 2
            continue
        seg_len = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if seg_len < 2 or pos + 2 + seg_len > n:
            break
        if marker in {0xC0, 0xC1, 0xC2} and seg_len >= 7:
            height, width = struct.unpack(">HH", data[pos + 5 : pos + 9])
            if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                raise ValueError(f"JPEG dimensions exceed safe ceiling ({width}x{height}).")
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError(f"JPEG pixel area exceeds decompression limit ({width}x{height}).")
            return
        pos += 2 + seg_len


def _sniff_and_sanitize_media(
    data: bytes,
    filename: str,
    *,
    max_bytes: int = DEFAULT_HANDOUT_MAX_BYTES,
) -> tuple[bytes, str]:
    """Validate file size, magic bytes, image bombs, EXIF, and unsafe SVG scripts."""
    if not data:
        raise ValueError("Handout media payload cannot be empty.")
    if len(data) > max_bytes:
        raise ValueError(f"Handout media exceeds maximum size ({len(data)} > {max_bytes} bytes).")

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) >= 24 and data[12:16] == b"IHDR":
            width, height = struct.unpack(">II", data[16:24])
            if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                raise ValueError(f"PNG dimensions exceed safe ceiling ({width}x{height}).")
            if width * height > MAX_IMAGE_PIXELS:
                raise ValueError(f"PNG pixel area exceeds decompression limit ({width}x{height}).")
        return data, "image/png"

    if data.startswith(b"\xff\xd8\xff"):
        _check_jpeg_dimensions(data)
        return _strip_jpeg_exif(data), "image/jpeg"

    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return data, "image/webp"

    if data.startswith(b"%PDF-"):
        return data, "application/pdf"

    if data.startswith(b"OggS"):
        return data, "audio/ogg"

    if data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0):
        return data, "audio/mpeg"

    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return data, "audio/wav"

    if data.startswith(b"fLaC"):
        return data, "audio/flac"

    low_name = filename.lower()
    head_txt = data[:1024].decode("utf-8", errors="ignore").lower()
    if "<svg" in head_txt or (low_name.endswith(".svg") and "<" in head_txt):
        raw_svg = data.decode("utf-8", errors="strict")
        cleaned_svg = SVG_SCRIPT_RE.sub("", raw_svg)
        cleaned_svg = SVG_ON_HANDLER_RE.sub("", cleaned_svg)
        cleaned_svg = SVG_JS_URI_RE.sub("blocked:", cleaned_svg)
        return cleaned_svg.encode("utf-8"), "image/svg+xml"

    raise ValueError(f"Unsupported or unrecognized handout media format for {filename!r}.")


class HandoutJournalCodexStore:
    """SQLite-backed store for Handouts, 3-Tier Journals & Discovery-Gated Lore Codex."""

    def __init__(self, campaign_dir: Path) -> None:
        self.campaign_dir = Path(campaign_dir).resolve()
        self.db_path = self.campaign_dir / "campaign.sqlite"
        self.handout_media_dir = self.campaign_dir / "media" / "handouts"
        self.handout_media_dir.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS handouts (
                    handout_id TEXT PRIMARY KEY,
                    handout_json TEXT NOT NULL,
                    updated_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS handout_visibility_events (
                    event_id TEXT PRIMARY KEY,
                    handout_id TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    recorded_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS journal_entries (
                    entry_id TEXT PRIMARY KEY,
                    tier TEXT NOT NULL,
                    author_seat_id TEXT NOT NULL,
                    entry_json TEXT NOT NULL,
                    updated_at_iso TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS codex_entries (
                    entry_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    entry_json TEXT NOT NULL,
                    updated_at_iso TEXT NOT NULL
                );
                """
            )

    def import_handout_media(
        self,
        data: bytes,
        filename: str,
        *,
        max_bytes: int = DEFAULT_HANDOUT_MAX_BYTES,
    ) -> tuple[str, str]:
        """Validate, scrub, and content-address store handout bytes; return `(sha256, mime)`."""
        sanitized, mime = _sniff_and_sanitize_media(data, filename, max_bytes=max_bytes)
        digest = hashlib.sha256(sanitized).hexdigest()
        dest = self.handout_media_dir / digest
        dest.write_bytes(sanitized)
        return digest, mime

    def read_handout_media_bytes(
        self,
        handout_id: str,
        *,
        seat_id: str,
        is_gm: bool = False,
    ) -> bytes:
        """Return raw handout media bytes ONLY if `seat_id` is authorized to view it."""
        visible = self.get_handout_for_seat(handout_id, seat_id=seat_id, is_gm=is_gm)
        if visible is None:
            raise PermissionError(f"Seat '{seat_id}' is not authorized to read '{handout_id}'.")
        if not visible.media_sha256:
            raise FileNotFoundError(f"Handout '{handout_id}' has no binary media attachment.")
        safe_hash = validate_safe_id(visible.media_sha256, "media_sha256")
        target = self.handout_media_dir / safe_hash
        if not target.is_file():
            raise FileNotFoundError(f"Handout media blob missing: {target}")
        return target.read_bytes()

    def upsert_handout(self, handout: HandoutBlock) -> HandoutBlock:
        """Insert or update a campaign HandoutBlock."""
        validate_safe_id(handout.handout_id, "handout_id")
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO handouts (handout_id, handout_json, updated_at_iso) "
                "VALUES (?, ?, ?)",
                (handout.handout_id, handout.model_dump_json(), now_iso),
            )
        return handout

    def set_visibility(
        self,
        handout_id: str,
        visibility_mode: HandoutVisibilityMode,
        *,
        allowed_seat_ids: Sequence[str] = (),
        pop_up: bool = False,
        pin_in_drawer: bool | None = None,
        actor_seat_id: str = "seat_host",
    ) -> tuple[HandoutBlock, HandoutVisibilityEvent]:
        """Update handout seat visibility and record an immutable audit event."""
        validate_safe_id(handout_id, "handout_id")
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT handout_json FROM handouts WHERE handout_id = ?",
                (handout_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown handout '{handout_id}'.")
            current = HandoutBlock.model_validate_json(str(row["handout_json"]))
            updated = current.model_copy(
                update={
                    "visibility_mode": visibility_mode,
                    "allowed_seat_ids": tuple(sorted(set(allowed_seat_ids))),
                    "pinned_in_drawer": (
                        pin_in_drawer
                        if pin_in_drawer is not None
                        else (current.pinned_in_drawer or visibility_mode != "gm_only")
                    ),
                }
            )
            conn.execute(
                "INSERT OR REPLACE INTO handouts (handout_id, handout_json, updated_at_iso) "
                "VALUES (?, ?, ?)",
                (handout_id, updated.model_dump_json(), now_iso),
            )
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM handout_visibility_events"
            ).fetchone()
            seq = (int(cnt_row["cnt"]) + 1) if cnt_row is not None else 1
            vis_evt = HandoutVisibilityEvent(
                event_id=f"hvis_{handout_id}_{seq:05d}",
                handout_id=handout_id,
                visibility_mode=visibility_mode,
                allowed_seat_ids=updated.allowed_seat_ids,
                pop_up=pop_up,
                actor_seat_id=actor_seat_id,
                recorded_at_iso=now_iso,
            )
            conn.execute(
                """
                INSERT INTO handout_visibility_events (
                    event_id, handout_id, event_json, recorded_at_iso
                ) VALUES (?, ?, ?, ?)
                """,
                (vis_evt.event_id, handout_id, vis_evt.model_dump_json(), now_iso),
            )
            return updated, vis_evt

    def list_visibility_events(self, handout_id: str | None = None) -> list[HandoutVisibilityEvent]:
        """List recorded handout visibility transitions."""
        with self._transaction(immediate=False) as conn:
            if handout_id is not None:
                rows = conn.execute(
                    "SELECT event_json FROM handout_visibility_events "
                    "WHERE handout_id = ? ORDER BY rowid ASC",
                    (handout_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT event_json FROM handout_visibility_events ORDER BY rowid ASC"
                ).fetchall()
            return [HandoutVisibilityEvent.model_validate_json(str(r["event_json"])) for r in rows]

    @staticmethod
    def _filter_handout_for_seat(
        handout: HandoutBlock,
        *,
        seat_id: str,
        is_gm: bool,
        languages: Mapping[str, LanguageBlock] | None,
        reader_profile: ListenerLanguageProfile | None,
    ) -> HandoutBlock | None:
        if not is_gm:
            if handout.visibility_mode == "gm_only":
                return None
            if (
                handout.visibility_mode == "selected_seats"
                and seat_id not in handout.allowed_seat_ids
            ):
                return None

        rendered_body = handout.markdown_body
        if (
            not is_gm
            and handout.language_id is not None
            and languages is not None
            and handout.language_id in languages
            and rendered_body
        ):
            lang_block = languages[handout.language_id]
            profile = reader_profile or ListenerLanguageProfile(seat_id=seat_id, entity_id=seat_id)
            fluency = determine_listener_fluency(profile, lang_block, all_languages=languages)
            if fluency == "partial":
                rendered_body = mask_partial_comprehension(rendered_body, lang_block)
            elif fluency == "none":
                rendered_body = generate_phonetic_cipher(rendered_body, lang_block)

        if is_gm:
            return handout
        return handout.model_copy(update={"markdown_body": rendered_body, "gm_notes": ""})

    def get_handout_for_seat(
        self,
        handout_id: str,
        *,
        seat_id: str,
        is_gm: bool = False,
        languages: Mapping[str, LanguageBlock] | None = None,
        reader_profile: ListenerLanguageProfile | None = None,
    ) -> HandoutBlock | None:
        """Fetch one handout filtered by seat visibility, GM-note stripping & cipher fluency."""
        with self._transaction(immediate=False) as conn:
            row = conn.execute(
                "SELECT handout_json FROM handouts WHERE handout_id = ?",
                (handout_id,),
            ).fetchone()
            if row is None:
                return None
            raw = HandoutBlock.model_validate_json(str(row["handout_json"]))
        return self._filter_handout_for_seat(
            raw,
            seat_id=seat_id,
            is_gm=is_gm,
            languages=languages,
            reader_profile=reader_profile,
        )

    def list_handouts_for_seat(
        self,
        *,
        seat_id: str,
        is_gm: bool = False,
        languages: Mapping[str, LanguageBlock] | None = None,
        reader_profile: ListenerLanguageProfile | None = None,
    ) -> list[HandoutBlock]:
        """List all handouts visible to `seat_id` with language ciphers & GM redactions."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute("SELECT handout_json FROM handouts ORDER BY rowid ASC").fetchall()
        out: list[HandoutBlock] = []
        for r in rows:
            raw = HandoutBlock.model_validate_json(str(r["handout_json"]))
            filtered = self._filter_handout_for_seat(
                raw,
                seat_id=seat_id,
                is_gm=is_gm,
                languages=languages,
                reader_profile=reader_profile,
            )
            if filtered is not None:
                out.append(filtered)
        return out

    def get_attached_handouts(
        self,
        *,
        room_id: str | None = None,
        entity_id: str | None = None,
        quest_id: str | None = None,
        seat_id: str,
        is_gm: bool = False,
        languages: Mapping[str, LanguageBlock] | None = None,
        reader_profile: ListenerLanguageProfile | None = None,
    ) -> list[HandoutBlock]:
        """Return handouts attached to a room, entity, or quest filtered for `seat_id`."""
        all_visible = self.list_handouts_for_seat(
            seat_id=seat_id,
            is_gm=is_gm,
            languages=languages,
            reader_profile=reader_profile,
        )
        matched: list[HandoutBlock] = []
        for h in all_visible:
            if (
                (room_id is not None and h.attached_room_id == room_id)
                or (entity_id is not None and h.attached_entity_id == entity_id)
                or (quest_id is not None and h.attached_quest_id == quest_id)
            ):
                matched.append(h)
        return matched

    def save_journal_entry(
        self,
        entry_id: str,
        *,
        tier: JournalTier,
        author_seat_id: str,
        title: str,
        markdown_body: str,
    ) -> JournalEntry:
        """Create or update a 3-tier journal entry extracting `@backlinks` deterministically."""
        validate_safe_id(entry_id, "entry_id")
        now_iso = utc_now_iso()
        links = tuple(sorted(set(BACKLINK_RE.findall(markdown_body))))
        entry = JournalEntry(
            entry_id=entry_id,
            tier=tier,
            author_seat_id=author_seat_id,
            title=title,
            markdown_body=markdown_body,
            backlinks=links,
            updated_at_iso=now_iso,
        )
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO journal_entries (
                    entry_id, tier, author_seat_id, entry_json, updated_at_iso
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (entry_id, tier, author_seat_id, entry.model_dump_json(), now_iso),
            )
        return entry

    def list_journal_entries(
        self,
        *,
        seat_id: str,
        is_gm: bool = False,
        tier: JournalTier | None = None,
    ) -> list[JournalEntry]:
        """Return journal entries permitted for `seat_id` across Private/Shared/GM tiers."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT entry_json FROM journal_entries ORDER BY updated_at_iso ASC, rowid ASC"
            ).fetchall()
        results: list[JournalEntry] = []
        for r in rows:
            entry = JournalEntry.model_validate_json(str(r["entry_json"]))
            if tier is not None and entry.tier != tier:
                continue
            if entry.tier == "private_player" and entry.author_seat_id != seat_id:
                continue
            if entry.tier == "gm_only" and not is_gm:
                continue
            results.append(entry)
        return results

    def upsert_codex_entry(self, entry: CodexEntry) -> CodexEntry:
        """Create or update a Lore Codex or Bestiary knowledge entry."""
        validate_safe_id(entry.entry_id, "entry_id")
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO codex_entries (
                    entry_id, category, entry_json, updated_at_iso
                ) VALUES (?, ?, ?, ?)
                """,
                (entry.entry_id, entry.category, entry.model_dump_json(), now_iso),
            )
        return entry

    def unlock_bestiary_traits(
        self,
        entry_id: str,
        traits_to_unlock: Sequence[str],
        *,
        seat_id: str | None = None,
        all_party: bool = True,
    ) -> CodexEntry:
        """Promote hidden Bestiary/Codex traits into discovered `known_traits`."""
        now_iso = utc_now_iso()
        with self._transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT entry_json FROM codex_entries WHERE entry_id = ?",
                (entry_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown codex entry '{entry_id}'.")
            entry = CodexEntry.model_validate_json(str(row["entry_json"]))
            known = dict(entry.known_traits)
            hidden = dict(entry.hidden_traits)
            for trait_key in traits_to_unlock:
                if trait_key in hidden:
                    known[trait_key] = hidden.pop(trait_key)
            seats = set(entry.discovered_by_seats)
            if seat_id is not None:
                seats.add(seat_id)
            updated = entry.model_copy(
                update={
                    "known_traits": known,
                    "hidden_traits": hidden,
                    "discovered_by_seats": tuple(sorted(seats)),
                    "discovered_all_party": entry.discovered_all_party or all_party,
                }
            )
            conn.execute(
                "INSERT OR REPLACE INTO codex_entries "
                "(entry_id, category, entry_json, updated_at_iso) VALUES (?, ?, ?, ?)",
                (entry_id, updated.category, updated.model_dump_json(), now_iso),
            )
            return updated

    def list_codex_for_seat(
        self,
        *,
        seat_id: str,
        is_gm: bool = False,
        category: CodexCategory | None = None,
        query: str | None = None,
    ) -> list[CodexEntry]:
        """List discovered Codex/Bestiary entries with undiscovered traits masked as `???`."""
        with self._transaction(immediate=False) as conn:
            rows = conn.execute(
                "SELECT entry_json FROM codex_entries ORDER BY rowid ASC"
            ).fetchall()
        q = query.strip().lower() if query else ""
        results: list[CodexEntry] = []
        for r in rows:
            entry = CodexEntry.model_validate_json(str(r["entry_json"]))
            if category is not None and entry.category != category:
                continue
            if (
                not is_gm
                and not entry.discovered_all_party
                and seat_id not in entry.discovered_by_seats
            ):
                continue
            filtered = (
                entry
                if is_gm
                else entry.model_copy(
                    update={
                        "hidden_traits": dict.fromkeys(entry.hidden_traits, "???"),
                        "gm_secrets": "",
                    }
                )
            )
            if q:
                haystack = " ".join(
                    [
                        filtered.title,
                        filtered.summary,
                        " ".join(f"{k} {v}" for k, v in filtered.known_traits.items()),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            results.append(filtered)
        return results

    def export_player_safe_strip_tables(self, target_conn: sqlite3.Connection) -> None:
        """Scrub GM-only handouts, journals & codex secrets from an exported DB copy."""
        rows_h = target_conn.execute("SELECT handout_id, handout_json FROM handouts").fetchall()
        for r in rows_h:
            hb = HandoutBlock.model_validate_json(str(r["handout_json"]))
            if hb.visibility_mode == "gm_only":
                target_conn.execute("DELETE FROM handouts WHERE handout_id = ?", (hb.handout_id,))
                target_conn.execute(
                    "DELETE FROM handout_visibility_events WHERE handout_id = ?",
                    (hb.handout_id,),
                )
            else:
                scrubbed = hb.model_copy(update={"gm_notes": ""})
                target_conn.execute(
                    "UPDATE handouts SET handout_json = ? WHERE handout_id = ?",
                    (scrubbed.model_dump_json(), hb.handout_id),
                )

        target_conn.execute("DELETE FROM journal_entries WHERE tier = 'gm_only'")
        target_conn.execute("DELETE FROM journal_entries WHERE tier = 'private_player'")

        rows_c = target_conn.execute("SELECT entry_id, entry_json FROM codex_entries").fetchall()
        for r in rows_c:
            ce = CodexEntry.model_validate_json(str(r["entry_json"]))
            if not ce.discovered_all_party and not ce.discovered_by_seats:
                target_conn.execute("DELETE FROM codex_entries WHERE entry_id = ?", (ce.entry_id,))
            else:
                scrubbed_c = ce.model_copy(
                    update={
                        "hidden_traits": dict.fromkeys(ce.hidden_traits, "???"),
                        "gm_secrets": "",
                    }
                )
                target_conn.execute(
                    "UPDATE codex_entries SET entry_json = ? WHERE entry_id = ?",
                    (scrubbed_c.model_dump_json(), ce.entry_id),
                )
        _ = cast(object, target_conn)
        _ = json.dumps
