"""Canonical table-ready SRD overlay definitions for the 3 showcase rulesets.

Applied by `tools/ingest_showcase_srds.py` during `--live` compilation so the
live-ingested SRD bundles always match the table-ready `sample_rulesets/showcase/`
artifacts (zero orphan blocks, authentic class/skill/save/form/covert-ops mechanics).
"""

# ruff: noqa: E501

from __future__ import annotations

from typing import Any


def _d20_rand(formula: str = "1d20") -> dict[str, Any]:
    return {
        "kind": "dice_formula",
        "formula": formula,
        "pool_size_formula": "1",
        "die_sides": 6,
        "success_threshold": 5,
        "glitch_face": 1,
        "glitch_ratio": 0.5,
        "zero_pool_mode": "empty",
        "step_die_formula": "",
        "explode": False,
        "face_symbols": {},
        "coin_heads_label": "heads",
        "coin_tails_label": "tails",
        "draw_count": 1,
        "reshuffle_on_empty": True,
        "base_value": 0,
    }


def _fitd_rand(pool_prop: str) -> dict[str, Any]:
    return {
        "kind": "dice_pool",
        "formula": "",
        "pool_size_formula": f"@self.{pool_prop}",
        "die_sides": 6,
        "success_threshold": 6,
        "glitch_face": 1,
        "glitch_ratio": 0.5,
        "zero_pool_mode": "roll_two_take_lowest",
        "step_die_formula": "",
        "explode": False,
        "face_symbols": {},
        "coin_heads_label": "heads",
        "coin_tails_label": "tails",
        "draw_count": 1,
        "reshuffle_on_empty": True,
        "base_value": 0,
    }


def _fitd_tiers(extra_success_cond: str | None = None) -> list[dict[str, Any]]:
    def _with_cond(base: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if extra_success_cond is None:
            return base
        return [
            *base,
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": extra_success_cond,
                "formula": "1",
                "forced": False,
            },
        ]

    return [
        {
            "tier_id": "crit",
            "label": "Critical (Double 6s)",
            "condition": "@roll.hits >= 2",
            "outcome_kind": "success",
            "effects": _with_cond(
                [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "heist_progress",
                        "formula": "2",
                        "forced": False,
                    }
                ]
            ),
        },
        {
            "tier_id": "full_success",
            "label": "Full Success (6)",
            "condition": "@roll.kept_max >= 6",
            "outcome_kind": "success",
            "effects": _with_cond(
                [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "heist_progress",
                        "formula": "1",
                        "forced": False,
                    }
                ]
            ),
        },
        {
            "tier_id": "mixed_success",
            "label": "Partial Success (4-5)",
            "condition": "@roll.kept_max >= 4",
            "outcome_kind": "partial",
            "effects": _with_cond(
                [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "heist_progress",
                        "formula": "1",
                        "forced": False,
                    },
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "alert_heat",
                        "formula": "1",
                        "forced": False,
                    },
                ]
            ),
        },
        {
            "tier_id": "miss_hard_move",
            "label": "Bad Outcome (1-3)",
            "condition": "true",
            "outcome_kind": "failure",
            "effects": [
                {
                    "kind": "advance_clock",
                    "target_scope": "scene",
                    "target_key": "alert_heat",
                    "formula": "2",
                    "forced": False,
                },
                {
                    "kind": "modify_pool",
                    "target_scope": "self",
                    "target_key": "stress",
                    "formula": "2",
                    "forced": False,
                },
            ],
        },
    ]


