"""Zero-AI unit tests for PR 9A table-ready showcase rulesets & capability preparation."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.cli.models import CampaignMetadata
from app.cli.mud_session import MudSessionEngine
from app.cli.starter_adventure import build_neutral_sandbox_adventure
from app.ingestion import lint_ruleset_schema
from app.ruleset_vm import (
    AdvancementGraphSpec,
    CreationGraphSpec,
    EntityState,
    PackagePickStepSpec,
    PointBuyStepSpec,
    RulesetSchema,
    apply_package_pick,
    apply_point_buy,
    apply_tier_up,
    compute_entity_view,
    execute_action,
    finalize_character,
    initialize_scene_state,
    prepare_capabilities,
    replay_events,
    shift_into_form,
    start_creation_session,
    state_hash,
)

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]
SHOWCASE_DIR = REPO_ROOT / "sample_rulesets" / "showcase"
TOOLS_DIR = REPO_ROOT / "tools"


def _load_pkg(pkg_id: str) -> tuple[RulesetSchema, CreationGraphSpec, AdvancementGraphSpec]:
    folder = SHOWCASE_DIR / pkg_id
    rs = RulesetSchema.model_validate_json((folder / "ruleset.json").read_text("utf-8"))
    cr = CreationGraphSpec.model_validate_json((folder / "creation.json").read_text("utf-8"))
    adv = AdvancementGraphSpec.model_validate_json((folder / "advancement.json").read_text("utf-8"))
    return rs, cr, adv


def _create_d20_hero(
    entity_id: str,
    name: str,
    class_id: str,
    bg_id: str,
    anc_id: str,
    scores: dict[str, int],
) -> tuple[EntityState, RulesetSchema, AdvancementGraphSpec]:
    rs, cr, adv = _load_pkg("classic_d20_fantasy")
    pb = next(s for s in cr.steps if isinstance(s, PointBuyStepSpec))
    pkgs = [s for s in cr.steps if isinstance(s, PackagePickStepSpec)]
    sess = start_creation_session(cr, rs, entity_id=entity_id, name=name)
    sess = apply_point_buy(sess, pb, scores)
    sess = apply_package_pick(rs, sess, pkgs[0], class_id)
    sess = apply_package_pick(rs, sess, pkgs[1], bg_id)
    sess = apply_package_pick(rs, sess, pkgs[2], anc_id)
    ent, _ = finalize_character(cr, rs, sess)
    return ent, rs, adv


def test_all_showcase_rulesets_pass_offline_verify_and_zero_lint() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "ingest_showcase_srds", TOOLS_DIR / "ingest_showcase_srds.py"
    )
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.verify_offline() == 0
    for pkg_id in (
        "classic_d20_fantasy",
        "grimdark_d100_investigative",
        "narrative_2d6_clocks",
    ):
        rs, _, _ = _load_pkg(pkg_id)
        assert rs.validate_graph() == []
        report = lint_ruleset_schema(rs)
        assert report.is_valid is True
        assert report.diagnostics == ()


def test_d20_class_pools_hit_dice_saves_skills_and_subclass_grants() -> None:
    fighter, rs, adv = _create_d20_hero(
        "pc_fighter",
        "Rowan",
        "fighter",
        "soldier",
        "human",
        {
            "str_score": 15,
            "dex_score": 13,
            "con_score": 14,
            "int_score": 8,
            "wis_score": 12,
            "cha_score": 10,
        },
    )
    f_view = compute_entity_view(rs, fighter)
    assert fighter.pools["spell_slots_1"] == 0
    assert fighter.pools["second_wind_uses"] == 1
    assert fighter.pools["wild_shape_uses"] == 0
    assert f_view.properties["max_hp"] == 12  # d10 (10) + con_mod (+2)
    assert f_view.properties["str_save_bonus"] == 5  # +3 STR + 2 prof
    assert f_view.properties["athletics_bonus"] == 5  # +3 STR + 2 prof
    assert "background:soldier" in fighter.tags

    wizard, _, _ = _create_d20_hero(
        "pc_wiz",
        "Lyra",
        "wizard",
        "sage",
        "elf",
        {
            "str_score": 8,
            "dex_score": 14,
            "con_score": 13,
            "int_score": 15,
            "wis_score": 12,
            "cha_score": 10,
        },
    )
    w_view = compute_entity_view(rs, wizard)
    assert wizard.pools["spell_slots_1"] == 2
    assert wizard.pools["second_wind_uses"] == 0
    assert wizard.pools["arcane_recovery_uses"] == 1
    assert w_view.properties["max_hp"] == 7  # d6 (6) + con_mod (+1)
    assert w_view.properties["int_save_bonus"] == 4  # +2 INT + 2 prof
    assert w_view.properties["arcana_bonus"] == 4  # +2 INT + 2 prof
    assert "darkvision" in wizard.tags
    assert "magic_missile" in wizard.prepared_actions

    # All 6 saves and 18 skills exist as ActionBlocks
    for ab in ("str", "dex", "con", "int", "wis", "cha"):
        assert f"{ab}_save" in rs.actions
    for sk in (
        "athletics",
        "acrobatics",
        "sleight_of_hand",
        "stealth",
        "arcana",
        "history",
        "investigation",
        "nature",
        "religion",
        "animal_handling",
        "insight",
        "medicine",
        "perception",
        "survival",
        "deception",
        "intimidation",
        "performance",
        "persuasion",
    ):
        assert f"{sk}_check" in rs.actions

    # Level 3 wizard unlocks spell_slots_2 and Evocation subclass grants scorching_ray
    assert adv.level_up is not None
    w_l2 = apply_tier_up(
        rs,
        wizard.model_copy(update={"pools": {**wizard.pools, "xp": 3000}}),
        adv.level_up,
        2,
    )
    w2 = apply_tier_up(
        rs,
        w_l2.entity,
        adv.level_up,
        3,
        archetype_choice_id="evocation",
    )
    w2_view = compute_entity_view(rs, w2.entity)
    assert w2_view.pool_maxes["spell_slots_2"] == 2
    assert "scorching_ray" in w2.entity.granted_actions
    # Tier 4 ASI does NOT hardcode str_score: +2
    t4 = next(t for t in adv.level_up.tiers if t.tier == 4)
    assert "str_score" not in t4.property_bonuses


def test_d20_wild_shape_forms_and_spell_blocking() -> None:
    druid, rs, _ = _create_d20_hero(
        "pc_druid",
        "Sylva",
        "druid",
        "folk_hero",
        "elf",
        {
            "str_score": 10,
            "dex_score": 12,
            "con_score": 14,
            "int_score": 10,
            "wis_score": 15,
            "cha_score": 8,
        },
    )
    fighter, _, _ = _create_d20_hero(
        "pc_fighter",
        "Rowan",
        "fighter",
        "soldier",
        "human",
        {
            "str_score": 15,
            "dex_score": 12,
            "con_score": 14,
            "int_score": 8,
            "wis_score": 10,
            "cha_score": 10,
        },
    )
    foe = EntityState(
        entity_id="foe_goblin",
        name="Goblin",
        base_properties={"str_score": 8, "dex_score": 14, "con_score": 10},
        pools={"hp": 20},
    )
    state = initialize_scene_state(rs, "grove", (druid, fighter, foe), scene_seed="ws-seed-1")

    # Fighter is blocked from shifting into Wild Shape
    with pytest.raises(PermissionError):
        shift_into_form(rs, state, "pc_fighter", "wild_shape_wolf")

    # Druid shifts into Dire Wolf
    ws = shift_into_form(rs, state, "pc_druid", "wild_shape_wolf")
    shifted = ws.state.entities["pc_druid"]
    assert shifted.pools["wild_shape_uses"] == 1
    assert shifted.active_form is not None
    assert shifted.active_form.form_id == "wild_shape_wolf"
    assert shifted.active_form.form_pools["hp"] == 37
    s_view = compute_entity_view(rs, shifted)
    assert s_view.properties["str_score"] == 17
    assert "bite_attack" in s_view.granted_actions
    assert "spell" in s_view.blocked_tags

    # Spells blocked while in beast form
    with pytest.raises(PermissionError):
        execute_action(rs, ws.state, "pc_druid", "cure_wounds")

    # Bite attack executes cleanly
    bite_res = execute_action(
        rs,
        ws.state,
        "pc_druid",
        "bite_attack",
        target_id="foe_goblin",
        bypass_reactions=True,
    )
    assert bite_res.status == "executed"

    # Brown bear also available
    bear_ws = shift_into_form(rs, state, "pc_druid", "wild_shape_brown_bear")
    b_view = compute_entity_view(rs, bear_ws.state.entities["pc_druid"])
    assert "claw_attack" in b_view.granted_actions
    assert b_view.properties["str_score"] == 19


def test_d20_prepared_capabilities_vm_mud_and_sacred_flame_fix() -> None:
    wizard, rs, _ = _create_d20_hero(
        "pc_wiz",
        "Lyra",
        "wizard",
        "sage",
        "elf",
        {
            "str_score": 8,
            "dex_score": 14,
            "con_score": 12,
            "int_score": 15,
            "wis_score": 12,
            "cha_score": 10,
        },
    )
    foe = EntityState(
        entity_id="foe_dummy",
        name="Training Dummy",
        base_properties={"dex_score": 10},
        pools={"hp": 30},
    )
    state = initialize_scene_state(rs, "study", (wizard, foe), scene_seed="prep-seed-1")

    # sleep_spell is preparable and NOT in wizard's starting prepared list -> blocked
    with pytest.raises(PermissionError):
        execute_action(rs, state, "pc_wiz", "sleep_spell", target_id="foe_dummy")

    # Prepare sleep_spell -> succeeds and replays identically
    prep = prepare_capabilities(rs, state, "pc_wiz", ["magic_missile", "sleep_spell"])
    assert prep.status == "executed"
    assert prep.events[0].event_type == "CAPABILITIES_PREPARED"
    replayed = replay_events(rs, state, prep.events)
    assert state_hash(replayed) == state_hash(prep.state)
    cast = execute_action(rs, prep.state, "pc_wiz", "sleep_spell", target_id="foe_dummy")
    assert cast.status == "executed"

    # Over-limit preparation fails (INT mod +2 + level 1 = limit 3)
    with pytest.raises(ValueError, match="limit is 3"):
        prepare_capabilities(
            rs,
            state,
            "pc_wiz",
            ["magic_missile", "ward_shield", "detect_magic", "sleep_spell"],
        )

    # Sacred Flame no longer deals self-damage on save_fail
    cleric, _, _ = _create_d20_hero(
        "pc_cleric",
        "Vane",
        "cleric",
        "acolyte",
        "human",
        {
            "str_score": 12,
            "dex_score": 10,
            "con_score": 14,
            "int_score": 8,
            "wis_score": 15,
            "cha_score": 12,
        },
    )
    sf_state = initialize_scene_state(rs, "chapel", (cleric, foe), scene_seed="sf-seed-1")
    hp_before = sf_state.entities["pc_cleric"].pools["hp"]
    sf_res = execute_action(
        rs,
        sf_state,
        "pc_cleric",
        "sacred_flame",
        target_id="foe_dummy",
        bypass_reactions=True,
    )
    assert sf_res.status == "executed"
    assert sf_res.state.entities["pc_cleric"].pools["hp"] == hp_before

    # MUD `prepare` command lists & swaps prepared capabilities
    adv = build_neutral_sandbox_adventure(rs)
    camp = CampaignMetadata(
        campaign_id="camp_9a",
        name="PR 9A Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="prep-mud-seed-1",
    )
    engine = MudSessionEngine(camp, rs, adventure=adv, actor_name="Lyra")
    engine.state = engine.state.model_copy(
        update={
            "entities": {
                **engine.state.entities,
                "pc_lead": wizard.model_copy(update={"entity_id": "pc_lead"}),
            }
        }
    )
    list_res = engine.execute_command("prepare")
    assert "Prepared (limit 3):" in "\n".join(list_res.output_lines)
    swap_res = engine.execute_command("prepare bless magic_missile")
    assert "bless" in engine.state.entities["pc_lead"].prepared_actions
    assert "magic_missile" in engine.state.entities["pc_lead"].prepared_actions
    assert swap_res.error is None


def test_d100_all_skills_stealth_first_aid_and_dodge_fixes() -> None:
    rs, _, _ = _load_pkg("grimdark_d100_investigative")
    for aid in (
        "stealth_roll",
        "persuade_roll",
        "listen_roll",
        "melee_weapon_attack",
        "library_research",
        "psychoanalysis_calm",
        "first_aid_treat",
        "dodge_reaction",
    ):
        assert aid in rs.actions
    assert rs.covert_ops is not None
    assert rs.covert_ops.stealth is not None

    # first_aid_treat does NOT clear temporary_insanity
    fa_removed = {
        e.target_key
        for e in rs.actions["first_aid_treat"].default_effects
        if e.kind == "remove_condition"
    }
    assert "temporary_insanity" not in fa_removed
    assert "major_wound" in fa_removed

    # dodge_reaction does NOT inflict shaken on self
    dodge_added = {
        e.target_key
        for e in rs.actions["dodge_reaction"].default_effects
        if e.kind == "add_condition"
    }
    assert "shaken" not in dodge_added
    assert rs.actions["dodge_reaction"].resolution_id == "d100_dodge_roll"

    # Verify psychoanalysis can clear temporary_insanity on success
    inv = EntityState(
        entity_id="pc_inv",
        name="Clara",
        base_properties={"persuade": 99, "mind_pct": 99, "dodge": 99, "stealth": 99},
        pools={"hp": 12, "sanity": 50, "fatigue": 0},
    )
    st = initialize_scene_state(rs, "reef", (inv,), scene_seed="d100-fix-1")
    r_dodge = execute_action(rs, st, "pc_inv", "dodge_reaction")
    assert r_dodge.status == "executed"
    assert "shaken" not in r_dodge.state.entities["pc_inv"].conditions
    assert "evasive" in r_dodge.state.entities["pc_inv"].conditions


def test_fitd_all_twelve_actions_covert_pillars_and_playbook_gating() -> None:
    rs, cr, _ = _load_pkg("narrative_2d6_clocks")
    for aid in (
        "hunt_action",
        "study_action",
        "survey_action",
        "tinker_action",
        "finesse_action",
        "infiltrate_action",
        "skirmish_action",
        "wreck_action",
        "attune_action",
        "command_action",
        "consort_action",
        "sway_action",
    ):
        assert aid in rs.actions
    assert rs.covert_ops is not None
    assert rs.covert_ops.stealth is not None
    assert rs.covert_ops.theft is not None
    assert rs.covert_ops.disguise is not None
    assert rs.inventory_config is not None

    # Playbook gating: cutter cannot invoke lurk's ghost_veil
    cutter = EntityState(
        entity_id="pc_cut",
        name="Brigg",
        tags=("playbook:cutter",),
        pools={"stress": 0, "armor_uses": 1},
    )
    lurk = EntityState(
        entity_id="pc_lurk",
        name="Corvus",
        tags=("playbook:lurk",),
        pools={"stress": 0, "armor_uses": 1},
    )
    st = initialize_scene_state(rs, "train", (cutter, lurk), scene_seed="fitd-9a-1")
    with pytest.raises(ValueError, match="Precondition failed"):
        execute_action(rs, st, "pc_cut", "ghost_veil")
    gv = execute_action(rs, st, "pc_lurk", "ghost_veil")
    assert gv.status == "executed"
    assert "unseen" in gv.state.entities["pc_lurk"].conditions
    assert gv.state.entities["pc_lurk"].pools["stress"] == 2
    assert any(
        opt.granted_actions
        for step in cr.steps
        if isinstance(step, PackagePickStepSpec)
        for opt in step.options
    )
