"""Zero-AI verification tests for PR 9C 3-act showcase adventures & alternate routes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import AdventureModuleSpec
from app.ruleset_vm import compute_entity_view
from app.vtt import SpatialSceneMap

pytestmark = pytest.mark.zero_ai

SHOWCASE_IDS = (
    "classic_d20_fantasy",
    "grimdark_d100_investigative",
    "narrative_2d6_clocks",
)


@pytest.mark.parametrize("ruleset_id", SHOWCASE_IDS)
def test_showcase_3act_adventures_lint_clean_and_meet_structural_invariants(
    ruleset_id: str,
    tmp_path: Path,
) -> None:
    store = HeadlessLibraryStore(tmp_path)
    assert store.sample_rulesets_dir is not None
    adv_path = store.sample_rulesets_dir / "showcase" / ruleset_id / "adventure.json"
    raw = json.loads(adv_path.read_text(encoding="utf-8"))
    adv = AdventureModuleSpec.model_validate(raw)

    report = store.adventure_studio_service.lint_adventure(raw)
    assert report["valid"] is True, report["diagnostics"]
    assert report["diagnostics"] == [], report["diagnostics"]

    # 12-13 rooms, all reachable, >=2 canonical 2.5D VTT maps
    assert 12 <= len(adv.rooms) <= 13
    vtt_rooms = [r for r in adv.rooms if r.vtt_map is not None]
    assert len(vtt_rooms) >= 2
    for rm in vtt_rooms:
        assert rm.vtt_map is not None
        SpatialSceneMap.model_validate(rm.vtt_map)

    # Rich default PC identity & ruleset archetype
    assert adv.pc_name
    assert adv.pc_name.strip()
    assert adv.pc_archetype_id
    assert adv.pc_archetype_id.strip()
    assert adv.pc_background
    assert adv.pc_motivation
    assert adv.pc_biography

    # Multi-revelation 3-Clue Matrix, branching quest graphs, fronts, episodes & 3 endings
    assert adv.clue_matrix is not None
    revs = adv.clue_matrix.get("revelations")
    assert isinstance(revs, dict)
    assert len(revs) >= 2
    for rev in revs.values():
        assert len(rev["clue_sources"]) >= 3
    assert len(adv.quest_graphs) >= 1
    assert len(adv.fronts) >= 1
    assert len(adv.episodes) >= 1
    assert len(adv.endings) == 3
    assert len(adv.languages) >= 2
    assert len(adv.comms_channels) >= 1
    assert len(adv.handouts) >= 3
    assert len(adv.codex_entries) >= 4


def test_ashfall_fighter_kit_and_brother_cael_alternate_bypass_route(tmp_path: Path) -> None:
    store = HeadlessLibraryStore(tmp_path)
    store.create_campaign("ash_alt", "Ashfall Alt", "classic_d20_fantasy")
    store.start_session("ash_alt")
    rt = store.ensure_active_runtime()
    eng = rt.engine

    # Authentic Rowan Vance SRD Fighter kit: AC 18, no lockpicks, no artificial ward_shield lock
    assert eng.state.entities["pc_lead"].name == "Rowan Vance"
    assert "brass_lockpicks" not in eng.state.entity_inventories["pc_lead"].items
    assert not eng.adventure.action_unlock_requirements
    view = compute_entity_view(eng.ruleset, eng.state.entities["pc_lead"])
    assert view.properties["armor_class"] == 18
    assert "abbey_bells" in rt.channel_registry.presets
    assert "liturgical_solari" in rt.languages

    # Non-combat Brother Cael trial unlocks flooded undercroft bypass past the Crypt Warden
    eng.execute_command("west")
    eng.execute_command("south")
    assert eng.execute_command("search chancel_lectern").error is None
    assert eng.execute_command("take abbey_ledger").error is None
    eng.execute_command("east")
    assert eng.entity_rooms[eng.active_entity_id] == "bell_tower_cloister"
    assert eng.execute_command("down").error == "Exit is locked."

    while "font_consecrated" not in eng.story_flags:
        eng.execute_command("search penitents_font")
    while "cael_trial_passed" not in eng.story_flags:
        eng.execute_command("search iron_censer")

    gift = eng.execute_command("ask npc_brother_cael about postern")
    assert gift.error is None
    assert "cael_blessing" in eng.story_flags
    assert "cloister_postern_key" in eng.state.entity_inventories["pc_lead"].items

    down = eng.execute_command("down")
    assert down.current_room_id == "flooded_undercroft"
    while "sluice_opened" not in eng.story_flags:
        eng.execute_command("search sluice_wheel")
    eng.execute_command("north")
    assert eng.entity_rooms[eng.active_entity_id] == "drainage_cistern"
    while "cistern_slipped" not in eng.story_flags:
        eng.execute_command("search grate_barricade")
    eng.execute_command("west")
    assert eng.entity_rooms[eng.active_entity_id] == "ossuary_nave"
    assert "npc_crypt_warden" not in eng.defeated_npcs


def test_devils_reef_radio_cipher_safety_and_harmonic_ending(tmp_path: Path) -> None:
    store = HeadlessLibraryStore(tmp_path)
    store.create_campaign("reef_alt", "Reef Alt", "grimdark_d100_investigative")
    store.start_session("reef_alt")
    rt = store.ensure_active_runtime()
    eng = rt.engine

    assert eng.state.entities["pc_lead"].name == "Clara Marlowe"
    assert "pelagic_cipher" in rt.languages
    assert rt.channel_registry.resolve("#maritime-distress") is not None
    assert "body_horror" in eng.state.entities["npc_reef_stalker"].tags

    # Gather 3 authentic clues + silver tuning fork & reach gallery for Harmonic Banishment
    while "found_skiff_log" not in eng.story_flags:
        eng.execute_command("search beached_skiff")
    eng.execute_command("west")
    eng.execute_command("north")
    assert eng.entity_rooms[eng.active_entity_id] == "radio_shack"
    eng.execute_command("ask npc_operator_greaves about cipher")
    assert "greaves_cipher_lead" in eng.story_flags
    while "decoded_distress_band" not in eng.story_flags:
        eng.execute_command("search marconi_transceiver")

    eng.execute_command("east")
    eng.execute_command("north")
    while "read_keepers_journal" not in eng.story_flags:
        eng.execute_command("search keepers_journal")
    eng.execute_command("search locked_strongbox")
    eng.execute_command("take tower_iron_key")
    eng.execute_command("east")
    while "found_tuning_fork" not in eng.story_flags:
        eng.execute_command("search brine_crate")
    eng.execute_command("take silver_tuning_fork")

    # Ascend via earned clues_uncovered >= 3 & trigger Harmonic Banishment ending
    eng.execute_command("west")
    eng.execute_command("south")
    eng.execute_command("south")
    eng.execute_command("east")
    eng.execute_command("up")
    eng.execute_command("up")
    assert eng.entity_rooms[eng.active_entity_id] == "lantern_gallery"
    eng.execute_command("use acoustic_resonator")
    assert eng.adventure_outcome == "victory"
    ending = eng._select_matching_ending("victory")
    assert ending is not None
    assert ending["ending_id"] == "harmonic_banishment"


def test_clockwork_heist_roof_gate_disguises_comms_and_dual_fronts(tmp_path: Path) -> None:
    store = HeadlessLibraryStore(tmp_path)
    store.create_campaign("heist_alt", "Heist Alt", "narrative_2d6_clocks")
    store.start_session("heist_alt")
    rt = store.ensure_active_runtime()
    eng = rt.engine

    assert eng.state.entities["pc_lead"].name == "Corvus Vale"
    assert eng.adventure.flow_mode == "popcorn_spotlight"
    assert "rail_cant" in rt.languages
    assert rt.channel_registry.resolve("#party-tac") is not None
    assert rt.channel_registry.resolve("#rail-dispatch") is not None
    assert "dining_steward" in eng.state.entities["pc_lead"].disguise_presets
    assert "rail_inspector" in eng.state.entities["pc_lead"].disguise_presets
    assert len(rt.campaign_plan.front_threats) == 2

    # Roof route has a co-equal searchlight gate on baggage_roof
    eng.execute_command("up")
    eng.execute_command("north")
    assert eng.entity_rooms[eng.active_entity_id] == "baggage_roof"
    blocked = eng.execute_command("north")
    assert blocked.error == "Exit is locked."
    while "searchlight_blinded" not in eng.story_flags:
        eng.execute_command("search searchlight_turret")
    assert eng.execute_command("north").current_room_id == "dining_car_roof"
