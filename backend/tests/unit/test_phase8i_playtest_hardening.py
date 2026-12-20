"""Zero-AI regression tests for PR 8I security, persistence, mechanics, quests & multiplayer."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agents.contracts import RollPromptProposal
from app.agents.improvised_stunt_resolver import resolve_improvised_stunt
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    DialogueTopicSpec,
    QuestStageSpec,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_director_ops import seed_phase4_quest_and_plan_state
from app.cli.session_runtime import SessionRuntime
from app.cli.starter_adventure import resolve_sample_rulesets_dir
from app.ingestion import import_ruleset_file
from app.mud_parser.custom_commands import ChannelingTaskSpec, EmittedCommandEffect
from app.multiplayer import HandshakeRequest, LobbyManager
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    ActionBlock,
    ConditionBlock,
    CreationGraphSpec,
    EffectSpec,
    EntityState,
    FlowConfig,
    LevelTierGrant,
    LevelUpParadigmSpec,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    VmEvent,
    apply_tier_up,
    initialize_scene_state,
    open_reaction_window,
    resolve_pending_reaction,
)
from app.ruleset_vm.advancement import RandomRollStepSpec

pytestmark = pytest.mark.zero_ai


def _make_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8i_rs",
            package_type="ruleset",
            name="Test PR 8I Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=2
            ),
            "tier": PropertyBlock(prop_id="tier", label="Tier", value_kind="int", default_value=1),
        },
        resource_pools={
            "hp": ResourcePoolBlock(pool_id="hp", label="HP", default_current=10, max_formula="10"),
            "xp": ResourcePoolBlock(pool_id="xp", label="XP", default_current=0, max_formula="100"),
            "reaction_token": ResourcePoolBlock(
                pool_id="reaction_token",
                label="Reaction",
                default_current=1,
                max_formula="1",
                reset_on="turn",
            ),
        },
        flow_config=FlowConfig(
            default_mode="round_initiative",
            turn_pool_resets=("reaction_token",),
        ),
        resolutions={
            "atk_roll": ResolutionMechanicBlock(
                mech_id="atk_roll",
                label="Attack",
                randomizer=RandomizerSpec(kind="dice_formula", formula="2d6"),
                modifier_formula="@self.might",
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
                                formula="-4",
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
            "stunned": ConditionBlock(
                condition_id="stunned",
                label="Stunned",
                blocks_tags=("attack",),
                default_duration_turns=1,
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
                resolution_id="atk_roll",
            ),
            "stun_counter": ActionBlock(
                action_id="stun_counter",
                label="Stun Counter",
                category="reaction",
                trigger="on_targeted",
                pool_costs={"reaction_token": "1"},
                default_effects=(
                    EffectSpec(
                        kind="add_condition",
                        target_scope="target",
                        target_key="stunned",
                    ),
                ),
            ),
        },
    )


def _make_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8i",
        title="Iron Spire Test",
        ruleset_id="test_p8i_rs",
        start_room_id="room_a",
        rooms=(
            RoomNodeSpec(
                room_id="room_a",
                name="Atrium",
                description="Spiders lurk near the altar.",
                exits={"east": "room_b"},
                npc_ids=("npc_a",),
            ),
            RoomNodeSpec(
                room_id="room_b",
                name="Gallery",
                description="Quiet stone hall.",
                exits={"west": "room_a"},
                npc_ids=("npc_b",),
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_a",
                name="Keeper",
                room_id="room_a",
                role="neutral",
                description="Guards the atrium.",
                greeting="Welcome.",
                topics=(
                    DialogueTopicSpec(
                        topic_id="lore",
                        keywords=("lore",),
                        response="The clock ticks toward doom.",
                    ),
                ),
            ),
            AdventureNpcSpec(
                entity_id="npc_b",
                name="Warden",
                room_id="room_b",
                role="neutral",
                description="Watches the gallery.",
                greeting="State your business.",
            ),
        ),
        quest_stages=(
            QuestStageSpec(
                stage_id="st_clock",
                title="Advance Clock",
                objective="Fill doom clock to 2.",
                hint="Use fronts.",
                complete_if_clocks={"doom_clock": 2},
            ),
        ),
        defeat_pool_id="hp",
        advancement_options=(
            {
                "id": "adv_relic_boon",
                "label": "Relic Boon",
                "property_bonuses": {"might": 1},
                "granted_tags": ["boon_relic"],
            },
        ),
    )


def _make_runtime(tmp_path: Path) -> SessionRuntime:
    rs = _make_ruleset()
    adv = _make_adventure()
    meta = CampaignMetadata(
        campaign_id="camp_p8i",
        name="PR 8I Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path="",
        scene_seed="seed_p8i",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    return SessionRuntime(eng, campaign_dir=tmp_path)


def test_unauthenticated_host_seat_takeover_blocked() -> None:
    lobby = LobbyManager()
    lobby.register_seat(
        MultiplayerSeatRecord(
            seat_id="seat_host",
            display_name="Host GM",
            seat_role="host",
            is_server_admin=True,
            device_token=None,
        )
    )
    resp = lobby.request_join(
        HandshakeRequest(
            seat_id="seat_host",
            display_name="Attacker",
            client_kind="web",
        ),
        ruleset_hash="rh",
        world_hash="wh",
        current_event_seq=0,
    )
    assert resp.accepted is False
    assert resp.seat_id is None


def test_runtime_persistence_roundtrip_and_pending_contexts(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    # Mutate dialogue, custom room, clue matrix, quest, channeling task & pending reaction context
    prof = rt.dialogue_broker.get_profile("npc_a")
    rt.dialogue_broker.register_npc(prof.model_copy(update={"trust": 42}))
    rt.handle_studio_action(
        "add_world_room",
        {"node_id": "vault", "name": "Secret Vault", "connect_to_node_id": "room_a"},
        seat_role="host",
    )
    rt.active_channeling_tasks["pc_lead"] = ChannelingTaskSpec(
        command_id="ward",
        actor_id="pc_lead",
        channel_condition_id="channeling",
        remaining_turns=2,
        interrupt_on_move=True,
        interrupt_on_damage=True,
        completion_effects=(
            EmittedCommandEffect(kind="mud_text", target_scope="actor", target_key=""),
        ),
    )
    rt.engine.pending_reaction_context = {"action_id": "strike", "target_id": "npc_a"}
    rt.engine.pending_manual_action = {"actor_id": "pc_lead", "action_id": "strike"}
    rt._save_runtime_state()
    snap_dict = rt.engine.to_snapshot_dict()
    rt.close()

    restored_eng = MudSessionEngine.from_snapshot_dict(
        snap_dict,
        rt.engine.ruleset,
    )
    assert restored_eng.pending_reaction_context == {"action_id": "strike", "target_id": "npc_a"}
    assert restored_eng.pending_manual_action == {"actor_id": "pc_lead", "action_id": "strike"}

    rt2 = SessionRuntime(restored_eng, campaign_dir=tmp_path)
    try:
        assert rt2.dialogue_broker.get_profile("npc_a").trust == 42
        assert "vault" in rt2.engine.rooms
        assert "pc_lead" in rt2.active_channeling_tasks
    finally:
        rt2.close()


def test_creation_pools_advancement_options_and_duplicate_tier_guard(tmp_path: Path) -> None:
    # grimdark_d100_investigative pool_assign round-trip
    rs_path = (
        resolve_sample_rulesets_dir() / "showcase" / "grimdark_d100_investigative" / "ruleset.json"
    )
    rs_d100, _ = import_ruleset_file(rs_path)
    meta = CampaignMetadata(
        campaign_id="camp_d100",
        name="D100 Creation",
        ruleset_id=rs_d100.manifest.package_id,
        ruleset_hash=rs_d100.content_hash(),
        ruleset_path=str(rs_path),
        scene_seed="seed_d100",
    )
    rt_d100 = SessionRuntime(MudSessionEngine(meta, rs_d100), campaign_dir=tmp_path / "d100")
    try:
        roll_step = next(
            s for s in rt_d100.creation_spec.steps if isinstance(s, RandomRollStepSpec)
        )
        rolled = rt_d100.handle_sheet_action(
            "roll_creation_pool",
            {
                "step_id": roll_step.step_id,
                "dice_formula": roll_step.roll_spec.formula,
                "count": len(roll_step.target_properties),
            },
            seat_id="seat_host",
            seat_role="host",
        )
        vals = rolled["rolled_values"]
        assert isinstance(vals, list)
        assigns = dict(zip(roll_step.target_properties, vals, strict=True))
        created = rt_d100.handle_sheet_action(
            "apply_character_creation",
            {"name": "Inspector", "selections": {roll_step.step_id: assigns}},
            seat_id="seat_host",
            seat_role="host",
        )
        assert created["entity"]["name"] == "Inspector"  # type: ignore[index]
    finally:
        rt_d100.close()

    # in_order RandomRollStepSpec
    rt = _make_runtime(tmp_path / "in_order")
    try:
        rt.creation_spec = CreationGraphSpec(
            steps=(
                RandomRollStepSpec(
                    step_id="roll_in_order",
                    label="Roll In Order",
                    roll_spec=RandomizerSpec(kind="dice_formula", formula="2d6"),
                    target_properties=("might",),
                    assign_mode="in_order",
                ),
            )
        )
        out = rt.handle_sheet_action(
            "apply_character_creation",
            {"name": "Hero"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert out["entity"]["name"] == "Hero"  # type: ignore[index]

        # adventure.advancement_options applies and blocks duplicate application
        adv_out = rt.handle_sheet_action(
            "commit_advancement",
            {"advancement_id": "adv_relic_boon"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert adv_out["paradigm"] == "adventure_option"
        assert "boon_relic" in rt.engine.state.entities["pc_lead"].tags
        with pytest.raises(ValueError, match="already been applied"):
            rt.handle_sheet_action(
                "commit_advancement",
                {"advancement_id": "adv_relic_boon"},
                seat_id="seat_host",
                seat_role="host",
            )

        # Duplicate tier-up guard
        lvl_spec = LevelUpParadigmSpec(tiers=(LevelTierGrant(tier=2, xp_required=0),))
        res_t2 = apply_tier_up(
            rt.engine.ruleset,
            rt.engine.state.entities["pc_lead"],
            lvl_spec,
            target_tier=2,
            milestone=True,
        )
        with pytest.raises(ValueError, match="already at tier 2"):
            apply_tier_up(rt.engine.ruleset, res_t2.entity, lvl_spec, target_tier=2, milestone=True)
    finally:
        rt.close()


def test_turn_pool_resets_blocking_reaction_and_quests_and_dialogue(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    try:
        # Spend reaction_token then advance turn -> resets to 1
        rt.engine._apply_new_event(
            VmEvent(
                event_id=rt.engine._next_event_id(),
                event_type="POOL_MODIFIED",
                actor_id="pc_lead",
                payload={"entity_id": "pc_lead", "pool_id": "reaction_token", "new_value": 0},
            )
        )
        assert rt.engine.state.entities["pc_lead"].pools["reaction_token"] == 0
        rt.engine._tick_turn_durations(actor_seat_id="seat_host")
        assert rt.engine.state.entities["pc_lead"].pools["reaction_token"] == 1

        # Blocking reaction does not wedge pending_reaction
        rs = rt.engine.ruleset
        sc = initialize_scene_state(
            rs,
            "sc_react",
            (
                EntityState(entity_id="a", name="A", pools={"hp": 10, "reaction_token": 1}),
                EntityState(entity_id="b", name="B", pools={"hp": 10, "reaction_token": 1}),
            ),
        )
        win = open_reaction_window(
            window_id="w_block",
            pending_action_id="strike",
            actor_id="a",
            target_ids=("b",),
            ruleset=rs,
            entity_views={"a": {}, "b": {"pools": {"reaction_token": 1}}},
            entity_pools={"a": {"hp": 10}, "b": {"hp": 10, "reaction_token": 1}},
        )
        assert win is not None
        sc = sc.model_copy(update={"pending_reaction": win})
        r_res = resolve_pending_reaction(rs, sc, responses=(("b", "stun_counter"),))
        assert r_res.status == "executed"
        assert r_res.state.pending_reaction is None
        assert "stunned" in r_res.state.entities["a"].conditions

        # Clock quest stage seeded properly & synced when front_advance updates live clock
        rt.quests.clear()
        seed_phase4_quest_and_plan_state(rt)
        main_q = rt.quests["quest_adv_p8i_main"]
        assert main_q.stages["st_clock"].objectives[0].trigger_kind == "clock"
        rt.handle_director_action(
            "front_upsert",
            {"front_id": "f_doom", "clock_id": "doom_clock", "segments": 4},
            seat_id="seat_host",
            seat_role="host",
        )
        rt.handle_director_action(
            "front_advance",
            {"front_id": "f_doom", "steps": 2},
            seat_id="seat_host",
            seat_role="host",
        )
        assert rt.engine.state.clocks["doom_clock"] == 2
        assert "st_clock" in rt.engine.completed_stages
        assert rt.quests["quest_adv_p8i_main"].status == "completed"

        # Emergent quest adds reachable POI room into engine.rooms
        cq = rt.handle_director_action(
            "crystallize_quest",
            {
                "title": "Investigate Ruins",
                "target_poi_id": "ruins_1",
                "poi_name": "Ruins",
                "accept": True,
            },
            seat_id="seat_host",
            seat_role="host",
        )
        assert cq["accepted"] is True
        assert "ruins_1" in rt.engine.rooms

        # GUI dialogue chip writes to chronicle_store
        logs_before = len(rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=50))
        rt.handle_director_action(
            "dialogue_talk_chip",
            {"npc_id": "npc_a", "entry_id": "npc_a_lore"},
            seat_id="seat_host",
            seat_role="host",
        )
        logs_after = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=50)
        assert len(logs_after) == logs_before + 1
        assert "clock ticks toward doom" in logs_after[-1].text

        # Freeform roll prompt with target_entity_id=None does NOT self-damage PC
        hp_before = rt.engine.state.entities["pc_lead"].pools["hp"]
        prop = RollPromptProposal(
            prompt_id="p_no_tgt",
            actor_id="pc_lead",
            target_entity_id=None,
            action_summary="Kick debris",
            difficulty_target=1,
            stakes_summary="Gain edge",
        )
        st_res = resolve_improvised_stunt(
            rt.engine.ruleset,
            rt.engine.state,
            prop,
            chosen_outcome="improvised_damage_push",
        )
        assert st_res.scene_state.entities["pc_lead"].pools["hp"] == hp_before
        assert "tactical_advantage" in st_res.scene_state.entities["pc_lead"].tags
    finally:
        rt.close()


def test_split_party_isolation_safety_scrubbing_and_xcard_single_rewind(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    try:
        # Register Player 2 in room_b
        p2_seat = MultiplayerSeatRecord(
            seat_id="seat_p2",
            display_name="Player Two",
            seat_role="player",
            controlled_entity_ids=("pc_two",),
            connected=True,
        )
        rt.lobby.register_seat(p2_seat)
        rt.bind_seat_entity(
            "seat_p2", entity_id="pc_two", entity_name="Player Two", room_id="room_b"
        )
        rt.lobby.register_seat(
            MultiplayerSeatRecord(
                seat_id="seat_host",
                display_name="Host GM",
                seat_role="host",
                is_server_admin=True,
                controlled_entity_ids=("pc_lead",),
                connected=True,
            )
        )

        # VTT action for Player 2 in room_b does NOT raise KeyError
        res_vtt = rt.handle_vtt_action(
            "trace_path",
            {"waypoints": [[1, 2], [2, 2]]},
            seat_id="seat_p2",
            is_gm_view=False,
        )
        assert "total_world_distance" in res_vtt

        # Dialogue isolation: Player 2 sees only npc_b (room_b), host sees only npc_a (room_a)
        host_snap = rt.build_snapshot(seat=rt.lobby.seats["seat_host"], policy=rt.lobby.policy)
        p2_snap = rt.build_snapshot(seat=p2_seat, policy=rt.lobby.policy)
        assert [n["npc_id"] for n in host_snap["dialogue"]["npcs"]] == ["npc_a"]  # type: ignore[index]
        assert [n["npc_id"] for n in p2_snap["dialogue"]["npcs"]] == ["npc_b"]  # type: ignore[index]

        # Defeating Player 2 alone does NOT trigger global defeat while Player 1 has HP > 0
        rt.engine._apply_new_event(
            VmEvent(
                event_id=rt.engine._next_event_id(),
                event_type="POOL_MODIFIED",
                actor_id="pc_two",
                payload={"entity_id": "pc_two", "pool_id": "hp", "new_value": 0},
            )
        )
        rt.engine._evaluate_world_progress()
        assert rt.engine.adventure_outcome == "active"

        # Multiplayer time-skip requires BOTH seats' votes
        ts_out = rt.handle_director_action(
            "timeskip_propose",
            {"label": "Long Rest", "duration_seconds": 3600},
            seat_id="seat_host",
            seat_role="host",
        )
        assert ts_out["pending_time_skip"] is not None
        assert set(ts_out["pending_time_skip"]["required_voter_seat_ids"]) == {  # type: ignore[index]
            "seat_host",
            "seat_p2",
        }

        # Safety scrubbing on room descriptions and handouts
        rt.handle_safety_action(
            "update_contract",
            {"lines": ["spiders"]},
            seat_id="seat_p2",
            seat_role="player",
        )
        p1_snap_scrubbed = rt.build_snapshot(
            seat=MultiplayerSeatRecord(
                seat_id="seat_p1",
                display_name="P1",
                seat_role="player",
                controlled_entity_ids=("pc_lead",),
            ),
            policy=rt.lobby.policy,
        )
        assert "spiders" not in str(p1_snap_scrubbed["mud"]["current_room"]["description"]).lower()  # type: ignore[index]

        # X-Card pause_and_rewrite does not rewind; resolve_xcard rewinds once
        seq_before = rt.engine.state.event_seq
        xc = rt.handle_safety_action(
            "trigger_xcard",
            {"mode": "pause_and_rewrite", "anonymous": True},
            seat_id="seat_p2",
            seat_role="player",
        )
        assert xc["paused"] is True
        assert rt.engine.state.event_seq == seq_before
        with pytest.raises(PermissionError):
            rt.handle_sheet_action(
                "toggle_roll_bypass",
                {},
                seat_id="seat_p2",
                seat_role="player",
            )
        rt.handle_safety_action(
            "resolve_xcard",
            {"rewind": True, "rewind_beats": 1},
            seat_id="seat_host",
            seat_role="host",
        )
        assert rt.engine.state.event_seq == seq_before - 1
    finally:
        rt.close()
