#!/usr/bin/env python3
"""Live and offline verifiable ingestion pipeline for the 3 showcase public SRDs.

Ingests and compiles:
1. classic_d20_fantasy -> System Reference Document 5.1 (CC-BY-4.0, 5e-bits JSON)
2. grimdark_d100_investigative -> Basic Roleplaying: Universal Game Engine (ORC License)
3. narrative_2d6_clocks -> Blades in the Dark SRD (CC-BY-3.0)

Usage (from backend/):
  .venv/bin/python ../tools/ingest_showcase_srds.py --live
  .venv/bin/python ../tools/ingest_showcase_srds.py --verify-offline
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
TOOLS_DIR = REPO_ROOT / "tools"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from showcase_srd_overlays import (  # noqa: E402
    apply_classic_d20_overlay,
    apply_grimdark_d100_overlay,
    apply_narrative_2d6_overlay,
)

from app.ingestion import (  # noqa: E402
    CompendiumCategory,
    CompendiumEntry,
    CompendiumIndex,
    PoliteFetchPolicy,
    PoliteUrlIngestor,
    extract_markdown_compendium_entries,
    import_ruleset_data,
    ingest_catalog_records,
    lint_ruleset_schema,
    parse_markdown,
)
from app.ruleset_vm import (  # noqa: E402
    AdvancementGraphSpec,
    CreationGraphSpec,
    RulesetSchema,
)

SHOWCASE_DIR = REPO_ROOT / "sample_rulesets" / "showcase"

SRD51_BASE_URL = "https://raw.githubusercontent.com/5e-bits/5e-database/main/src/2014/en"
SRD51_FILES: tuple[str, ...] = (
    "5e-SRD-Ability-Scores.json",
    "5e-SRD-Classes.json",
    "5e-SRD-Conditions.json",
    "5e-SRD-Equipment.json",
    "5e-SRD-Monsters.json",
    "5e-SRD-Rule-Sections.json",
    "5e-SRD-Skills.json",
    "5e-SRD-Spells.json",
    "5e-SRD-Subclasses.json",
)
BRP_ORC_URL = (
    "https://raw.githubusercontent.com/raleel/basic-roleplaying-UGE/main/BRP%20UGE%20ORC.md"
)
BITD_SRD_URL = (
    "https://raw.githubusercontent.com/amazingrando/blades-in-the-dark-srd-content/"
    "main/Blades-in-the-Dark-SRD.md"
)

SRD51_ATTRIBUTION = (
    'This work includes material taken from the System Reference Document 5.1 ("SRD 5.1") '
    "by Wizards of the Coast LLC and available at "
    "https://dnd.wizards.com/resources/systems-reference-document. "
    "The SRD 5.1 is licensed under the Creative Commons Attribution 4.0 International License "
    "available at https://creativecommons.org/licenses/by/4.0/legalcode."
)

BRP_ORC_ATTRIBUTION = (
    "This product includes material from Basic Roleplaying: Universal Game Engine SRD "
    "(ORC Edition) published by Chaosium Inc., licensed under the ORC License "
    "(https://paizo.com/orclicense)."
)

BITD_ATTRIBUTION = (
    "This work is based on Blades in the Dark (found at http://www.bladesinthedark.com/), "
    "product of One Seven Design, developed and authored by John Harper, and licensed for our "
    "use under the Creative Commons Attribution 3.0 Unported license "
    "(http://creativecommons.org/licenses/by/3.0/)."
)


def _fetch_live_sources() -> dict[str, dict[str, Any]]:
    """Fetch all public SRD source files politely with SSRF & SHA-256 verification."""
    ingestor = PoliteUrlIngestor(
        PoliteFetchPolicy(
            min_delay_seconds=0.15,
            max_delay_seconds=0.35,
            jitter_seconds=0.05,
            max_response_bytes=15 * 1024 * 1024,
        )
    )
    urls: list[tuple[str, str]] = [
        (f"srd51:{fname}", f"{SRD51_BASE_URL}/{fname}") for fname in SRD51_FILES
    ]
    urls.append(("brp_orc:md", BRP_ORC_URL))
    urls.append(("bitd_srd:md", BITD_SRD_URL))

    fetched: dict[str, dict[str, Any]] = {}
    for idx, (key, url) in enumerate(urls):
        resp = ingestor._fetch_one_page_polite(url, apply_delay=idx > 0)
        if resp.status_code != 200:
            raise RuntimeError(f"Failed fetching {url}: HTTP {resp.status_code}")
        sha256 = hashlib.sha256(resp.body).hexdigest()
        fetched[key] = {
            "url": url,
            "bytes": len(resp.body),
            "sha256": sha256,
            "body": resp.body,
        }
    return fetched


def _decode_json_records(payload: bytes) -> list[dict[str, object]]:
    raw = json.loads(payload.decode("utf-8"))
    if not isinstance(raw, list):
        raise ValueError("Expected JSON list payload from SRD endpoint")
    return [dict(item) for item in raw if isinstance(item, Mapping)]


def _build_classic_d20_package(
    fetched: Mapping[str, Mapping[str, Any]],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    list[CompendiumEntry],
    dict[str, Any],
]:
    """Compile SRD 5.1 (CC-BY-4.0) JSON catalogs into classic_d20_fantasy package."""
    ability_recs = _decode_json_records(fetched["srd51:5e-SRD-Ability-Scores.json"]["body"])
    class_recs = _decode_json_records(fetched["srd51:5e-SRD-Classes.json"]["body"])
    condition_recs = _decode_json_records(fetched["srd51:5e-SRD-Conditions.json"]["body"])
    equip_recs = _decode_json_records(fetched["srd51:5e-SRD-Equipment.json"]["body"])
    monster_recs = _decode_json_records(fetched["srd51:5e-SRD-Monsters.json"]["body"])
    rule_recs = _decode_json_records(fetched["srd51:5e-SRD-Rule-Sections.json"]["body"])
    skill_recs = _decode_json_records(fetched["srd51:5e-SRD-Skills.json"]["body"])
    spell_recs = _decode_json_records(fetched["srd51:5e-SRD-Spells.json"]["body"])
    subclass_recs = _decode_json_records(fetched["srd51:5e-SRD-Subclasses.json"]["body"])

    # Ingest compendium entries across SRD 5.1 domains using ingest_catalog_records
    filtered_spells = [
        rec for rec in spell_recs if isinstance(rec.get("level"), int) and int(rec["level"]) <= 3
    ]
    filtered_monsters = [
        rec
        for rec in monster_recs
        if isinstance(rec.get("challenge_rating"), (int, float))
        and float(rec["challenge_rating"]) <= 6.0
    ]

    compendium: list[CompendiumEntry] = []
    compendium.extend(
        ingest_catalog_records(
            ability_recs,
            category="rule_note",
            source_name="SRD 5.1 Ability Scores",
            source_url=str(fetched["srd51:5e-SRD-Ability-Scores.json"]["url"]),
            structured_keys=("full_name", "skills"),
            tags=("srd51", "ability_score"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            class_recs,
            category="rule_note",
            source_name="SRD 5.1 Classes",
            source_url=str(fetched["srd51:5e-SRD-Classes.json"]["url"]),
            structured_keys=("hit_die", "saving_throws", "spellcasting"),
            tags=("srd51", "class"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            condition_recs,
            category="condition",
            source_name="SRD 5.1 Conditions",
            source_url=str(fetched["srd51:5e-SRD-Conditions.json"]["url"]),
            tags=("srd51", "condition"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            equip_recs,
            category="item",
            source_name="SRD 5.1 Equipment",
            source_url=str(fetched["srd51:5e-SRD-Equipment.json"]["url"]),
            structured_keys=(
                "equipment_category",
                "weapon_category",
                "damage",
                "armor_category",
                "armor_class",
                "cost",
                "weight",
                "properties",
            ),
            tags=("srd51", "equipment"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            skill_recs,
            category="action",
            source_name="SRD 5.1 Skills",
            source_url=str(fetched["srd51:5e-SRD-Skills.json"]["url"]),
            structured_keys=("ability_score",),
            tags=("srd51", "skill"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            filtered_spells,
            category="action",
            source_name="SRD 5.1 Spells",
            source_url=str(fetched["srd51:5e-SRD-Spells.json"]["url"]),
            structured_keys=(
                "level",
                "school",
                "casting_time",
                "range",
                "duration",
                "concentration",
                "ritual",
                "classes",
            ),
            tags=("srd51", "spell"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            filtered_monsters,
            category="creature",
            source_name="SRD 5.1 Monsters",
            source_url=str(fetched["srd51:5e-SRD-Monsters.json"]["url"]),
            structured_keys=(
                "size",
                "type",
                "armor_class",
                "hit_points",
                "hit_dice",
                "challenge_rating",
                "xp",
            ),
            tags=("srd51", "monster"),
        )
    )
    compendium.extend(
        ingest_catalog_records(
            rule_recs,
            category="rule_note",
            source_name="SRD 5.1 Rules",
            source_url=str(fetched["srd51:5e-SRD-Rule-Sections.json"]["url"]),
            tags=("srd51", "rules"),
        )
    )

    # Extract authentic SRD condition descriptions keyed by index
    cond_desc_by_id = {
        str(rec["index"]): "\n".join(str(line) for line in rec.get("desc", []) if line)
        for rec in condition_recs
        if isinstance(rec.get("index"), str)
    }

    conditions_map: dict[str, dict[str, Any]] = {}
    srd_condition_mods: dict[str, tuple[dict[str, str], tuple[str, ...]]] = {
        "blinded": ({"attack_bonus": "-2"}, ()),
        "frightened": ({"attack_bonus": "-2"}, ()),
        "incapacitated": ({}, ("action",)),
        "paralyzed": ({}, ("action", "reaction")),
        "poisoned": ({"attack_bonus": "-2"}, ()),
        "prone": ({"attack_bonus": "-2"}, ()),
        "restrained": ({"attack_bonus": "-2"}, ()),
        "stunned": ({}, ("action", "reaction")),
        "unconscious": ({}, ("action", "reaction")),
    }
    for cid in (
        "blinded",
        "frightened",
        "incapacitated",
        "paralyzed",
        "poisoned",
        "prone",
        "stunned",
        "unconscious",
    ):
        if cid in cond_desc_by_id:
            mods, blocked = srd_condition_mods.get(cid, ({}, ()))
            cap_blocks: list[str] = []
            if cid == "unconscious":
                cap_blocks = ["vocal", "somatic", "mental"]
            elif cid == "paralyzed":
                cap_blocks = ["vocal", "somatic"]
            entry: dict[str, Any] = {
                "condition_id": cid,
                "label": cid.replace("_", " ").title(),
                "description": cond_desc_by_id[cid],
                "property_modifiers": mods,
                "blocks_tags": list(blocked),
            }
            if cap_blocks:
                entry["capability_blocks"] = cap_blocks
            conditions_map[cid] = entry

    conditions_map.update(
        {
            "warded_shield": {
                "condition_id": "warded_shield",
                "label": "Arcane Shield (+4 AC)",
                "description": "An invisible barrier of magical force adds +4 to Armor Class.",
                "property_modifiers": {"armor_class": "4"},
                "default_duration_turns": 1,
            },
            "dying": {
                "condition_id": "dying",
                "label": "Dying (Unconscious at 0 HP)",
                "description": (
                    "Dropped to 0 hit points; requires death saving throws or stabilization."
                ),
                "blocks_tags": ["action", "reaction"],
                "capability_blocks": ["vocal", "somatic", "mental"],
                "alert_message": "CRITICAL: You are dying! Use 'use death_save' or seek aid.",
                "persistent_flag": True,
            },
            "stabilized": {
                "condition_id": "stabilized",
                "label": "Stabilized",
                "description": (
                    "Unconscious at 0 hit points but no longer making death saving throws."
                ),
            },
        }
    )

    unarmored_or_armored_ac = (
        "(exists(@self.equipped.worn_armor.ac_base) ? "
        "((exists(@self.equipped.worn_armor.dex_cap) && "
        "@self.equipped.worn_armor.dex_cap >= 0) ? "
        "(@self.equipped.worn_armor.ac_base + "
        "min(@self.dex_mod, @self.equipped.worn_armor.dex_cap)) : "
        "(@self.equipped.worn_armor.ac_base + @self.dex_mod)) : "
        "(10 + @self.dex_mod)) + "
        "(exists(@self.equipped.off_hand.ac_bonus) ? "
        "@self.equipped.off_hand.ac_bonus : 0)"
    )

    ruleset_data: dict[str, Any] = {
        "manifest": {
            "schema_version": "0.1.0",
            "package_type": "ruleset",
            "package_id": "classic_d20_fantasy",
            "name": "Classic d20 Fantasy (SRD 5.1)",
            "version": "0.6.0",
            "description": (
                "System Reference Document 5.1 (CC-BY-4.0) ruleset featuring d20 + modifier + "
                "proficiency, equipped weapon damage formulas, Armor Class, spell save DC, "
                "death saving throws, and short/long rest recovery."
            ),
            "authors": [
                "Wizards of the Coast LLC (SRD 5.1)",
                "Meddah Ingestion Pipeline",
            ],
            "license": "CC-BY-4.0",
        },
        "declared_primitives": [
            "d20_roll_over",
            "modifier_formula",
            "spell_save_dc",
            "death_saves",
            "round_initiative",
            "equipped_weapon_damage",
            "recovery_tiers",
        ],
        "properties": {
            "str_score": {
                "prop_id": "str_score",
                "label": "Strength",
                "value_kind": "int",
                "default_value": 14,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "dex_score": {
                "prop_id": "dex_score",
                "label": "Dexterity",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "con_score": {
                "prop_id": "con_score",
                "label": "Constitution",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "int_score": {
                "prop_id": "int_score",
                "label": "Intelligence",
                "value_kind": "int",
                "default_value": 10,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "wis_score": {
                "prop_id": "wis_score",
                "label": "Wisdom",
                "value_kind": "int",
                "default_value": 10,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "cha_score": {
                "prop_id": "cha_score",
                "label": "Charisma",
                "value_kind": "int",
                "default_value": 10,
                "min_value": 1,
                "max_value": 30,
                "category": "core",
            },
            "level": {
                "prop_id": "level",
                "label": "Level",
                "value_kind": "int",
                "default_value": 1,
                "min_value": 1,
                "max_value": 20,
                "category": "core",
            },
            "proficiency_bonus": {
                "prop_id": "proficiency_bonus",
                "label": "Proficiency Bonus",
                "value_kind": "int",
                "default_value": 2,
                "formula": "2 + floor((@self.level - 1) / 4)",
                "category": "derived",
            },
            "str_mod": {
                "prop_id": "str_mod",
                "label": "Strength Modifier",
                "value_kind": "int",
                "default_value": 2,
                "formula": "floor((@self.str_score - 10) / 2)",
                "category": "derived",
            },
            "dex_mod": {
                "prop_id": "dex_mod",
                "label": "Dexterity Modifier",
                "value_kind": "int",
                "default_value": 1,
                "formula": "floor((@self.dex_score - 10) / 2)",
                "category": "derived",
            },
            "con_mod": {
                "prop_id": "con_mod",
                "label": "Constitution Modifier",
                "value_kind": "int",
                "default_value": 1,
                "formula": "floor((@self.con_score - 10) / 2)",
                "category": "derived",
            },
            "int_mod": {
                "prop_id": "int_mod",
                "label": "Intelligence Modifier",
                "value_kind": "int",
                "default_value": 0,
                "formula": "floor((@self.int_score - 10) / 2)",
                "category": "derived",
            },
            "wis_mod": {
                "prop_id": "wis_mod",
                "label": "Wisdom Modifier",
                "value_kind": "int",
                "default_value": 0,
                "formula": "floor((@self.wis_score - 10) / 2)",
                "category": "derived",
            },
            "cha_mod": {
                "prop_id": "cha_mod",
                "label": "Charisma Modifier",
                "value_kind": "int",
                "default_value": 0,
                "formula": "floor((@self.cha_score - 10) / 2)",
                "category": "derived",
            },
            "max_hp": {
                "prop_id": "max_hp",
                "label": "Maximum Hit Points",
                "value_kind": "int",
                "default_value": 12,
                "formula": (
                    "max(1, 10 + @self.con_mod + ((@self.level - 1) * max(1, 6 + @self.con_mod)))"
                ),
                "category": "derived",
            },
            "armor_class": {
                "prop_id": "armor_class",
                "label": "Armor Class",
                "value_kind": "int",
                "default_value": 12,
                "formula": unarmored_or_armored_ac,
                "category": "derived",
            },
            "attack_bonus": {
                "prop_id": "attack_bonus",
                "label": "Melee Attack Bonus",
                "value_kind": "int",
                "default_value": 4,
                "formula": "@self.str_mod + @self.proficiency_bonus",
                "category": "derived",
            },
            "ranged_attack_bonus": {
                "prop_id": "ranged_attack_bonus",
                "label": "Ranged Attack Bonus",
                "value_kind": "int",
                "default_value": 3,
                "formula": "@self.dex_mod + @self.proficiency_bonus",
                "category": "derived",
            },
            "spell_save_dc": {
                "prop_id": "spell_save_dc",
                "label": "Spell Save DC",
                "value_kind": "int",
                "default_value": 12,
                "formula": (
                    "8 + @self.proficiency_bonus + max(@self.wis_mod, @self.int_mod, @self.cha_mod)"
                ),
                "category": "derived",
            },
            "initiative_bonus": {
                "prop_id": "initiative_bonus",
                "label": "Initiative",
                "value_kind": "int",
                "default_value": 1,
                "formula": "@self.dex_mod",
                "category": "derived",
            },
            "perception_bonus": {
                "prop_id": "perception_bonus",
                "label": "Perception Bonus",
                "value_kind": "int",
                "default_value": 2,
                "formula": "@self.wis_mod + @self.proficiency_bonus",
                "category": "derived",
            },
        },
        "resource_pools": {
            "hp": {
                "pool_id": "hp",
                "label": "Hit Points",
                "default_current": 12,
                "max_formula": "@self.max_hp",
                "min_value": 0,
                "reset_on": "long_rest",
            },
            "hit_dice": {
                "pool_id": "hit_dice",
                "label": "Hit Dice",
                "default_current": 1,
                "max_formula": "@self.level",
                "min_value": 0,
                "reset_on": "long_rest",
            },
            "spell_slots_1": {
                "pool_id": "spell_slots_1",
                "label": "1st-Level Spell Slots",
                "default_current": 2,
                "max_formula": "2",
                "min_value": 0,
                "reset_on": "long_rest",
            },
            "second_wind_uses": {
                "pool_id": "second_wind_uses",
                "label": "Second Wind Uses",
                "default_current": 1,
                "max_formula": "1",
                "min_value": 0,
                "reset_on": "short_rest",
            },
            "reaction_token": {
                "pool_id": "reaction_token",
                "label": "Reaction",
                "default_current": 1,
                "max_formula": "1",
                "min_value": 0,
                "reset_on": "turn",
            },
            "xp": {
                "pool_id": "xp",
                "label": "Experience Points",
                "default_current": 0,
                "max_formula": "355000",
                "min_value": 0,
                "reset_on": "manual",
            },
            "death_save_successes": {
                "pool_id": "death_save_successes",
                "label": "Death Save Successes",
                "default_current": 0,
                "max_formula": "3",
                "min_value": 0,
                "reset_on": "manual",
                "track_segments": 3,
            },
            "death_save_failures": {
                "pool_id": "death_save_failures",
                "label": "Death Save Failures",
                "default_current": 0,
                "max_formula": "3",
                "min_value": 0,
                "reset_on": "manual",
                "track_segments": 3,
            },
        },
        "resolutions": {
            "d20_melee_attack": {
                "mech_id": "d20_melee_attack",
                "label": "SRD 5.1 Melee Attack Roll",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "@self.attack_bonus",
                "target_formula": "exists(@target) ? @target.armor_class : 12",
                "tiers": [
                    {
                        "tier_id": "crit",
                        "label": "Critical Hit (Natural 20)",
                        "condition": "@roll.raw_max >= 20",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "(roll(@self.equipped.main_hand.damage_die) + "
                                    "roll(@self.equipped.main_hand.damage_die)) : "
                                    "(roll('1d4') + roll('1d4'))) + @self.str_mod)"
                                ),
                            }
                        ],
                    },
                    {
                        "tier_id": "hit",
                        "label": "Hit",
                        "condition": "@roll.total >= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : roll('1d4')) + "
                                    "@self.str_mod)"
                                ),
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
            },
            "d20_ranged_attack": {
                "mech_id": "d20_ranged_attack",
                "label": "SRD 5.1 Ranged Attack Roll",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "@self.ranged_attack_bonus",
                "target_formula": "exists(@target) ? @target.armor_class : 12",
                "tiers": [
                    {
                        "tier_id": "crit",
                        "label": "Critical Hit (Natural 20)",
                        "condition": "@roll.raw_max >= 20",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "(roll(@self.equipped.main_hand.damage_die) + "
                                    "roll(@self.equipped.main_hand.damage_die)) : "
                                    "(roll('1d6') + roll('1d6'))) + @self.dex_mod)"
                                ),
                            }
                        ],
                    },
                    {
                        "tier_id": "hit",
                        "label": "Hit",
                        "condition": "@roll.total >= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : roll('1d6')) + "
                                    "@self.dex_mod)"
                                ),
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
            },
            "d20_spell_save": {
                "mech_id": "d20_spell_save",
                "label": "SRD 5.1 Saving Throw",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "@self.wis_mod + @self.proficiency_bonus",
                "target_formula": "@self.spell_save_dc",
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
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "hp",
                                "formula": "-roll('1d4')",
                            }
                        ],
                    },
                ],
            },
            "d20_ability_check": {
                "mech_id": "d20_ability_check",
                "label": "SRD 5.1 Ability Check",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "@self.perception_bonus",
                "target_formula": "12",
                "tiers": [
                    {
                        "tier_id": "success",
                        "label": "Check Succeeded",
                        "condition": "@roll.total >= @roll.target",
                        "outcome_kind": "success",
                        "effects": [],
                    },
                    {
                        "tier_id": "fail",
                        "label": "Check Failed",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [],
                    },
                ],
            },
            "d20_stabilize_check": {
                "mech_id": "d20_stabilize_check",
                "label": "Medicine Check (DC 10) to Stabilize",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "@self.wis_mod + @self.proficiency_bonus",
                "target_formula": "10",
                "tiers": [
                    {
                        "tier_id": "stabilized",
                        "label": "Stabilized",
                        "condition": "@roll.total >= 10",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "remove_condition",
                                "target_scope": "target",
                                "target_key": "dying",
                            },
                            {
                                "kind": "add_condition",
                                "target_scope": "target",
                                "target_key": "stabilized",
                                "formula": "1",
                            },
                        ],
                    },
                    {
                        "tier_id": "still_dying",
                        "label": "No Improvement",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [],
                    },
                ],
            },
            "d20_death_saving_throw": {
                "mech_id": "d20_death_saving_throw",
                "label": "Death Saving Throw (DC 10)",
                "randomizer": {"kind": "dice_formula", "formula": "1d20"},
                "modifier_formula": "0",
                "target_formula": "10",
                "tiers": [
                    {
                        "tier_id": "nat_20",
                        "label": "Natural 20 (Regain 1 HP)",
                        "condition": "@roll.raw_max >= 20",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "hp",
                                "formula": "1",
                            },
                            {
                                "kind": "remove_condition",
                                "target_scope": "self",
                                "target_key": "dying",
                            },
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "death_save_successes",
                                "formula": "-@self.pools.death_save_successes",
                            },
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "death_save_failures",
                                "formula": "-@self.pools.death_save_failures",
                            },
                        ],
                    },
                    {
                        "tier_id": "nat_1",
                        "label": "Natural 1 (2 Failures)",
                        "condition": "@roll.raw_min <= 1",
                        "outcome_kind": "failure",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "death_save_failures",
                                "formula": "2",
                            }
                        ],
                    },
                    {
                        "tier_id": "success",
                        "label": "Death Save Success (10+)",
                        "condition": "@roll.total >= 10",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "death_save_successes",
                                "formula": "1",
                            }
                        ],
                    },
                    {
                        "tier_id": "failure",
                        "label": "Death Save Failure (<10)",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "death_save_failures",
                                "formula": "1",
                            }
                        ],
                    },
                ],
            },
        },
        "conditions": conditions_map,
        "actions": {
            "melee_strike": {
                "action_id": "melee_strike",
                "label": "Melee Attack",
                "category": "action",
                "resolution_id": "d20_melee_attack",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "attack", "melee"],
            },
            "ranged_attack": {
                "action_id": "ranged_attack",
                "label": "Ranged Attack",
                "category": "action",
                "resolution_id": "d20_ranged_attack",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "attack", "ranged"],
            },
            "resist_spell": {
                "action_id": "resist_spell",
                "label": "Spell Saving Throw",
                "category": "action",
                "resolution_id": "d20_spell_save",
                "tags": ["action", "spell", "save"],
            },
            "sacred_flame": {
                "action_id": "sacred_flame",
                "label": "Sacred Flame (Cantrip)",
                "category": "action",
                "resolution_id": "d20_spell_save",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "requires_target": True,
                "default_effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "target",
                        "target_key": "hp",
                        "formula": "-roll('1d8')",
                    }
                ],
                "tags": ["action", "spell", "cantrip"],
            },
            "skill_check": {
                "action_id": "skill_check",
                "label": "Perception / Ability Check",
                "category": "action",
                "resolution_id": "d20_ability_check",
                "tags": ["action", "skill"],
            },
            "second_wind": {
                "action_id": "second_wind",
                "label": "Second Wind (1d10 + Level)",
                "category": "action",
                "requires": "@self.pools.second_wind_uses > 0",
                "pool_costs": {"second_wind_uses": "1"},
                "default_effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "self",
                        "target_key": "hp",
                        "formula": "roll('1d10') + @self.level",
                    }
                ],
                "tags": ["action", "class_feature"],
            },
            "cure_wounds": {
                "action_id": "cure_wounds",
                "label": "Cure Wounds (1st-Level Spell)",
                "category": "action",
                "requires": "@self.pools.spell_slots_1 > 0",
                "pool_costs": {"spell_slots_1": "1"},
                "default_effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "self",
                        "target_key": "hp",
                        "formula": "roll('1d8') + max(1, @self.wis_mod)",
                    }
                ],
                "tags": ["action", "spell", "healing"],
            },
            "ward_shield": {
                "action_id": "ward_shield",
                "label": "Cast Shield (+4 AC Reaction)",
                "category": "reaction",
                "trigger": "on_targeted",
                "requires": "@self.pools.reaction_token > 0 && @self.pools.spell_slots_1 > 0",
                "pool_costs": {"reaction_token": "1", "spell_slots_1": "1"},
                "default_effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "warded_shield",
                        "formula": "1",
                    }
                ],
                "tags": ["reaction", "spell"],
            },
            "stabilize": {
                "action_id": "stabilize",
                "label": "Stabilize Dying Ally",
                "category": "action",
                "resolution_id": "d20_stabilize_check",
                "requires": "exists(@target) && has_condition(@target, 'dying')",
                "requires_target": True,
                "tags": ["action", "medicine"],
            },
            "shove_prone": {
                "action_id": "shove_prone",
                "label": "Shove Prone (Athletics)",
                "category": "action",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "requires_target": True,
                "default_effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "prone",
                        "formula": "1",
                    }
                ],
                "tags": ["action", "melee"],
            },
            "lesser_restoration": {
                "action_id": "lesser_restoration",
                "label": "Lesser Restoration (2nd-Tier / Scroll)",
                "category": "action",
                "requires": "@self.pools.spell_slots_1 > 0",
                "pool_costs": {"spell_slots_1": "1"},
                "default_effects": [
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "blinded",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "paralyzed",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "poisoned",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "frightened",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "stunned",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "incapacitated",
                    },
                ],
                "tags": ["action", "spell", "healing"],
            },
            "death_save": {
                "action_id": "death_save",
                "label": "Death Saving Throw",
                "category": "action",
                "resolution_id": "d20_death_saving_throw",
                "requires": "has_condition(@self, 'dying')",
                "tags": ["death_save"],
            },
        },
        "event_hooks": {
            "on_zero_hp": {
                "hook_id": "on_zero_hp",
                "event_name": "on_action_resolved",
                "condition": (
                    "@target != null && @target.pools.hp <= 0 && "
                    "!has_condition(@target, 'dying') && !has_condition(@target, 'stabilized')"
                ),
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "target",
                        "target_key": "dying",
                        "formula": "1",
                    }
                ],
            },
            "on_three_death_fails": {
                "hook_id": "on_three_death_fails",
                "event_name": "on_action_resolved",
                "condition": (
                    "has_condition(@self, 'dying') && @self.pools.death_save_failures >= 3 && "
                    "!has_condition(@self, 'unconscious')"
                ),
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "unconscious",
                        "formula": "1",
                    }
                ],
            },
        },
        "flow_config": {
            "default_mode": "round_initiative",
            "initiative_formula": "@self.initiative_bonus",
            "turn_pool_resets": ["reaction_token"],
            "recovery_tiers": {
                "short_rest": {
                    "tier_id": "short_rest",
                    "label": "Short Rest (1 Hour)",
                    "duration_seconds": 3600,
                    "resets_pools_matching": ["short_rest"],
                    "clears_non_persistent_conditions": False,
                    "is_default": True,
                },
                "long_rest": {
                    "tier_id": "long_rest",
                    "label": "Long Rest (8 Hours)",
                    "duration_seconds": 28800,
                    "resets_pools_matching": ["short_rest", "long_rest"],
                    "clears_non_persistent_conditions": True,
                },
            },
        },
        "inventory_config": {
            "slot_aliases": {"worn_armor": ["protective_armor", "torso"]},
        },
    }

    # Build creation.json with all 12 SRD 5.1 classes
    class_stat_focus: dict[str, tuple[dict[str, int], dict[str, int], list[str]]] = {
        "barbarian": (
            {"str_score": 15, "con_score": 14, "dex_score": 13},
            {"str_score": 2, "con_score": 1},
            ["martial", "rage"],
        ),
        "bard": (
            {"cha_score": 15, "dex_score": 14, "con_score": 12},
            {"cha_score": 2, "dex_score": 1},
            ["spellcaster", "bardic"],
        ),
        "cleric": (
            {"wis_score": 15, "con_score": 14, "str_score": 12},
            {"wis_score": 2, "con_score": 1},
            ["spellcaster", "divine_domain"],
        ),
        "druid": (
            {"wis_score": 15, "con_score": 14, "dex_score": 12},
            {"wis_score": 2, "con_score": 1},
            ["spellcaster", "druidic"],
        ),
        "fighter": (
            {"str_score": 15, "con_score": 14, "dex_score": 13},
            {"str_score": 2, "con_score": 1},
            ["martial", "fighting_style"],
        ),
        "monk": (
            {"dex_score": 15, "wis_score": 14, "con_score": 12},
            {"dex_score": 2, "wis_score": 1},
            ["martial", "unarmored_defense"],
        ),
        "paladin": (
            {"str_score": 15, "cha_score": 14, "con_score": 13},
            {"str_score": 2, "cha_score": 1},
            ["martial", "divine_smite"],
        ),
        "ranger": (
            {"dex_score": 15, "wis_score": 14, "con_score": 12},
            {"dex_score": 2, "wis_score": 1},
            ["martial", "favored_enemy"],
        ),
        "rogue": (
            {"dex_score": 15, "int_score": 14, "con_score": 12},
            {"dex_score": 2, "int_score": 1},
            ["sneak_attack", "expertise"],
        ),
        "sorcerer": (
            {"cha_score": 15, "con_score": 14, "dex_score": 12},
            {"cha_score": 2, "con_score": 1},
            ["spellcaster", "font_of_magic"],
        ),
        "warlock": (
            {"cha_score": 15, "con_score": 14, "dex_score": 12},
            {"cha_score": 2, "con_score": 1},
            ["spellcaster", "pact_magic"],
        ),
        "wizard": (
            {"int_score": 15, "con_score": 14, "dex_score": 13},
            {"int_score": 2, "int_score_bonus": 0},
            ["spellcaster", "arcane_recovery"],
        ),
    }

    class_options: list[dict[str, Any]] = []
    for crec in class_recs:
        cid = str(crec.get("index", "")).strip()
        cname = str(crec.get("name", cid.title())).strip()
        if not cid:
            continue
        sets, bonuses, extra_tags = class_stat_focus.get(cid, ({}, {"str_score": 1}, []))
        clean_bonuses = {k: v for k, v in bonuses.items() if k in ruleset_data["properties"]}
        opt: dict[str, Any] = {
            "option_id": cid,
            "label": cname,
            "requires": "true",
            "property_bonuses": clean_bonuses,
            "property_sets": sets if cid != "fighter" else {},
            "granted_tags": [f"class:{cid}", *extra_tags],
            "granted_actions": (
                ["second_wind"]
                if cid == "fighter"
                else (["cure_wounds"] if cid == "cleric" else [])
            ),
        }
        class_options.append(opt)

    creation_data: dict[str, Any] = {
        "starting_pools": {
            "hp": 12,
            "hit_dice": 1,
            "spell_slots_1": 2,
            "second_wind_uses": 1,
        },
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
                "options": class_options,
            },
        ],
    }

    # Build advancement.json preserving Battle Master tier-2 conformance + ingested SRD subclasses
    subclass_options: list[dict[str, Any]] = [
        {
            "option_id": "battle_master",
            "label": "Battle Master",
            "requires": "has_tag(@self, 'class:fighter')",
            "property_bonuses": {"str_score": 1},
            "granted_actions": [],
            "granted_tags": ["subclass:battle_master", "maneuver_dice"],
        }
    ]
    seen_subclasses = {"battle_master"}
    for srec in subclass_recs:
        sid = str(srec.get("index", "")).strip()
        sname = str(srec.get("name", sid.title())).strip()
        if not sid or sid in seen_subclasses:
            continue
        seen_subclasses.add(sid)
        cls_ref = srec.get("class")
        cls_idx = cls_ref.get("index") if isinstance(cls_ref, Mapping) else ""
        req = f"has_tag(@self, 'class:{cls_idx}')" if cls_idx else "true"
        subclass_options.append(
            {
                "option_id": sid,
                "label": sname,
                "requires": req,
                "property_bonuses": {},
                "granted_actions": [],
                "granted_tags": [f"subclass:{sid}"],
            }
        )

    advancement_data: dict[str, Any] = {
        "level_up": {
            "paradigm": "level_up_graph",
            "tiers": [
                {
                    "tier": 1,
                    "xp_required": 0,
                    "property_bonuses": {"level": 0},
                    "pool_max_bonuses": {},
                    "granted_actions": [],
                    "granted_tags": ["tier_1_novice"],
                },
                {
                    "tier": 2,
                    "xp_required": 300,
                    "property_bonuses": {"level": 1},
                    "pool_max_bonuses": {"hp": 6},
                    "granted_actions": [],
                    "granted_tags": ["tier_2_veteran"],
                },
                {
                    "tier": 3,
                    "xp_required": 900,
                    "property_bonuses": {"level": 1},
                    "pool_max_bonuses": {"hp": 6, "spell_slots_1": 1},
                    "granted_actions": [],
                    "granted_tags": ["tier_3_archetype"],
                },
                {
                    "tier": 4,
                    "xp_required": 2700,
                    "property_bonuses": {"level": 1, "str_score": 2},
                    "pool_max_bonuses": {"hp": 6},
                    "granted_actions": [],
                    "granted_tags": ["tier_4_asi"],
                },
                {
                    "tier": 5,
                    "xp_required": 6500,
                    "property_bonuses": {"level": 1},
                    "pool_max_bonuses": {"hp": 6},
                    "granted_actions": [],
                    "granted_tags": ["tier_5_extra_attack"],
                },
            ],
            "archetype_options": subclass_options,
        },
    }

    provenance_data: dict[str, Any] = {
        "package_id": "classic_d20_fantasy",
        "source_title": "System Reference Document 5.1 (5e-bits 2014 SRD Database)",
        "license": "CC-BY-4.0",
        "attribution": SRD51_ATTRIBUTION,
        "compendium_count": len(compendium),
        "sources": [
            {
                "name": fname,
                "url": fetched[f"srd51:{fname}"]["url"],
                "bytes": fetched[f"srd51:{fname}"]["bytes"],
                "sha256": fetched[f"srd51:{fname}"]["sha256"],
            }
            for fname in SRD51_FILES
        ],
    }
    ruleset_data, creation_data, advancement_data = apply_classic_d20_overlay(
        ruleset_data, advancement_data
    )
    return ruleset_data, creation_data, advancement_data, compendium, provenance_data


def _normalize_bold_headings_markdown(raw_text: str) -> str:
    """Promote standalone bold chapter/section lines in Pandoc-exported Markdown to ATX headings."""
    out_lines: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        chapter_match = re.fullmatch(r"\*\*(\d+\.\s+[^*]{2,80})\*\*", stripped)
        if chapter_match:
            out_lines.append(f"# {chapter_match.group(1).strip()}")
            continue
        sec_match = re.fullmatch(r"\*\*([^*]{3,75})\*\*", stripped)
        if sec_match:
            title = sec_match.group(1).strip()
            if not title.endswith((".", ":", ",", ";")):
                out_lines.append(f"### {title}")
                continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _build_grimdark_d100_package(
    fetched: Mapping[str, Mapping[str, Any]],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    list[CompendiumEntry],
    dict[str, Any],
]:
    """Compile Basic Roleplaying UGE ORC SRD into grimdark_d100_investigative package."""
    brp_bytes = fetched["brp_orc:md"]["body"]
    brp_text = _normalize_bold_headings_markdown(brp_bytes.decode("utf-8", errors="replace"))
    parsed_brp = parse_markdown(
        brp_text,
        source_name="BRP UGE ORC.md",
        url=str(fetched["brp_orc:md"]["url"]),
    )
    heading_map: dict[str, CompendiumCategory] = {
        "equipment": "item",
        "weapon": "item",
        "armor": "item",
        "creature": "creature",
        "monster": "creature",
        "bestiary": "creature",
        "skill": "action",
        "power": "action",
        "magic": "action",
        "sorcery": "action",
        "psychic": "action",
        "wound": "condition",
        "sanity": "condition",
        "fatigue": "condition",
        "table": "table",
    }
    raw_entries = extract_markdown_compendium_entries(
        parsed_brp,
        default_category="rule_note",
        min_body_chars=100,
        heading_category_map=heading_map,
        base_tags=("brp_orc", "d100"),
    )
    # Keep substantive SRD sections within readable compendium bounds
    compendium = [entry for entry in raw_entries if len(entry.body) <= 12000][:350]

    ruleset_data: dict[str, Any] = {
        "manifest": {
            "schema_version": "0.1.0",
            "package_type": "ruleset",
            "package_id": "grimdark_d100_investigative",
            "name": "Grimdark d100 Investigative (BRP ORC)",
            "version": "0.6.0",
            "description": (
                "Basic Roleplaying Universal Game Engine (ORC License) investigative horror ruleset"
                " using percentile roll-under with Critical/Special/Regular/Failure/Fumble tiers,"
                " HP/Major Wound thresholds, Sanity checks, and usage-driven skill ticks."
            ),
            "authors": ["Chaosium Inc. (BRP ORC SRD)", "Meddah Ingestion Pipeline"],
            "license": "ORC License",
        },
        "declared_primitives": [
            "d100_roll_under",
            "skill_usage_ticks",
            "sanity_spiral",
            "resurrection_none",
            "equipped_weapon_damage",
            "recovery_tiers",
        ],
        "properties": {
            "str_stat": {
                "prop_id": "str_stat",
                "label": "Strength (STR)",
                "value_kind": "int",
                "default_value": 11,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "con_stat": {
                "prop_id": "con_stat",
                "label": "Constitution (CON)",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "siz_stat": {
                "prop_id": "siz_stat",
                "label": "Size (SIZ)",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "int_stat": {
                "prop_id": "int_stat",
                "label": "Intelligence (INT)",
                "value_kind": "int",
                "default_value": 14,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "pow_stat": {
                "prop_id": "pow_stat",
                "label": "Power (POW)",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "dex_stat": {
                "prop_id": "dex_stat",
                "label": "Dexterity (DEX)",
                "value_kind": "int",
                "default_value": 12,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "app_stat": {
                "prop_id": "app_stat",
                "label": "Appearance (APP)",
                "value_kind": "int",
                "default_value": 10,
                "min_value": 1,
                "max_value": 30,
                "category": "characteristic",
            },
            "agility_pct": {
                "prop_id": "agility_pct",
                "label": "Agility Roll (%)",
                "value_kind": "int",
                "default_value": 60,
                "min_value": 3,
                "max_value": 99,
                "category": "characteristic_roll",
            },
            "mind_pct": {
                "prop_id": "mind_pct",
                "label": "Idea Roll (%)",
                "value_kind": "int",
                "default_value": 70,
                "min_value": 3,
                "max_value": 99,
                "category": "characteristic_roll",
            },
            "resolve_pct": {
                "prop_id": "resolve_pct",
                "label": "Luck / Resolve (%)",
                "value_kind": "int",
                "default_value": 60,
                "min_value": 3,
                "max_value": 99,
                "category": "characteristic_roll",
            },
            "max_hp": {
                "prop_id": "max_hp",
                "label": "Hit Points Max",
                "value_kind": "int",
                "default_value": 12,
                "formula": "max(1, floor((@self.con_stat + @self.siz_stat) / 2))",
                "category": "derived",
            },
            "major_wound_threshold": {
                "prop_id": "major_wound_threshold",
                "label": "Major Wound Threshold",
                "value_kind": "int",
                "default_value": 6,
                "formula": "max(1, floor(@self.max_hp / 2))",
                "category": "derived",
            },
            "max_mp": {
                "prop_id": "max_mp",
                "label": "Power Points Max",
                "value_kind": "int",
                "default_value": 12,
                "formula": "@self.pow_stat",
                "category": "derived",
            },
            "max_sanity": {
                "prop_id": "max_sanity",
                "label": "Sanity Max",
                "value_kind": "int",
                "default_value": 60,
                "formula": "min(99, @self.pow_stat * 5)",
                "category": "derived",
            },
            "armor_class": {
                "prop_id": "armor_class",
                "label": "Armor Protection",
                "value_kind": "int",
                "default_value": 0,
                "formula": (
                    "exists(@self.equipped.worn_armor.armor_value) ? "
                    "@self.equipped.worn_armor.armor_value : 0"
                ),
                "category": "derived",
            },
            "spot_hidden": {
                "prop_id": "spot_hidden",
                "label": "Spot (%)",
                "value_kind": "int",
                "default_value": 65,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "library_use": {
                "prop_id": "library_use",
                "label": "Research / Library Use (%)",
                "value_kind": "int",
                "default_value": 60,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "stealth": {
                "prop_id": "stealth",
                "label": "Stealth (%)",
                "value_kind": "int",
                "default_value": 40,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "brawl": {
                "prop_id": "brawl",
                "label": "Brawl (%)",
                "value_kind": "int",
                "default_value": 50,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "firearms": {
                "prop_id": "firearms",
                "label": "Firearms (%)",
                "value_kind": "int",
                "default_value": 45,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "melee_weapon": {
                "prop_id": "melee_weapon",
                "label": "Melee Weapon (%)",
                "value_kind": "int",
                "default_value": 50,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "first_aid": {
                "prop_id": "first_aid",
                "label": "First Aid (%)",
                "value_kind": "int",
                "default_value": 45,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "listen": {
                "prop_id": "listen",
                "label": "Listen (%)",
                "value_kind": "int",
                "default_value": 50,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "occult": {
                "prop_id": "occult",
                "label": "Knowledge (Occult) (%)",
                "value_kind": "int",
                "default_value": 35,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "persuade": {
                "prop_id": "persuade",
                "label": "Persuade (%)",
                "value_kind": "int",
                "default_value": 45,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
            "dodge": {
                "prop_id": "dodge",
                "label": "Dodge (%)",
                "value_kind": "int",
                "default_value": 40,
                "min_value": 1,
                "max_value": 99,
                "category": "skill",
            },
        },
        "resource_pools": {
            "hp": {
                "pool_id": "hp",
                "label": "Hit Points",
                "default_current": 12,
                "max_formula": "@self.max_hp",
                "min_value": 0,
                "reset_on": "long_rest",
            },
            "sanity": {
                "pool_id": "sanity",
                "label": "Sanity",
                "default_current": 60,
                "max_formula": "@self.max_sanity",
                "min_value": 0,
                "reset_on": "manual",
            },
            "magic_points": {
                "pool_id": "magic_points",
                "label": "Power Points",
                "default_current": 12,
                "max_formula": "@self.max_mp",
                "min_value": 0,
                "reset_on": "short_rest",
            },
            "fatigue": {
                "pool_id": "fatigue",
                "label": "Fatigue",
                "default_current": 0,
                "max_formula": "@self.con_stat",
                "min_value": 0,
                "reset_on": "short_rest",
            },
            "luck": {
                "pool_id": "luck",
                "label": "Luck / Fate",
                "default_current": 50,
                "max_formula": "99",
                "min_value": 0,
                "reset_on": "manual",
            },
        },
        "resolutions": {
            "d100_spot_check": {
                "mech_id": "d100_spot_check",
                "label": "BRP d100 Spot Roll-Under",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "@self.spot_hidden",
                "tiers": [
                    {
                        "tier_id": "critical",
                        "label": "Critical Success (<= 5%)",
                        "condition": "@roll.total <= max(1, floor(@roll.target / 20))",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "advance_clock",
                                "target_scope": "scene",
                                "target_key": "clues_uncovered",
                                "formula": "2",
                            }
                        ],
                    },
                    {
                        "tier_id": "special",
                        "label": "Special Success (<= 20%)",
                        "condition": "@roll.total <= max(1, floor(@roll.target / 5))",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "advance_clock",
                                "target_scope": "scene",
                                "target_key": "clues_uncovered",
                                "formula": "1",
                            }
                        ],
                    },
                    {
                        "tier_id": "regular",
                        "label": "Regular Success",
                        "condition": "@roll.total <= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "advance_clock",
                                "target_scope": "scene",
                                "target_key": "clues_uncovered",
                                "formula": "1",
                            }
                        ],
                    },
                    {
                        "tier_id": "fumble",
                        "label": "Fumble (96-100)",
                        "condition": "@roll.total >= 96",
                        "outcome_kind": "failure",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "sanity",
                                "formula": "-2",
                            }
                        ],
                    },
                    {
                        "tier_id": "failure",
                        "label": "Failure",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [],
                    },
                ],
            },
            "d100_sanity_check": {
                "mech_id": "d100_sanity_check",
                "label": "BRP Sanity Roll",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "@self.pools.sanity",
                "tiers": [
                    {
                        "tier_id": "composed",
                        "label": "Saved vs Horror",
                        "condition": "@roll.total <= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "sanity",
                                "formula": "-1",
                            }
                        ],
                    },
                    {
                        "tier_id": "fumble",
                        "label": "Panic / Fumble (96-100)",
                        "condition": "@roll.total >= 96",
                        "outcome_kind": "failure",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "sanity",
                                "formula": "-roll('1d6')",
                            },
                            {
                                "kind": "add_condition",
                                "target_scope": "self",
                                "target_key": "shaken",
                                "formula": "2",
                            },
                        ],
                    },
                    {
                        "tier_id": "shock",
                        "label": "Sanity Lost",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "sanity",
                                "formula": "-roll('1d4')",
                            }
                        ],
                    },
                ],
            },
            "d100_brawl_roll": {
                "mech_id": "d100_brawl_roll",
                "label": "BRP Melee / Brawl Check",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "@self.brawl",
                "tiers": [
                    {
                        "tier_id": "critical",
                        "label": "Critical Hit",
                        "condition": "@roll.total <= max(1, floor(@roll.target / 20))",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "(roll(@self.equipped.main_hand.damage_die) * 2) : "
                                    "roll('2d4')) - @target.armor_class)"
                                ),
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
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : roll('1d4')) - "
                                    "@target.armor_class)"
                                ),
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
            },
            "d100_firearms_roll": {
                "mech_id": "d100_firearms_roll",
                "label": "BRP Firearms Check",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "@self.firearms",
                "tiers": [
                    {
                        "tier_id": "special",
                        "label": "Impale / Special Shot",
                        "condition": "@roll.total <= max(1, floor(@roll.target / 5))",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : "
                                    "roll('1d8')) + 3 - @target.armor_class)"
                                ),
                            }
                        ],
                    },
                    {
                        "tier_id": "hit",
                        "label": "Shot Lands",
                        "condition": "@roll.total <= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "target",
                                "target_key": "hp",
                                "formula": (
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : roll('1d8')) - "
                                    "@target.armor_class)"
                                ),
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
            },
            "d100_first_aid_roll": {
                "mech_id": "d100_first_aid_roll",
                "label": "BRP First Aid Check",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "@self.first_aid",
                "tiers": [
                    {
                        "tier_id": "success",
                        "label": "Treated Wound (+1d3 HP)",
                        "condition": "@roll.total <= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "modify_pool",
                                "target_scope": "self",
                                "target_key": "hp",
                                "formula": "roll('1d3')",
                            }
                        ],
                    },
                    {
                        "tier_id": "fail",
                        "label": "Treatment Failed",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [],
                    },
                ],
            },
            "d100_occult_roll": {
                "mech_id": "d100_occult_roll",
                "label": "BRP Occult / Library Check",
                "randomizer": {"kind": "dice_formula", "formula": "1d100"},
                "modifier_formula": "0",
                "target_formula": "max(@self.occult, @self.library_use)",
                "tiers": [
                    {
                        "tier_id": "success",
                        "label": "Lore Deciphered",
                        "condition": "@roll.total <= @roll.target",
                        "outcome_kind": "success",
                        "effects": [
                            {
                                "kind": "advance_clock",
                                "target_scope": "scene",
                                "target_key": "clues_uncovered",
                                "formula": "1",
                            }
                        ],
                    },
                    {
                        "tier_id": "fail",
                        "label": "Obscured Reference",
                        "condition": "true",
                        "outcome_kind": "failure",
                        "effects": [],
                    },
                ],
            },
        },
        "conditions": {
            "shaken": {
                "condition_id": "shaken",
                "label": "Shaken",
                "description": "Rattled by eldritch shock (-10% to investigation skills).",
                "property_modifiers": {"spot_hidden": "-10"},
                "default_duration_turns": 2,
            },
            "major_wound": {
                "condition_id": "major_wound",
                "label": "Major Wound",
                "description": "Single blow exceeded half max HP; persists across basic rest.",
                "blocks_tags": ["strenuous"],
                "persistent_flag": True,
            },
            "unconscious": {
                "condition_id": "unconscious",
                "label": "Unconscious",
                "description": "Incapacitated at 0-2 HP or critical shock.",
                "blocks_tags": ["action", "reaction"],
                "capability_blocks": ["vocal", "somatic", "mental"],
                "alert_message": "CRITICAL: You are unconscious! Seek medical aid or first aid.",
            },
            "temporary_insanity": {
                "condition_id": "temporary_insanity",
                "label": "Bout of Madness",
                "description": "Lost 5+ Sanity in one shock.",
                "property_modifiers": {"library_use": "-15"},
                "default_duration_turns": 3,
            },
            "indefinite_insanity": {
                "condition_id": "indefinite_insanity",
                "label": "Indefinite Insanity",
                "description": "Long-term mental fracture requiring extended treatment.",
                "persistent_flag": True,
            },
        },
        "actions": {
            "investigate_clue": {
                "action_id": "investigate_clue",
                "label": "Spot & Examine Clues",
                "category": "action",
                "resolution_id": "d100_spot_check",
                "tags": ["investigation"],
            },
            "push_investigation": {
                "action_id": "push_investigation",
                "label": "Spend Luck to Press Investigation",
                "category": "action",
                "resolution_id": "d100_spot_check",
                "requires": "@self.pools.luck >= 5",
                "pool_costs": {"luck": "5"},
                "tags": ["investigation", "luck_spend"],
            },
            "witness_horror": {
                "action_id": "witness_horror",
                "label": "Witness Horror (Sanity Check)",
                "category": "action",
                "resolution_id": "d100_sanity_check",
                "tags": ["sanity", "horror"],
            },
            "brawl_attack": {
                "action_id": "brawl_attack",
                "label": "Close Strike (Brawl)",
                "category": "action",
                "resolution_id": "d100_brawl_roll",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "combat"],
            },
            "firearms_shot": {
                "action_id": "firearms_shot",
                "label": "Firearms Shot",
                "category": "action",
                "resolution_id": "d100_firearms_roll",
                "requires": "exists(@target) && @target.pools.hp > 0",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "combat", "ranged"],
            },
            "first_aid_treat": {
                "action_id": "first_aid_treat",
                "label": "Apply First Aid",
                "category": "action",
                "resolution_id": "d100_first_aid_roll",
                "default_effects": [
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "major_wound",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "unconscious",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "temporary_insanity",
                    },
                ],
                "tags": ["action", "healing"],
            },
            "dodge_reaction": {
                "action_id": "dodge_reaction",
                "label": "Dodge Incoming Blow",
                "category": "reaction",
                "trigger": "on_targeted",
                "pool_costs": {"fatigue": "0"},
                "default_effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "shaken",
                        "formula": "1",
                    }
                ],
                "tags": ["reaction", "defense"],
            },
            "occult_research": {
                "action_id": "occult_research",
                "label": "Research Occult Lore",
                "category": "action",
                "resolution_id": "d100_occult_roll",
                "tags": ["investigation", "occult"],
            },
        },
        "event_hooks": {
            "on_critical_sanity": {
                "hook_id": "on_critical_sanity",
                "event_name": "on_action_resolved",
                "condition": (
                    "@self.pools.sanity <= 0 && !has_condition(@self, 'indefinite_insanity')"
                ),
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "indefinite_insanity",
                        "formula": "1",
                    }
                ],
            }
        },
        "flow_config": {
            "default_mode": "freeform",
            "initiative_formula": "@self.dex_stat",
            "recovery_tiers": {
                "short_rest": {
                    "tier_id": "short_rest",
                    "label": "Short Breather (1h)",
                    "duration_seconds": 3600,
                    "resets_pools_matching": ["short_rest"],
                    "clears_non_persistent_conditions": False,
                    "is_default": True,
                },
                "long_rest": {
                    "tier_id": "long_rest",
                    "label": "Overnight Recuperation (8h)",
                    "duration_seconds": 28800,
                    "resets_pools_matching": ["short_rest", "long_rest"],
                    "clears_non_persistent_conditions": True,
                },
            },
        },
        "inventory_config": {
            "slot_aliases": {"worn_armor": ["protective_armor", "torso"]},
        },
    }

    creation_data: dict[str, Any] = {
        "starting_pools": {"hp": 12, "sanity": 60, "magic_points": 12, "luck": 50},
        "steps": [
            {
                "kind": "random_roll_assign",
                "step_id": "roll_characteristics",
                "label": "Roll Investigative Aptitude Pools (3d6)",
                "target_properties": ["agility_pct", "mind_pct", "resolve_pct"],
                "roll_spec": {"kind": "dice_formula", "formula": "3d6"},
                "assign_mode": "pool_assign",
                "min_total_mercy": 24,
                "max_rerolls": 8,
            },
            {
                "kind": "package_pick",
                "step_id": "profession_pick",
                "label": "BRP Profession Selection",
                "options": [
                    {
                        "option_id": "private_investigator",
                        "label": "Private Investigator",
                        "property_bonuses": {
                            "spot_hidden": 15,
                            "firearms": 15,
                            "listen": 10,
                        },
                        "granted_tags": ["profession:private_investigator"],
                    },
                    {
                        "option_id": "antiquarian",
                        "label": "Antiquarian",
                        "property_bonuses": {
                            "library_use": 20,
                            "occult": 15,
                            "spot_hidden": 10,
                        },
                        "granted_tags": ["profession:antiquarian"],
                    },
                    {
                        "option_id": "doctor",
                        "label": "Physician / Surgeon",
                        "property_bonuses": {
                            "first_aid": 30,
                            "library_use": 15,
                            "persuade": 10,
                        },
                        "granted_tags": ["profession:doctor"],
                    },
                    {
                        "option_id": "occultist",
                        "label": "Occultist",
                        "property_bonuses": {"occult": 25, "library_use": 15},
                        "granted_tags": ["profession:occultist"],
                    },
                    {
                        "option_id": "scholar",
                        "label": "Scholar",
                        "property_bonuses": {"library_use": 25, "persuade": 15},
                        "granted_tags": ["profession:scholar"],
                    },
                    {
                        "option_id": "soldier",
                        "label": "Veteran Soldier",
                        "property_bonuses": {"firearms": 25, "brawl": 20, "dodge": 15},
                        "granted_tags": ["profession:soldier"],
                    },
                    {
                        "option_id": "journalist",
                        "label": "Investigative Journalist",
                        "property_bonuses": {
                            "persuade": 20,
                            "listen": 15,
                            "library_use": 15,
                        },
                        "granted_tags": ["profession:journalist"],
                    },
                ],
            },
        ],
    }

    advancement_data: dict[str, Any] = {
        "skill_ticks": {
            "paradigm": "skill_usage_ticks",
            "tick_tag_prefix": "skill_tick:",
            "check_roll": {"kind": "dice_formula", "formula": "1d100"},
            "gain_roll": {"kind": "dice_formula", "formula": "1d6"},
            "max_skill_value": 99,
        },
    }

    provenance_data: dict[str, Any] = {
        "package_id": "grimdark_d100_investigative",
        "source_title": "Basic Roleplaying: Universal Game Engine (ORC Edition)",
        "license": "ORC License",
        "attribution": BRP_ORC_ATTRIBUTION,
        "compendium_count": len(compendium),
        "sources": [
            {
                "name": "BRP UGE ORC.md",
                "url": fetched["brp_orc:md"]["url"],
                "bytes": fetched["brp_orc:md"]["bytes"],
                "sha256": fetched["brp_orc:md"]["sha256"],
            }
        ],
    }
    ruleset_data, creation_data, advancement_data = apply_grimdark_d100_overlay(
        ruleset_data, creation_data, advancement_data
    )
    return ruleset_data, creation_data, advancement_data, compendium, provenance_data


def _build_narrative_2d6_package(
    fetched: Mapping[str, Mapping[str, Any]],
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    list[CompendiumEntry],
    dict[str, Any],
]:
    """Compile Blades in the Dark SRD (CC-BY-3.0) into narrative_2d6_clocks package."""
    bitd_bytes = fetched["bitd_srd:md"]["body"]
    bitd_text = bitd_bytes.decode("utf-8", errors="replace")
    parsed_bitd = parse_markdown(
        bitd_text,
        source_name="Blades-in-the-Dark-SRD.md",
        url=str(fetched["bitd_srd:md"]["url"]),
    )
    heading_map: dict[str, CompendiumCategory] = {
        "action": "action",
        "downtime": "action",
        "resistance": "action",
        "item": "item",
        "gear": "item",
        "load": "item",
        "harm": "condition",
        "trauma": "condition",
        "stress": "condition",
        "faction": "creature",
        "clock": "rule_note",
    }
    compendium = extract_markdown_compendium_entries(
        parsed_bitd,
        default_category="rule_note",
        min_body_chars=50,
        heading_category_map=heading_map,
        base_tags=("bitd_srd", "fitd"),
    )[:500]

    def _fitd_action_mech(mech_id: str, label: str, rating_prop: str) -> dict[str, Any]:
        return {
            "mech_id": mech_id,
            "label": label,
            "randomizer": {
                "kind": "dice_pool",
                "die_sides": 6,
                "pool_size_formula": f"@self.{rating_prop}",
                "success_threshold": 6,
                "zero_pool_mode": "roll_two_take_lowest",
            },
            "modifier_formula": "0",
            "tiers": [
                {
                    "tier_id": "crit",
                    "label": "Critical (Double 6s)",
                    "condition": "@roll.hits >= 2",
                    "outcome_kind": "success",
                    "effects": [
                        {
                            "kind": "advance_clock",
                            "target_scope": "scene",
                            "target_key": "heist_progress",
                            "formula": "2",
                        }
                    ],
                },
                {
                    "tier_id": "full_success",
                    "label": "Full Success (6)",
                    "condition": "@roll.kept_max >= 6",
                    "outcome_kind": "success",
                    "effects": [
                        {
                            "kind": "advance_clock",
                            "target_scope": "scene",
                            "target_key": "heist_progress",
                            "formula": "1",
                        }
                    ],
                },
                {
                    "tier_id": "mixed_success",
                    "label": "Partial Success (4-5)",
                    "condition": "@roll.kept_max >= 4",
                    "outcome_kind": "partial",
                    "effects": [
                        {
                            "kind": "advance_clock",
                            "target_scope": "scene",
                            "target_key": "heist_progress",
                            "formula": "1",
                        },
                        {
                            "kind": "advance_clock",
                            "target_scope": "scene",
                            "target_key": "alert_heat",
                            "formula": "1",
                        },
                    ],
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
                        },
                        {
                            "kind": "modify_pool",
                            "target_scope": "self",
                            "target_key": "stress",
                            "formula": "2",
                        },
                    ],
                },
            ],
        }

    action_ratings = (
        ("hunt", "Hunt"),
        ("study", "Study"),
        ("survey", "Survey"),
        ("tinker", "Tinker"),
        ("finesse", "Finesse"),
        ("prowl", "Prowl"),
        ("skirmish", "Skirmish"),
        ("wreck", "Wreck"),
        ("attune", "Attune"),
        ("command", "Command"),
        ("consort", "Consort"),
        ("sway", "Sway"),
    )
    properties: dict[str, Any] = {
        pid: {
            "prop_id": pid,
            "label": label,
            "value_kind": "int",
            "default_value": 1 if pid in {"prowl", "finesse", "sway"} else 0,
            "min_value": 0,
            "max_value": 4,
            "category": "action_rating",
        }
        for pid, label in action_ratings
    }
    properties.update(
        {
            "insight_attr": {
                "prop_id": "insight_attr",
                "label": "Insight",
                "value_kind": "int",
                "default_value": 1,
                "formula": (
                    "(@self.hunt > 0 ? 1 : 0) + (@self.study > 0 ? 1 : 0) + "
                    "(@self.survey > 0 ? 1 : 0) + (@self.tinker > 0 ? 1 : 0)"
                ),
                "category": "attribute",
            },
            "prowess_attr": {
                "prop_id": "prowess_attr",
                "label": "Prowess",
                "value_kind": "int",
                "default_value": 2,
                "formula": (
                    "(@self.finesse > 0 ? 1 : 0) + (@self.prowl > 0 ? 1 : 0) + "
                    "(@self.skirmish > 0 ? 1 : 0) + (@self.wreck > 0 ? 1 : 0)"
                ),
                "category": "attribute",
            },
            "resolve_attr": {
                "prop_id": "resolve_attr",
                "label": "Resolve",
                "value_kind": "int",
                "default_value": 1,
                "formula": (
                    "(@self.attune > 0 ? 1 : 0) + (@self.command > 0 ? 1 : 0) + "
                    "(@self.consort > 0 ? 1 : 0) + (@self.sway > 0 ? 1 : 0)"
                ),
                "category": "attribute",
            },
            "load_limit": {
                "prop_id": "load_limit",
                "label": "Load Limit",
                "value_kind": "int",
                "default_value": 5,
                "min_value": 3,
                "max_value": 9,
                "category": "core",
            },
        }
    )

    ruleset_data: dict[str, Any] = {
        "manifest": {
            "schema_version": "0.1.0",
            "package_type": "ruleset",
            "package_id": "narrative_2d6_clocks",
            "name": "Forged in the Dark (Blades SRD)",
            "version": "0.6.0",
            "description": (
                "Blades in the Dark SRD (CC-BY-3.0) ruleset featuring d6 action dice pools with "
                "zero-dice 2kl1 resolution, 12 action ratings, Stress & Trauma, Harm levels, "
                "Armor resistance, Progress/Heat clocks, and Playbook XP triggers."
            ),
            "authors": [
                "John Harper / Evil Hat Productions (BitD SRD)",
                "Meddah Ingestion Pipeline",
            ],
            "license": "CC-BY-3.0",
        },
        "declared_primitives": [
            "dice_pool_highest",
            "zero_pool_roll_two_lowest",
            "popcorn_spotlight",
            "progress_clocks",
            "resistance_reaction",
            "abstract_load",
            "playbook_triggers",
            "recovery_tiers",
        ],
        "properties": properties,
        "resource_pools": {
            "stress": {
                "pool_id": "stress",
                "label": "Stress",
                "default_current": 0,
                "max_formula": "9",
                "min_value": 0,
                "reset_on": "downtime",
                "track_segments": 9,
            },
            "trauma": {
                "pool_id": "trauma",
                "label": "Trauma",
                "default_current": 0,
                "max_formula": "4",
                "min_value": 0,
                "reset_on": "manual",
                "track_segments": 4,
            },
            "armor_uses": {
                "pool_id": "armor_uses",
                "label": "Armor Uses",
                "default_current": 1,
                "max_formula": "2",
                "min_value": 0,
                "reset_on": "score",
            },
            "harm_level": {
                "pool_id": "harm_level",
                "label": "Harm Level",
                "default_current": 0,
                "max_formula": "3",
                "min_value": 0,
                "reset_on": "manual",
                "track_segments": 3,
            },
            "playbook_xp": {
                "pool_id": "playbook_xp",
                "label": "Playbook XP",
                "default_current": 0,
                "max_formula": "8",
                "min_value": 0,
                "reset_on": "manual",
                "track_segments": 8,
            },
            "coin": {
                "pool_id": "coin",
                "label": "Coin",
                "default_current": 2,
                "max_formula": "16",
                "min_value": 0,
                "reset_on": "manual",
            },
        },
        "resolutions": {
            "fitd_prowl_roll": _fitd_action_mech(
                "fitd_prowl_roll", "FitD Prowl Action Roll", "prowl"
            ),
            "fitd_skirmish_roll": _fitd_action_mech(
                "fitd_skirmish_roll", "FitD Skirmish Action Roll", "skirmish"
            ),
            "fitd_tinker_roll": _fitd_action_mech(
                "fitd_tinker_roll", "FitD Tinker Action Roll", "tinker"
            ),
            "fitd_sway_roll": _fitd_action_mech("fitd_sway_roll", "FitD Sway Action Roll", "sway"),
            "fitd_attune_roll": _fitd_action_mech(
                "fitd_attune_roll", "FitD Attune Action Roll", "attune"
            ),
            "fitd_study_roll": _fitd_action_mech(
                "fitd_study_roll", "FitD Study Action Roll", "study"
            ),
        },
        "conditions": {
            "resisted_harm": {
                "condition_id": "resisted_harm",
                "label": "Armor / Resisted",
                "description": "Marked Armor or resisted a hard consequence.",
                "default_duration_turns": 1,
            },
            "harm_l1_lesser": {
                "condition_id": "harm_l1_lesser",
                "label": "Level 1 Harm (Reduced Effect)",
                "description": "Bruised, battered, or winded.",
                "property_modifiers": {"prowl": "-1"},
                "default_duration_turns": 2,
            },
            "harm_l2_moderate": {
                "condition_id": "harm_l2_moderate",
                "label": "Level 2 Harm (-1d)",
                "description": "Deep wound requiring downtime recovery.",
                "property_modifiers": {"skirmish": "-1"},
                "persistent_flag": True,
            },
            "harm_l3_severe": {
                "condition_id": "harm_l3_severe",
                "label": "Level 3 Harm (Incapacitated)",
                "description": "Need help to act; push yourself or receive aid.",
                "blocks_tags": ["strenuous"],
                "alert_message": (
                    "CRITICAL: Level 3 Harm (Incapacitated)! Push yourself or receive aid to act."
                ),
                "persistent_flag": True,
            },
            "traumatized": {
                "condition_id": "traumatized",
                "label": "Trauma Scar",
                "description": "Permanent psychological toll from maxing Stress.",
                "persistent_flag": True,
            },
        },
        "actions": {
            "infiltrate_action": {
                "action_id": "infiltrate_action",
                "label": "Prowl (Infiltrate & Slip Past)",
                "category": "action",
                "resolution_id": "fitd_prowl_roll",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "move", "heist", "prowess"],
            },
            "skirmish_action": {
                "action_id": "skirmish_action",
                "label": "Skirmish (Brawl & Grapple)",
                "category": "action",
                "resolution_id": "fitd_skirmish_roll",
                "allow_reactions": True,
                "requires_target": True,
                "tags": ["action", "combat", "prowess"],
            },
            "tinker_action": {
                "action_id": "tinker_action",
                "label": "Tinker (Locks, Traps & Mechanisms)",
                "category": "action",
                "resolution_id": "fitd_tinker_roll",
                "tags": ["action", "insight"],
            },
            "sway_action": {
                "action_id": "sway_action",
                "label": "Sway (Deceive & Manipulate)",
                "category": "action",
                "resolution_id": "fitd_sway_roll",
                "tags": ["action", "social", "resolve"],
            },
            "attune_action": {
                "action_id": "attune_action",
                "label": "Attune (Ghost Field)",
                "category": "action",
                "resolution_id": "fitd_attune_roll",
                "tags": ["action", "arcane", "resolve"],
            },
            "study_action": {
                "action_id": "study_action",
                "label": "Study (Scrutinize Details)",
                "category": "action",
                "resolution_id": "fitd_study_roll",
                "tags": ["action", "insight"],
            },
            "resist_consequence": {
                "action_id": "resist_consequence",
                "label": "Mark Armor / Resist",
                "category": "reaction",
                "trigger": "on_targeted",
                "pool_costs": {"armor_uses": "1"},
                "default_effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "resisted_harm",
                        "formula": "1",
                    }
                ],
                "tags": ["reaction", "resistance"],
            },
            "clear_stress_downtime": {
                "action_id": "clear_stress_downtime",
                "label": "Indulge Vice / Recover Harm",
                "category": "action",
                "default_effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "self",
                        "target_key": "stress",
                        "formula": "-roll('1d6')",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "harm_l1_lesser",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "harm_l2_moderate",
                    },
                    {
                        "kind": "remove_condition",
                        "target_scope": "self",
                        "target_key": "harm_l3_severe",
                    },
                ],
                "tags": ["downtime"],
            },
            "push_yourself": {
                "action_id": "push_yourself",
                "label": "Push Yourself (+2 Stress -> +1 Progress)",
                "category": "action",
                "requires": "@self.pools.stress <= 7",
                "pool_costs": {"stress": "2"},
                "default_effects": [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "heist_progress",
                        "formula": "1",
                    }
                ],
                "tags": ["action", "stress"],
            },
            "devils_bargain": {
                "action_id": "devils_bargain",
                "label": "Accept Devil's Bargain (+1 Progress, +2 Heat)",
                "category": "action",
                "default_effects": [
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "heist_progress",
                        "formula": "1",
                    },
                    {
                        "kind": "advance_clock",
                        "target_scope": "scene",
                        "target_key": "alert_heat",
                        "formula": "2",
                    },
                ],
                "tags": ["action", "bargain"],
            },
        },
        "event_hooks": {
            "on_trauma_stress": {
                "hook_id": "on_trauma_stress",
                "event_name": "on_action_resolved",
                "condition": "@self.pools.stress >= 9 && !has_condition(@self, 'traumatized')",
                "effects": [
                    {
                        "kind": "modify_pool",
                        "target_scope": "self",
                        "target_key": "trauma",
                        "formula": "1",
                    },
                    {
                        "kind": "add_condition",
                        "target_scope": "self",
                        "target_key": "traumatized",
                        "formula": "1",
                    },
                    {
                        "kind": "modify_pool",
                        "target_scope": "self",
                        "target_key": "stress",
                        "formula": "-@self.pools.stress",
                    },
                ],
            }
        },
        "flow_config": {
            "default_mode": "popcorn_spotlight",
            "initiative_formula": "@self.prowl",
            "recovery_tiers": {
                "downtime_indulge": {
                    "tier_id": "downtime_indulge",
                    "label": "Downtime Recovery",
                    "duration_seconds": 3600,
                    "resets_pools_matching": ["downtime"],
                    "clears_non_persistent_conditions": False,
                    "is_default": True,
                },
                "score_reset": {
                    "tier_id": "score_reset",
                    "label": "Between-Score Recovery",
                    "duration_seconds": 14400,
                    "resets_pools_matching": ["downtime", "score"],
                    "clears_non_persistent_conditions": True,
                },
            },
        },
    }

    creation_data: dict[str, Any] = {
        "starting_pools": {
            "stress": 0,
            "trauma": 0,
            "armor_uses": 1,
            "coin": 2,
            "playbook_xp": 0,
        },
        "steps": [
            {
                "kind": "package_pick",
                "step_id": "playbook_pick",
                "label": "Choose Blades in the Dark Playbook",
                "options": [
                    {
                        "option_id": "cutter",
                        "label": "Cutter",
                        "property_bonuses": {"skirmish": 2, "command": 1},
                        "granted_tags": ["playbook:cutter"],
                    },
                    {
                        "option_id": "hound",
                        "label": "Hound",
                        "property_bonuses": {"hunt": 2, "survey": 1},
                        "granted_tags": ["playbook:hound"],
                    },
                    {
                        "option_id": "leech",
                        "label": "Leech",
                        "property_bonuses": {"tinker": 2, "wreck": 1},
                        "granted_tags": ["playbook:leech"],
                    },
                    {
                        "option_id": "lurk",
                        "label": "Lurk",
                        "property_bonuses": {"prowl": 1, "finesse": 1},
                        "granted_tags": ["playbook:lurk"],
                    },
                    {
                        "option_id": "slide",
                        "label": "Slide",
                        "property_bonuses": {"consort": 1, "sway": 2},
                        "granted_tags": ["playbook:slide"],
                    },
                    {
                        "option_id": "spider",
                        "label": "Spider",
                        "property_bonuses": {"consort": 2, "study": 1},
                        "granted_tags": ["playbook:spider"],
                    },
                    {
                        "option_id": "whisper",
                        "label": "Whisper",
                        "property_bonuses": {"attune": 2, "study": 1},
                        "granted_tags": ["playbook:whisper"],
                    },
                ],
            },
            {
                "kind": "array_assign",
                "step_id": "action_dots_array",
                "label": "Assign Starting Action Dots",
                "target_properties": ["prowl", "finesse", "sway", "attune"],
                "array_values": [2, 1, 1, 0],
            },
        ],
    }

    advancement_data: dict[str, Any] = {
        "playbook_triggers": {
            "paradigm": "playbook_triggers",
            "xp_clock_pool_id": "playbook_xp",
            "advancement_threshold": 8,
            "triggers": [
                "desperate_action",
                "addressed_challenge_stealth_or_subterfuge",
                "expressed_beliefs_drives_heritage",
                "struggled_with_vice_or_trauma",
            ],
        },
    }

    provenance_data: dict[str, Any] = {
        "package_id": "narrative_2d6_clocks",
        "source_title": "Blades in the Dark System Reference Document",
        "license": "CC-BY-3.0",
        "attribution": BITD_ATTRIBUTION,
        "compendium_count": len(compendium),
        "sources": [
            {
                "name": "Blades-in-the-Dark-SRD.md",
                "url": fetched["bitd_srd:md"]["url"],
                "bytes": fetched["bitd_srd:md"]["bytes"],
                "sha256": fetched["bitd_srd:md"]["sha256"],
            }
        ],
    }
    ruleset_data, creation_data, advancement_data = apply_narrative_2d6_overlay(
        ruleset_data, creation_data, advancement_data
    )
    return ruleset_data, creation_data, advancement_data, compendium, provenance_data


def _validate_and_write_package(
    pkg_dir: Path,
    ruleset_data: Mapping[str, Any],
    creation_data: Mapping[str, Any],
    advancement_data: Mapping[str, Any],
    compendium: Sequence[CompendiumEntry],
    provenance_data: Mapping[str, Any],
) -> tuple[int, int]:
    """Validate via Ruleset VM & ingestion pipeline and persist showcase JSON artifacts."""
    ruleset, _staging_job = import_ruleset_data(
        ruleset_data,
        source_name=f"{pkg_dir.name}/ruleset.json",
    )
    graph_errors = ruleset.validate_graph()
    if graph_errors:
        raise RuntimeError(f"{pkg_dir.name} validate_graph errors: {graph_errors}")
    lint_report = lint_ruleset_schema(ruleset)
    if lint_report.diagnostics:
        details = [(d.code, d.block_key, d.message) for d in lint_report.diagnostics]
        raise RuntimeError(f"{pkg_dir.name} lint_ruleset_schema diagnostics: {details}")

    CreationGraphSpec.model_validate(creation_data)
    AdvancementGraphSpec.model_validate(advancement_data)

    pkg_dir.mkdir(parents=True, exist_ok=True)
    (pkg_dir / "ruleset.json").write_text(
        json.dumps(ruleset.model_dump(mode="json", exclude_none=True), indent=2) + "\n",
        encoding="utf-8",
    )
    (pkg_dir / "creation.json").write_text(
        json.dumps(creation_data, indent=2) + "\n",
        encoding="utf-8",
    )
    (pkg_dir / "advancement.json").write_text(
        json.dumps(advancement_data, indent=2) + "\n",
        encoding="utf-8",
    )
    (pkg_dir / "compendium.json").write_text(
        json.dumps([c.model_dump(mode="json") for c in compendium], indent=2) + "\n",
        encoding="utf-8",
    )
    (pkg_dir / "provenance.json").write_text(
        json.dumps(provenance_data, indent=2) + "\n",
        encoding="utf-8",
    )
    return len(ruleset.actions), len(compendium)


def verify_offline() -> int:
    """Validate all 3 showcase SRD directories from disk with FTS5 compendium queries."""
    expected_queries = {
        "classic_d20_fantasy": "Longsword",
        "grimdark_d100_investigative": "Sanity",
        "narrative_2d6_clocks": "Stress",
    }
    for pkg_id, query in expected_queries.items():
        pkg_dir = SHOWCASE_DIR / pkg_id
        for fname in (
            "ruleset.json",
            "creation.json",
            "advancement.json",
            "compendium.json",
            "provenance.json",
        ):
            fpath = pkg_dir / fname
            if not fpath.is_file():
                raise FileNotFoundError(f"Missing expected showcase artifact: {fpath}")

        ruleset = RulesetSchema.model_validate_json((pkg_dir / "ruleset.json").read_text("utf-8"))
        graph_errors = ruleset.validate_graph()
        if graph_errors:
            raise RuntimeError(f"{pkg_id} validate_graph errors: {graph_errors}")
        lint_report = lint_ruleset_schema(ruleset)
        if lint_report.diagnostics:
            raise RuntimeError(
                f"{pkg_id} lint_ruleset_schema diagnostics: {lint_report.diagnostics}"
            )
        CreationGraphSpec.model_validate_json((pkg_dir / "creation.json").read_text("utf-8"))
        AdvancementGraphSpec.model_validate_json((pkg_dir / "advancement.json").read_text("utf-8"))

        raw_comp = json.loads((pkg_dir / "compendium.json").read_text("utf-8"))
        if not isinstance(raw_comp, list) or not raw_comp:
            raise RuntimeError(f"{pkg_id} compendium.json is empty")
        comp_entries = [CompendiumEntry.model_validate(item) for item in raw_comp]

        prov = json.loads((pkg_dir / "provenance.json").read_text("utf-8"))
        if not prov.get("sources") or not all(
            isinstance(src.get("sha256"), str) and len(src["sha256"]) == 64
            for src in prov["sources"]
        ):
            raise RuntimeError(f"{pkg_id} provenance.json missing valid SHA-256 source records")

        idx = CompendiumIndex(":memory:")
        idx.upsert_entries(comp_entries)
        hits = idx.search(query, limit=5)
        if not hits:
            raise RuntimeError(f"{pkg_id} FTS5 query '{query}' returned 0 hits")
        print(
            f"[verify-offline] {pkg_id}: ruleset OK ({len(ruleset.actions)} actions), "
            f"compendium={len(comp_entries)} entries, query='{query}' hits={len(hits)}"
        )
    return 0


def run_live() -> int:
    """Fetch all 3 live SRD sources, compile packages, write disk artifacts, and verify."""
    fetched = _fetch_live_sources()
    builders = (
        ("classic_d20_fantasy", _build_classic_d20_package),
        ("grimdark_d100_investigative", _build_grimdark_d100_package),
        ("narrative_2d6_clocks", _build_narrative_2d6_package),
    )
    for pkg_id, builder in builders:
        rs_data, cr_data, adv_data, comp_entries, prov_data = builder(fetched)
        act_count, comp_count = _validate_and_write_package(
            SHOWCASE_DIR / pkg_id,
            rs_data,
            cr_data,
            adv_data,
            comp_entries,
            prov_data,
        )
        print(f"[ingest-live] {pkg_id}: wrote {act_count} actions, {comp_count} compendium entries")
    return verify_offline()


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for live SRD ingestion and offline verification."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Fetch public SRDs and compile packages.")
    mode.add_argument(
        "--verify-offline",
        action="store_true",
        help="Validate compiled showcase SRD artifacts offline with FTS5 queries.",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.live:
        return run_live()
    return verify_offline()


if __name__ == "__main__":
    raise SystemExit(main())
