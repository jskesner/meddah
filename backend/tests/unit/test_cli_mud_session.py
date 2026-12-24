"""Unit tests for the Phase 2.5 Deterministic Terminal MUD Session Engine."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.cli import (
    CampaignMetadata,
    MudSessionEngine,
)
from app.ingestion import SystemWizardConfig, run_deterministic_system_wizard

pytestmark = pytest.mark.zero_ai


def _make_covert_and_forms_engine() -> MudSessionEngine:
    ruleset, _ = run_deterministic_system_wizard(
        SystemWizardConfig(
            package_id="ashfall_test_rules",
            name="Ashfall Test Rules",
            paradigm="tiered_2d6",
            enable_forms=True,
            covert_pillars=("stealth", "theft", "disguise"),
        )
    )
    meta = CampaignMetadata(
        campaign_id="camp_test",
        name="Test Campaign",
        ruleset_id=ruleset.manifest.package_id,
        ruleset_hash=ruleset.content_hash(),
        scene_seed="test_seed_1",
    )
    return MudSessionEngine(meta, ruleset)


def test_mud_navigation_multi_floor_sheet_override_and_manual_roll() -> None:
    """MUD handles Z0<->Z-1 navigation, direct SHEET_OVERRIDE, and manual-roll toggle."""
    engine = _make_covert_and_forms_engine()

    # Initial Sandbox Origin Z0 -> Down to Sandbox Lower Chamber Z-1 -> Up -> Down
    look_res = engine.execute_command("look")
    assert any("Sandbox Origin [Z0]" in ln for ln in look_res.output_lines)

    down_res = engine.execute_command("d")
    assert down_res.current_room_id == "sandbox_lower"
    assert any("Z0 -> Z-1" in ln for ln in down_res.output_lines)

    up_res = engine.execute_command("up")
    assert up_res.current_room_id == "sandbox_origin"
    engine.execute_command("d")

    # Direct SHEET_OVERRIDE property, pool, condition & tag edits
    prop_res = engine.execute_command("sheet set prop might 6 Heroic surge")
    assert prop_res.error is None
    assert engine.state.entities["pc_lead"].base_properties["might"] == 6

    pool_res = engine.execute_command("sheet set pool vitality 14 Table adjust")
    assert pool_res.error is None
    assert engine.state.entities["pc_lead"].pools["vitality"] == 14

    cond_res = engine.execute_command("sheet cond add off_balance 2")
    assert "off_balance" in engine.state.entities["pc_lead"].conditions
    assert cond_res.error is None

    engine.execute_command("sheet cond remove off_balance")
    assert "off_balance" not in engine.state.entities["pc_lead"].conditions

    engine.execute_command("sheet tag add blessed_banner")
    assert "blessed_banner" in engine.state.entities["pc_lead"].tags

    # Manual-roll mode pauses strike with formula prompt, then resolve/off completes it
    on_res = engine.execute_command("manual-roll on")
    assert engine.manual_roll_mode is True
    assert on_res.error is None

    paused = engine.execute_command("use strike npc_sparring_dummy")
    assert paused.pending_manual_roll is not None
    assert paused.pending_manual_roll["action_id"] == "strike"

    resolved = engine.execute_command("manual-roll resolve")
    assert resolved.pending_manual_roll is None
    assert any("Roll:" in ln for ln in resolved.output_lines)

    engine.execute_command("manual-roll off")
    assert engine.manual_roll_mode is False
    assert engine.verify_replay_hash() is True


def test_mud_forms_covert_disguise_slots_and_time_skip_voting() -> None:
    """MUD executes form shift/revert, stealth, theft, disguise presets & time-skip voting."""
    engine = _make_covert_and_forms_engine()

    # Alternate Forms
    flist = engine.execute_command("form list")
    assert any("feral_aspect" in ln for ln in flist.output_lines)
    fshift = engine.execute_command("form shift feral_aspect")
    assert fshift.error is None
    assert engine.state.entities["pc_lead"].active_form is not None
    assert engine.state.entities["pc_lead"].active_form.form_id == "feral_aspect"
    frevert = engine.execute_command("form revert")
    assert frevert.error is None
    assert engine.state.entities["pc_lead"].active_form is None

    # Move down to Sparring Construct (Z-1) for Stealth & Theft
    engine.execute_command("d")
    hide_res = engine.execute_command("hide npc_sparring_dummy")
    assert hide_res.error is None
    assert engine.state.awareness_map["npc_sparring_dummy"]["pc_lead"] == "unaware"

    steal_res = engine.execute_command("steal sandbox_token from npc_sparring_dummy")
    assert steal_res.error is None
    inv_res = engine.execute_command("inv")
    assert any("sandbox_token" in ln for ln in inv_res.output_lines)
    assert any("stolen" in ln for ln in inv_res.output_lines)

    # Disguise preset save + timed don via synchronized TimeSkipProposal + vote
    save_res = engine.execute_command(
        "disguise save dock_clerk alias_clerk Archivist Clerk --duration 60"
    )
    assert save_res.error is None
    don_res = engine.execute_command("disguise don dock_clerk")
    assert don_res.pending_time_skip is not None
    assert engine.state.elapsed_world_seconds == 0

    sched_res = engine.execute_command("timeskip schedule sharpen blades")
    assert sched_res.error is None

    vote_res = engine.execute_command("timeskip vote approve")
    assert vote_res.error is None
    assert engine.state.elapsed_world_seconds == 60
    assert engine.state.entities["pc_lead"].active_disguise is not None
    assert engine.state.entities["pc_lead"].active_disguise.presented_name == "Archivist Clerk"

    # GM direct time skip + wait + rewind checkpoint parity
    cp = engine.create_checkpoint("before_gm_skip")
    gm_skip = engine.execute_command("timeskip gm 120 Torch burn")
    assert gm_skip.error is None
    assert engine.state.elapsed_world_seconds == 180

    rewound = engine.rewind_to_event(cp.event_seq)
    assert rewound.state_hash == cp.state_hash
    assert engine.state.elapsed_world_seconds == 60
    assert engine.verify_replay_hash() is True


def test_mud_dormant_covert_ops_emotes_dice_and_snapshot_roundtrip() -> None:
    """Covert commands degrade gracefully when dormant; emotes & snapshots replay cleanly."""
    ruleset, _ = run_deterministic_system_wizard(
        SystemWizardConfig(
            package_id="dormant_covert",
            name="Dormant Covert",
            paradigm="tiered_2d6",
            covert_pillars=(),
        )
    )
    meta = CampaignMetadata(
        campaign_id="dormant_camp",
        name="Dormant",
        ruleset_id=ruleset.manifest.package_id,
        ruleset_hash=ruleset.content_hash(),
        scene_seed="dormant_seed",
    )
    engine = MudSessionEngine(meta, ruleset)

    hide_res = engine.execute_command("hide")
    assert hide_res.error is None
    assert any("dormant" in ln.lower() for ln in hide_res.output_lines)

    roll_res = engine.execute_command("roll 2d6")
    assert any("Rolled:" in ln for ln in roll_res.output_lines)

    shout_res = engine.execute_command("shout Ready at the gate!")
    assert any("shouts" in ln for ln in shout_res.output_lines)

    pose_res = engine.execute_command('act (calmly) adjusts lantern, "Into the dark."')
    assert any("Traveler" in ln for ln in pose_res.output_lines)

    snap = engine.to_snapshot_dict()
    restored = MudSessionEngine.from_snapshot_dict(snap, ruleset)
    assert restored.verify_replay_hash() is True
    assert (
        restored.execute_command("status").state_hash == engine.execute_command("status").state_hash
    )


def test_mud_showcase_adventures_dialogue_props_gates_combat_rest_and_rewind(
    tmp_path: Path,
) -> None:
    """Showcase adventures drive distinct rooms, dialogue gifts, gates, combat, rest & rewind."""
    from app.cli import HeadlessLibraryStore
    from app.ingestion import import_ruleset_file

    repo_root = Path(__file__).resolve().parents[3]
    samples = repo_root / "sample_rulesets" / "showcase"

    # Verify classic_d20_fantasy validates cleanly with zero orphan lint diagnostics
    store = HeadlessLibraryStore(tmp_path)
    d20_val = store.validate_ruleset("classic_d20_fantasy")
    assert d20_val["valid"] is True
    assert d20_val["lint_diagnostics"] == []
    d20_path = samples / "classic_d20_fantasy" / "ruleset.json"
    d20_rs, _ = import_ruleset_file(d20_path)

    meta_d20 = CampaignMetadata(
        campaign_id="camp_d20_story",
        name="Ashfall Delve",
        ruleset_id=d20_rs.manifest.package_id,
        ruleset_hash=d20_rs.content_hash(),
        ruleset_path=str(d20_path),
        scene_seed="story_d20",
    )
    eng_d20 = MudSessionEngine(meta_d20, d20_rs, ruleset_path=d20_path)
    assert eng_d20.adventure.title == "The Sunken Crypt of Ashfall"
    assert eng_d20.state.entities["pc_lead"].name == "Rowan Vance"

    # Authentic SRD Fighter kit: no artificial lock on ward_shield, AC 18 from chain mail + shield
    from app.ruleset_vm import compute_entity_view

    rowan_view = compute_entity_view(d20_rs, eng_d20.state.entities["pc_lead"])
    assert rowan_view.properties["armor_class"] == 18
    acts_start = eng_d20.execute_command("actions")
    assert all("ward_shield (" not in ln or "[LOCKED:" not in ln for ln in acts_start.output_lines)

    # Briefing, quest, hint, dialogue, prop reveal, take/drop/use consumable
    brief = eng_d20.execute_command("briefing")
    assert any("Sunken Crypt of Ashfall" in ln for ln in brief.output_lines)
    quest_res = eng_d20.execute_command("quest")
    assert any("[ACTIVE]" in ln for ln in quest_res.output_lines)
    assert any("Hint:" in ln for ln in eng_d20.execute_command("hint").output_lines)

    talk_vane = eng_d20.execute_command("ask comp_vane about tactics")
    assert talk_vane.error is None
    assert "briefed_by_vane" in eng_d20.story_flags

    srch_pack = eng_d20.execute_command("search weathered_pack")
    assert any("healing_draught" in ln for ln in srch_pack.output_lines)
    assert eng_d20.execute_command("take healing_draught").error is None
    drop_res = eng_d20.execute_command("drop healing_draught")
    assert "Dropped" in "\n".join(drop_res.output_lines)
    assert eng_d20.execute_command("take healing_draught").error is None

    # Watchtower: astrolabe requires Archivist Shade seal dialogue first, then uses real wis_save
    eng_d20.execute_command("south")
    eng_d20.execute_command("east")
    early_astro = eng_d20.execute_command("search fallen_astrolabe")
    assert any("Archivist Shade" in ln for ln in early_astro.output_lines)
    assert "astrolabe_lore" not in eng_d20.story_flags

    seal_talk = eng_d20.execute_command("ask npc_archivist_shade about seal")
    assert "learned_ward_litany" in eng_d20.story_flags
    assert "Wisdom saving throw" in "\n".join(seal_talk.output_lines)
    while "astrolabe_lore" not in eng_d20.story_flags:
        if eng_d20.state.entities["pc_lead"].pools["hp"] <= 4:
            eng_d20.execute_command("rest")
        eng_d20.execute_command("search fallen_astrolabe")
    eng_d20.execute_command("rest")
    eng_d20.execute_command("west")
    eng_d20.execute_command("north")

    # Down to Sunken Vestibule: locked north gate, blocked rest, combat counter-attack & loot drop
    down_res = eng_d20.execute_command("down")
    assert down_res.current_room_id == "sunken_vestibule"
    locked_res = eng_d20.execute_command("north")
    assert locked_res.error == "Exit is locked."
    assert locked_res.current_room_id == "sunken_vestibule"
    assert any("Signet Vault Key" in ln for ln in eng_d20.execute_command("unlock").output_lines)
    assert eng_d20.execute_command("rest").error is not None

    while "npc_crypt_warden" not in eng_d20.defeated_npcs:
        if eng_d20.state.entities["pc_lead"].pools["hp"] <= 5:
            eng_d20.execute_command("use second_wind")
        eng_d20.execute_command("use melee_strike npc_crypt_warden")
    dead_hit = eng_d20.execute_command("use melee_strike npc_crypt_warden")
    assert any("already defeated" in ln for ln in dead_hit.output_lines)
    assert "crypt_vault_key" in eng_d20.item_locations
    assert eng_d20.execute_command("take crypt_vault_key").error is None

    # Safe rest restores vitality & clears conditions while consumable clamps cleanly
    eng_d20.execute_command("sheet cond add dying")
    use_pot = eng_d20.execute_command("use healing_draught")
    assert "dying" not in eng_d20.state.entities["pc_lead"].conditions
    assert "healing_draught" not in eng_d20.state.entity_inventories["pc_lead"].items
    assert any("Cleared conditions: dying" in ln for ln in use_pot.output_lines)

    rest_ok = eng_d20.execute_command("rest")
    assert rest_ok.error is None
    assert eng_d20.verify_replay_hash() is True

    # Bone Sentinel boss takes direct SRD weapon strikes (no artificial shield-only lock)
    eng_d20.execute_command("north")
    before_boss_hp = eng_d20.state.entities["npc_bone_sentinel"].pools["hp"]
    for _ in range(8):
        eng_d20.execute_command("use melee_strike npc_bone_sentinel")
        if eng_d20.state.entities["npc_bone_sentinel"].pools["hp"] < before_boss_hp:
            break
    assert eng_d20.state.entities["npc_bone_sentinel"].pools["hp"] < before_boss_hp

    # Snapshot roundtrip preserves adventure_state; rewind_to_event(0) resets adventure cleanly
    snap = eng_d20.to_snapshot_dict()
    restored = MudSessionEngine.from_snapshot_dict(snap, d20_rs, ruleset_path=d20_path)
    assert "npc_crypt_warden" in restored.defeated_npcs
    assert restored.verify_replay_hash() is True

    restored.rewind_to_event(0)
    assert restored.defeated_npcs == set()
    assert restored.story_flags == set()
    assert restored.verify_replay_hash() is True

    # Distinct showcase settings + dialogue item gift + manual-reset pool preservation on rest
    heist_path = samples / "narrative_2d6_clocks" / "ruleset.json"
    heist_rs, _ = import_ruleset_file(heist_path)
    heist_meta = CampaignMetadata(
        campaign_id="camp_2d6",
        name="Heist",
        ruleset_id=heist_rs.manifest.package_id,
        ruleset_hash=heist_rs.content_hash(),
        ruleset_path=str(heist_path),
        scene_seed="story_2d6",
    )
    eng_2d6 = MudSessionEngine(heist_meta, heist_rs, ruleset_path=heist_path)
    assert eng_2d6.adventure.title == "The Clockwork Train Heist"
    gift = eng_2d6.execute_command("ask comp_sparks about plan")
    assert any("magnetic_clamp" in ln for ln in gift.output_lines)
    assert "magnetic_clamp" in eng_2d6.state.entity_inventories["pc_lead"].items
    eng_2d6.execute_command("sheet set pool stress 4 Spike")
    eng_2d6.execute_command("sheet set pool playbook_xp 3 Earned XP")
    eng_2d6.execute_command("rest")
    assert eng_2d6.state.entities["pc_lead"].pools["stress"] == 0
    assert eng_2d6.state.entities["pc_lead"].pools["playbook_xp"] == 3
    assert eng_2d6.verify_replay_hash() is True


def test_action_unlock_requirements_and_vulnerable_condition_engine_mechanics() -> None:
    """Keep generic engine coverage for action_unlock_requirements & boss condition shields."""
    from app.cli.models import ActionUnlockSpec, AdventureModuleSpec, AdventureNpcSpec, RoomNodeSpec
    from app.ruleset_vm import ActionBlock, ConditionBlock, EffectSpec

    base_rs = _make_covert_and_forms_engine().ruleset
    attack_action = next(iter(base_rs.actions))
    rs = base_rs.model_copy(
        update={
            "conditions": {
                **base_rs.conditions,
                "warded": ConditionBlock(condition_id="warded", label="Warded"),
            },
            "actions": {
                **base_rs.actions,
                "raise_ward": ActionBlock(
                    action_id="raise_ward",
                    label="Raise Ward",
                    category="action",
                    default_effects=(
                        EffectSpec(
                            kind="add_condition",
                            target_scope="self",
                            target_key="warded",
                            formula="1",
                        ),
                    ),
                ),
            },
        }
    )
    adv = AdventureModuleSpec(
        module_id="synth_unlock_test",
        title="Unlock Test",
        ruleset_id=rs.manifest.package_id,
        start_room_id="r1",
        rooms=(
            RoomNodeSpec(
                room_id="r1",
                name="Hall",
                description="Test hall.",
                npc_ids=("boss_1",),
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="boss_1",
                name="Shielded Golem",
                room_id="r1",
                role="boss",
                description="Protected by a ward.",
                greeting="Clank!",
                vulnerable_only_if_actor_condition="warded",
                invulnerable_narrative="Your strike rebounds off its arcane shell!",
            ),
        ),
        action_unlock_requirements={
            "raise_ward": ActionUnlockSpec(
                required_flag="learned_ward",
                locked_description="Ward is sealed until learned.",
            )
        },
    )
    meta = CampaignMetadata(
        campaign_id="camp_unlock",
        name="Unlock Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="unlock_seed",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    locked = eng.execute_command("use raise_ward")
    assert locked.error == "Action is locked."
    rebound = eng.execute_command(f"use {attack_action} boss_1")
    assert any("arcane shell" in ln.lower() for ln in rebound.output_lines)
    eng.story_flags.add("learned_ward")
    ward_ok = eng.execute_command("use raise_ward")
    assert ward_ok.error is None
    assert "warded" in eng.state.entities["pc_lead"].conditions