def apply_classic_d20_overlay(
    rs: dict[str, Any],
    adv: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Upgrade compiled SRD 5.1 dicts with full saves, skills, pools, prep & Wild Shape."""
    rs["manifest"]["description"] = (
        "System Reference Document 5.1 (CC-BY-4.0) table-ready ruleset featuring all 6 saving "
        "throws, 18 skills with proficiency/expertise, class-authentic hit dice and pools, "
        "prepared spellcasting, Druid Wild Shape forms, stealth covert ops, and short/long rest."
    )
    prims = list(rs["declared_primitives"])
    for p in ("stealth", "polymorph_and_forms"):
        if p not in prims:
            prims.append(p)
    rs["declared_primitives"] = prims

    props = rs["properties"]
    props["max_hp"]["formula"] = (
        "has_tag(@self, 'class:barbarian') ? "
        "max(1, 12 + @self.con_mod + ((@self.level - 1) * max(1, 7 + @self.con_mod))) : "
        "((has_tag(@self, 'class:wizard') || has_tag(@self, 'class:sorcerer')) ? "
        "max(1, 6 + @self.con_mod + ((@self.level - 1) * max(1, 4 + @self.con_mod))) : "
        "((has_tag(@self, 'class:cleric') || has_tag(@self, 'class:druid') || "
        "has_tag(@self, 'class:bard') || has_tag(@self, 'class:monk') || "
        "has_tag(@self, 'class:rogue') || has_tag(@self, 'class:warlock')) ? "
        "max(1, 8 + @self.con_mod + ((@self.level - 1) * max(1, 5 + @self.con_mod))) : "
        "max(1, 10 + @self.con_mod + ((@self.level - 1) * max(1, 6 + @self.con_mod)))))"
    )
    props["spell_attack_bonus"] = {
        "prop_id": "spell_attack_bonus",
        "label": "Spell Attack Bonus",
        "value_kind": "int",
        "default_value": 2,
        "formula": "@self.proficiency_bonus + max(@self.wis_mod, @self.int_mod, @self.cha_mod)",
        "category": "derived",
        "tags": ["spellcasting"],
    }
    for ab, label in (
        ("str", "Strength Save"),
        ("dex", "Dexterity Save"),
        ("con", "Constitution Save"),
        ("int", "Intelligence Save"),
        ("wis", "Wisdom Save"),
        ("cha", "Charisma Save"),
    ):
        pid = f"{ab}_save_bonus"
        props[pid] = {
            "prop_id": pid,
            "label": label,
            "value_kind": "int",
            "default_value": 0,
            "formula": (
                f"@self.{ab}_mod + (has_tag(@self, 'save_prof:{ab}') ? @self.proficiency_bonus : 0)"
            ),
            "category": "save",
            "tags": ["save"],
        }

    srd_skills: tuple[tuple[str, str, str], ...] = (
        ("athletics", "Athletics", "str"),
        ("acrobatics", "Acrobatics", "dex"),
        ("sleight_of_hand", "Sleight of Hand", "dex"),
        ("stealth", "Stealth", "dex"),
        ("arcana", "Arcana", "int"),
        ("history", "History", "int"),
        ("investigation", "Investigation", "int"),
        ("nature", "Nature", "int"),
        ("religion", "Religion", "int"),
        ("animal_handling", "Animal Handling", "wis"),
        ("insight", "Insight", "wis"),
        ("medicine", "Medicine", "wis"),
        ("perception", "Perception", "wis"),
        ("survival", "Survival", "wis"),
        ("deception", "Deception", "cha"),
        ("intimidation", "Intimidation", "cha"),
        ("performance", "Performance", "cha"),
        ("persuasion", "Persuasion", "cha"),
    )
    for sk_id, sk_label, ab in srd_skills:
        pid = f"{sk_id}_bonus"
        props[pid] = {
            "prop_id": pid,
            "label": sk_label,
            "value_kind": "int",
            "default_value": 0,
            "formula": (
                f"@self.{ab}_mod + (has_tag(@self, 'expertise:{sk_id}') ? "
                f"(@self.proficiency_bonus * 2) : "
                f"(has_tag(@self, 'skill_prof:{sk_id}') ? @self.proficiency_bonus : 0))"
            ),
            "category": "skill",
            "tags": ["skill"],
        }

    pools = rs["resource_pools"]
    non_caster_expr = (
        "(has_tag(@self, 'class:fighter') || has_tag(@self, 'class:barbarian') || "
        "has_tag(@self, 'class:rogue') || has_tag(@self, 'class:monk') || "
        "has_tag(@self, 'class:paladin') || has_tag(@self, 'class:ranger')) && "
        "!has_tag(@self, 'spellcaster')"
    )
    pools["spell_slots_1"] = {
        "pool_id": "spell_slots_1",
        "label": "1st-Level Spell Slots",
        "default_current": 2,
        "max_formula": (
            f"({non_caster_expr}) ? 0 : (@self.level >= 3 ? 4 : (@self.level >= 2 ? 3 : 2))"
        ),
        "min_value": 0,
        "reset_on": "long_rest",
    }
    pools["spell_slots_2"] = {
        "pool_id": "spell_slots_2",
        "label": "2nd-Level Spell Slots",
        "default_current": f"({non_caster_expr}) ? 0 : (@self.level >= 3 ? 2 : 0)",
        "max_formula": f"({non_caster_expr}) ? 0 : (@self.level >= 3 ? 2 : 0)",
        "min_value": 0,
        "reset_on": "long_rest",
    }
    for pid, label, expr, reset_on in (
        (
            "second_wind_uses",
            "Second Wind Uses",
            "has_tag(@self, 'class:fighter') ? 1 : 0",
            "short_rest",
        ),
        (
            "action_surge_uses",
            "Action Surge Uses",
            "has_tag(@self, 'class:fighter') && @self.level >= 2 ? 1 : 0",
            "short_rest",
        ),
        (
            "wild_shape_uses",
            "Wild Shape Uses",
            "has_tag(@self, 'class:druid') ? 2 : 0",
            "short_rest",
        ),
        (
            "rage_uses",
            "Rage Uses",
            "has_tag(@self, 'class:barbarian') ? (@self.level >= 3 ? 3 : 2) : 0",
            "long_rest",
        ),
        (
            "ki_points",
            "Ki Points",
            "has_tag(@self, 'class:monk') && @self.level >= 2 ? @self.level : 0",
            "short_rest",
        ),
        (
            "bardic_inspiration",
            "Bardic Inspiration",
            "has_tag(@self, 'class:bard') ? max(1, @self.cha_mod) : 0",
            "long_rest",
        ),
        (
            "channel_divinity_uses",
            "Channel Divinity Uses",
            "(has_tag(@self, 'class:cleric') || has_tag(@self, 'class:paladin')) && @self.level >= 2 ? 1 : 0",
            "short_rest",
        ),
        (
            "lay_on_hands_pool",
            "Lay on Hands Pool",
            "has_tag(@self, 'class:paladin') ? (@self.level * 5) : 0",
            "long_rest",
        ),
        (
            "arcane_recovery_uses",
            "Arcane Recovery Uses",
            "has_tag(@self, 'class:wizard') ? 1 : 0",
            "long_rest",
        ),
    ):
        pools[pid] = {
            "pool_id": pid,
            "label": label,
            "default_current": expr,
            "max_formula": expr,
            "min_value": 0,
            "reset_on": reset_on,
        }

    # Resolutions
    res = rs["resolutions"]
    res["d20_spell_save"] = {
        "mech_id": "d20_spell_save",
        "label": "SRD 5.1 Wisdom Saving Throw",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.wis_save_bonus",
        "target_formula": "exists(@target) ? @target.spell_save_dc : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "resisted",
                "label": "Save Succeeded",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [],
            },
            {
                "tier_id": "save_fail",
                "label": "Save Failed",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_saving_throw"] = {
        "mech_id": "d20_saving_throw",
        "label": "SRD 5.1 Ability Saving Throw",
        "randomizer": _d20_rand(),
        "modifier_formula": "0",
        "target_formula": "exists(@target) ? @target.spell_save_dc : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "resisted",
                "label": "Save Succeeded",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [],
            },
            {
                "tier_id": "save_fail",
                "label": "Save Failed",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_sacred_flame"] = {
        "mech_id": "d20_sacred_flame",
        "label": "Sacred Flame (Target DEX Save)",
        "randomizer": _d20_rand(),
        "modifier_formula": "exists(@target) ? @target.dex_save_bonus : 0",
        "target_formula": "@self.spell_save_dc",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "evaded",
                "label": "Target Evaded Sacred Flame",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "failure",
                "effects": [],
            },
            {
                "tier_id": "seared",
                "label": "Target Seared (1d8 Radiant)",
                "condition": "true",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('1d8')",
                        "forced": False,
                    }
                ],
            },
        ],
    }
    res["d20_spell_attack_1d10"] = {
        "mech_id": "d20_spell_attack_1d10",
        "label": "Ranged Spell Attack (1d10)",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.spell_attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Hit (2d10)",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('2d10')",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "hit",
                "label": "Hit (1d10)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('1d10')",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_guiding_bolt_attack"] = {
        "mech_id": "d20_guiding_bolt_attack",
        "label": "Guiding Bolt (4d6 Radiant)",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.spell_attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Hit (8d6 Radiant)",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('8d6')",
                        "forced": False,
                    },
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "faerie_lit",
                        "formula": "1",
                        "forced": False,
                    },
                ],
            },
            {
                "tier_id": "hit",
                "label": "Hit (4d6 Radiant)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('4d6')",
                        "forced": False,
                    },
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "faerie_lit",
                        "formula": "1",
                        "forced": False,
                    },
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_entangle_save"] = {
        "mech_id": "d20_entangle_save",
        "label": "Entangle (Target STR Save)",
        "randomizer": _d20_rand(),
        "modifier_formula": "exists(@target) ? @target.str_save_bonus : 0",
        "target_formula": "@self.spell_save_dc",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "resisted",
                "label": "Broke Free",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "failure",
                "effects": [],
            },
            {
                "tier_id": "entangled",
                "label": "Restrained by Vines",
                "condition": "true",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "restrained",
                        "formula": "3",
                        "forced": False,
                    }
                ],
            },
        ],
    }
    res["d20_shove_check"] = {
        "mech_id": "d20_shove_check",
        "label": "Shove Check (Athletics vs Strength)",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.athletics_bonus",
        "target_formula": "exists(@target) ? (10 + @target.str_mod) : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "shoved",
                "label": "Knocked Prone",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "prone",
                        "formula": "1",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "resisted",
                "label": "Target Held Ground",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_stealth_check"] = {
        "mech_id": "d20_stealth_check",
        "label": "SRD 5.1 Stealth Check",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.stealth_bonus",
        "target_formula": "12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "hidden",
                "label": "Hidden in Shadows",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "hidden",
                        "formula": "2",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "spotted",
                "label": "Spotted",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_sneak_attack"] = {
        "mech_id": "d20_sneak_attack",
        "label": "Sneak Attack (Finesse/Ranged +1d6)",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.ranged_attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Sneak Attack",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('4d6') + @self.dex_mod)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "hit",
                "label": "Sneak Attack Hit",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('2d6') + @self.dex_mod)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_beast_bite"] = {
        "mech_id": "d20_beast_bite",
        "label": "Wild Shape Bite Attack",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Bite (4d6 + STR & Prone)",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('4d6') + @self.str_mod)",
                        "forced": False,
                    },
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "prone",
                        "formula": "1",
                        "forced": False,
                    },
                ],
            },
            {
                "tier_id": "hit",
                "label": "Bite Hit (2d6 + STR)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('2d6') + @self.str_mod)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_beast_claw"] = {
        "mech_id": "d20_beast_claw",
        "label": "Wild Shape Claw Attack",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Claws (4d6 + STR)",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('4d6') + @self.str_mod)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "hit",
                "label": "Claw Hit (2d6 + STR)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, roll('2d6') + @self.str_mod)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_scorching_ray"] = {
        "mech_id": "d20_scorching_ray",
        "label": "Scorching Ray (3 Rays, 6d6 Fire)",
        "randomizer": _d20_rand(),
        "modifier_formula": "@self.spell_attack_bonus",
        "target_formula": "exists(@target) ? @target.armor_class : 12",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "crit",
                "label": "Critical Ray Burst (12d6 Fire)",
                "condition": "@roll.raw_max >= 20",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('12d6')",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "hit",
                "label": "Ray Hit (6d6 Fire)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('6d6')",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d20_moonbeam_save"] = {
        "mech_id": "d20_moonbeam_save",
        "label": "Moonbeam (Target CON Save, 2d10 Radiant)",
        "randomizer": _d20_rand(),
        "modifier_formula": "exists(@target) ? @target.con_save_bonus : 0",
        "target_formula": "@self.spell_save_dc",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "resisted",
                "label": "Half Radiant Damage (1d10)",
                "condition": "@roll.total >= @roll.target",
                "outcome_kind": "partial",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('1d10')",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "seared",
                "label": "Full Radiant Damage (2d10)",
                "condition": "true",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('2d10')",
                        "forced": False,
                    }
                ],
            },
        ],
    }

    conds = rs["conditions"]
    conds["restrained"] = {
        "condition_id": "restrained",
        "label": "Restrained",
        "description": "Speed becomes 0; attack rolls have disadvantage (-2).",
        "property_modifiers": {"attack_bonus": "-2"},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 3,
        "visual_priority": 1,
    }
    conds["hidden"] = {
        "condition_id": "hidden",
        "label": "Hidden",
        "description": "Concealed from observers until revealed or attacking.",
        "property_modifiers": {},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 2,
        "visual_priority": 1,
    }
    conds["blessed"] = {
        "condition_id": "blessed",
        "label": "Blessed (+2 Attack)",
        "description": "Bolstered by divine or tactical favor (+2 to attacks).",
        "property_modifiers": {"attack_bonus": "2"},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 10,
        "visual_priority": 1,
    }
    conds["raging"] = {
        "condition_id": "raging",
        "label": "Raging (+2 Attack)",
        "description": "Primal battle fury adds +2 to melee attacks.",
        "property_modifiers": {"attack_bonus": "2"},
        "blocks_tags": ["spell"],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 10,
        "visual_priority": 2,
    }
    conds["faerie_lit"] = {
        "condition_id": "faerie_lit",
        "label": "Faerie Lit (-2 AC)",
        "description": "Outlined in bright light, making strikes easier to land (-2 AC).",
        "property_modifiers": {"armor_class": "-2"},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 5,
        "visual_priority": 1,
    }
    conds["asleep"] = {
        "condition_id": "asleep",
        "label": "Asleep",
        "description": "Slumbering helplessly until woken or taking damage.",
        "property_modifiers": {},
        "blocks_tags": ["action", "reaction"],
        "capability_blocks": ["vocal", "somatic"],
        "persistent_flag": False,
        "default_duration_turns": 3,
        "visual_priority": 2,
    }

    acts = rs["actions"]
    acts["shove_prone"] = {
        "action_id": "shove_prone",
        "label": "Shove Prone (Athletics)",
        "category": "action",
        "resolution_id": "d20_shove_check",
        "requires": "exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "melee"],
    }
    for ab, label in (
        ("str", "Strength Saving Throw"),
        ("dex", "Dexterity Saving Throw"),
        ("con", "Constitution Saving Throw"),
        ("int", "Intelligence Saving Throw"),
        ("wis", "Wisdom Saving Throw"),
        ("cha", "Charisma Saving Throw"),
    ):
        aid = f"{ab}_save"
        acts[aid] = {
            "action_id": aid,
            "label": label,
            "category": "action",
            "resolution_id": "d20_saving_throw",
            "requires": "true",
            "pool_costs": {},
            "allow_reactions": False,
            "requires_target": False,
            "modifier_override_formula": f"@self.{ab}_save_bonus",
            "default_effects": [],
            "preparable": False,
            "tags": ["action", "save"],
        }
    for sk_id, sk_label, _ab in srd_skills:
        aid = f"{sk_id}_check"
        if sk_id == "stealth":
            acts[aid] = {
                "action_id": aid,
                "label": f"{sk_label} Check",
                "category": "action",
                "resolution_id": "d20_stealth_check",
                "requires": "true",
                "pool_costs": {},
                "allow_reactions": False,
                "requires_target": False,
                "default_effects": [],
                "preparable": False,
                "tags": ["action", "skill", "stealth"],
            }
        else:
            acts[aid] = {
                "action_id": aid,
                "label": f"{sk_label} Check",
                "category": "action",
                "resolution_id": "d20_ability_check",
                "requires": "true",
                "pool_costs": {},
                "allow_reactions": False,
                "requires_target": False,
                "modifier_override_formula": f"@self.{sk_id}_bonus",
                "default_effects": [],
                "preparable": False,
                "tags": ["action", "skill"],
            }

    acts["second_wind"] = {
        "action_id": "second_wind",
        "label": "Second Wind (1d10 + Level)",
        "category": "action",
        "requires": "has_tag(@self, 'class:fighter') && @self.pools.second_wind_uses > 0",
        "pool_costs": {"second_wind_uses": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "hp",
                "formula": "roll('1d10') + @self.level",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "class_feature"],
    }
    acts["action_surge"] = {
        "action_id": "action_surge",
        "label": "Action Surge (+1 Reaction & Blessed)",
        "category": "action",
        "requires": "has_tag(@self, 'class:fighter') && @self.level >= 2 && @self.pools.action_surge_uses > 0",
        "pool_costs": {"action_surge_uses": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "reaction_token",
                "formula": "1",
                "forced": False,
            },
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": "blessed",
                "formula": "1",
                "forced": False,
            },
        ],
        "preparable": False,
        "tags": ["action", "class_feature"],
    }
    acts["barbarian_rage"] = {
        "action_id": "barbarian_rage",
        "label": "Rage (Barbarian Stance)",
        "category": "stance",
        "requires": "has_tag(@self, 'class:barbarian') && @self.pools.rage_uses > 0",
        "pool_costs": {"rage_uses": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": "raging",
                "formula": "10",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["stance", "class_feature"],
    }
    acts["sneak_attack"] = {
        "action_id": "sneak_attack",
        "label": "Sneak Attack (2d6 + DEX)",
        "category": "action",
        "resolution_id": "d20_sneak_attack",
        "requires": "has_tag(@self, 'class:rogue') && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "attack", "class_feature"],
    }
    acts["lay_on_hands"] = {
        "action_id": "lay_on_hands",
        "label": "Lay on Hands (Restore 5 HP)",
        "category": "action",
        "requires": "has_tag(@self, 'class:paladin') && @self.pools.lay_on_hands_pool >= 5",
        "pool_costs": {"lay_on_hands_pool": "5"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "hp",
                "formula": "5",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "healing", "class_feature"],
    }
    acts["bardic_inspire"] = {
        "action_id": "bardic_inspire",
        "label": "Bardic Inspiration (Grant Blessed)",
        "category": "action",
        "requires": "has_tag(@self, 'class:bard') && @self.pools.bardic_inspiration > 0",
        "pool_costs": {"bardic_inspiration": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": "blessed",
                "formula": "3",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "class_feature"],
    }
    acts["flurry_of_blows"] = {
        "action_id": "flurry_of_blows",
        "label": "Flurry of Blows (1 Ki, 2d4 + DEX)",
        "category": "action",
        "requires": "has_tag(@self, 'class:monk') && @self.level >= 2 && @self.pools.ki_points > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"ki_points": "1"},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "target",
                "target_key": "hp",
                "formula": "-max(1, roll('2d4') + @self.dex_mod)",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "attack", "melee", "class_feature"],
    }
    acts["arcane_recovery"] = {
        "action_id": "arcane_recovery",
        "label": "Arcane Recovery (+1 1st-Level Slot)",
        "category": "action",
        "requires": "has_tag(@self, 'class:wizard') && @self.pools.arcane_recovery_uses > 0",
        "pool_costs": {"arcane_recovery_uses": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "spell_slots_1",
                "formula": "1",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "class_feature"],
    }
    acts["channel_divinity_preserve"] = {
        "action_id": "channel_divinity_preserve",
        "label": "Channel Divinity: Preserve Life",
        "category": "action",
        "requires": "(has_tag(@self, 'class:cleric') || has_tag(@self, 'class:paladin')) && @self.level >= 2 && @self.pools.channel_divinity_uses > 0",
        "pool_costs": {"channel_divinity_uses": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "hp",
                "formula": "@self.level * 5",
                "forced": False,
            }
        ],
        "preparable": False,
        "tags": ["action", "healing", "class_feature"],
    }
    acts["bite_attack"] = {
        "action_id": "bite_attack",
        "label": "Beast Bite (2d6 + STR)",
        "category": "action",
        "resolution_id": "d20_beast_bite",
        "requires": "@self.active_form_id != null && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "attack", "melee"],
    }
    acts["claw_attack"] = {
        "action_id": "claw_attack",
        "label": "Beast Claws (2d6 + STR)",
        "category": "action",
        "resolution_id": "d20_beast_claw",
        "requires": "@self.active_form_id != null && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "attack", "melee"],
    }

    acts["sacred_flame"] = {
        "action_id": "sacred_flame",
        "label": "Sacred Flame (Cantrip, 1d8 Radiant)",
        "category": "power",
        "resolution_id": "d20_sacred_flame",
        "requires": "has_tag(@self, 'spellcaster') && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "spell", "cantrip"],
    }
    acts["fire_bolt"] = {
        "action_id": "fire_bolt",
        "label": "Fire Bolt (Cantrip, 1d10 Fire)",
        "category": "power",
        "resolution_id": "d20_spell_attack_1d10",
        "requires": "has_tag(@self, 'spellcaster') && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "spell", "cantrip", "attack"],
    }
    acts["produce_flame"] = {
        "action_id": "produce_flame",
        "label": "Produce Flame (Cantrip, 1d10 Fire)",
        "category": "power",
        "resolution_id": "d20_spell_attack_1d10",
        "requires": "has_tag(@self, 'class:druid') && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "spell", "cantrip", "attack"],
    }
    acts["eldritch_blast"] = {
        "action_id": "eldritch_blast",
        "label": "Eldritch Blast (Cantrip, 1d10 Force)",
        "category": "power",
        "resolution_id": "d20_spell_attack_1d10",
        "requires": "has_tag(@self, 'class:warlock') && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "spell", "cantrip", "attack"],
    }

    acts["cure_wounds"] = {
        "action_id": "cure_wounds",
        "label": "Cure Wounds (1st-Level Spell)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "hp",
                "formula": "roll('1d8') + max(1, @self.wis_mod)",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell", "healing"],
    }
    acts["ward_shield"] = {
        "action_id": "ward_shield",
        "label": "Cast Shield (+4 AC Reaction)",
        "category": "reaction",
        "requires": "@self.pools.reaction_token > 0 && @self.pools.spell_slots_1 > 0",
        "pool_costs": {"reaction_token": "1", "spell_slots_1": "1"},
        "allow_reactions": False,
        "trigger": "on_targeted",
        "requires_target": False,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": "warded_shield",
                "formula": "1",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["reaction", "spell"],
    }
    acts["magic_missile"] = {
        "action_id": "magic_missile",
        "label": "Magic Missile (1st-Level, 3d4+3 Force)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [
            {
                "kind": "modify_pool",
                "target_scope": "target",
                "target_key": "hp",
                "formula": "-(roll('3d4') + 3)",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell", "attack"],
    }
    acts["guiding_bolt"] = {
        "action_id": "guiding_bolt",
        "label": "Guiding Bolt (1st-Level, 4d6 Radiant)",
        "category": "power",
        "resolution_id": "d20_guiding_bolt_attack",
        "requires": "@self.pools.spell_slots_1 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": True,
        "tags": ["action", "spell", "attack"],
    }
    acts["bless"] = {
        "action_id": "bless",
        "label": "Bless (1st-Level, +2 Attack)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "self",
                "target_key": "blessed",
                "formula": "10",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell"],
    }
    acts["entangle"] = {
        "action_id": "entangle",
        "label": "Entangle (1st-Level, Restrain)",
        "category": "power",
        "resolution_id": "d20_entangle_save",
        "requires": "@self.pools.spell_slots_1 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [],
        "preparable": True,
        "tags": ["action", "spell"],
    }
    acts["faerie_fire"] = {
        "action_id": "faerie_fire",
        "label": "Faerie Fire (1st-Level, -2 AC)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0 && exists(@target)",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "target",
                "target_key": "faerie_lit",
                "formula": "5",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell"],
    }
    acts["sleep_spell"] = {
        "action_id": "sleep_spell",
        "label": "Sleep (1st-Level, Slumber)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [
            {
                "kind": "add_condition",
                "target_scope": "target",
                "target_key": "asleep",
                "formula": "3",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell"],
    }
    acts["detect_magic"] = {
        "action_id": "detect_magic",
        "label": "Detect Magic (1st-Level Ritual)",
        "category": "power",
        "requires": "@self.pools.spell_slots_1 > 0",
        "pool_costs": {"spell_slots_1": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "emit_message",
                "target_scope": "self",
                "target_key": "detect_magic",
                "formula": "0",
                "forced": False,
            }
        ],
        "preparable": True,
        "tags": ["action", "spell"],
    }

    acts["lesser_restoration"] = {
        "action_id": "lesser_restoration",
        "label": "Lesser Restoration (2nd-Level Spell)",
        "category": "power",
        "requires": "@self.level >= 3 && @self.pools.spell_slots_2 > 0",
        "pool_costs": {"spell_slots_2": "1"},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [
            {
                "kind": "remove_condition",
                "target_scope": "self",
                "target_key": cid,
                "formula": "0",
                "forced": False,
            }
            for cid in (
                "blinded",
                "paralyzed",
                "poisoned",
                "frightened",
                "stunned",
                "incapacitated",
                "restrained",
                "asleep",
            )
        ],
        "preparable": True,
        "tags": ["action", "spell", "healing"],
    }
    acts["scorching_ray"] = {
        "action_id": "scorching_ray",
        "label": "Scorching Ray (2nd-Level, 6d6 Fire)",
        "category": "power",
        "resolution_id": "d20_scorching_ray",
        "requires": "@self.level >= 3 && @self.pools.spell_slots_2 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_2": "1"},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": True,
        "tags": ["action", "spell", "attack"],
    }
    acts["moonbeam"] = {
        "action_id": "moonbeam",
        "label": "Moonbeam (2nd-Level, 2d10 Radiant)",
        "category": "power",
        "resolution_id": "d20_moonbeam_save",
        "requires": "@self.level >= 3 && @self.pools.spell_slots_2 > 0 && exists(@target) && @target.pools.hp > 0",
        "pool_costs": {"spell_slots_2": "1"},
        "allow_reactions": False,
        "requires_target": True,
        "default_effects": [],
        "preparable": True,
        "tags": ["action", "spell"],
    }

    rs["forms"] = {
        "wild_shape_wolf": {
            "form_id": "wild_shape_wolf",
            "label": "Dire Wolf (Wild Shape)",
            "description": "SRD 5.1 beast form: STR 17, DEX 15, CON 15, 37 HP, Bite attack. Spells blocked while shifted.",
            "requires": "has_tag(@self, 'class:druid')",
            "pool_costs": {"wild_shape_uses": "1"},
            "property_mode": "replace_subset",
            "property_values": {"str_score": 17, "dex_score": 15, "con_score": 15},
            "property_deltas": {},
            "pool_policies": {
                "hp": {
                    "mode": "separate_form_pool",
                    "initial_formula": "37",
                    "max_formula": "37",
                    "overflow_to_base": True,
                    "auto_revert_on_zero": True,
                }
            },
            "action_mode": "merge",
            "granted_actions": ["bite_attack"],
            "blocked_tags": ["spell"],
            "granted_tags": ["wild_shape", "beast_form"],
            "gear_handling": "merge_into_form",
            "suppress_gear_auras": True,
            "default_duration_turns": 60,
            "size_category": "large",
        },
        "wild_shape_brown_bear": {
            "form_id": "wild_shape_brown_bear",
            "label": "Brown Bear (Wild Shape)",
            "description": "SRD 5.1 beast form: STR 19, DEX 10, CON 16, 34 HP, Bite & Claw attacks. Spells blocked while shifted.",
            "requires": "has_tag(@self, 'class:druid')",
            "pool_costs": {"wild_shape_uses": "1"},
            "property_mode": "replace_subset",
            "property_values": {"str_score": 19, "dex_score": 10, "con_score": 16},
            "property_deltas": {},
            "pool_policies": {
                "hp": {
                    "mode": "separate_form_pool",
                    "initial_formula": "34",
                    "max_formula": "34",
                    "overflow_to_base": True,
                    "auto_revert_on_zero": True,
                }
            },
            "action_mode": "merge",
            "granted_actions": ["bite_attack", "claw_attack"],
            "blocked_tags": ["spell"],
            "granted_tags": ["wild_shape", "beast_form"],
            "gear_handling": "merge_into_form",
            "suppress_gear_auras": True,
            "default_duration_turns": 60,
            "size_category": "large",
        },
    }
    rs["covert_ops"] = {
        "stealth": {
            "hide_action_ids": ["stealth_check"],
            "hidden_condition_ids": ["hidden"],
            "detection_action_ids": ["perception_check", "skill_check"],
            "awareness_levels": ["unaware", "suspected", "searching", "detected"],
            "detected_level": "detected",
            "unaware_level": "unaware",
            "visible_levels": [],
            "sensory_bypass_tags": {},
            "sync_hidden_condition_on_detect": True,
            "noisy_action_tags": ["attack", "spell"],
        }
    }
    rs["flow_config"]["preparation_limit_formula"] = (
        "max(1, max(@self.int_mod, @self.wis_mod, @self.cha_mod) + @self.level)"
    )
    rs["flow_config"]["recovery_tiers"]["long_rest"]["allows_capability_preparation"] = True

    creation: dict[str, Any] = {
        "starting_pools": {"hp": 10, "hit_dice": 1, "reaction_token": 1, "xp": 0},
        "steps": [
            {
                "kind": "point_buy_pool",
                "step_id": "ability_point_buy",
                "label": "27-Point Ability Score Buy",
                "target_properties": [
                    "str_score",
                    "dex_score",
                    "con_score",
                    "int_score",
                    "wis_score",
                    "cha_score",
                ],
                "budget_points": 27,
                "base_value": 8,
                "min_score": 8,
                "max_score": 15,
                "cost_table": {
                    "8": 0,
                    "9": 1,
                    "10": 2,
                    "11": 3,
                    "12": 4,
                    "13": 5,
                    "14": 7,
                    "15": 9,
                },
            },
            {
                "kind": "package_pick",
                "step_id": "class_selection",
                "label": "SRD 5.1 Class Selection",
                "options": [
                    {
                        "option_id": "barbarian",
                        "label": "Barbarian",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                            "rage_uses": 2,
                        },
                        "granted_tags": [
                            "class:barbarian",
                            "martial",
                            "save_prof:str",
                            "save_prof:con",
                            "skill_prof:athletics",
                            "skill_prof:survival",
                        ],
                        "granted_actions": ["melee_strike", "shove_prone", "barbarian_rage"],
                        "starting_prepared_actions": [],
                    },
                    {
                        "option_id": "bard",
                        "label": "Bard",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 2,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                            "bardic_inspiration": 2,
                        },
                        "granted_tags": [
                            "class:bard",
                            "spellcaster",
                            "save_prof:dex",
                            "save_prof:cha",
                            "skill_prof:persuasion",
                            "skill_prof:performance",
                        ],
                        "granted_actions": [
                            "melee_strike",
                            "bardic_inspire",
                            "cure_wounds",
                            "faerie_fire",
                            "sleep_spell",
                        ],
                        "starting_prepared_actions": ["cure_wounds", "faerie_fire", "sleep_spell"],
                    },
                    {
                        "option_id": "cleric",
                        "label": "Cleric",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 2,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:cleric",
                            "spellcaster",
                            "prepares_capabilities",
                            "save_prof:wis",
                            "save_prof:cha",
                            "skill_prof:medicine",
                            "skill_prof:religion",
                        ],
                        "granted_actions": [
                            "melee_strike",
                            "sacred_flame",
                            "cure_wounds",
                            "guiding_bolt",
                            "bless",
                            "detect_magic",
                        ],
                        "starting_prepared_actions": ["cure_wounds", "guiding_bolt", "bless"],
                    },
                    {
                        "option_id": "druid",
                        "label": "Druid",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 2,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                            "wild_shape_uses": 2,
                        },
                        "granted_tags": [
                            "class:druid",
                            "spellcaster",
                            "prepares_capabilities",
                            "save_prof:int",
                            "save_prof:wis",
                            "skill_prof:nature",
                            "skill_prof:animal_handling",
                        ],
                        "granted_actions": [
                            "melee_strike",
                            "produce_flame",
                            "cure_wounds",
                            "entangle",
                            "faerie_fire",
                            "detect_magic",
                        ],
                        "starting_prepared_actions": ["cure_wounds", "entangle", "faerie_fire"],
                    },
                    {
                        "option_id": "fighter",
                        "label": "Fighter",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 1,
                        },
                        "granted_tags": [
                            "class:fighter",
                            "martial",
                            "save_prof:str",
                            "save_prof:con",
                            "skill_prof:athletics",
                            "skill_prof:perception",
                        ],
                        "granted_actions": [
                            "melee_strike",
                            "ranged_attack",
                            "shove_prone",
                            "second_wind",
                        ],
                        "starting_prepared_actions": [],
                    },
                    {
                        "option_id": "monk",
                        "label": "Monk",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:monk",
                            "martial",
                            "save_prof:str",
                            "save_prof:dex",
                            "skill_prof:acrobatics",
                            "skill_prof:stealth",
                        ],
                        "granted_actions": ["melee_strike", "stealth_check"],
                        "starting_prepared_actions": [],
                    },
                    {
                        "option_id": "paladin",
                        "label": "Paladin",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                            "lay_on_hands_pool": 5,
                        },
                        "granted_tags": [
                            "class:paladin",
                            "martial",
                            "prepares_capabilities",
                            "save_prof:wis",
                            "save_prof:cha",
                            "skill_prof:athletics",
                            "skill_prof:religion",
                        ],
                        "granted_actions": ["melee_strike", "shove_prone", "lay_on_hands", "bless"],
                        "starting_prepared_actions": ["bless"],
                    },
                    {
                        "option_id": "ranger",
                        "label": "Ranger",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:ranger",
                            "martial",
                            "save_prof:str",
                            "save_prof:dex",
                            "skill_prof:survival",
                            "skill_prof:stealth",
                        ],
                        "granted_actions": ["melee_strike", "ranged_attack", "stealth_check"],
                        "starting_prepared_actions": [],
                    },
                    {
                        "option_id": "rogue",
                        "label": "Rogue",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 0,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:rogue",
                            "sneak_attack",
                            "expertise:stealth",
                            "save_prof:dex",
                            "save_prof:int",
                            "skill_prof:stealth",
                            "skill_prof:sleight_of_hand",
                        ],
                        "granted_actions": [
                            "melee_strike",
                            "ranged_attack",
                            "sneak_attack",
                            "stealth_check",
                        ],
                        "starting_prepared_actions": [],
                    },
                    {
                        "option_id": "sorcerer",
                        "label": "Sorcerer",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 2,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:sorcerer",
                            "spellcaster",
                            "save_prof:con",
                            "save_prof:cha",
                            "skill_prof:arcana",
                            "skill_prof:persuasion",
                        ],
                        "granted_actions": [
                            "fire_bolt",
                            "magic_missile",
                            "ward_shield",
                            "sleep_spell",
                        ],
                        "starting_prepared_actions": ["magic_missile", "ward_shield"],
                    },
                    {
                        "option_id": "warlock",
                        "label": "Warlock",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 1,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                        },
                        "granted_tags": [
                            "class:warlock",
                            "spellcaster",
                            "pact_magic",
                            "save_prof:wis",
                            "save_prof:cha",
                            "skill_prof:arcana",
                            "skill_prof:deception",
                        ],
                        "granted_actions": [
                            "eldritch_blast",
                            "melee_strike",
                            "faerie_fire",
                            "detect_magic",
                        ],
                        "starting_prepared_actions": ["faerie_fire"],
                    },
                    {
                        "option_id": "wizard",
                        "label": "Wizard",
                        "requires": "true",
                        "property_bonuses": {},
                        "property_sets": {},
                        "pool_sets": {
                            "spell_slots_1": 2,
                            "spell_slots_2": 0,
                            "second_wind_uses": 0,
                            "arcane_recovery_uses": 1,
                        },
                        "granted_tags": [
                            "class:wizard",
                            "spellcaster",
                            "prepares_capabilities",
                            "save_prof:int",
                            "save_prof:wis",
                            "skill_prof:arcana",
                            "skill_prof:investigation",
                        ],
                        "granted_actions": [
                            "fire_bolt",
                            "arcane_recovery",
                            "magic_missile",
                            "ward_shield",
                            "detect_magic",
                            "sleep_spell",
                        ],
                        "starting_prepared_actions": [
                            "magic_missile",
                            "ward_shield",
                            "detect_magic",
                        ],
                    },
                ],
            },
            {
                "kind": "package_pick",
                "step_id": "background_selection",
                "label": "SRD 5.1 Background",
                "options": [
                    {
                        "option_id": "soldier",
                        "label": "Soldier",
                        "requires": "true",
                        "granted_tags": [
                            "background:soldier",
                            "skill_prof:athletics",
                            "skill_prof:intimidation",
                        ],
                    },
                    {
                        "option_id": "acolyte",
                        "label": "Acolyte",
                        "requires": "true",
                        "granted_tags": [
                            "background:acolyte",
                            "skill_prof:insight",
                            "skill_prof:religion",
                        ],
                    },
                    {
                        "option_id": "criminal",
                        "label": "Criminal",
                        "requires": "true",
                        "granted_tags": [
                            "background:criminal",
                            "skill_prof:deception",
                            "skill_prof:stealth",
                        ],
                    },
                    {
                        "option_id": "sage",
                        "label": "Sage",
                        "requires": "true",
                        "granted_tags": [
                            "background:sage",
                            "skill_prof:arcana",
                            "skill_prof:history",
                        ],
                    },
                    {
                        "option_id": "folk_hero",
                        "label": "Folk Hero",
                        "requires": "true",
                        "granted_tags": [
                            "background:folk_hero",
                            "skill_prof:animal_handling",
                            "skill_prof:survival",
                        ],
                    },
                    {
                        "option_id": "noble",
                        "label": "Noble",
                        "requires": "true",
                        "granted_tags": [
                            "background:noble",
                            "skill_prof:history",
                            "skill_prof:persuasion",
                        ],
                    },
                ],
            },
            {
                "kind": "package_pick",
                "step_id": "ancestry_selection",
                "label": "SRD 5.1 Ancestry / Species",
                "options": [
                    {
                        "option_id": "human",
                        "label": "Human",
                        "requires": "true",
                        "property_bonuses": {
                            "str_score": 1,
                            "dex_score": 1,
                            "con_score": 1,
                            "int_score": 1,
                            "wis_score": 1,
                            "cha_score": 1,
                        },
                        "granted_tags": ["ancestry:human"],
                    },
                    {
                        "option_id": "elf",
                        "label": "Elf",
                        "requires": "true",
                        "property_bonuses": {"dex_score": 2, "wis_score": 1},
                        "granted_tags": ["ancestry:elf", "darkvision", "skill_prof:perception"],
                    },
                    {
                        "option_id": "dwarf",
                        "label": "Dwarf",
                        "requires": "true",
                        "property_bonuses": {"con_score": 2, "str_score": 1},
                        "granted_tags": ["ancestry:dwarf", "darkvision"],
                    },
                    {
                        "option_id": "halfling",
                        "label": "Halfling",
                        "requires": "true",
                        "property_bonuses": {"dex_score": 2, "cha_score": 1},
                        "granted_tags": ["ancestry:halfling", "lucky"],
                    },
                    {
                        "option_id": "dragonborn",
                        "label": "Dragonborn",
                        "requires": "true",
                        "property_bonuses": {"str_score": 2, "cha_score": 1},
                        "granted_tags": ["ancestry:dragonborn"],
                    },
                    {
                        "option_id": "tiefling",
                        "label": "Tiefling",
                        "requires": "true",
                        "property_bonuses": {"cha_score": 2, "int_score": 1},
                        "granted_tags": ["ancestry:tiefling", "darkvision"],
                    },
                ],
            },
        ],
    }

    for tier in adv["level_up"]["tiers"]:
        if tier["tier"] == 3:
            tier["pool_max_bonuses"] = {"hp": 6}
        if tier["tier"] == 4:
            tier["property_bonuses"] = {"level": 1}

    subclass_actions = {
        "battle_master": ["action_surge"],
        "champion": ["action_surge"],
        "berserker": ["barbarian_rage"],
        "lore": ["detect_magic"],
        "life": ["lesser_restoration", "channel_divinity_preserve"],
        "land": ["moonbeam"],
        "open-hand": ["flurry_of_blows"],
        "devotion": ["channel_divinity_preserve"],
        "hunter": ["ranged_attack"],
        "thief": ["sleight_of_hand_check"],
        "draconic": ["scorching_ray"],
        "fiend": ["scorching_ray"],
        "evocation": ["scorching_ray"],
    }
    for arch in adv["level_up"]["archetype_options"]:
        if arch["option_id"] in subclass_actions:
            arch["granted_actions"] = subclass_actions[arch["option_id"]]
    return rs, creation, adv


def apply_grimdark_d100_overlay(
    rs: dict[str, Any],
    creation: dict[str, Any],
    adv: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Upgrade compiled BRP ORC dicts with all 11 skills, stealth, dodge & psychoanalysis."""
    rs["manifest"]["description"] = (
        "Basic Roleplaying Universal Game Engine (ORC License) table-ready investigative horror "
        "ruleset with all 11 skill actions, stealth covert ops, dodge defense, first aid vs "
        "psychoanalysis, Sanity checks, and usage-driven skill ticks."
    )
    prims = list(rs["declared_primitives"])
    if "stealth" not in prims:
        prims.append("stealth")
    rs["declared_primitives"] = prims

    res = rs["resolutions"]
    res["d100_stealth_roll"] = {
        "mech_id": "d100_stealth_roll",
        "label": "BRP Stealth Roll-Under",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.stealth",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "hidden",
                "label": "Hidden in Darkness",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "hidden",
                        "formula": "2",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "spotted",
                "label": "Spotted",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_persuade_roll"] = {
        "mech_id": "d100_persuade_roll",
        "label": "BRP Persuade Roll-Under",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.persuade",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "success",
                "label": "Persuaded",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [],
            },
            {
                "tier_id": "failure",
                "label": "Unconvinced",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_listen_roll"] = {
        "mech_id": "d100_listen_roll",
        "label": "BRP Listen Roll-Under",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.listen",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "success",
                "label": "Heard Telling Clue",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "clues_uncovered",
                        "formula": "1",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "failure",
                "label": "Only Wind & Surf",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_melee_weapon_roll"] = {
        "mech_id": "d100_melee_weapon_roll",
        "label": "BRP Melee Weapon Roll-Under",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.melee_weapon",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "critical",
                "label": "Critical Strike",
                "condition": "@roll.total <= max(1, floor(@roll.target / 20))",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, (exists(@self.equipped.main_hand.damage_die) ? (roll(@self.equipped.main_hand.damage_die) * 2) : roll('2d6')) - @target.armor_class)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "hit",
                "label": "Hit",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-max(1, (exists(@self.equipped.main_hand.damage_die) ? roll(@self.equipped.main_hand.damage_die) : roll('1d6')) - @target.armor_class)",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "miss",
                "label": "Miss",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_dodge_roll"] = {
        "mech_id": "d100_dodge_roll",
        "label": "BRP Dodge Roll-Under",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.dodge",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "evaded",
                "label": "Evaded Blow (+2 Protection)",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "evasive",
                        "formula": "1",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "failed",
                "label": "Failed to Evade",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_library_roll"] = {
        "mech_id": "d100_library_roll",
        "label": "BRP Library Use / Research",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "@self.library_use",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "success",
                "label": "Found Key Reference",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "clues_uncovered",
                        "formula": "1",
                        "forced": False,
                    }
                ],
            },
            {
                "tier_id": "failure",
                "label": "Dead End",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }
    res["d100_psychoanalysis_roll"] = {
        "mech_id": "d100_psychoanalysis_roll",
        "label": "BRP Psychoanalysis / Composure",
        "randomizer": _d20_rand("1d100"),
        "modifier_formula": "0",
        "target_formula": "max(@self.persuade, @self.mind_pct)",
        "resolution_mode": "standard",
        "tiers": [
            {
                "tier_id": "calmed",
                "label": "Restored Composure",
                "condition": "@roll.total <= @roll.target",
                "outcome_kind": "success",
                "effects": [
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "shaken",
                        "formula": "0",
                        "forced": False,
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "temporary_insanity",
                        "formula": "0",
                        "forced": False,
                    },
                ],
            },
            {
                "tier_id": "failed",
                "label": "Failed to Steady Nerves",
                "condition": "true",
                "outcome_kind": "failure",
                "effects": [],
            },
        ],
    }

    conds = rs["conditions"]
    conds["hidden"] = {
        "condition_id": "hidden",
        "label": "Hidden",
        "description": "Out of sight in shadow or coastal fog.",
        "property_modifiers": {},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 2,
        "visual_priority": 1,
    }
    conds["evasive"] = {
        "condition_id": "evasive",
        "label": "Evasive (+2 Armor)",
        "description": "Ducking aside from an incoming blow (+2 effective protection).",
        "property_modifiers": {"armor_class": "2"},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 1,
        "visual_priority": 1,
    }

    acts = rs["actions"]
    acts["first_aid_treat"]["default_effects"] = [
        {
            "kind": "remove_condition",
            "target_scope": "self",
            "target_key": "major_wound",
            "formula": "0",
            "forced": False,
        },
        {
            "kind": "remove_condition",
            "target_scope": "self",
            "target_key": "unconscious",
            "formula": "0",
            "forced": False,
        },
    ]
    acts["dodge_reaction"] = {
        "action_id": "dodge_reaction",
        "label": "Dodge Incoming Blow",
        "category": "reaction",
        "resolution_id": "d100_dodge_roll",
        "requires": "true",
        "pool_costs": {"fatigue": "0"},
        "allow_reactions": False,
        "trigger": "on_targeted",
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["reaction", "defense"],
    }
    acts["stealth_roll"] = {
        "action_id": "stealth_roll",
        "label": "Stealth (Slip Unseen)",
        "category": "action",
        "resolution_id": "d100_stealth_roll",
        "requires": "true",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "stealth"],
    }
    acts["persuade_roll"] = {
        "action_id": "persuade_roll",
        "label": "Persuade (Parley / Negotiate)",
        "category": "action",
        "resolution_id": "d100_persuade_roll",
        "requires": "true",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "social"],
    }
    acts["listen_roll"] = {
        "action_id": "listen_roll",
        "label": "Listen (Detect Sounds)",
        "category": "action",
        "resolution_id": "d100_listen_roll",
        "requires": "true",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["investigation"],
    }
    acts["melee_weapon_attack"] = {
        "action_id": "melee_weapon_attack",
        "label": "Melee Weapon Strike",
        "category": "action",
        "resolution_id": "d100_melee_weapon_roll",
        "requires": "exists(@target) && @target.pools.hp > 0",
        "pool_costs": {},
        "allow_reactions": True,
        "requires_target": True,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "combat"],
    }
    acts["library_research"] = {
        "action_id": "library_research",
        "label": "Research / Library Use",
        "category": "action",
        "resolution_id": "d100_library_roll",
        "requires": "true",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["investigation"],
    }
    acts["psychoanalysis_calm"] = {
        "action_id": "psychoanalysis_calm",
        "label": "Psychoanalysis (Restore Composure)",
        "category": "action",
        "resolution_id": "d100_psychoanalysis_roll",
        "requires": "true",
        "pool_costs": {},
        "allow_reactions": False,
        "requires_target": False,
        "default_effects": [],
        "preparable": False,
        "tags": ["action", "healing"],
    }

    rs["covert_ops"] = {
        "stealth": {
            "hide_action_ids": ["stealth_roll"],
            "hidden_condition_ids": ["hidden"],
            "detection_action_ids": ["investigate_clue", "listen_roll"],
            "awareness_levels": ["unaware", "suspected", "searching", "detected"],
            "detected_level": "detected",
            "unaware_level": "unaware",
            "visible_levels": [],
            "sensory_bypass_tags": {},
            "sync_hidden_condition_on_detect": True,
            "noisy_action_tags": ["combat"],
        }
    }
    prof_actions = {
        "private_investigator": [
            "investigate_clue",
            "firearms_shot",
            "listen_roll",
            "stealth_roll",
        ],
        "antiquarian": ["library_research", "occult_research", "investigate_clue"],
        "doctor": ["first_aid_treat", "psychoanalysis_calm", "library_research"],
        "occultist": ["occult_research", "library_research", "witness_horror"],
        "scholar": ["library_research", "persuade_roll", "investigate_clue"],
        "soldier": ["firearms_shot", "melee_weapon_attack", "brawl_attack", "dodge_reaction"],
        "journalist": ["persuade_roll", "listen_roll", "library_research"],
    }
    for step in creation["steps"]:
        if step["step_id"] == "profession_pick":
            for opt in step["options"]:
                if opt["option_id"] in prof_actions:
                    opt["granted_actions"] = prof_actions[opt["option_id"]]
    return rs, creation, adv


