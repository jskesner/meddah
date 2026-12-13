"""Zero-AI unit tests for Phase 5A FoW/Disguise filtering, Split-Party queues & Time-Skips."""

from __future__ import annotations

import pytest

from app.multiplayer import (
    ConnectionTierConfig,
    LobbyManager,
    MultiplayerGateway,
    RoomCommandEnvelope,
    RoomLocationTag,
    SeatRecord,
    TablePolicyConfig,
    filter_scene_state_for_seat,
)
from app.ruleset_vm import (
    ActionBlock,
    ActiveCondition,
    ActiveDisguiseState,
    ConditionBlock,
    CovertOpsConfigBlock,
    DisguisePillarConfig,
    EffectSpec,
    EntityState,
    PackageManifest,
    PropertyBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
    initialize_scene_state,
)
from app.ruleset_vm.covert_ops import mark_disguise_seen_through, set_awareness_level

pytestmark = pytest.mark.zero_ai


def _split_party_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="mp_split_test",
            name="Multiplayer Split Party Test",
            version="0.1.0",
        ),
        properties={
            "resolve": PropertyBlock(prop_id="resolve", label="Resolve", default_value=10),
        },
        resource_pools={
            "stamina": ResourcePoolBlock(
                pool_id="stamina",
                label="Stamina",
                default_current=20,
                max_formula="30",
                min_value=0,
            ),
        },
        conditions={
            "hidden": ConditionBlock(condition_id="hidden", label="Hidden"),
        },
        actions={
            "probe": ActionBlock(
                action_id="probe",
                label="Probe",
                category="action",
                default_effects=(
                    EffectSpec(
                        kind="advance_clock",
                        target_scope="scene",
                        target_key="progress",
                        formula="1",
                    ),
                ),
            ),
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                category="action",
                allow_reactions=True,
                requires_target=True,
                default_effects=(
                    EffectSpec(
                        kind="modify_pool",
                        target_scope="target",
                        target_key="stamina",
                        formula="-2",
                    ),
                ),
            ),
            "parry_react": ActionBlock(
                action_id="parry_react",
                label="Parry Reaction",
                category="reaction",
                trigger="on_targeted",
                default_effects=(
                    EffectSpec(
                        kind="modify_pool",
                        target_scope="self",
                        target_key="stamina",
                        formula="1",
                    ),
                ),
            ),
        },
        covert_ops=CovertOpsConfigBlock(
            stealth=StealthPillarConfig(
                awareness_levels=("unaware", "suspecting", "detected"),
                unaware_level="unaware",
                detected_level="detected",
                hidden_condition_ids=("hidden",),
            ),
            disguise=DisguisePillarConfig(),
        ),
    )


def _make_split_gateway(
    *,
    policy: TablePolicyConfig | None = None,
) -> tuple[MultiplayerGateway, RulesetSchema]:
    ruleset = _split_party_ruleset()
    lobby = LobbyManager(
        policy=policy or TablePolicyConfig(freeform_batch_window_ms=150),
        connection=ConnectionTierConfig(require_waiting_room=False),
    )
    seats = (
        SeatRecord(
            seat_id="gm_seat",
            display_name="Director",
            seat_role="gm",
            is_server_admin=True,
            connected=True,
            room_id="tavern",
        ),
        SeatRecord(
            seat_id="host_pc_seat",
            display_name="Host Player",
            seat_role="host_player",
            is_server_admin=True,
            controlled_entity_ids=("pc_tavern",),
            party_id="alpha",
            room_id="tavern",
            connected=True,
        ),
        SeatRecord(
            seat_id="sewer_seat",
            display_name="Scout",
            seat_role="player",
            controlled_entity_ids=("pc_sewer",),
            party_id="beta",
            room_id="sewer",
            connected=True,
        ),
        SeatRecord(
            seat_id="spec_party",
            display_name="Alpha Viewer",
            seat_role="spectator",
            spectator_audience="party",
            spectator_party_id="alpha",
            room_id="tavern",
            connected=True,
        ),
        SeatRecord(
            seat_id="spec_public",
            display_name="Public Viewer",
            seat_role="spectator",
            spectator_audience="public",
            room_id="tavern",
            connected=True,
        ),
    )
    for s in seats:
        lobby.register_seat(s)

    gw = MultiplayerGateway(ruleset, world_hash="world_split", lobby=lobby)

    tavern_state = initialize_scene_state(
        ruleset,
        "scene_tavern",
        entities=(
            EntityState(
                entity_id="pc_tavern",
                name="Aria",
                is_player_controlled=True,
                pools={"stamina": 20},
                stealth_score=15,
            ),
            EntityState(
                entity_id="shadow_rogue",
                name="Vesper Realname",
                is_player_controlled=False,
                pools={"stamina": 18},
                conditions={"hidden": ActiveCondition(condition_id="hidden")},
                stealth_score=19,
            ),
            EntityState(
                entity_id="masked_envoy",
                name="Duke Thorne",
                is_player_controlled=False,
                pools={"stamina": 22},
                active_disguise=ActiveDisguiseState(
                    alias_id="alias_merchant",
                    presented_name="Harmless Peddler",
                    presented_tags=("merchant",),
                    portrait_override_ref="portraits/peddler.svg",
                    token_override_ref="tokens/peddler.png",
                ),
            ),
        ),
    ).model_copy(update={"clocks": {"progress": 0}})
    sewer_state = initialize_scene_state(
        ruleset,
        "scene_sewer",
        entities=(
            EntityState(
                entity_id="pc_sewer",
                name="Kael",
                is_player_controlled=True,
                pools={"stamina": 20},
                base_properties={"resolve": 12},
            ),
            EntityState(
                entity_id="sewer_sentry",
                name="Grate Watch",
                is_player_controlled=False,
                pools={"stamina": 12},
            ),
        ),
    ).model_copy(update={"clocks": {"progress": 0}})

    gw.engine.register_room(
        "tavern",
        tavern_state,
        location=RoomLocationTag(room_id="tavern", floor_id="floor_0", z_stratum=0),
        gm_secrets=("Duke Thorne carries the vault key.",),
    )
    gw.engine.register_room(
        "sewer",
        sewer_state,
        location=RoomLocationTag(room_id="sewer", floor_id="sub_1", z_stratum=-1),
        gm_secrets=("Floodgate valve is rusted shut.",),
    )
    return gw, ruleset


