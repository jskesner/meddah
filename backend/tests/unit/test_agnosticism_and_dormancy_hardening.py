"""Regression suite for Golden Rule #1 (Absolute Agnosticism) and #4 (Strict Dormancy)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.cli import CampaignMetadata, MudSessionEngine, load_adventure_for_ruleset
from app.cli.models import AdventureModuleSpec, AdventureNpcSpec, RoomNodeSpec, RoomPropSpec
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import (
    ListenerAcousticState,
    ListenerLanguageProfile,
    SpeakerAcousticState,
    WhisperEavesdropListener,
    evaluate_speech_gating,
    parse_mud_command,
    resolve_whisper_eavesdrop,
)
from app.ruleset_vm import (
    ActionBlock,
    CapacityRule,
    ConditionBlock,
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
    WearableLayerSpec,
    add_item,
    compute_equipped_slots,
    initialize_scene_state,
    wear_item,
)

pytestmark = pytest.mark.zero_ai


def _custom_sci_fi_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="custom_void_ops",
            name="Void Ops",
            version="0.1.0",
        ),
        properties={
            "edge": PropertyBlock(prop_id="edge", label="Edge", default_value=2),
            "hull_rating": PropertyBlock(
                prop_id="hull_rating",
                label="Hull Rating",
                default_value=0,
                formula=(
                    "exists(@self.equipped.exo_rig.plating) ? @self.equipped.exo_rig.plating : 0"
                ),
                category="derived",
            ),
        },
        resource_pools={
            "stamina": ResourcePoolBlock(
                pool_id="stamina",
                label="Stamina",
                default_current=6,
                max_formula="6",
                reset_on="breather_cycle",
            ),
        },
        resolutions={
            "scan_mech": ResolutionMechanicBlock(
                mech_id="scan_mech",
                label="Sensor Sweep",
                randomizer=RandomizerSpec(kind="none", base_value=5),
                target_formula="5",
                tiers=(
                    OutcomeTier(
                        tier_id="glancing_omen",
                        label="Glancing Omen",
                        condition="@roll.total >= 5",
                        outcome_kind="success",
                    ),
                    OutcomeTier(
                        tier_id="catastrophe_zero",
                        label="Catastrophe Zero",
                        condition="true",
                        outcome_kind="failure",
                    ),
                ),
            ),
        },
        conditions={
            "signal_jammed": ConditionBlock(
                condition_id="signal_jammed",
                label="Signal Jammed",
                description="Mental comms blocked.",
                capability_blocks=("mental",),
            ),
            "breach_alarm": ConditionBlock(
                condition_id="breach_alarm",
                label="Suit Breach",
                description="Critical hull integrity failure.",
                alert_message="ALERT: Seal breach! Run 'use emergency_patch' immediately.",
                persistent_flag=True,
            ),
        },
        actions={
            "sensor_ping": ActionBlock(
                action_id="sensor_ping",
                label="Sensor Ping",
                category="action",
                resolution_id="scan_mech",
            ),
            "drone_zap": ActionBlock(
                action_id="drone_zap",
                label="Drone Zap",
                category="action",
                default_effects=(
                    EffectSpec(
                        kind="add_condition",
                        target_scope="target",
                        target_key="breach_alarm",
                        formula="1",
                    ),
                ),
            ),
            "emergency_patch": ActionBlock(
                action_id="emergency_patch",
                label="Emergency Patch",
                category="action",
                default_effects=(
                    EffectSpec(
                        kind="remove_condition",
                        target_scope="self",
                        target_key="breach_alarm",
                    ),
                ),
            ),
        },
        flow_config=FlowConfig(
            recovery_tiers={
                "deep_cycle": RecoveryTierSpec(
                    tier_id="deep_cycle",
                    label="Deep Cycle",
                    duration_seconds=1200,
                    resets_pools_matching=("other",),
                ),
                "quick_breather": RecoveryTierSpec(
                    tier_id="quick_breather",
                    label="Quick Breather",
                    duration_seconds=180,
                    resets_pools_matching=("breather_cycle",),
                    is_default=True,
                ),
            }
        ),
        inventory_config=InventoryConfigBlock(
            attachment_nodes=("rig_mount", "utility_bay"),
            slot_aliases={"exo_rig": ("protective_armor", "torso")},
        ),
    )


def test_arbitrary_custom_ruleset_uses_neutral_sandbox_and_dormant_comms(tmp_path: Path) -> None:
    """Custom rulesets never inherit Ashfall lore or pre-seeded fantasy comms."""
    rs = _custom_sci_fi_ruleset()
    adv = load_adventure_for_ruleset(rs)
    assert adv.start_room_id == "sandbox_origin"
    assert all("ashfall" not in rm.room_id for rm in adv.rooms)
    assert all("Ashfall" not in rm.name for rm in adv.rooms)

    meta = CampaignMetadata(
        campaign_id="camp_void",
        name="Void Ops",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="void-seed-1",
    )
    engine = MudSessionEngine(meta, rs)
    runtime = SessionRuntime(engine, tmp_path / "camp_void")

    # Golden Rule #4: channels & languages stay strictly dormant unless declared
    assert runtime.channel_registry.presets == {}
    assert list(runtime.languages) == ["common"]

    from app.multiplayer import SeatRecord as MultiplayerSeatRecord
    from app.multiplayer import TablePolicyConfig

    snap = runtime.build_snapshot(
        seat=MultiplayerSeatRecord(seat_id="seat_1", display_name="GM", seat_role="gm"),
        policy=TablePolicyConfig(),
    )
    assert snap["comms"] == {
        "channels": [],
        "languages": [{"id": "common", "label": "Common"}],
    }


def test_equipped_slot_aliases_outcome_kind_alert_message_and_default_recovery() -> None:
    """VM & MUD rely on declarative schema fields instead of hardcoded IDs."""
    rs = _custom_sci_fi_ruleset()

    rig = ItemNode(
        item_id="void_rig",
        template_id="void_rig",
        name="Void Rig",
        wearable=WearableLayerSpec(
            layer_id="protective_armor",
            covered_locations=("torso",),
            mitigation_value=3,
        ),
        item_stats={"plating": 7},
    )
    inv = wear_item(
        add_item(InventoryGraphState(root_capacity=CapacityRule(mode="unlimited")), rig), "void_rig"
    )

    # Without slot_aliases, worn_armor is NOT synthesized magically
    raw_slots = compute_equipped_slots(inv)
    assert "worn_armor" not in raw_slots
    assert raw_slots["protective_armor"]["plating"] == 7
    assert raw_slots["torso"]["plating"] == 7

    aliased_slots = compute_equipped_slots(
        inv, slot_aliases=rs.inventory_config.slot_aliases if rs.inventory_config else None
    )
    assert aliased_slots["exo_rig"]["plating"] == 7

    # Prop check outcome driven by OutcomeTier.outcome_kind + custom alert_message + is_default rest
    adv = AdventureModuleSpec(
        module_id="void_test_adv",
        title="Void Station",
        ruleset_id="custom_void_ops",
        start_room_id="airlock",
        rooms=(
            RoomNodeSpec(
                room_id="airlock",
                name="Airlock",
                description="Metal deck plating.",
                exits={"north": "docking_bay"},
                npc_ids=("npc_drone",),
                props=(
                    RoomPropSpec(
                        prop_id="beacon",
                        name="Survey Beacon",
                        aliases=("beacon",),
                        short_description="Blinking transponder.",
                        examine_text="Transponder active.",
                        check_action_id="sensor_ping",
                        grants_flag="beacon_ok",
                        success_text="Beacon decoded.",
                    ),
                ),
            ),
            RoomNodeSpec(
                room_id="docking_bay",
                name="Docking Bay",
                description="Quiet maintenance recess.",
                exits={"south": "airlock"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_drone",
                name="Target Drone",
                room_id="airlock",
                role="hostile",
                description="Calibration drone.",
                greeting="Target Drone spins up.",
                combat_action_id="drone_zap",
                retaliates_on_attack=True,
                pool_overrides={"stamina": 10},
            ),
        ),
    )
    engine = MudSessionEngine(
        CampaignMetadata(
            campaign_id="camp_void_2",
            name="Void 2",
            ruleset_id="custom_void_ops",
            ruleset_hash=rs.content_hash(),
            scene_seed="void-seed-2",
        ),
        rs,
        adventure=adv,
    )

    # Custom outcome_kind="success" with non-standard tier_id="glancing_omen" succeeds
    srch = engine.execute_command("search beacon")
    assert "beacon_ok" in engine.story_flags
    assert any("Beacon decoded." in ln for ln in srch.output_lines)

    # Ruleset alert_message fires when NPC inflicts breach_alarm without "dying" hardcoded ID
    atk = engine.execute_command("sensor_ping npc_drone")
    assert atk.category == "vm_action"
    # Direct strike triggers counterattack applying breach_alarm
    atk_drone = engine.execute_command("use drone_zap npc_drone")
    assert any("ALERT: Seal breach!" in ln for ln in atk_drone.output_lines)

    # Default rest selects quick_breather via is_default=True (180s), not sorted first or short_rest
    engine.execute_command("north")
    engine.execute_command("sheet set pool stamina 1 spent")
    rest_res = engine.execute_command("rest")
    assert rest_res.error is None
    assert engine.state.elapsed_world_seconds == 180
    assert engine.state.entities["pc_lead"].pools["stamina"] == 6


def test_mud_parser_dormant_medium_verbs_and_generic_speech_gating() -> None:
    """Medium verbs stay dormant unless declared, and whisper eavesdrop has no hidden d20 roll."""
    # Dormant without medium_verbs
    unregistered = parse_mud_command("radio party Hold position")
    assert unregistered.category == "narrative_fallback"

    # Active when declared
    declared = parse_mud_command("radio party Hold position", medium_verbs=("radio",))
    assert declared.category == "diegetic_comm"
    assert declared.verb == "radio"

    # Whisper without stealth_dc does not leak or run hidden d20 rolls
    listeners = [
        WhisperEavesdropListener(
            entity_id="npc_ear",
            name="Listener",
            passive_observation=99,
            keen_hearing=True,
        )
    ]
    quiet = resolve_whisper_eavesdrop(
        "pc_1",
        "Alice",
        "pc_2",
        "Bob",
        "Secret code",
        listeners,
    )
    assert quiet[0].role == "observer"
    assert quiet[0].leaked_speech is None

    # Generic capability_blocks on SpeakerAcousticState
    blocked_speaker = SpeakerAcousticState(
        entity_id="pc_1",
        name="Alice",
        room_id="bridge",
        blocked_capabilities=("vocal",),
    )
    allowed, reason, _ = evaluate_speech_gating(blocked_speaker)
    assert allowed is False
    assert reason == "capability_blocked:vocal"

    # Unused acoustic silence tag is purely neutral & genre-agnostic
    _ = (EntityState, ListenerAcousticState, ListenerLanguageProfile, initialize_scene_state)
