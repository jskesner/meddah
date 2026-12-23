"""Zero-AI regression tests for PR 8K traversal, comms, markup stripping & persistence."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from app.cli.main import _print_turn
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import strip_hypertext_markup
from app.mud_parser.diegetic_languages import LanguageBlock
from app.ruleset_vm import (
    PackageManifest,
    PropertyBlock,
    ResourcePoolBlock,
    RulesetSchema,
    apply_sheet_override,
)
from app.world_gen import WorldOverlayEngine
from app.world_gen.contracts import TraversalRequirement, WorldEdge

pytestmark = pytest.mark.zero_ai


def _make_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8k_rs",
            package_type="ruleset",
            name="Test PR 8K Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=2
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(pool_id="hp", label="HP", default_current=10, max_formula="10"),
        },
    )


def _make_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8k",
        title="PR 8K Foundry",
        ruleset_id="test_p8k_rs",
        start_room_id="atrium",
        rooms=(
            RoomNodeSpec(
                room_id="atrium",
                name="Atrium Hall",
                description="Brass conduits hum overhead.",
                exits={"north": "sanctum"},
                props=(
                    RoomPropSpec(
                        prop_id="brass_dial",
                        name="Brass Dial",
                        short_description="A notched dial.",
                        examine_text="Etched markings ring the dial.",
                    ),
                ),
            ),
            RoomNodeSpec(
                room_id="sanctum",
                name="Inner Sanctum",
                description="Silent shelves line the steel walls.",
                exits={"south": "atrium"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_watchman",
                name="Watchman Sol",
                role="neutral",
                room_id="atrium",
                description="Wears a heavy brass badge.",
                greeting="Evening.",
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="relay_key",
                name="Relay Key",
                room_id="atrium",
                description="A small stamped brass key.",
            ),
        ),
    )


def _make_runtime(campaign_dir: Path) -> SessionRuntime:
    rs = _make_ruleset()
    adv = _make_adventure()
    meta = CampaignMetadata(
        campaign_id="camp_p8k",
        name="PR 8K Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path="",
        scene_seed="seed_p8k",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    return SessionRuntime(eng, campaign_dir=campaign_dir)


def _reload_runtime(campaign_dir: Path) -> SessionRuntime:
    return _make_runtime(campaign_dir)


def test_world_edge_traversal_blocks_go_room_id_and_room_name(tmp_path: Path) -> None:
    cdir = tmp_path / "camp_p8k_edge"
    rt = _make_runtime(cdir)
    # Attach a WorldEdge traversal requirement on atrium -> sanctum
    edges = dict(rt.world_template.edges)
    edges["edge_atrium_sanctum_gated"] = WorldEdge(
        edge_id="edge_atrium_sanctum_gated",
        from_node_id="atrium",
        to_node_id="sanctum",
        direction_label="north",
        traversal_requirement=TraversalRequirement(requires_all_tags=("pass_seal",)),
        provenance="gm_edit",
    )
    # Remove any ungated edge from atrium -> sanctum so the gated edge is matched first
    edges = {
        eid: e
        for eid, e in edges.items()
        if not (
            e.from_node_id == "atrium"
            and e.to_node_id == "sanctum"
            and eid != "edge_atrium_sanctum_gated"
        )
    }
    rt.world_template = rt.world_template.model_copy(update={"edges": edges})
    rt.world_overlay = WorldOverlayEngine(
        rt.world_template,
        rt.world_overlay.overlay,
        campaign_id=rt.engine.campaign.campaign_id,
    )

    for cmd in ("go north", "go sanctum", "go Inner Sanctum"):
        res = rt.execute_mud_command(cmd)
        assert res.error is not None
        assert res.current_room_id == "atrium"

    # Grant required tag and verify navigation succeeds
    next_state, tag_evt = apply_sheet_override(
        rt.engine.ruleset,
        rt.engine.state,
        entity_id=rt.engine.active_entity_id,
        add_tags=("pass_seal",),
        actor_seat_id="seat_host",
        reason="test_grant_seal",
    )
    rt.engine._append_events((tag_evt,), next_state)
    ok = rt.execute_mud_command("go Inner Sanctum")
    assert ok.error is None
    assert ok.current_room_id == "sanctum"


def test_custom_comms_channel_executes_known_commands_and_transmits_speech(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path / "camp_p8k_comms")
    rt.languages["high_cipher"] = LanguageBlock(
        language_id="high_cipher",
        label="High Cipher",
        phonetic_syllables=("sha", "kor", "vel"),
    )

    # Known commands must execute normally even with a custom channel selected
    look_res = rt.execute_mud_command("look", channel="tuned_comms", language="high_cipher")
    assert look_res.category == "observation"
    assert look_res.error is None

    act_res = rt.execute_mud_command("actions", channel="tuned_comms")
    assert act_res.category == "meta"

    # Plain speech still transmits over the custom channel
    speech_res = rt.execute_mud_command(
        "Signal check on deck",
        channel="tuned_comms",
        language="high_cipher",
    )
    assert speech_res.category == "communication"
    assert any("[tuned_comms]" in ln for ln in speech_res.output_lines)


def test_hypertext_markup_stripped_outside_desktop_logs(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path / "camp_p8k_markup")
    res = rt.execute_mud_command("look")

    # Desktop MUD logs preserve raw clickable [[kind:id|label]] markup
    logs = rt.chronicle_store.search_logs(limit=20)
    assert any("[[exit:north|north -> Inner Sanctum]]" in entry.text for entry in logs)

    # FTS5 search indexes plain readable text without requiring brackets
    hits = rt.chronicle_store.search_logs(query="Inner Sanctum", limit=20)
    assert len(hits) >= 1

    # TTS narration receives plain text (no raw [[...]] tokens)
    assert rt.last_tts_result is not None
    tts_joined = " ".join(seg.text for seg in rt.last_tts_result.segments)
    assert "[[" not in tts_joined
    assert "north -> Inner Sanctum" in tts_joined

    # Deed ledger summary is stripped
    deeds = rt.deed_ledger.query_deeds(campaign_id=rt.engine.campaign.campaign_id, limit=10)
    assert all("[[" not in d.summary for d in deeds)

    # Chronicle exports (markdown, html, jsonl) are stripped
    md_out = rt.chronicle_store.export_chronicle("markdown", is_gm=True).decode("utf-8")
    assert "[[" not in md_out
    assert "north -> Inner Sanctum" in md_out

    html_out = rt.chronicle_store.export_chronicle("html", is_gm=True).decode("utf-8")
    assert "[[" not in html_out

    jsonl_out = rt.chronicle_store.export_chronicle("jsonl", is_gm=True).decode("utf-8")
    for line in jsonl_out.strip().splitlines():
        obj = json.loads(line)
        assert "[[" not in obj["text"]

    # PDF export renders without raising
    pdf_bytes = rt.chronicle_store.export_chronicle("pdf", is_gm=True)
    assert pdf_bytes.startswith(b"%PDF")

    # Terminal CLI _print_turn strips markup for human mode
    buf = io.StringIO()
    _print_turn(buf, res, as_json=False)
    cli_text = buf.getvalue()
    assert "[[" not in cli_text
    assert "north -> Inner Sanctum" in cli_text

    assert (
        strip_hypertext_markup("Use [[capability:ward_shield|Ward Shield]] now")
        == "Use Ward Shield now"
    )


def test_persistence_roundtrip_counters_clocks_and_prompts(tmp_path: Path) -> None:
    cdir = tmp_path / "camp_p8k_persist"
    rt = _make_runtime(cdir)

    # Record two turns at event_seq=0 (look, actions)
    rt.execute_mud_command("look")
    rt.execute_mud_command("actions")

    # Author a custom faction clock in world_template
    rt.handle_studio_action(
        "world_upsert_faction_clock",
        {"clock_id": "clk_tide", "faction_id": "harbor_guild", "label": "Rising Tide"},
        seat_role="gm",
    )

    # Create a pending stunt prompt, blunder warning & hint stage
    rt.execute_mud_command("/stunt vault over the brass pipe")
    rt.pending_blunder_warning = {"warning_id": "bw_1", "command_raw": "attack npc_watchman"}
    rt.hint_stage = 2
    prompt_ids_before = set(rt.pending_roll_prompts.keys())
    assert len(prompt_ids_before) == 1
    stunt_counter_before = rt._stunt_counter
    logs_before = len(rt.chronicle_store.search_logs(limit=100))
    deeds_before = len(rt.deed_ledger.query_deeds(campaign_id="camp_p8k", limit=100))

    rt._save_runtime_state()

    # Reload a fresh SessionRuntime from the same campaign directory
    rt2 = _reload_runtime(cdir)
    assert "clk_tide" in rt2.world_template.faction_clocks
    assert rt2.world_template.faction_clocks["clk_tide"].label == "Rising Tide"
    assert set(rt2.pending_roll_prompts.keys()) == prompt_ids_before
    assert rt2.pending_blunder_warning == {
        "warning_id": "bw_1",
        "command_raw": "attack npc_watchman",
    }
    assert rt2.hint_stage == 2
    assert rt2._stunt_counter == stunt_counter_before

    # New non-advancing turns MUST append rather than overwrite prior rows
    rt2.execute_mud_command("look")
    logs_after = len(rt2.chronicle_store.search_logs(limit=100))
    deeds_after = len(rt2.deed_ledger.query_deeds(campaign_id="camp_p8k", limit=100))
    assert logs_after == logs_before + 1
    assert deeds_after == deeds_before + 1

    # New stunt prompt MUST NOT collide with existing persisted prompt ID
    rt2.execute_mud_command("/stunt cut the lamp rope")
    assert len(rt2.pending_roll_prompts) == 2