def test_fow_isolation_covert_awareness_disguise_and_spoiler_shield() -> None:
    gw, ruleset = _make_split_gateway()

    # Host-as-Player sees only tavern entities (never sewer_seat/sewer_sentry),
    # omits hidden shadow_rogue completely, sees Peddler alias, and sees no secrets.
    hp_view = gw.get_seat_view("host_pc_seat", room_id="tavern")
    assert hp_view is not None
    assert hp_view.spoiler_shielded is True
    assert hp_view.gm_secrets == ()
    entity_ids = {e.entity_id for e in hp_view.entities}
    assert entity_ids == {"pc_tavern", "masked_envoy"}
    assert "shadow_rogue" not in entity_ids
    assert "pc_sewer" not in entity_ids

    envoy_view = next(e for e in hp_view.entities if e.entity_id == "masked_envoy")
    assert envoy_view.perceived_name == "Harmless Peddler"
    assert envoy_view.seen_through is False
    assert envoy_view.pools is None
    assert envoy_view.stealth_score is None

    pc_self = next(e for e in hp_view.entities if e.entity_id == "pc_tavern")
    assert pc_self.pools == {"stamina": 20}
    assert pc_self.stealth_score == 15

    # GM sees true names, hidden rogue, secrets, and all stats.
    gm_view = gw.get_seat_view("gm_seat", room_id="tavern")
    assert gm_view is not None
    assert gm_view.spoiler_shielded is False
    assert gm_view.gm_secrets == ("Duke Thorne carries the vault key.",)
    gm_envoy = next(e for e in gm_view.entities if e.entity_id == "masked_envoy")
    assert gm_envoy.perceived_name == "Duke Thorne"
    assert any(e.entity_id == "shadow_rogue" for e in gm_view.entities)

    # Reveal shadow_rogue and see through masked_envoy specifically for pc_tavern.
    tavern_q = gw.engine.rooms["tavern"]
    tavern_q.state = set_awareness_level(
        ruleset, tavern_q.state, "pc_tavern", "shadow_rogue", "detected", actor_seat_id="gm_seat"
    ).state
    tavern_q.state = mark_disguise_seen_through(
        ruleset, tavern_q.state, "pc_tavern", "masked_envoy"
    ).state

    hp_after = gw.get_seat_view("host_pc_seat", room_id="tavern")
    assert hp_after is not None
    assert {e.entity_id for e in hp_after.entities} == {
        "pc_tavern",
        "shadow_rogue",
        "masked_envoy",
    }
    after_envoy = next(e for e in hp_after.entities if e.entity_id == "masked_envoy")
    assert after_envoy.perceived_name == "Duke Thorne"
    assert after_envoy.seen_through is True

    # Public spectator never sees Duke Thorne true name (public observer stays masked) nor sheets.
    spec_view = filter_scene_state_for_seat(
        ruleset,
        tavern_q.state,
        gw.lobby.seats["spec_public"],
        gw.lobby.policy,
        entity_locations=gw.engine.get_entity_locations(),
        gm_secrets=tavern_q.gm_secrets,
    )
    spec_envoy = next(e for e in spec_view.entities if e.entity_id == "masked_envoy")
    assert spec_envoy.perceived_name == "Harmless Peddler"
    assert spec_view.gm_secrets == ()

    # Party spectator following alpha sees alpha's party perspective (Duke Thorne + shadow_rogue).
    party_spec_view = gw.get_seat_view("spec_party", room_id="tavern")
    assert party_spec_view is not None
    party_envoy = next(e for e in party_spec_view.entities if e.entity_id == "masked_envoy")
    assert party_envoy.perceived_name == "Duke Thorne"
    assert party_spec_view.gm_secrets == ()


