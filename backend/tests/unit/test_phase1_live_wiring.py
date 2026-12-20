"""End-to-end Zero-AI unit & integration tests for PR 3 (Phase 1 live wiring G1.1-G1.6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from app.cli import HeadlessLibraryStore, MudSessionEngine, dispatch_rpc_method
from app.cli.models import AdventureModuleSpec, CampaignMetadata, RoomNodeSpec
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import LanguageBlock
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    AdvancementGraphSpec,
    CreationGraphSpec,
    DiegeticTrainingParadigmSpec,
    EntityState,
    ItemNode,
    PackageManifest,
    PackageOptionSpec,
    PackagePickStepSpec,
    PointBuyStepSpec,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    TrainingTechniqueSpec,
    WearableLayerSpec,
    XpStoreEntry,
    XpStoreParadigmSpec,
    add_item,
    execute_action,
    match_concept_to_creation_draft,
)

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_runtime(
    tmp_path: Path,
    *,
    declared_primitives: tuple[str, ...] = (),
    interactive_reactions: bool = False,
) -> tuple[HeadlessLibraryStore, SessionRuntime]:
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_id="test_phase1_rs",
            package_type="ruleset",
            name="Test Phase1 Ruleset",
            version="0.1.0",
        ),
        declared_primitives=declared_primitives,
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=12
            ),
            "agility": PropertyBlock(
                prop_id="agility", label="Agility", value_kind="int", default_value=14
            ),
            "tier": PropertyBlock(prop_id="tier", label="Tier", value_kind="int", default_value=1),
        },
        resource_pools={
            "vitality": ResourcePoolBlock(
                pool_id="vitality", label="Vitality", default_current=20, max_formula="20"
            ),
            "reaction_pip": ResourcePoolBlock(
                pool_id="reaction_pip", label="Reaction Pip", default_current=1, max_formula="1"
            ),
            "xp": ResourcePoolBlock(
                pool_id="xp", label="XP", default_current=10, max_formula="100"
            ),
            "currency": ResourcePoolBlock(
                pool_id="currency", label="Currency", default_current=50, max_formula="999"
            ),
        },
        resolutions={
            "strike_check": ResolutionMechanicBlock(
                mech_id="strike_check",
                label="Strike Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="@self.agility",
                target_formula="10",
            )
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Precision Strike",
                requires_target=True,
                resolution_id="strike_check",
                allow_reactions=True,
            ),
            "parry": ActionBlock(
                action_id="parry",
                label="Parry",
                category="reaction",
                trigger="on_targeted",
                requires_target=True,
                pool_costs={"reaction_pip": "1"},
            ),
        },
    )
    adventure = AdventureModuleSpec(
        module_id="adv_p1",
        ruleset_id="test_phase1_rs",
        title="Phase 1 Live Test",
        start_room_id="hall",
        rooms=(
            RoomNodeSpec(
                room_id="hall",
                name="Echo Hall",
                description="A stone test hall.",
                exits={},
                npc_ids=("foe_1",),
            ),
        ),
    )
    campaign = CampaignMetadata(
        campaign_id="camp_p1",
        name="Phase 1 Live Campaign",
        ruleset_id="test_phase1_rs",
        ruleset_hash=ruleset.content_hash(),
        scene_seed="p1_seed",
    )
    ent_pc = EntityState(
        entity_id="pc_lead",
        name="Vesper",
        is_player_controlled=True,
        base_properties={"might": 12, "agility": 14, "tier": 1},
        pools={"vitality": 20, "reaction_pip": 1, "xp": 10, "currency": 50},
    )
    ent_foe = EntityState(
        entity_id="foe_1",
        name="Training Automaton",
        is_player_controlled=False,
        base_properties={"might": 10, "agility": 10, "tier": 1},
        pools={"vitality": 20, "reaction_pip": 1},
    )
    engine = MudSessionEngine(
        campaign,
        ruleset,
        adventure=adventure,
        interactive_reactions_enabled=interactive_reactions,
    )
    engine.state = engine.state.model_copy(
        update={
            "entities": {"pc_lead": ent_pc, "foe_1": ent_foe},
        }
    )
    store = HeadlessLibraryStore(data_dir=tmp_path / "lib")
    rt = SessionRuntime(engine, tmp_path / "camp_dir")
    store._active_engine = engine
    store._active_runtime = rt
    return store, rt


def test_g1_1_module_registry_dormancy_rbac_sandbox_and_profiles(tmp_path: Path) -> None:
    store, rt = _make_runtime(tmp_path, declared_primitives=())
    res_list = cast(
        dict[str, object],
        dispatch_rpc_method(store, "module.action", {"action": "list"}, seat_role="player"),
    )
    mods = {str(m["module_id"]): m for m in cast(list[dict[str, object]], res_list["modules"])}
    assert mods["covert_ops"]["state"] == "dormant"
    assert mods["tactical_vtt"]["state"] == "active"

    # Player cannot toggle campaign-scoped module without delegation
    with pytest.raises(PermissionError):
        dispatch_rpc_method(
            store,
            "module.action",
            {"action": "toggle", "module_id": "tactical_vtt", "enabled": False},
            seat_id="seat_p1",
            seat_role="player",
        )

    # Player CAN toggle player_local module (manual_dice_mode)
    local_out = cast(
        dict[str, object],
        dispatch_rpc_method(
            store,
            "module.action",
            {"action": "toggle", "module_id": "manual_dice_mode", "enabled": True},
            seat_id="seat_p1",
            seat_role="player",
        ),
    )
    assert rt._seat_manual_roll_mode["seat_p1"] is True
    assert rt.engine.manual_roll_mode is False
    assert "checkpoint_id" in local_out

    # Delegate campaign module toggle (GM/Co-GM) & test sandbox preview without mutating live state
    with pytest.raises(PermissionError):
        dispatch_rpc_method(
            store,
            "module.action",
            {"action": "toggle", "module_id": "tactical_vtt", "enabled": False},
            seat_id="seat_cogm",
            seat_role="co_gm",
        )
    dispatch_rpc_method(
        store,
        "module.action",
        {"action": "set_toggle_delegation", "seat_id": "seat_cogm", "allow": True},
        seat_role="host",
    )
    sb = cast(
        dict[str, object],
        rt.handle_module_action(
            "sandbox_preview",
            {"module_id": "tactical_vtt", "enabled": False},
            seat_id="seat_cogm",
            seat_role="co_gm",
        ),
    )
    statuses = cast(dict[str, dict[str, object]], sb["statuses"])
    assert statuses["tactical_vtt"]["state"] == "available"
    assert rt._is_module_active("tactical_vtt") is True

    # Delegated Co-GM queues override at end_of_current_turn; Host flushes it & tests profiles
    rt.handle_module_action(
        "toggle",
        {"module_id": "tactical_vtt", "enabled": False, "boundary": "end_of_current_turn"},
        seat_id="seat_cogm",
        seat_role="co_gm",
    )
    assert rt._is_module_active("tactical_vtt") is True
    flushed = rt.handle_module_action(
        "flush_boundary",
        {"boundary": "end_of_current_turn"},
        seat_id="seat_host",
        seat_role="host",
    )
    assert flushed["flushed_count"] == 1
    assert rt._is_module_active("tactical_vtt") is False

    prof_out = rt.handle_module_action(
        "export_profile",
        {},
        seat_id="seat_p1",
        seat_role="player",
    )
    rt.handle_module_action(
        "apply_profile", {"profile_id": "minimal"}, seat_id="seat_host", seat_role="host"
    )
    rt.handle_module_action(
        "import_profile",
        {"profile": json.dumps(prof_out["profile"])},
        seat_id="seat_host",
        seat_role="host",
    )
    assert rt._is_module_active("tactical_vtt") is False


def test_g1_3_interactive_reactions_manual_rolls_and_flow_rpcs(tmp_path: Path) -> None:
    store, rt = _make_runtime(tmp_path, interactive_reactions=True)
    # Trigger foe targeting pc_lead -> opens ReactionWindow on pc_lead
    res_open = rt.engine.ruleset.actions["strike"]
    _ = res_open
    # Invoke execute_action targeting pc_lead from foe_1 to open PENDING_REACTION
    act_res = execute_action(
        rt.engine.ruleset,
        rt.engine.state,
        "foe_1",
        "strike",
        target_id="pc_lead",
        bypass_reactions=False,
    )
    assert act_res.status == "pending_reaction"
    rt.engine._append_events(act_res.events, act_res.state)
    snap_pending = rt.build_snapshot(
        seat=MultiplayerSeatRecord(seat_id="seat_host", display_name="Host", seat_role="gm"),
        policy=TablePolicyConfig(),
    )
    assert cast(dict[str, object], snap_pending["mud"])["pending_reaction"] is not None

    # Resolve reaction via sheet.action
    out = cast(
        dict[str, object],
        dispatch_rpc_method(
            store,
            "sheet.action",
            {"action": "respond_reaction", "choice": "parry"},
            seat_role="gm",
        ),
    )
    assert rt.engine.state.pending_reaction is None
    assert "parry" in "\n".join(
        cast(list[str], cast(dict[str, object], out["turn"])["output_lines"])
    )

    # Manual Roll UI prompt + submission
    rt.engine.manual_roll_mode = True
    turn_pause = rt.execute_mud_command("strike foe_1", seat_id="seat_host", seat_role="gm")
    assert rt.engine.pending_manual_action is not None
    assert "Manual roll required" in "\n".join(turn_pause.output_lines)
    roll_out = rt.handle_sheet_action(
        "submit_manual_roll",
        {"total": 18},
        seat_id="seat_host",
        seat_role="gm",
    )
    assert rt.engine.pending_manual_action is None
    assert "tabletop total=18" in "\n".join(
        cast(list[str], cast(dict[str, object], roll_out["turn"])["output_lines"])
    )

    # FlowController VTT RPCs
    rt.handle_vtt_action(
        "set_flow_mode", {"mode": "round_initiative"}, seat_id="seat_host", is_gm_view=True
    )
    init_res = rt.handle_vtt_action("start_initiative", {}, seat_id="seat_host", is_gm_view=True)
    flow_state = cast(dict[str, object], init_res["flow_state"])
    assert len(cast(list[str], flow_state["turn_order"])) >= 2
    rt.handle_vtt_action("advance_turn", {}, seat_id="seat_host", is_gm_view=True)
    rt.handle_vtt_action(
        "delay_turn", {"entity_id": "pc_lead"}, seat_id="seat_host", is_gm_view=True
    )
    spot = rt.handle_vtt_action(
        "handoff_spotlight",
        {"entity_id": "foe_1"},
        seat_id="seat_host",
        is_gm_view=True,
    )
    assert cast(dict[str, object], spot["flow_state"])["active_entity_id"] == "foe_1"


def test_g1_4_inventory_graph_crud_outfits_and_transmog(tmp_path: Path) -> None:
    _store, rt = _make_runtime(tmp_path)
    inv = rt.engine.state.entity_inventories["pc_lead"]
    inv = add_item(
        inv,
        ItemNode(
            item_id="blade_1",
            template_id="iron_blade",
            name="Iron Blade",
            attachable_nodes=("main_hand",),
        ),
    )
    inv = add_item(
        inv,
        ItemNode(
            item_id="cloak_1",
            template_id="shadow_cloak",
            name="Shadow Cloak",
            wearable=WearableLayerSpec(layer_id="outer_layer", covered_locations=("torso",)),
        ),
    )
    inv = add_item(
        inv,
        ItemNode(item_id="pack_1", template_id="pack", name="Pack", slot_size=1),
    )
    rt._apply_inventory_graph_event("pc_lead", inv, audit_action="SEED", detail="seed items")

    rt.handle_sheet_action(
        "equip_item",
        {"item_id": "blade_1", "slot_id": "main_hand"},
        seat_id="seat_host",
        seat_role="gm",
    )
    rt.handle_sheet_action("wear_item", {"item_id": "cloak_1"}, seat_id="seat_host", seat_role="gm")
    rt.handle_sheet_action(
        "save_outfit_preset",
        {"preset_id": "combat_kit", "label": "Combat Kit"},
        seat_id="seat_host",
        seat_role="gm",
    )
    rt.handle_sheet_action(
        "unequip_item",
        {"slot_id": "main_hand"},
        seat_id="seat_host",
        seat_role="gm",
    )
    rt.handle_sheet_action("doff_item", {"item_id": "cloak_1"}, seat_id="seat_host", seat_role="gm")
    applied = rt.handle_sheet_action(
        "apply_outfit_preset",
        {"preset_id": "combat_kit"},
        seat_id="seat_host",
        seat_role="gm",
    )
    inv_json = cast(dict[str, object], applied["inventory"])
    assert cast(dict[str, str], inv_json["attachments"])["main_hand"] == "blade_1"
    assert "cloak_1" in cast(list[str], inv_json["worn_items"])

    # CLI outfit command + Host transmog toggle
    turn_outfit = rt.execute_mud_command("outfit list", seat_id="seat_host", seat_role="gm")
    assert "combat_kit" in "\n".join(turn_outfit.output_lines)

    with pytest.raises(PermissionError):
        rt.handle_sheet_action(
            "toggle_cosmetic_transmog", {"enabled": True}, seat_id="seat_p1", seat_role="player"
        )
    trans_out = rt.handle_sheet_action(
        "toggle_cosmetic_transmog", {"enabled": True}, seat_id="seat_host", seat_role="gm"
    )
    assert cast(dict[str, object], trans_out["inventory"])["cosmetic_transmog_enabled"] is True


def test_g1_5_creation_matcher_5_paradigm_advancement_and_archives(tmp_path: Path) -> None:
    _store, rt = _make_runtime(tmp_path)
    creation_spec = CreationGraphSpec(
        steps=(
            PointBuyStepSpec(
                step_id="stats_pb",
                label="Allocate Stats",
                target_properties=("might", "agility"),
                budget_points=10,
                base_value=8,
                min_score=8,
                max_score=16,
            ),
            PackagePickStepSpec(
                step_id="role_pick",
                label="Choose Calling",
                options=(
                    PackageOptionSpec(
                        option_id="shadow_scout",
                        label="Shadow Scout",
                        property_bonuses={"agility": 2},
                        granted_tags=("stealth_specialist",),
                        granted_actions=(),
                    ),
                    PackageOptionSpec(
                        option_id="iron_vanguard",
                        label="Iron Vanguard",
                        property_bonuses={"might": 2},
                        granted_tags=("frontline_guard",),
                        granted_actions=(),
                    ),
                ),
            ),
        )
    )
    rt.creation_spec = creation_spec
    draft = match_concept_to_creation_draft(
        rt.engine.ruleset, creation_spec, "stealthy agile scout"
    )
    assert draft.matched_packages.get("role_pick") == "shadow_scout"
    assert any(st.chosen_id == "shadow_scout" for st in draft.step_selections)

    rt.handle_sheet_action(
        "apply_character_creation",
        {
            "name": "Nyx",
            "selections": {
                "stats_pb": {"might": 10, "agility": 14},
                "role_pick": {"option_id": "shadow_scout"},
            },
        },
        seat_id="seat_host",
        seat_role="gm",
    )
    assert rt.engine.state.entities["pc_lead"].name == "Nyx"
    assert rt.engine.state.entities["pc_lead"].base_properties["agility"] == 16

    # Paradigm 2: XP store
    rt.advancement_spec = AdvancementGraphSpec(
        xp_store=XpStoreParadigmSpec(
            entries={
                "agile_edge": XpStoreEntry(
                    entry_id="agile_edge",
                    label="Agile Edge",
                    cost_formula="4",
                    target_property="agility",
                    property_step=1,
                )
            }
        )
    )
    xp_res = rt.handle_sheet_action(
        "commit_advancement",
        {"advancement_id": "agile_edge", "paradigm": "xp_store"},
        seat_id="seat_host",
        seat_role="gm",
    )
    assert "agility" in cast(
        dict[str, object], cast(dict[str, object], xp_res["summary"])["property_changes"]
    )

    # Paradigm 3: Skill ticks auto-tick on action + pass
    showcase_adv = AdvancementGraphSpec.model_validate_json(
        (
            REPO_ROOT
            / "sample_rulesets"
            / "showcase"
            / "grimdark_d100_investigative"
            / "advancement.json"
        ).read_text(encoding="utf-8")
    )
    rt.advancement_spec = showcase_adv
    rt.execute_mud_command("strike foe_1", seat_id="seat_host", seat_role="gm")
    assert "skill_tick:agility" in rt.engine.state.entities["pc_lead"].tags
    rt.handle_sheet_action(
        "commit_advancement",
        {"paradigm": "skill_usage_ticks", "skill_prop_ids": ["agility"]},
        seat_id="seat_host",
        seat_role="gm",
    )
    assert "skill_tick:agility" not in rt.engine.state.entities["pc_lead"].tags

    # Paradigm 5: Diegetic training
    rt.advancement_spec = AdvancementGraphSpec(
        diegetic_training=DiegeticTrainingParadigmSpec(
            techniques={
                "ward_drill": TrainingTechniqueSpec(
                    technique_id="ward_drill",
                    label="Ward Drill",
                    currency_cost=10,
                    required_downtime_ticks=1,
                    property_bonuses={"might": 1},
                )
            }
        )
    )
    rt.handle_sheet_action(
        "commit_advancement",
        {
            "advancement_id": "ward_drill",
            "paradigm": "diegetic_training",
            "downtime_ticks_logged": 2,
        },
        seat_id="seat_host",
        seat_role="gm",
    )
    assert rt.engine.state.entities["pc_lead"].base_properties["might"] == 11

    # Export .rpgcharacter & Guest import -> Host approval queue
    exp = rt.handle_sheet_action(
        "export_character_package", {}, seat_id="seat_host", seat_role="gm"
    )
    imp_guest = rt.handle_sheet_action(
        "import_character_package",
        {"archive_base64": exp["archive_base64"]},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert imp_guest["status"] == "pending_host_approval"
    approved = rt.handle_sheet_action(
        "approve_character_import",
        {"import_id": imp_guest["import_id"], "approve": True},
        seat_id="seat_host",
        seat_role="host",
    )
    assert approved["status"] == "applied"


def test_g1_6_aliases_custom_commands_comms_and_language_wire_scrubbing(tmp_path: Path) -> None:
    _store, rt = _make_runtime(tmp_path)
    # Register custom command & custom emote via studio
    rt.handle_studio_action(
        "register_custom_command",
        {"verb": "salute", "actor_text": "You offer a crisp watch salute."},
        seat_role="host",
    )
    rt.handle_studio_action(
        "register_custom_emote",
        {"verb": "kneel", "no_target_actor": "You kneel in silent reverence."},
        seat_role="host",
    )

    # Personal client alias expansion + in-terminal custom command + emote dispatch
    rt.execute_mud_command("alias sal = salute", seat_id="seat_p1", seat_role="player")
    turn_cmd = rt.execute_mud_command("sal", seat_id="seat_p1", seat_role="player")
    assert "crisp watch salute" in "\n".join(turn_cmd.output_lines)

    turn_emote = rt.execute_mud_command("kneel", seat_id="seat_p1", seat_role="player")
    assert "silent reverence" in "\n".join(turn_emote.output_lines)

    # Diegetic language scrambling in build_snapshot for non-fluent seats
    rt.languages["old_elvish"] = LanguageBlock(
        language_id="old_elvish",
        label="Old Elvish",
        flavor_adjective="melodic",
    )
    rt.handle_sheet_action(
        "set_language_profile",
        {"seat_id": "seat_nonfluent", "fluent_languages": ["common"]},
        seat_id="seat_host",
        seat_role="gm",
    )
    rt.execute_mud_command(
        "say Secret vault password is moonstone",
        seat_id="seat_host",
        seat_role="gm",
        language="old_elvish",
    )
    nonfluent_snap = rt.build_snapshot(
        seat=MultiplayerSeatRecord(
            seat_id="seat_nonfluent", display_name="Guest", seat_role="player"
        ),
        policy=TablePolicyConfig(),
    )
    gm_snap = rt.build_snapshot(
        seat=MultiplayerSeatRecord(seat_id="seat_host", display_name="GM", seat_role="gm"),
        policy=TablePolicyConfig(),
    )
    nonfluent_texts = "\n".join(
        str(log["text"])
        for log in cast(
            list[dict[str, object]], cast(dict[str, object], nonfluent_snap["mud"])["logs"]
        )
    )
    gm_texts = "\n".join(
        str(log["text"])
        for log in cast(list[dict[str, object]], cast(dict[str, object], gm_snap["mud"])["logs"])
    )
    assert "moonstone" in gm_texts
    assert "moonstone" not in nonfluent_texts