def apply_narrative_2d6_overlay(
    rs: dict[str, Any],
    creation: dict[str, Any],
    adv: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Upgrade compiled Blades SRD dicts with all 12 actions, 3 covert pillars & inventory."""
    rs["manifest"]["description"] = (
        "Blades in the Dark SRD (CC-BY-3.0) table-ready ruleset with all 12 action ratings, "
        "zero-dice 2kl1 pools, all 3 covert ops pillars (stealth, theft, disguise), abstract "
        "load inventory, Stress & Trauma, Harm levels, and playbook-gated special abilities."
    )
    prims = list(rs["declared_primitives"])
    for p in ("stealth", "theft", "disguise"):
        if p not in prims:
            prims.append(p)
    rs["declared_primitives"] = prims

    res = rs["resolutions"]
    for rating, label in (
        ("hunt", "Hunt"),
        ("survey", "Survey"),
        ("finesse", "Finesse"),
        ("wreck", "Wreck"),
        ("command", "Command"),
        ("consort", "Consort"),
    ):
        mid = f"fitd_{rating}_roll"
        res[mid] = {
            "mech_id": mid,
            "label": f"FitD {label} Action Roll",
            "randomizer": _fitd_rand(rating),
            "modifier_formula": "0",
            "resolution_mode": "standard",
            "tiers": _fitd_tiers(),
        }
    res["fitd_shadow_prowl"] = {
        "mech_id": "fitd_shadow_prowl",
        "label": "FitD Shadow Prowl (Slip Unseen)",
        "randomizer": _fitd_rand("prowl"),
        "modifier_formula": "0",
        "resolution_mode": "standard",
        "tiers": _fitd_tiers(extra_success_cond="unseen"),
    }
    res["fitd_disguise_sway"] = {
        "mech_id": "fitd_disguise_sway",
        "label": "FitD Disguise Sway (Assume Cover)",
        "randomizer": _fitd_rand("sway"),
        "modifier_formula": "0",
        "resolution_mode": "standard",
        "tiers": _fitd_tiers(extra_success_cond="in_disguise"),
    }

    conds = rs["conditions"]
    conds["unseen"] = {
        "condition_id": "unseen",
        "label": "Unseen",
        "description": "Hidden in smoke, shadow, or blind spots.",
        "property_modifiers": {},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 2,
        "visual_priority": 1,
    }
    conds["in_disguise"] = {
        "condition_id": "in_disguise",
        "label": "In Disguise",
        "description": "Wearing a convincing cover identity.",
        "property_modifiers": {},
        "blocks_tags": [],
        "capability_blocks": [],
        "persistent_flag": False,
        "default_duration_turns": 4,
        "visual_priority": 1,
    }

    acts = rs["actions"]
    for action_id, label, mech_id, tags in (
        ("hunt_action", "Hunt (Track & Aim)", "fitd_hunt_roll", ["action", "insight"]),
        ("survey_action", "Survey (Scout & Spot)", "fitd_survey_roll", ["action", "insight"]),
        (
            "finesse_action",
            "Finesse (Sleight & Misdirect)",
            "fitd_finesse_roll",
            ["action", "prowess"],
        ),
        (
            "wreck_action",
            "Wreck (Smash & Sabotage)",
            "fitd_wreck_roll",
            ["action", "prowess", "loud"],
        ),
        (
            "command_action",
            "Command (Compel & Intimidate)",
            "fitd_command_roll",
            ["action", "social", "resolve", "loud"],
        ),
        (
            "consort_action",
            "Consort (Socialize & Network)",
            "fitd_consort_roll",
            ["action", "social", "resolve"],
        ),
        (
            "slip_into_shadows",
            "Slip into Shadows (Stealth)",
            "fitd_shadow_prowl",
            ["action", "stealth", "prowess"],
        ),
        (
            "assume_disguise",
            "Assume Disguise (Cover Persona)",
            "fitd_disguise_sway",
            ["action", "disguise", "social"],
        ),
        (
            "pickpocket_or_lift",
            "Lift / Pickpocket (Theft)",
            "fitd_finesse_roll",
            ["action", "theft", "prowess"],
        ),
    ):
        acts[action_id] = {
            "action_id": action_id,
            "label": label,
            "category": "action",
            "resolution_id": mech_id,
            "requires": "true",
            "pool_costs": {},
            "allow_reactions": False,
            "requires_target": False,
            "default_effects": [],
            "preparable": False,
            "tags": tags,
        }

    if "push_yourself" in acts:
        acts["push_yourself"]["pool_costs"] = {}
        py_effs = [
            e
            for e in acts["push_yourself"].get("default_effects", [])
            if not (e.get("kind") == "modify_pool" and e.get("target_key") == "stress")
        ]
        py_effs.insert(
            0,
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "stress",
                "formula": "2",
                "forced": False,
            },
        )
        acts["push_yourself"]["default_effects"] = py_effs

    for aid, label, pb, cond, stress_cost, clock_key, clock_delta in (
        (
            "ghost_veil",
            "Ghost Veil (Lurk, +2 Stress)",
            "lurk",
            "unseen",
            "2",
            "heist_progress",
            "1",
        ),
        (
            "alchemical_bomb",
            "Alchemical Flash (Leech, +2 Stress)",
            "leech",
            "unseen",
            "2",
            "heist_progress",
            "2",
        ),
        (
            "cloak_and_dagger",
            "Cloak & Dagger (Slide, +1 Stress)",
            "slide",
            "in_disguise",
            "1",
            "heist_progress",
            "1",
        ),
        (
            "battleborn",
            "Battleborn (Cutter, +1 Stress)",
            "cutter",
            "resisted_harm",
            "1",
            "heist_progress",
            "1",
        ),
        (
            "sharpshooter",
            "Sharpshooter (Hound, +1 Stress)",
            "hound",
            None,
            "1",
            "heist_progress",
            "2",
        ),
        ("foresight", "Foresight (Spider, +2 Stress)", "spider", None, "2", "heist_progress", "2"),
        (
            "compel_ghost",
            "Compel Spirit (Whisper, +2 Stress)",
            "whisper",
            None,
            "2",
            "heist_progress",
            "2",
        ),
    ):
        effects: list[dict[str, Any]] = [
            {
                "kind": "modify_pool",
                "target_scope": "self",
                "target_key": "stress",
                "formula": stress_cost,
                "forced": False,
            },
            {
                "kind": "advance_clock",
                "target_scope": "scene",
                "target_key": clock_key,
                "formula": clock_delta,
                "forced": False,
            },
        ]
        if cond is not None:
            effects.append(
                {
                    "kind": "add_condition",
                    "target_scope": "self",
                    "target_key": cond,
                    "formula": "1",
                    "forced": False,
                }
            )
        acts[aid] = {
            "action_id": aid,
            "label": label,
            "category": "action",
            "requires": f"has_tag(@self, 'playbook:{pb}') && @self.pools.stress <= {9 - int(stress_cost)}",
            "pool_costs": {},
            "allow_reactions": False,
            "requires_target": False,
            "default_effects": effects,
            "preparable": False,
            "tags": ["action", "playbook_ability"],
        }

    rs["covert_ops"] = {
        "stealth": {
            "hide_action_ids": ["slip_into_shadows", "infiltrate_action"],
            "hidden_condition_ids": ["unseen"],
            "detection_action_ids": ["survey_action"],
            "awareness_levels": ["unaware", "suspected", "searching", "detected"],
            "detected_level": "detected",
            "unaware_level": "unaware",
            "visible_levels": [],
            "sensory_bypass_tags": {},
            "sync_hidden_condition_on_detect": True,
            "noisy_action_tags": ["loud", "combat"],
        },
        "theft": {
            "steal_action_ids": ["pickpocket_or_lift", "finesse_action"],
            "plant_action_ids": ["finesse_action"],
            "lockpick_action_ids": ["tinker_action"],
            "stolen_tag": "stolen",
            "planted_tag": "planted",
            "contraband_tag": "contraband",
            "default_notice_delay_turns": 2,
        },
        "disguise": {
            "disguise_action_ids": ["assume_disguise"],
            "scrutiny_action_ids": ["survey_action", "study_action"],
            "disguised_condition_ids": ["in_disguise"],
            "requires_voice_modulation_for_speech": False,
            "default_don_duration_seconds": 60,
            "default_doff_duration_seconds": 30,
            "source_don_durations_seconds": {},
        },
    }
    rs["inventory_config"] = {
        "attachment_nodes": ["main_hand", "off_hand", "worn_armor", "head", "neck", "belt", "pack"],
        "layer_order": [
            "base_skin",
            "underlayer",
            "clothing",
            "overlayer",
            "protective_armor",
            "accessories",
        ],
        "body_locations": ["head", "torso", "arms", "hands", "legs", "feet"],
        "slot_aliases": {"worn_armor": ["protective_armor", "torso"]},
    }
    pb_actions = {
        "cutter": ["skirmish_action", "command_action", "battleborn"],
        "hound": ["hunt_action", "survey_action", "sharpshooter"],
        "leech": ["tinker_action", "wreck_action", "alchemical_bomb"],
        "lurk": ["infiltrate_action", "slip_into_shadows", "pickpocket_or_lift", "ghost_veil"],
        "slide": ["sway_action", "consort_action", "assume_disguise", "cloak_and_dagger"],
        "spider": ["consort_action", "study_action", "foresight"],
        "whisper": ["attune_action", "study_action", "compel_ghost"],
    }
    for step in creation["steps"]:
        if step["step_id"] == "playbook_pick":
            for opt in step["options"]:
                if opt["option_id"] in pb_actions:
                    opt["granted_actions"] = pb_actions[opt["option_id"]]
    return rs, creation, adv