def test_pvp_covert_policy_and_manual_roll_sheet_override() -> None:
    gw, _ = _make_split_gateway(
        policy=TablePolicyConfig(
            disable_player_facing_rolls=True,
            allow_player_sheet_override=True,
            pvp_covert_policy="npc_only",
        )
    )
    # Put pc_sewer temporarily into tavern so we can test PvP covert block in-room.
    tavern_q = gw.engine.rooms["tavern"]
    tavern_q.state = tavern_q.state.model_copy(
        update={
            "entities": {
                **tavern_q.state.entities,
                "pc_sewer": EntityState(
                    entity_id="pc_sewer",
                    name="Kael",
                    is_player_controlled=True,
                    pools={"stamina": 20},
                ),
            }
        }
    )

    pvp_blocked = gw.handle_rpc_message(
        "host_pc_seat",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "intent.covert_action",
            "params": {
                "room_id": "tavern",
                "actor_id": "pc_tavern",
                "target_id": "pc_sewer",
                "awareness_level": "detected",
            },
        },
    )
    assert pvp_blocked.error is not None
    assert "npc_only" in pvp_blocked.error.message

    # Host/GM updates policy via JSON-RPC -> syncs across rooms and allows PvP covert.
    pol_res = gw.handle_rpc_message(
        "gm_seat",
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "lobby.update_policy",
            "params": {
                "disable_player_facing_rolls": True,
                "allow_player_sheet_override": True,
                "pvp_covert_policy": "unrestricted",
            },
        },
    )
    assert pol_res.error is None
    assert gw.engine.rooms["sewer"].state.pvp_covert_policy == "unrestricted"

    pvp_ok = gw.handle_rpc_message(
        "host_pc_seat",
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "intent.covert_action",
            "params": {
                "room_id": "tavern",
                "actor_id": "pc_tavern",
                "target_id": "pc_sewer",
                "awareness_level": "suspecting",
            },
        },
    )
    assert pvp_ok.error is None

    # Manual-roll mode + direct SHEET_OVERRIDE via JSON-RPC.
    override_res = gw.handle_rpc_message(
        "host_pc_seat",
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "intent.sheet_override",
            "params": {
                "room_id": "tavern",
                "entity_id": "pc_tavern",
                "pool_overrides": {"stamina": 14},
                "reason": "Player rolled physical die",
            },
        },
    )
    assert override_res.error is None
    assert gw.engine.rooms["tavern"].state.entities["pc_tavern"].pools["stamina"] == 14


