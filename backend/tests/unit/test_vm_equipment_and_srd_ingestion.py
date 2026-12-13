"""Unit and integration verification for VM equipped slot stats, roll() effects,
zero-dice FitD pools, MUD equip/wear/rest commands, and SRD ingestion.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cli import CampaignMetadata, MudSessionEngine
from app.cli.models import AdventureModuleSpec, RoomItemSpec, RoomNodeSpec
from app.cli.session_runtime import SessionRuntime
from app.ingestion import (
    CompendiumEntry,
    CompendiumIndex,
    extract_markdown_compendium_entries,
    ingest_catalog_records,
    lint_ruleset_schema,
    parse_markdown,
)
from app.ruleset_vm import (
    ActionBlock,
    AdvancementGraphSpec,
    CapacityRule,
    ConditionBlock,
    CreationGraphSpec,
    EffectSpec,
    EntityState,
    FlowConfig,
    InventoryConfigBlock,
    InventoryGraphState,
    ItemNode,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    RecoveryTierSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    VmEvent,
    WearableLayerSpec,
    add_item,
    apply_event,
    compute_entity_view,
    equip_to_node,
    execute_action,
    initialize_scene_state,
    replay_events,
    state_hash,
    unequip_node,
    wear_item,
)

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]
SHOWCASE_DIR = REPO_ROOT / "sample_rulesets" / "showcase"


def _build_equipment_test_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="equip_roll_test",
            name="Equipment & Roll Effects Test",
            version="0.1.0",
        ),
        properties={
            "might": PropertyBlock(prop_id="might", label="Might", default_value=3),
            "defense": PropertyBlock(
                prop_id="defense",
                label="Defense",
                default_value=10,
                formula=(
                    "(exists(@self.equipped.worn_armor.armor_base) ? "
                    "@self.equipped.worn_armor.armor_base : 10) + "
                    "(exists(@self.equipped.off_hand.shield_bonus) ? "
                    "@self.equipped.off_hand.shield_bonus : 0)"
                ),
                category="derived",
            ),
            "rating": PropertyBlock(prop_id="rating", label="Zero Rating", default_value=0),
        },
        resource_pools={
            "vitality": ResourcePoolBlock(
                pool_id="vitality",
                label="Vitality",
                default_current=20,
                max_formula="20",
                reset_on="long_rest",
            ),
            "stamina": ResourcePoolBlock(
                pool_id="stamina",
                label="Stamina",
                default_current=4,
                max_formula="4",
                reset_on="short_rest",
            ),
        },
        resolutions={
            "strike_res": ResolutionMechanicBlock(
                mech_id="strike_res",
                label="Strike",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="@self.might",
                target_formula="5",
                tiers=(
                    OutcomeTier(
                        tier_id="hit",
                        label="Hit",
                        condition="@roll.total >= 2",
                        effects=(
                            EffectSpec(
                                kind="modify_pool",
                                target_scope="target",
                                target_key="vitality",
                                formula=(
                                    "-max(1, (exists(@self.equipped.main_hand.damage_die) ? "
                                    "roll(@self.equipped.main_hand.damage_die) : roll('1d4')) + "
                                    "@self.might)"
                                ),
                            ),
                        ),
                    ),
                    OutcomeTier(tier_id="miss", label="Miss", condition="true", effects=()),
                ),
            ),
            "zero_pool_res": ResolutionMechanicBlock(
                mech_id="zero_pool_res",
                label="Zero Pool 2kl1",
                randomizer=RandomizerSpec(
                    kind="dice_pool",
                    die_sides=6,
                    pool_size_formula="@self.rating",
                    success_threshold=6,
                    zero_pool_mode="roll_two_take_lowest",
                ),
                tiers=(
                    OutcomeTier(
                        tier_id="full",
                        label="Full",
                        condition="@roll.kept_max >= 6",
                        effects=(),
                    ),
                    OutcomeTier(
                        tier_id="partial",
                        label="Partial",
                        condition="@roll.kept_max >= 4",
                        effects=(),
                    ),
                    OutcomeTier(tier_id="miss", label="Bad", condition="true", effects=()),
                ),
            ),
        },
        conditions={
            "winded": ConditionBlock(
                condition_id="winded",
                label="Winded",
                description="Clears on long rest.",
                persistent_flag=False,
            ),
            "deep_wound": ConditionBlock(
                condition_id="deep_wound",
                label="Deep Wound",
                description="Persists across rests until treated.",
                persistent_flag=True,
            ),
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                resolution_id="strike_res",
                requires_target=True,
            ),
            "desperate_attempt": ActionBlock(
                action_id="desperate_attempt",
                label="Desperate Attempt",
                resolution_id="zero_pool_res",
            ),
        },
        flow_config=FlowConfig(
            default_mode="freeform",
            recovery_tiers={
                "short_rest": RecoveryTierSpec(
                    tier_id="short_rest",
                    label="Short Rest",
                    duration_seconds=3600,
                    resets_pools_matching=("short_rest",),
                    clears_non_persistent_conditions=False,
                ),
                "long_rest": RecoveryTierSpec(
                    tier_id="long_rest",
                    label="Long Rest",
                    duration_seconds=28800,
                    resets_pools_matching=("short_rest", "long_rest"),
                    clears_non_persistent_conditions=True,
                ),
            },
        ),
        inventory_config=InventoryConfigBlock(
            slot_aliases={"worn_armor": ("protective_armor", "torso")},
        ),
    )


def test_equipped_weapon_roll_effect_and_rng_replay_determinism() -> None:
    """Equipped weapon stats & roll() in EffectSpec replay with identical state_hash."""
    rs = _build_equipment_test_ruleset()
    blade = ItemNode(
        item_id="greatsword",
        template_id="greatsword",
        name="Greatsword",
        attachable_nodes=("main_hand",),
        item_stats={"damage_die": "2d6"},
    )
    buckler = ItemNode(
        item_id="buckler",
        template_id="buckler",
        name="Steel Buckler",
        attachable_nodes=("off_hand",),
        item_stats={"shield_bonus": 2},
    )
    hauberk = ItemNode(
        item_id="chain_hauberk",
        template_id="chain_hauberk",
        name="Chain Hauberk",
        wearable=WearableLayerSpec(
            layer_id="protective_armor",
            covered_locations=("torso",),
            mitigation_value=4,
        ),
        item_stats={"armor_base": 14},
    )

    inv = InventoryGraphState(root_capacity=CapacityRule(mode="unlimited"))
    inv = add_item(inv, blade)
    inv = add_item(inv, buckler)
    inv = add_item(inv, hauberk)
    inv = equip_to_node(inv, "greatsword", "main_hand")
    inv = equip_to_node(inv, "buckler", "off_hand")
    inv = wear_item(inv, "chain_hauberk")

    hero = EntityState(
        entity_id="pc_hero",
        name="Rowan",
        base_properties={"might": 3, "rating": 0},
        pools={"vitality": 20, "stamina": 4},
        is_player_controlled=True,
    )
    foe = EntityState(
        entity_id="foe_1",
        name="Training Dummy",
        base_properties={"might": 1},
        pools={"vitality": 30, "stamina": 4},
    )

    scene0 = initialize_scene_state(
        rs,
        "equip_scene",
        [hero, foe],
        scene_seed="equip-roll-seed-1",
        entity_inventories={"pc_hero": inv},
    )
    evt_eq = VmEvent(
        event_id="evt_000001",
        event_type="INVENTORY_EQUIPPED",
        actor_id="pc_hero",
        payload={"entity_id": "pc_hero", "inventory": inv.model_dump(mode="json")},
    )
    scene1 = apply_event(rs, scene0, evt_eq)

    view = compute_entity_view(rs, scene1.entities["pc_hero"])
    assert view.equipped_slots["main_hand"]["damage_die"] == "2d6"
    assert view.equipped_slots["worn_armor"]["armor_base"] == 14
    assert view.properties["defense"] == 16  # 14 armor_base + 2 shield_bonus

    res_a = execute_action(rs, scene1, "pc_hero", "strike", target_id="foe_1")
    res_b = execute_action(rs, scene1, "pc_hero", "strike", target_id="foe_1")

    assert state_hash(res_a.state) == state_hash(res_b.state)
    assert any(
        ev.event_type == "RNG_ADVANCED"
        and ev.payload.get("stream_state")
        and isinstance(ss := ev.payload.get("stream_state"), dict)
        and dict(ss).get("stream_name") == "effects"
        for ev in res_a.events
    )
    replayed = replay_events(rs, scene0, [evt_eq, *res_a.events])
    assert state_hash(replayed) == state_hash(res_a.state)
    assert res_a.state.entities["foe_1"].pools["vitality"] < 30

    # Unequip main_hand -> falls back cleanly to 1d4 unarmed formula
    inv_unarmed = unequip_node(inv, "main_hand")
    evt_uneq = VmEvent(
        event_id="evt_000002",
        event_type="INVENTORY_EQUIPPED",
        actor_id="pc_hero",
        payload={"entity_id": "pc_hero", "inventory": inv_unarmed.model_dump(mode="json")},
    )
    scene2 = apply_event(rs, scene0, evt_uneq)
    assert "main_hand" not in scene2.entities["pc_hero"].equipped_slots
    res_unarmed = execute_action(rs, scene2, "pc_hero", "strike", target_id="foe_1")
    assert res_unarmed.state.entities["foe_1"].pools["vitality"] < 30


def test_fitd_zero_dice_pool_rolls_two_take_lowest() -> None:
    """Zero-dice pool with zero_pool_mode='roll_two_take_lowest' rolls 2 dice and keeps min."""
    rs = _build_equipment_test_ruleset()
    actor = EntityState(
        entity_id="pc_1",
        name="Wren",
        base_properties={"might": 0, "rating": 0},
        pools={"vitality": 10, "stamina": 4},
        is_player_controlled=True,
    )
    scene = initialize_scene_state(rs, "fitd_0d", [actor], scene_seed="fitd-zero-pool-seed")
    res = execute_action(rs, scene, "pc_1", "desperate_attempt")
    assert res.roll_result is not None
    assert len(res.roll_result.raw_rolls) == 2
    assert res.roll_result.kept_rolls == (min(res.roll_result.raw_rolls),)
    assert "2kl1" in res.roll_result.breakdown


def test_mud_equip_wear_doff_drop_and_recovery_tiers() -> None:
    """MUD commands manage equipment state via INVENTORY_EQUIPPED and honor recovery_tiers."""
    rs = _build_equipment_test_ruleset()
    adv = AdventureModuleSpec(
        module_id="equip_mud_adv",
        title="Equipment Test Keep",
        ruleset_id="equip_roll_test",
        start_room_id="armory",
        rooms=(
            RoomNodeSpec(
                room_id="armory",
                name="Armory",
                description="Weapons and armor racks line the walls.",
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="halberd",
                name="Steel Halberd",
                description="A heavy polearm.",
                room_id="armory",
                attachable_nodes=("main_hand",),
                item_stats={"damage_die": "1d10"},
            ),
            RoomItemSpec(
                item_id="brigandine",
                name="Brigandine Coat",
                description="Riveted torso armor.",
                room_id="armory",
                wearable_slot="torso",
                wearable_layer="protective_armor",
                mitigation_value=4,
                item_stats={"armor_base": 15},
            ),
        ),
    )
    engine = MudSessionEngine(
        CampaignMetadata(
            campaign_id="camp_eq",
            name="Equip Test",
            ruleset_id="equip_roll_test",
            ruleset_hash=rs.content_hash(),
            scene_seed="mud-eq-seed",
        ),
        rs,
        adventure=adv,
        actor_name="Rowan",
    )

    assert not engine.execute_command("take halberd").error
    assert not engine.execute_command("take brigandine").error
    assert "Equipped Steel Halberd" in "\n".join(
        engine.execute_command("equip halberd main_hand").output_lines
    )
    assert "put on Brigandine Coat" in "\n".join(
        engine.execute_command("wear brigandine").output_lines
    )
    gear_out = "\n".join(engine.execute_command("gear").output_lines)
    assert "main_hand: Steel Halberd (halberd)" in gear_out
    assert "Brigandine Coat (brigandine)" in gear_out
    assert engine.state.entities["pc_lead"].equipped_slots["main_hand"]["damage_die"] == "1d10"
    assert compute_entity_view(rs, engine.state.entities["pc_lead"]).properties["defense"] == 15

    # Drop currently equipped weapon -> INVENTORY_EQUIPPED keeps EntityState.equipped_slots in sync
    assert not engine.execute_command("drop halberd").error
    assert "main_hand" not in engine.state.entities["pc_lead"].equipped_slots

    # Test doff + unequip
    assert "remove Brigandine Coat" in "\n".join(
        engine.execute_command("doff brigandine").output_lines
    )
    assert "worn_armor" not in engine.state.entities["pc_lead"].equipped_slots

    # Test recovery_tiers & persistent_flag preservation
    assert not engine.execute_command("sheet set pool stamina 1 spend_stamina").error
    assert not engine.execute_command("sheet set pool vitality 8 take_damage").error
    assert not engine.execute_command("sheet cond add winded 3").error
    assert not engine.execute_command("sheet cond add deep_wound 3").error

    short_res = engine.execute_command("rest short")
    assert not short_res.error
    pc_after_short = engine.state.entities["pc_lead"]
    assert pc_after_short.pools["stamina"] == 4
    assert pc_after_short.pools["vitality"] == 8  # long_rest pool untouched on short_rest
    assert "winded" in pc_after_short.conditions
    assert "deep_wound" in pc_after_short.conditions
    assert engine.state.elapsed_world_seconds == 3600

    long_res = engine.execute_command("rest long")
    assert not long_res.error
    pc_after_long = engine.state.entities["pc_lead"]
    assert pc_after_long.pools["vitality"] == 20
    assert "winded" not in pc_after_long.conditions
    assert "deep_wound" in pc_after_long.conditions  # persistent_flag=True preserved


def test_agnostic_catalog_and_markdown_compendium_ingestion_and_session_seeding(
    tmp_path: Path,
) -> None:
    """Verify catalog/Markdown compendium ingestion and SessionRuntime seeding."""
    cat_entries = ingest_catalog_records(
        [
            {
                "index": "quarterstaff",
                "name": "Quarterstaff",
                "desc": ["A balanced wooden stave usable with one or two hands."],
                "damage": {"damage_dice": "1d6"},
            }
        ],
        category="item",
        source_name="Test Equipment Catalog",
        structured_keys=("damage",),
        tags=("weapon",),
    )
    assert len(cat_entries) == 1
    assert cat_entries[0].category == "item"
    assert cat_entries[0].structured_fields["damage"]

    md_doc = parse_markdown(
        "# Core Rules\n\n## Wound Recovery\n\n"
        "Rest restores fatigue but deep wounds require surgery.\n",
        source_name="manual.md",
    )
    md_entries = extract_markdown_compendium_entries(
        md_doc,
        heading_category_map={"wound": "condition"},
        base_tags=("test_srd",),
    )
    assert len(md_entries) == 1
    assert md_entries[0].category == "condition"
    assert md_entries[0].citation.anchor == "wound-recovery"

    # SessionRuntime loads bundled classic_d20_fantasy compendium.json into FTS5 index
    rs_path = SHOWCASE_DIR / "classic_d20_fantasy" / "ruleset.json"
    rs = RulesetSchema.model_validate_json(rs_path.read_text(encoding="utf-8"))
    engine = MudSessionEngine(
        CampaignMetadata(
            campaign_id="camp_srd_comp",
            name="SRD Compendium Test",
            ruleset_id="classic_d20_fantasy",
            ruleset_hash=rs.content_hash(),
            ruleset_path=str(rs_path),
            scene_seed="comp-seed",
        ),
        rs,
        ruleset_path=rs_path,
        actor_name="Lyra",
    )
    runtime = SessionRuntime(engine, tmp_path / "runtime_camp")
    hits = runtime.compendium_index.search("Longsword", limit=5)
    assert len(hits) >= 1
    assert any("Longsword" in h.entry.title for h in hits)


@pytest.mark.parametrize(
    ("pkg_id", "query"),
    [
        ("classic_d20_fantasy", "Longsword"),
        ("grimdark_d100_investigative", "Sanity"),
        ("narrative_2d6_clocks", "Stress"),
    ],
)
def test_showcase_ingested_srd_packages_offline_integrity(pkg_id: str, query: str) -> None:
    """Verify all 3 ingested showcase SRD directories compile, lint cleanly, and index in FTS5."""
    pkg_dir = SHOWCASE_DIR / pkg_id
    rs = RulesetSchema.model_validate_json((pkg_dir / "ruleset.json").read_text("utf-8"))
    assert rs.validate_graph() == []
    lint_report = lint_ruleset_schema(rs)
    assert lint_report.diagnostics == ()

    CreationGraphSpec.model_validate_json((pkg_dir / "creation.json").read_text("utf-8"))
    AdvancementGraphSpec.model_validate_json((pkg_dir / "advancement.json").read_text("utf-8"))

    comp_raw = json.loads((pkg_dir / "compendium.json").read_text("utf-8"))
    assert isinstance(comp_raw, list)
    assert len(comp_raw) >= 100
    entries = [CompendiumEntry.model_validate(item) for item in comp_raw]

    prov = json.loads((pkg_dir / "provenance.json").read_text("utf-8"))
    assert prov["package_id"] == pkg_id
    assert prov["license"]
    assert all(len(src["sha256"]) == 64 for src in prov["sources"])

    idx = CompendiumIndex(":memory:")
    idx.upsert_entries(entries)
    assert idx.search(query, limit=5)
