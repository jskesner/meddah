"""Phase 2.5 Conformance Gate: 30-min equivalent playable CLI slice across 3 showcase rulesets."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from app.cli import HeadlessLibraryStore, main

pytestmark = [pytest.mark.zero_ai, pytest.mark.conformance]

SHOWCASE_ACTION_SCRIPT_BY_RULESET: dict[str, tuple[str, ...]] = {
    "classic_d20_fantasy": (
        "briefing",
        "look",
        "actions",
        "talk comp_vane",
        "ask comp_vane about tactics",
        "search weathered_pack",
        "take healing_draught",
        "say Ready your steel beside the sinkhole.",
        "bow to comp_vane",
        "south",
        "examine notice_board",
        "east",
        "talk npc_archivist_shade",
        "ask npc_archivist_shade about seal",
        "search fallen_astrolabe",
        "search fallen_astrolabe",
        "rest",
        "search fallen_astrolabe",
        "west",
        "north",
        "down",
        "manual-roll on",
        "use melee_strike npc_crypt_warden",
        "manual-roll cancel",
        "manual-roll off",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use second_wind",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "use melee_strike npc_crypt_warden",
        "take crypt_vault_key",
        "east",
        "search",
        "take sun_ward_talisman",
        "use healing_draught",
        "west",
        "rest",
        "north",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use sun_ward_talisman",
        "use second_wind",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "use melee_strike npc_bone_sentinel",
        "take ashfall_sun_relic",
        "north",
        "use consecrated_pedestal",
        "quest",
        "sheet",
        "quit",
    ),
    "grimdark_d100_investigative": (
        "briefing",
        "look",
        "actions",
        "talk comp_blackwood",
        "whisper to comp_blackwood Check those lichen marks.",
        "search beached_skiff",
        "west",
        "search steam_whistle_valve",
        "north",
        "talk npc_operator_greaves",
        "ask npc_operator_greaves about cipher",
        "search marconi_transceiver",
        "east",
        "talk npc_old_jonah",
        "ask npc_old_jonah about cellar",
        "search tide_ledger",
        "take smelling_salts",
        "north",
        "search keepers_journal",
        "search locked_strongbox",
        "take tower_iron_key",
        "south",
        "down",
        "use smelling_salts",
        "search barnacle_monolith",
        "search barnacle_monolith",
        "up",
        "south",
        "rest",
        "east",
        "up",
        "search harmonic_log",
        "search harmonic_log",
        "up",
        "search fresnel_lens",
        "quest",
        "sheet",
        "quit",
    ),
    "narrative_2d6_clocks": (
        "briefing",
        "look",
        "actions",
        "ask comp_sparks about plan",
        "search signal_locker",
        "take conductor_pass_stub",
        "up",
        "search vent_grate",
        "north",
        "search searchlight_turret",
        "north",
        "search dynamo_junction",
        "search dynamo_junction",
        "use infiltrate_action",
        "use clear_stress_downtime",
        "clocks",
        "north",
        "search cipher_vault_door",
        "take guild_cipher_ledger",
        "timeskip gm 300 Escape past the river trestle",
        "quest",
        "sheet",
        "quit",
    ),
}

EXPECTED_VICTORY_MARKERS: dict[str, tuple[str, str]] = {
    "classic_d20_fantasy": ("=== VICTORY: Rekindled Vigil ===", "Z0 -> Z-1"),
    "grimdark_d100_investigative": (
        "=== VICTORY: Shattered Prism ===",
        "Z1 -> Z2",
    ),
    "narrative_2d6_clocks": ("=== VICTORY: Clean Extraction ===", "Z0 -> Z1"),
}


@pytest.mark.parametrize("ruleset_id", sorted(SHOWCASE_ACTION_SCRIPT_BY_RULESET))
def test_phase2_5_playable_cli_slice_across_showcase_rulesets(
    ruleset_id: str,
    tmp_path: Path,
) -> None:
    """Attach CLI completes full start-to-Victory showcase scenarios with 0 AI calls."""
    script_lines = SHOWCASE_ACTION_SCRIPT_BY_RULESET[ruleset_id]
    script_file = tmp_path / f"{ruleset_id}_script.txt"
    script_file.write_text("\n".join(script_lines) + "\n", encoding="utf-8")

    data_dir = tmp_path / f"data_{ruleset_id}"
    out = io.StringIO()
    err = io.StringIO()

    rc = main(
        [
            "--data-dir",
            str(data_dir),
            "attach",
            "--ruleset",
            ruleset_id,
            "--actor-name",
            "Lyra",
            "--script",
            str(script_file),
        ],
        stdout=out,
        stderr=err,
    )
    assert rc == 0, err.getvalue()
    transcript = out.getvalue()
    victory_banner, floor_marker = EXPECTED_VICTORY_MARKERS[ruleset_id]
    assert victory_banner in transcript
    assert floor_marker in transcript
    assert f"[ruleset={ruleset_id}]" in transcript
    assert "[DONE]" in transcript

    store = HeadlessLibraryStore(data_dir)
    camps = store.list_campaigns()
    assert len(camps) == 1
    st = store.start_session(camps[0].campaign_id)
    assert st.ruleset_id == ruleset_id
    assert store.active_engine is not None
    assert store.active_engine.adventure_outcome == "victory"
    assert store.active_engine.verify_replay_hash() is True


def test_showcase_classic_d20_fantasy_has_zero_lint_diagnostics(tmp_path: Path) -> None:
    """Regression check for LINT-ORPHAN d20_spell_save linkage in classic_d20_fantasy."""
    store = HeadlessLibraryStore(tmp_path)
    report = store.validate_ruleset("classic_d20_fantasy")
    assert report["valid"] is True
    assert report["lint_diagnostics"] == []