def test_split_party_parallel_rooms_reaction_isolation_batching_and_stale_ai() -> None:
    gw, _ = _make_split_gateway()

    # Rapid freeform commands within 150ms coalesce in tavern when flushed or next action arrives.
    r1 = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="ff_1",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="host_pc_seat",
            kind="freeform",
            payload={"text": "checks behind the bar"},
            timestamp_ms=100,
        )
    )
    assert r1.accepted is True
    assert r1.result_data["buffered"] is True

    r2 = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="ff_2",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="host_pc_seat",
            kind="freeform",
            payload={"text": "taps the floorboards"},
            timestamp_ms=260,
        )
    )
    assert r2.accepted is True
    assert r2.batched_command_ids == ("ff_1", "ff_2")

    # Strike pc_tavern in tavern opens PENDING_REACTION in tavern ONLY.
    strike_res = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="act_strike",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="gm_seat",
            entity_id="shadow_rogue",
            kind="action",
            payload={"action_id": "strike", "target_id": "pc_tavern"},
            timestamp_ms=300,
        )
    )
    assert strike_res.accepted is True
    assert strike_res.reaction_opened is True

    # Tavern rejects normal actions while pending reaction is open.
    blocked_tavern = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="act_blocked",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="host_pc_seat",
            entity_id="pc_tavern",
            kind="action",
            payload={"action_id": "probe"},
            timestamp_ms=310,
        )
    )
    assert blocked_tavern.accepted is False
    assert blocked_tavern.rejected_reason == "pending_reaction_window"

    # Meanwhile sewer room advances freely in parallel!
    sewer_ok = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="act_sewer",
            room_id="sewer",
            scene_id="scene_sewer",
            seat_id="sewer_seat",
            entity_id="pc_sewer",
            kind="action",
            payload={"action_id": "probe"},
            timestamp_ms=315,
        )
    )
    assert sewer_ok.accepted is True
    assert gw.engine.rooms["sewer"].state.clocks["progress"] == 1

    # Stale AI proposal with outdated expected_event_seq is safely dropped.
    stale_ai = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="ai_stale",
            room_id="sewer",
            scene_id="scene_sewer",
            seat_id="gm_seat",
            entity_id="sewer_sentry",
            kind="action",
            payload={"action_id": "probe"},
            expected_event_seq=0,
            source="ai_proposal",
            timestamp_ms=320,
        )
    )
    assert stale_ai.accepted is False
    assert stale_ai.stale_proposal_dropped is True

    # Reaction response resolves tavern window cleanly.
    react_res = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="react_1",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="host_pc_seat",
            entity_id="pc_tavern",
            kind="reaction_response",
            payload={"target_id": "pc_tavern", "reaction_action_id": "parry_react"},
            timestamp_ms=350,
        )
    )
    assert react_res.accepted is True
    assert gw.engine.rooms["tavern"].state.pending_reaction is None

    # Reaction timeout path auto-resolves expired reaction windows cleanly.
    strike_res_2 = gw.engine.submit_command(
        RoomCommandEnvelope(
            command_id="act_strike_2",
            room_id="tavern",
            scene_id="scene_tavern",
            seat_id="gm_seat",
            entity_id="shadow_rogue",
            kind="action",
            payload={"action_id": "strike", "target_id": "pc_tavern"},
            timestamp_ms=1000,
        )
    )
    assert strike_res_2.reaction_opened is True
    assert gw.engine.check_reaction_timeout("tavern", 5000) is None
    timeout_res = gw.engine.check_reaction_timeout("tavern", 35000)
    assert timeout_res is not None
    assert timeout_res.accepted is True
    assert gw.engine.rooms["tavern"].state.pending_reaction is None


def test_split_party_synchronized_timeskip_and_disconnect_handoff() -> None:
    gw, _ = _make_split_gateway()

    # Tavern proposes a 600s time skip requiring both seats.
    prop_res = gw.handle_rpc_message(
        "host_pc_seat",
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "timeskip.propose",
            "params": {
                "room_id": "tavern",
                "entity_id": "pc_tavern",
                "label": "Short Rest",
                "duration_seconds": 600,
                "required_voter_seat_ids": ["host_pc_seat", "sewer_seat"],
                "consensus_mode": "unanimous",
            },
        },
    )
    assert prop_res.error is None
    assert gw.engine.rooms["sewer"].state.pending_time_skip is not None

    # Sewer schedules concurrent activity and approves -> world clock syncs everywhere.
    sched_res = gw.handle_rpc_message(
        "sewer_seat",
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "timeskip.schedule",
            "params": {
                "room_id": "sewer",
                "entity_id": "pc_sewer",
                "activity_label": "Pick Grate Lock",
                "category": "custom",
            },
        },
    )
    assert sched_res.error is None

    gw.handle_rpc_message(
        "host_pc_seat",
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "timeskip.vote",
            "params": {"room_id": "tavern", "choice": "approve"},
        },
    )
    gw.handle_rpc_message(
        "sewer_seat",
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "timeskip.vote",
            "params": {"room_id": "sewer", "choice": "approve"},
        },
    )
    assert gw.engine.world_elapsed_seconds == 600
    assert gw.engine.rooms["tavern"].state.elapsed_world_seconds == 600
    assert gw.engine.rooms["sewer"].state.elapsed_world_seconds == 600
    assert gw.engine.resolve_comm_delivery_mode(True, "mental_link") == "live_synchronous"
    assert gw.engine.resolve_comm_delivery_mode(False, "mental_link") == "queue_until_settlement"

    # Disconnect sewer_seat under host_gm_manual_control handoff, advance sewer, then reconnect.
    handoff = gw.disconnect_client(
        "sewer_seat",
        fallback_override="host_gm_manual_control",
        handoff_seat_id="gm_seat",
    )
    assert handoff.active is True
    assert handoff.fallback_mode == "host_gm_manual_control"

    gm_drive = gw.handle_rpc_message(
        "gm_seat",
        {
            "jsonrpc": "2.0",
            "id": 14,
            "method": "intent.action",
            "params": {"room_id": "sewer", "entity_id": "pc_sewer", "action_id": "probe"},
        },
    )
    assert gm_drive.error is None

    reconn = gw.reconnect_client("sewer_seat")
    assert reconn["previous_handoff"] is not None
    assert len(list(reconn["missed_logs"])) >= 1  # type: ignore[arg-type]
