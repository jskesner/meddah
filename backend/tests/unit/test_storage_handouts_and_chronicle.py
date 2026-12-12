"""Unit tests for Phase 3A Handouts/Journals/Codex and FTS5 Chronicle Exporter."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.mud_parser import LanguageBlock, ListenerLanguageProfile
from app.storage import (
    ChronicleLogEntry,
    ChronicleStore,
    CodexEntry,
    HandoutBlock,
    HandoutJournalCodexStore,
)

pytestmark = pytest.mark.zero_ai


def test_handout_media_sanitization_seat_visibility_and_language_ciphers(tmp_path: Path) -> None:
    """Verify EXIF/SVG scrubbing, per-seat handouts, LanguageBlock ciphers, journals & codex."""
    camp_dir = tmp_path / "camp_lore"
    store = HandoutJournalCodexStore(camp_dir)

    # SVG XSS sanitization
    dirty_svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
        b'<script>alert("xss")</script><circle cx="10" cy="10" r="5"/></svg>'
    )
    svg_sha, svg_mime = store.import_handout_media(dirty_svg, "sigil.svg")
    assert svg_mime == "image/svg+xml"
    cleaned_svg = (camp_dir / "media" / "handouts" / svg_sha).read_bytes()
    assert b"<script" not in cleaned_svg
    assert b"onload" not in cleaned_svg

    # JPEG APP1 EXIF segment stripping
    fake_jpeg = b"\xff\xd8\xff\xe1\x00\x08EXIF\xff\xd9"
    jpg_sha, jpg_mime = store.import_handout_media(fake_jpeg, "clue.jpg")
    assert jpg_mime == "image/jpeg"
    stripped_jpg = (camp_dir / "media" / "handouts" / jpg_sha).read_bytes()
    assert b"EXIF" not in stripped_jpg

    # Language-gated document handout + visibility filtering
    draconic = LanguageBlock(
        language_id="old_tongue",
        label="Old Tongue",
        script_alphabet="runic",
    )
    langs = {"old_tongue": draconic}

    secret_letter = HandoutBlock(
        handout_id="h_cipher_note",
        title="Sealed Parchment",
        kind="document",
        markdown_body="Meet beside the flooded sluice gate at midnight.",
        language_id="old_tongue",
        media_sha256=svg_sha,
        media_mime=svg_mime,
        visibility_mode="gm_only",
        attached_room_id="sluice_hall",
        gm_notes="Villain waits with ambush.",
    )
    store.upsert_handout(secret_letter)

    # Hidden from players before reveal
    assert store.get_handout_for_seat("h_cipher_note", seat_id="seat_p1", is_gm=False) is None
    with pytest.raises(PermissionError):
        store.read_handout_media_bytes("h_cipher_note", seat_id="seat_p1", is_gm=False)

    # Reveal to selected seat_p1 -> visible ONLY to seat_p1, ciphered for non-speaker!
    updated_h, vis_evt = store.set_visibility(
        "h_cipher_note",
        "selected_seats",
        allowed_seat_ids=("seat_p1",),
        pop_up=True,
        actor_seat_id="seat_host",
    )
    assert updated_h.pinned_in_drawer is True
    assert vis_evt.pop_up is True
    assert len(store.list_visibility_events("h_cipher_note")) == 1

    assert store.get_handout_for_seat("h_cipher_note", seat_id="seat_p2", is_gm=False) is None
    p1_non_speaker = store.get_handout_for_seat(
        "h_cipher_note",
        seat_id="seat_p1",
        is_gm=False,
        languages=langs,
        reader_profile=ListenerLanguageProfile(
            seat_id="seat_p1", entity_id="pc_1", fluent_languages=()
        ),
    )
    assert p1_non_speaker is not None
    assert p1_non_speaker.gm_notes == ""
    assert "flooded sluice gate" not in p1_non_speaker.markdown_body

    p1_fluent = store.get_handout_for_seat(
        "h_cipher_note",
        seat_id="seat_p1",
        is_gm=False,
        languages=langs,
        reader_profile=ListenerLanguageProfile(
            seat_id="seat_p1", entity_id="pc_1", fluent_languages=("old_tongue",)
        ),
    )
    assert p1_fluent is not None
    assert "flooded sluice gate" in p1_fluent.markdown_body
    attached = store.get_attached_handouts(
        room_id="sluice_hall",
        seat_id="seat_p1",
        is_gm=False,
        languages=langs,
        reader_profile=ListenerLanguageProfile(
            seat_id="seat_p1", entity_id="pc_1", fluent_languages=("old_tongue",)
        ),
    )
    assert len(attached) == 1

    # 3-Tier Journals with @backlinks and strict seat isolation
    j1 = store.save_journal_entry(
        "j_priv_p1",
        tier="private_player",
        author_seat_id="seat_p1",
        title="P1 Secret Suspicions",
        markdown_body="Inspect @npc_archivist and @h_cipher_note tomorrow.",
    )
    assert j1.backlinks == ("@h_cipher_note", "@npc_archivist")
    store.save_journal_entry(
        "j_party_1",
        tier="shared_party",
        author_seat_id="seat_p1",
        title="Party Log",
        markdown_body="Visited @sluice_hall.",
    )
    store.save_journal_entry(
        "j_gm_1",
        tier="gm_only",
        author_seat_id="seat_host",
        title="GM Plot",
        markdown_body="True culprit is the Mayor.",
    )

    p2_journals = store.list_journal_entries(seat_id="seat_p2", is_gm=False)
    assert [e.entry_id for e in p2_journals] == ["j_party_1"]
    gm_journals = store.list_journal_entries(seat_id="seat_host", is_gm=True)
    assert {e.entry_id for e in gm_journals} == {"j_party_1", "j_gm_1"}

    # Fog-of-War Codex & Progressive Bestiary Trait Unlocks
    store.upsert_codex_entry(
        CodexEntry(
            entry_id="codex_sentinel",
            category="bestiary",
            title="Bronze Bone Construct",
            summary="Guarding the lower nave.",
            known_traits={"armor": "Plated Bronze"},
            hidden_traits={"vulnerability": "Arcane Barrier resonance"},
            discovered_all_party=True,
            gm_secrets="Controlled by the Mayor's signet.",
        )
    )
    player_codex = store.list_codex_for_seat(seat_id="seat_p1", is_gm=False, query="bronze")
    assert len(player_codex) == 1
    assert player_codex[0].hidden_traits["vulnerability"] == "???"
    assert player_codex[0].gm_secrets == ""

    store.unlock_bestiary_traits("codex_sentinel", ("vulnerability",), seat_id="seat_p1")
    after_scan = store.list_codex_for_seat(seat_id="seat_p1", is_gm=False, category="bestiary")
    assert after_scan[0].known_traits["vulnerability"] == "Arcane Barrier resonance"
    assert after_scan[0].hidden_traits == {}


def test_chronicle_fts5_search_bookmarks_and_fog_of_war_exports(tmp_path: Path) -> None:
    """Verify FTS5 search, bookmarks & Markdown/HTML/PDF/JSONL FoW Chronicle exports."""
    camp_dir = tmp_path / "camp_chron"
    cstore = ChronicleStore(camp_dir)
    cstore.append_log(
        ChronicleLogEntry(
            log_id="log_1",
            campaign_id="camp_c",
            session_id="s1",
            event_seq=1,
            channel="ic_narrative",
            speaker_name="Rowan",
            room_id="courtyard",
            text="Raises a brass lantern into the fog.",
            roll_detail="1d20[15]+3=18 (Success)",
            handout_id="h_cipher_note",
            created_at_iso="2026-12-11T01:00:00Z",
        )
    )
    cstore.append_log(
        ChronicleLogEntry(
            log_id="log_2",
            campaign_id="camp_c",
            session_id="s1",
            event_seq=2,
            channel="ooc_system",
            speaker_name="System",
            room_id="courtyard",
            text="Paused 5 minutes for snacks.",
            created_at_iso="2026-12-11T01:01:00Z",
        )
    )
    cstore.append_log(
        ChronicleLogEntry(
            log_id="log_3",
            campaign_id="camp_c",
            session_id="s1",
            event_seq=3,
            channel="comms_whispers",
            speaker_name="GM",
            room_id="courtyard",
            text="Hidden trapdoor triggers <script>alert(1)</script>.",
            gm_only=True,
            created_at_iso="2026-12-11T01:02:00Z",
        )
    )
    cstore.add_bookmark("bm_1", "log_1", "Lantern Moment", "seat_p1")
    assert len(cstore.list_bookmarks(seat_id="seat_p1")) == 1

    hits = cstore.search_logs(query="lantern", seat_id="seat_p1", is_gm=False)
    assert [h.log_id for h in hits] == ["log_1"]
    gm_hits = cstore.search_logs(query="trapdoor", seat_id="seat_host", is_gm=True)
    assert [h.log_id for h in gm_hits] == ["log_3"]

    narr_md = cstore.export_chronicle(
        "markdown",
        style="narrative",
        seat_id="seat_p1",
        is_gm=False,
        handout_titles={"h_cipher_note": "Sealed Parchment"},
    ).decode("utf-8")
    assert "Sealed Parchment" in narr_md
    assert "Hidden trapdoor" not in narr_md
    assert "snacks" not in narr_md
    assert "Roll Notes" in narr_md

    html_gm = cstore.export_chronicle(
        "html",
        style="transcript",
        seat_id="seat_host",
        is_gm=True,
    ).decode("utf-8")
    assert "&lt;script&gt;" in html_gm

    pdf_bytes = cstore.export_chronicle("pdf", seat_id="seat_p1", is_gm=False)
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes

    jsonl_txt = cstore.export_chronicle("jsonl", seat_id="seat_p1", is_gm=False).decode("utf-8")
    assert len(jsonl_txt.strip().splitlines()) == 2
