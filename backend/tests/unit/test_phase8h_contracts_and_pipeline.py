"""Zero-AI unit tests for PR 8H UI contracts, adventure pipeline & turn-loop seams."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agents.contracts import DialogueOutcomeSpec
from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    DialogueTopicSpec,
    QuestStageSpec,
    RoomItemSpec,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.runtime_eca_and_comms_helpers import apply_custom_command_turn
from app.cli.session_director_ops import apply_dialogue_outcome, post_process_turn
from app.cli.session_runtime import SessionRuntime
from app.cli.starter_adventure import bootstrap_adventure_state
from app.mud_parser import (
    CommandActionPipeline,
    CommandAuthorRole,
    CommandPayload,
    CommandResolutionStep,
    CustomMudCommandBlock,
)
from app.mud_parser.custom_commands import ChannelingSpec, ChannelingTaskSpec, EmittedCommandEffect
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    AdvancementGraphSpec,
    ConditionBlock,
    CovertOpsConfigBlock,
    EffectSpec,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
    TheftPillarConfig,
    VmEvent,
)
from app.ruleset_vm.advancement import SkillTicksParadigmSpec
from app.storage import export_world_package
from app.storage.package_manager import export_ruleset_package, extract_ruleset_sidecars
from app.world_gen import WorldEdge, WorldNode, WorldTemplate

pytestmark = pytest.mark.zero_ai


def _make_ruleset(*, with_covert: bool = False) -> RulesetSchema:
    covert = (
        CovertOpsConfigBlock(
            stealth=StealthPillarConfig(awareness_levels=("unaware", "suspecting", "detected")),
            theft=TheftPillarConfig(),
        )
        if with_covert
        else None
    )
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8h_rs",
            package_type="ruleset",
            name="Test PR 8H Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat", "stealth", "theft") if with_covert else ("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might",
                label="Might",
                value_kind="int",
                default_value=2,
            ),
            "attack_bonus": PropertyBlock(
                prop_id="attack_bonus",
                label="Attack Bonus",
                value_kind="int",
                default_value=0,
                formula="@self.might + 1",
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(
                pool_id="hp",
                label="Health",
                default_current=10,
                max_formula="10",
            ),
            "xp": ResourcePoolBlock(
                pool_id="xp",
                label="Experience",
                default_current=50,
                max_formula="100",
            ),
        },
        resolutions={
            "check_attack": ResolutionMechanicBlock(
                mech_id="check_attack",
                label="Attack Roll",
                randomizer=RandomizerSpec(kind="dice_formula", formula="2d6"),
                modifier_formula="@self.attack_bonus",
                target_formula="7",
                tiers=(
                    OutcomeTier(
                        tier_id="hit",
                        label="Hit",
                        condition="@roll.total >= @roll.target",
                        outcome_kind="success",
                        effects=(
                            EffectSpec(
                                kind="modify_pool",
                                target_scope="target",
                                target_key="hp",
                                formula="-3",
                            ),
                        ),
                    ),
                    OutcomeTier(
                        tier_id="miss",
                        label="Miss",
                        condition="@roll.total < @roll.target",
                        outcome_kind="failure",
                    ),
                ),
            )
        },
        conditions={
            "blessed": ConditionBlock(
                condition_id="blessed",
                label="Blessed",
                default_duration_turns=2,
            ),
            "downed": ConditionBlock(
                condition_id="downed",
                label="Downed",
                blocks_tags=("attack",),
            ),
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                category="action",
                tags=("attack",),
                requires_target=True,
                allow_reactions=True,
                resolution_id="check_attack",
            ),
            "parry_react": ActionBlock(
                action_id="parry_react",
                label="Parry",
                category="reaction",
                tags=("reaction",),
                trigger="on_targeted",
                requires_target=False,
            ),
        },
        covert_ops=covert,
    )


def _make_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8h",
        title="Clockwork Test Vault",
        subtitle="PR 8H verification",
        ruleset_id="test_p8h_rs",
        start_room_id="entry",
        world_clock_start_seconds=3600,
        flow_mode="popcorn_spotlight",
        rooms=(
            RoomNodeSpec(
                room_id="entry",
                name="Entry Hall",
                description="Stone foyer.",
                exits={"north": "sanctum"},
                exposure_type="indoor_windowed",
                z_stratum="Z0",
                npc_ids=("npc_scribe",),
            ),
            RoomNodeSpec(
                room_id="sanctum",
                name="Lower Sanctum",
                description="Deep vault.",
                exits={"south": "entry"},
                exposure_type="deep_indoor",
                z_stratum="Z-1",
                floor_index=-1,
                npc_ids=("npc_guard",),
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="satchel",
                name="Leather Satchel",
                description="A sturdy pouch.",
                room_id="entry",
                apparel_layer="utility_belt",
                provenance="contraband",
            ),
            RoomItemSpec(
                item_id="brass_key",
                name="Brass Key",
                description="Opens the sanctum.",
                room_id="entry",
                container_id="satchel",
                provenance="stolen",
            ),
            RoomItemSpec(
                item_id="sealed_scroll",
                name="Sealed Scroll",
                description="Ancient deed.",
                provenance="legitimate",
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_scribe",
                name="Archivist",
                room_id="entry",
                role="neutral",
                description="Keeps records.",
                greeting="Speak plainly.",
                initial_disposition=10,
                safety_tags=("mild_mystery",),
                awareness_state="suspecting",
                disguise_alias="Hooded Clerk",
                topics=(
                    DialogueTopicSpec(
                        topic_id="grant_scroll",
                        keywords=("scroll",),
                        response="Take this scroll.",
                        grants_flag="scroll_granted",
                        gives_item_id="sealed_scroll",
                    ),
                    DialogueTopicSpec(
                        topic_id="secret_vault",
                        keywords=("vault",),
                        response="The vault lies below.",
                        required_flag="scroll_granted",
                    ),
                ),
            ),
            AdventureNpcSpec(
                entity_id="npc_guard",
                name="Vault Guard",
                room_id="sanctum",
                role="hostile",
                description="Stands watch.",
                greeting="Halt!",
                combat_action_id="strike",
                retaliates_on_attack=True,
                defeat_pool_id="hp",
                defeat_grants_flag="guard_down",
            ),
        ),
        quest_stages=(
            QuestStageSpec(
                stage_id="st_scroll",
                title="Secure the Scroll",
                objective="Obtain the sealed scroll.",
                hint="Speak to the Archivist.",
                complete_if_items=("sealed_scroll",),
            ),
        ),
        endings=(
            {
                "ending_id": "clean_victory",
                "outcome": "victory",
                "title": "Vault Secured",
                "required_flags": ["scroll_granted"],
                "epilogue": ["The scroll is safely archived."],
            },
        ),
        advancement_options=({"id": "custom_perk", "label": "Vault Scholar", "eligible": True},),
        custom_commands=(
            {
                "verb": "inspectseal",
                "scope": "room_or_poi_only",
                "eligibility": "all_players",
                "resolution_id": "check_attack",
                "actor_text": "You inspect the seal closely.",
                "room_text": "{actor} inspects the seal.",
            },
        ),
        handouts=(
            {
                "handout_id": "ho_map",
                "title": "Vault Sketch",
                "markdown_body": "Two levels below.",
                "attached_room_id": "entry",
                "attached_quest_id": "st_scroll",
                "allowed_seat_ids": ["seat_host"],
            },
        ),
    )


def _make_runtime(tmp_path: Path, *, with_covert: bool = False) -> SessionRuntime:
    rs = _make_ruleset(with_covert=with_covert)
    adv = _make_adventure()
    meta = CampaignMetadata(
        campaign_id="camp_p8h",
        name="PR 8H Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path="",
        scene_seed="seed_p8h",
    )
    engine = MudSessionEngine(meta, rs, adventure=adv)
    return SessionRuntime(engine, campaign_dir=tmp_path)


def test_bookmarks_disposition_custom_commands_and_snapshot_contracts(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    rt.record_mud_turn(
        rt.engine._make_turn_result(raw="look", category="meta", lines=("Entry Hall.",)),
        seat_id="seat_host",
    )
    logs = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=10)
    assert logs
    log_id = logs[0].log_id
    added = rt.handle_handout_action(
        "add_bookmark",
        {"log_id": log_id, "tag": "fav"},
        seat_id="seat_host",
        is_gm_view=True,
    )
    assert len(added["bookmarks"]) == 1  # type: ignore[arg-type]
    removed = rt.handle_handout_action(
        "remove_bookmark",
        {"log_id": log_id},
        seat_id="seat_host",
        is_gm_view=True,
    )
    assert removed["removed"] is True
    assert removed["bookmarks"] == []

    adj = rt.handle_studio_action(
        "dialogue_adjust_disposition",
        {"npc_id": "npc_scribe", "axis": "trust", "delta": 25},
        seat_role="host_player",
    )
    assert adj["trust"] == 35
    assert adj["disposition_tier"] in {"friendly", "trusted"}

    reg = rt.handle_studio_action(
        "register_custom_command",
        {
            "verb": "chant",
            "scope": "guild_server_global",
            "eligibility": "requires_tag_or_faction",
            "resolution_id": "check_attack",
            "actor_text": "You chant softly.",
        },
        seat_role="host_player",
    )
    assert reg["scope"] == "guild_server_global"
    assert reg["eligibility"] == "requires_tag_or_faction"
    chant_cmd = rt.command_registry.resolve_command("chant")
    assert chant_cmd is not None
    assert chant_cmd.pipeline.resolution_step.kind == "skill_check"
    assert chant_cmd.pipeline.resolution_step.resolution_id == "check_attack"

    rt.handle_media_action(
        "set_tts_mode",
        {"backend": "silent_subtitle", "silent_subtitles": True},
        seat_id="seat_host",
        seat_role="host",
    )
    host_seat = MultiplayerSeatRecord(
        seat_id="seat_host",
        display_name="Host",
        seat_role="host",
    )
    snap = rt.build_snapshot(seat=host_seat, policy=TablePolicyConfig())
    assert snap["vtt"]["scene_map"]["exposure_type"] == "windowed_indoor"  # type: ignore[index]
    assert snap["character"]["advancement"]["xp"] == 50  # type: ignore[index]
    adv_opt_ids = {o["id"] for o in snap["character"]["advancement"]["options"]}  # type: ignore[index]
    assert "custom_perk" in adv_opt_ids
    assert snap["media"]["tts_backend"] == "silent_subtitle"  # type: ignore[index]
    assert snap["media"]["silent_subtitles"] is True  # type: ignore[index]
    assert isinstance(snap["vtt"]["fow_states"], dict)  # type: ignore[index]


def test_dialogue_outcome_grants_item_flags_deed_tags_and_ending(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    chips_before = rt.dialogue_broker.list_topic_chips(
        "npc_scribe",
        deed_tags=tuple(sorted(rt.engine.story_flags)),
    )
    secret_before = next(c for c in chips_before if c.entry_id == "npc_scribe_secret_vault")
    assert secret_before.unlocked is False

    reply = rt.handle_director_action(
        "dialogue_talk_chip",
        {"npc_id": "npc_scribe", "entry_id": "npc_scribe_grant_scroll"},
        seat_id="seat_host",
        seat_role="host",
    )
    assert reply["matched_entry_id"] == "npc_scribe_grant_scroll"
    assert "scroll_granted" in rt.engine.story_flags
    pc_inv = rt.engine.state.entity_inventories["pc_lead"]
    assert "sealed_scroll" in pc_inv.items
    assert rt.engine.adventure_outcome == "victory"
    assert rt.engine.matched_ending is not None
    assert rt.engine.matched_ending["ending_id"] == "clean_victory"

    chips_after = rt.dialogue_broker.list_topic_chips(
        "npc_scribe",
        deed_tags=tuple(sorted(rt.engine.story_flags)),
    )
    secret_after = next(c for c in chips_after if c.entry_id == "npc_scribe_secret_vault")
    assert secret_after.unlocked is True

    apply_dialogue_outcome(
        rt,
        DialogueOutcomeSpec(unlock_merchant_tier="vip"),
        npc_id="npc_scribe",
    )
    assert "merchant_tier:npc_scribe:vip" in rt.engine.story_flags

    restored = MudSessionEngine.from_snapshot_dict(
        rt.engine.to_snapshot_dict(),
        rt.engine.ruleset,
    )
    assert restored.matched_ending is not None
    assert restored.matched_ending["ending_id"] == "clean_victory"


def test_adventure_bootstrap_fields_z_stratum_and_sidecar_roundtrip(tmp_path: Path) -> None:
    rs = _make_ruleset()
    adv = _make_adventure()
    entities, invs, _, _ = bootstrap_adventure_state(rs, adv)
    scribe = next(e for e in entities if e.entity_id == "npc_scribe")
    assert "mild_mystery" in scribe.tags
    satchel = invs["__scene_stash__"].items["satchel"]
    assert satchel.wearable is not None
    assert satchel.wearable.layer_id == "utility_belt"
    assert satchel.provenance_state == "contraband"

    rt = _make_runtime(tmp_path)
    assert rt.engine.state.elapsed_world_seconds == 3600
    assert rt.engine.state.flow.mode == "popcorn_spotlight"
    assert rt.engine.state.entities["npc_scribe"].active_disguise is not None
    assert rt.engine.state.entities["npc_scribe"].active_disguise.presented_name == "Hooded Clerk"
    assert rt.engine.state.awareness_map["npc_scribe"]["pc_lead"] == "suspecting"
    world = rt._build_world_template()
    assert world.nodes["entry"].world_z_stratum == "z0_surface"
    assert world.nodes["sanctum"].world_z_stratum == "z_minus_1_subterranean"
    assert world.nodes["entry"].exposure_type == "windowed_indoor"

    archive = tmp_path / "bundled.rpgrules"
    export_ruleset_package(
        rs,
        archive,
        sidecars={"creation.json": '{"starting_pools":{},"steps":[]}'},
    )
    sidecars = extract_ruleset_sidecars(archive)
    assert "creation.json" in sidecars
    assert b"starting_pools" in sidecars["creation.json"]


def test_turn_tick_skill_trace_room_sync_blunder_reaction_and_world_import(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path, with_covert=True)
    rt.engine._apply_new_event(
        VmEvent(
            event_id=rt.engine._next_event_id(),
            event_type="CONDITION_CHANGED",
            actor_id="seat_host",
            payload={
                "entity_id": "pc_lead",
                "op": "add",
                "condition_id": "blessed",
                "duration_turns": 2,
            },
        )
    )
    rt.active_channeling_tasks["pc_lead"] = ChannelingTaskSpec(
        command_id="focus",
        actor_id="pc_lead",
        channel_condition_id="channeling",
        remaining_turns=1,
        interrupt_on_move=True,
        interrupt_on_damage=True,
        completion_effects=(
            EmittedCommandEffect(
                kind="modify_pool",
                target_scope="actor",
                target_key="hp",
                value=2,
                actor_text="Focus complete.",
            ),
        ),
    )
    adv_res = rt.handle_vtt_action(
        "advance_turn",
        {},
        seat_id="seat_host",
        is_gm_view=True,
    )
    assert "tick_notes" in adv_res
    assert rt.engine.state.entities["pc_lead"].conditions["blessed"].remaining_turns == 1
    assert "pc_lead" not in rt.active_channeling_tasks

    rt.handle_vtt_action("advance_turn", {}, seat_id="seat_host", is_gm_view=True)
    assert "blessed" not in rt.engine.state.entities["pc_lead"].conditions

    rt.advancement_spec = AdvancementGraphSpec(
        skill_ticks=SkillTicksParadigmSpec(tick_tag_prefix="ticked:")
    )
    rt._record_skill_tick_from_turn(
        rt.engine._make_turn_result(raw="hit guard", category="vm_action", lines=("Hit!",)),
        new_events=(
            VmEvent(
                event_id="evt_fake_act",
                event_type="ACTION_EXECUTED",
                actor_id="pc_lead",
                payload={"action_id": "strike"},
            ),
        ),
    )
    assert "ticked:might" in rt.engine.state.entities["pc_lead"].tags

    rm_res = rt.handle_studio_action(
        "add_world_room",
        {
            "node_id": "loft",
            "name": "Bell Loft",
            "connect_to_node_id": "entry",
            "direction_label": "up",
            "floor_index": 1,
        },
        seat_role="host",
    )
    assert rm_res["reverse_direction_label"] == "down"
    assert "loft" in rt.engine.rooms
    assert rt.engine.rooms["loft"].exits["down"] == "entry"
    assert rt.engine.rooms["entry"].exits["up"] == "loft"

    rt.handle_director_action(
        "set_ai_provider",
        {
            "provider": "ollama",
            "endpoint_url": "http://127.0.0.1:11435",
            "model": "llama3.2:3b",
        },
        seat_id="seat_host",
        seat_role="host",
    )
    assert rt.ollama_base_url == "http://127.0.0.1:11435"
    assert rt.ollama_model == "llama3.2:3b"

    rt.pending_blunder_warning = {"command_raw": "look", "reason": "test"}
    cb = rt.handle_director_action(
        "confirm_blunder",
        {"proceed": True},
        seat_id="seat_host",
        seat_role="host",
    )
    assert cb["proceeded"] is True

    # NPC counter-attack opens reaction window when interactive_reactions_enabled=True
    rt.engine.interactive_reactions_enabled = True
    rt.engine.entity_rooms["pc_lead"] = "sanctum"
    counter_lines = rt.engine._execute_npc_counter_attack("npc_guard")
    assert any("REACTION WINDOW" in line for line in counter_lines)
    assert rt.engine.pending_reaction_context is not None

    post_process_turn(
        rt,
        rt.engine._make_turn_result(raw="loot", category="inventory", lines=("Taken.",)),
        seat_id="seat_host",
        new_events=(
            VmEvent(
                event_id="evt_item_1",
                event_type="ITEM_TRANSFERRED",
                actor_id="pc_lead",
                payload={"item_id": "sealed_scroll"},
            ),
        ),
    )

    # Channeling command execution captures task on rt.active_channeling_tasks
    rt.command_registry = rt.command_registry.register_command(
        CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True),
        CustomMudCommandBlock(
            command_id="cmd_channel_test",
            verb="meditate",
            pipeline=CommandActionPipeline(
                resolution_step=CommandResolutionStep(kind="unconditional"),
                channeling=ChannelingSpec(
                    duration_turns=2,
                    completion_effects=(
                        CommandPayload(kind="mud_text", actor_text="Calm descends."),
                    ),
                ),
            ),
        ),
    )
    exec_res, _ = apply_custom_command_turn(
        rt,
        "meditate",
        ["meditate"],
        seat_id="seat_host",
        seat_role="host",
    )
    assert exec_res.channeling_task is not None
    assert "pc_lead" in rt.active_channeling_tasks

    # HeadlessLibraryStore.import_world_archive syncs new world nodes/edges into engine.rooms
    lib = HeadlessLibraryStore(tmp_path / "lib")
    rs_file = tmp_path / "lib" / "rulesets" / "test_p8h_rs.json"
    rs_file.parent.mkdir(parents=True, exist_ok=True)
    rs_file.write_text(_make_ruleset().model_dump_json(indent=2), encoding="utf-8")
    lib.create_campaign("camp_imp", "Import Test", "test_p8h_rs")
    lib.start_session("camp_imp")
    w_tpl = WorldTemplate(
        world_id="w_imp",
        name="Imported World",
        nodes={
            "dock": WorldNode(
                node_id="dock",
                name="Sky Dock",
                scale=4,
                world_z_stratum="z1_elevated",
                exposure_type="outdoor",
                description="Windy pier.",
            ),
            "tower": WorldNode(
                node_id="tower",
                name="Watchtower",
                scale=4,
                world_z_stratum="z1_elevated",
                exposure_type="windowed_indoor",
                description="Tall spire.",
            ),
        },
        edges={
            "e1": WorldEdge(
                edge_id="e1",
                from_node_id="dock",
                to_node_id="tower",
                direction_label="east",
            )
        },
    )
    w_arch = tmp_path / "imported.rpgworld"
    export_world_package(
        w_tpl.model_dump(mode="json"),
        w_arch,
        package_id="w_imp",
        name="Imported World",
    )
    lib.import_world_archive(w_arch)
    assert lib.active_runtime is not None
    assert "dock" in lib.active_runtime.engine.rooms
    assert lib.active_runtime.engine.rooms["dock"].exits["east"] == "tower"
