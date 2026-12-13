"""Split-party concurrent room queues, synchronized time-skips, and disconnect handoff."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, cast

from app.multiplayer.contracts import (
    CommandDispatchResult,
    DisconnectFallbackMode,
    DisconnectHandoffState,
    RoomCommandEnvelope,
    RoomLocationTag,
)
from app.multiplayer.fow_state_filter import validate_covert_intent
from app.multiplayer.seat_rbac_and_lobby import LobbyManager, resolve_seat_permissions
from app.ruleset_vm import (
    MeddahModuleManifest,
    ModuleProvides,
    PvpCovertPolicy,
    RulesetSchema,
    ScalarValue,
    SceneState,
    TimedActivityCategory,
    TimeSkipConsensusMode,
    TimeSkipVoteChoice,
    apply_sheet_override,
    execute_action,
    resolve_pending_reaction,
)
from app.ruleset_vm.covert_ops import set_awareness_level, set_pvp_covert_policy
from app.ruleset_vm.time_skip import (
    gm_trigger_time_skip,
    interrupt_time_skip,
    propose_time_skip,
    resolve_cross_branch_comm_delivery_mode,
    schedule_concurrent_activity,
    vote_on_time_skip,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="split_party_engine",
    spec_section="1.6",
    label="Split-Party Concurrent Room Queues, Time-Skip Sync & Disconnect Handoff",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("timeskip", "wait", "schedule_activity"),
        ui_panels=("split_party_room_bar", "time_skip_vote_banner", "disconnect_handoff_badge"),
        schema_blocks=("RoomCommandEnvelope", "DisconnectHandoffState", "RoomLocationTag"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_TIME_SKIP_CATEGORIES: frozenset[str] = frozenset(
    {"rest", "disguise_don", "crafting", "travel", "recovery", "custom"}
)
_TIME_SKIP_MODES: frozenset[str] = frozenset({"unanimous", "majority", "gm_only"})
_TIME_SKIP_CHOICES: frozenset[str] = frozenset({"approve", "hold_act_first", "keep_exploring"})


@dataclass
class RoomSceneQueue:
    """Isolated per-room execution queue keeping distinct scenes non-blocking (ADR-0082)."""

    room_id: str
    location: RoomLocationTag
    state: SceneState
    pending_freeform: list[RoomCommandEnvelope] = field(default_factory=list)
    freeform_window_opened_ms: int | None = None
    room_log: list[str] = field(default_factory=list)
    gm_secrets: list[str] = field(default_factory=list)
    reaction_opened_at_ms: int | None = None
    disconnect_log_cursors: dict[str, int] = field(default_factory=dict)


def _as_str(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _as_optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _as_int(value: object, default: int = 0) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return default


def _as_bool(value: object, default: bool = False) -> bool:
    return value if isinstance(value, bool) else default


def _as_float_or_int(value: object, default: int | float = 0) -> int | float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return default


def _as_scalar_dict(value: object) -> dict[str, ScalarValue] | None:
    if not isinstance(value, Mapping):
        return None
    mapping_val = cast(Mapping[object, object], value)
    out: dict[str, ScalarValue] = {}
    for k, v in mapping_val.items():
        if isinstance(v, (int, float, str, bool)):
            out[str(k)] = v
    return out


def _as_int_dict(value: object) -> dict[str, int] | None:
    if not isinstance(value, Mapping):
        return None
    mapping_val = cast(Mapping[object, object], value)
    out: dict[str, int] = {}
    for k, v in mapping_val.items():
        if isinstance(v, int) and not isinstance(v, bool):
            out[str(k)] = v
    return out


def _as_str_seq(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return None
    return tuple(str(item) for item in value)


def _as_conditions_input(value: object) -> dict[str, int | None] | None:
    if not isinstance(value, Mapping):
        return None
    mapping_val = cast(Mapping[object, object], value)
    out: dict[str, int | None] = {}
    for k, v in mapping_val.items():
        if v is None:
            out[str(k)] = None
        elif isinstance(v, int) and not isinstance(v, bool):
            out[str(k)] = v
    return out


class SplitPartyEngine:
    """Coordinates parallel split-party room queues, synchronized time skips, and handoffs."""

    def __init__(self, ruleset: RulesetSchema, lobby: LobbyManager) -> None:
        self.ruleset = ruleset
        self.lobby = lobby
        self.rooms: dict[str, RoomSceneQueue] = {}
        self.handoffs: dict[str, DisconnectHandoffState] = {}
        self.world_elapsed_seconds = 0

    def register_room(
        self,
        room_id: str,
        state: SceneState,
        *,
        location: RoomLocationTag | None = None,
        gm_secrets: Sequence[str] = (),
    ) -> RoomSceneQueue:
        """Register an active split-party room queue with unified world clock alignment."""
        loc = location or RoomLocationTag(room_id=room_id)
        if state.elapsed_world_seconds > self.world_elapsed_seconds:
            self.world_elapsed_seconds = state.elapsed_world_seconds
        aligned_state = state.model_copy(
            update={
                "elapsed_world_seconds": self.world_elapsed_seconds,
                "pvp_covert_policy": self.lobby.policy.pvp_covert_policy,
            }
        )
        queue = RoomSceneQueue(
            room_id=room_id,
            location=loc,
            state=aligned_state,
            room_log=list(state.log_messages),
            gm_secrets=list(gm_secrets),
        )
        self.rooms[room_id] = queue
        return queue

    def get_entity_locations(self) -> dict[str, RoomLocationTag]:
        """Return mapping from every entity_id across all rooms to its spatial RoomLocationTag."""
        locations: dict[str, RoomLocationTag] = {}
        for queue in self.rooms.values():
            for eid in queue.state.entities:
                locations[eid] = queue.location
        return locations

    def get_room_logs(self) -> dict[str, tuple[str, ...]]:
        """Return immutable per-room narrative/command log snapshots."""
        return {room_id: tuple(queue.room_log) for room_id, queue in self.rooms.items()}

    def _require_room(self, room_id: str) -> RoomSceneQueue:
        if room_id not in self.rooms:
            raise KeyError(f"Unknown room '{room_id}'.")
        return self.rooms[room_id]

    def _seat_can_control_actor(self, seat_id: str, actor_id: str) -> bool:
        seat = self.lobby.seats.get(seat_id)
        if seat is None:
            return False
        if seat.seat_role in {"host", "gm", "co_gm"}:
            return True
        if actor_id in seat.controlled_entity_ids:
            return True
        for handoff in self.handoffs.values():
            if (
                handoff.active
                and actor_id in handoff.entity_ids
                and handoff.controlled_by_seat_id == seat_id
            ):
                return True
        return False

    def _sync_world_clock_and_proposal(self, source_state: SceneState) -> None:
        self.world_elapsed_seconds = max(
            self.world_elapsed_seconds,
            source_state.elapsed_world_seconds,
        )
        for room_id, queue in self.rooms.items():
            self.rooms[room_id].state = queue.state.model_copy(
                update={
                    "elapsed_world_seconds": self.world_elapsed_seconds,
                    "pending_time_skip": source_state.pending_time_skip,
                }
            )

    def _reject(
        self,
        env: RoomCommandEnvelope,
        reason: str,
        *,
        event_seq: int = 0,
        stale: bool = False,
    ) -> CommandDispatchResult:
        return CommandDispatchResult(
            accepted=False,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=env.scene_id,
            rejected_reason=reason,
            stale_proposal_dropped=stale,
            new_event_seq=event_seq,
        )

    def flush_freeform_batch(self, room_id: str, now_ms: int) -> CommandDispatchResult | None:
        """Flush buffered freeform commands in a room into a single coalesced turn."""
        queue = self._require_room(room_id)
        if not queue.pending_freeform:
            queue.freeform_window_opened_ms = None
            return None

        batch = list(queue.pending_freeform)
        queue.pending_freeform.clear()
        queue.freeform_window_opened_ms = None

        batched_ids = tuple(item.command_id for item in batch)
        combined_text = " | ".join(
            f"{item.seat_id}: {_as_str(item.payload.get('text'), '<freeform>')}" for item in batch
        )
        queue.room_log.append(f"[batched@{now_ms}ms] {combined_text}")
        last = batch[-1]
        return CommandDispatchResult(
            accepted=True,
            command_id=last.command_id,
            room_id=room_id,
            scene_id=queue.state.scene_id,
            batched_command_ids=batched_ids,
            new_event_seq=queue.state.event_seq,
            result_data={"combined_text": combined_text, "batch_size": len(batch)},
        )

    def check_reaction_timeout(self, room_id: str, now_ms: int) -> CommandDispatchResult | None:
        """Auto-resolve an expired reaction window without blocking other split rooms."""
        queue = self._require_room(room_id)
        if queue.state.pending_reaction is None or queue.reaction_opened_at_ms is None:
            return None
        timeout_ms = self.lobby.policy.reaction_timeout_seconds * 1000
        if now_ms - queue.reaction_opened_at_ms < timeout_ms:
            return None

        resolution = resolve_pending_reaction(self.ruleset, queue.state, timed_out=True)
        queue.state = resolution.state
        queue.reaction_opened_at_ms = None
        queue.room_log.append(f"[reaction_timeout] resolved status={resolution.status}")
        return CommandDispatchResult(
            accepted=True,
            command_id=f"timeout_{queue.state.event_seq}",
            room_id=room_id,
            scene_id=queue.state.scene_id,
            emitted_event_ids=tuple(e.event_id for e in resolution.events),
            new_event_seq=queue.state.event_seq,
            result_data={"status": resolution.status, "timed_out": True},
        )

    def _flush_if_needed(self, queue: RoomSceneQueue, now_ms: int) -> None:
        if queue.pending_freeform:
            self.flush_freeform_batch(queue.room_id, now_ms)

    def _handle_freeform(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
        ts_ms: int,
    ) -> CommandDispatchResult:
        if queue.freeform_window_opened_ms is None:
            queue.freeform_window_opened_ms = ts_ms
        queue.pending_freeform.append(env)
        window_ms = self.lobby.policy.freeform_batch_window_ms
        if window_ms == 0 or ts_ms - queue.freeform_window_opened_ms >= window_ms:
            flushed = self.flush_freeform_batch(queue.room_id, ts_ms)
            if flushed is not None:
                return flushed
        return CommandDispatchResult(
            accepted=True,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=queue.state.scene_id,
            new_event_seq=queue.state.event_seq,
            result_data={"buffered": True, "pending_count": len(queue.pending_freeform)},
        )

    def _handle_action(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
        ts_ms: int,
    ) -> CommandDispatchResult:
        self._flush_if_needed(queue, ts_ms)
        actor_id = env.entity_id or _as_str(env.payload.get("actor_id"))
        action_id = _as_str(env.payload.get("action_id"))
        if not actor_id or not action_id:
            return self._reject(
                env,
                "action requires non-empty 'actor_id'/'entity_id' and 'action_id'.",
                event_seq=queue.state.event_seq,
            )
        if not self._seat_can_control_actor(env.seat_id, actor_id):
            return self._reject(
                env,
                f"Seat '{env.seat_id}' does not control actor '{actor_id}'.",
                event_seq=queue.state.event_seq,
            )
        target_id = _as_optional_str(env.payload.get("target_id"))
        wager_bonus = _as_float_or_int(env.payload.get("wager_bonus"), 0)
        bypass_reactions = _as_bool(env.payload.get("bypass_reactions"), False)

        res = execute_action(
            self.ruleset,
            queue.state,
            actor_id,
            action_id,
            target_id=target_id,
            manual_roll_mode=self.lobby.policy.disable_player_facing_rolls,
            wager_bonus=wager_bonus,
            bypass_reactions=bypass_reactions,
        )
        queue.state = res.state
        reaction_opened = res.state.pending_reaction is not None
        if reaction_opened:
            queue.reaction_opened_at_ms = ts_ms
        queue.room_log.append(f"[{actor_id}] executed '{action_id}' ({res.status})")
        return CommandDispatchResult(
            accepted=True,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=queue.state.scene_id,
            emitted_event_ids=tuple(e.event_id for e in res.events),
            new_event_seq=queue.state.event_seq,
            reaction_opened=reaction_opened,
            result_data={"status": res.status},
        )

    def _handle_reaction_response(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
    ) -> CommandDispatchResult:
        if queue.state.pending_reaction is None:
            return self._reject(
                env,
                "No pending reaction window in this room.",
                event_seq=queue.state.event_seq,
            )
        target_id = env.entity_id or _as_str(env.payload.get("target_id"))
        if not target_id or not self._seat_can_control_actor(env.seat_id, target_id):
            return self._reject(
                env,
                f"Seat '{env.seat_id}' cannot respond for reaction target '{target_id}'.",
                event_seq=queue.state.event_seq,
            )
        reaction_action_id = _as_optional_str(env.payload.get("reaction_action_id"))
        res = resolve_pending_reaction(
            self.ruleset,
            queue.state,
            responses=[(target_id, reaction_action_id)],
            timed_out=False,
        )
        queue.state = res.state
        if queue.state.pending_reaction is None:
            queue.reaction_opened_at_ms = None
        queue.room_log.append(
            f"[reaction:{target_id}] choice={reaction_action_id or 'decline'} ({res.status})"
        )
        return CommandDispatchResult(
            accepted=True,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=queue.state.scene_id,
            emitted_event_ids=tuple(e.event_id for e in res.events),
            new_event_seq=queue.state.event_seq,
            result_data={"status": res.status},
        )

    def _handle_sheet_override(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
        ts_ms: int,
    ) -> CommandDispatchResult:
        self._flush_if_needed(queue, ts_ms)
        entity_id = env.entity_id or _as_str(env.payload.get("entity_id"))
        if not entity_id:
            return self._reject(
                env,
                "sheet_override requires non-empty 'entity_id'.",
                event_seq=queue.state.event_seq,
            )
        if not self.lobby.can_edit_entity_sheet(env.seat_id, entity_id):
            return self._reject(
                env,
                f"Seat '{env.seat_id}' is not authorized to edit sheet '{entity_id}'.",
                event_seq=queue.state.event_seq,
            )
        new_state, event = apply_sheet_override(
            self.ruleset,
            queue.state,
            entity_id=entity_id,
            property_overrides=_as_scalar_dict(env.payload.get("property_overrides")),
            pool_overrides=_as_int_dict(env.payload.get("pool_overrides")),
            add_conditions=_as_conditions_input(env.payload.get("add_conditions")),
            remove_conditions=_as_str_seq(env.payload.get("remove_conditions")),
            add_tags=_as_str_seq(env.payload.get("add_tags")),
            remove_tags=_as_str_seq(env.payload.get("remove_tags")),
            actor_seat_id=env.seat_id,
            reason=_as_str(env.payload.get("reason")),
        )
        queue.state = new_state
        queue.room_log.append(f"[sheet_override:{entity_id}] by {env.seat_id}")
        return CommandDispatchResult(
            accepted=True,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=queue.state.scene_id,
            emitted_event_ids=(event.event_id,),
            new_event_seq=queue.state.event_seq,
            result_data={"event_id": event.event_id},
        )

    def _handle_covert_action(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
        ts_ms: int,
    ) -> CommandDispatchResult:
        self._flush_if_needed(queue, ts_ms)
        actor_id = env.entity_id or _as_str(env.payload.get("actor_id"))
        target_id = _as_str(env.payload.get("target_id"))
        seat = self.lobby.seats[env.seat_id]
        gm_approved = _as_bool(env.payload.get("gm_approved"), False)
        allowed, reason = validate_covert_intent(
            self.ruleset,
            queue.state,
            seat,
            self.lobby.policy,
            actor_id,
            target_id,
            gm_approved=gm_approved,
        )
        if not allowed:
            return self._reject(
                env,
                reason or "Covert intent blocked by pvp_covert_policy.",
                event_seq=queue.state.event_seq,
            )

        awareness_level = _as_optional_str(env.payload.get("awareness_level"))
        if awareness_level is not None:
            res = set_awareness_level(
                self.ruleset,
                queue.state,
                actor_id,
                target_id,
                awareness_level,
                actor_seat_id=env.seat_id,
                gm_approved=gm_approved or seat.seat_role in {"host", "gm", "co_gm"},
            )
            queue.state = res.state
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in res.events),
                new_event_seq=queue.state.event_seq,
                result_data={"awareness_level": res.awareness_level},
            )

        action_id = _as_optional_str(env.payload.get("action_id"))
        if action_id is not None:
            action_res = execute_action(
                self.ruleset,
                queue.state,
                actor_id,
                action_id,
                target_id=target_id,
                manual_roll_mode=self.lobby.policy.disable_player_facing_rolls,
            )
            queue.state = action_res.state
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in action_res.events),
                new_event_seq=queue.state.event_seq,
                result_data={"status": action_res.status},
            )

        return self._reject(
            env,
            "covert_action requires 'awareness_level' or 'action_id'.",
            event_seq=queue.state.event_seq,
        )

    def _handle_time_skip(
        self,
        queue: RoomSceneQueue,
        env: RoomCommandEnvelope,
        ts_ms: int,
    ) -> CommandDispatchResult:
        self._flush_if_needed(queue, ts_ms)
        seat = self.lobby.seats[env.seat_id]
        perms = resolve_seat_permissions(seat, self.lobby.policy)

        if env.kind == "time_skip_propose":
            entity_id = env.entity_id or _as_str(env.payload.get("proposer_entity_id"))
            label = _as_str(env.payload.get("label"), "Time Skip")
            duration = _as_int(env.payload.get("duration_seconds"), 60)
            raw_voters = _as_str_seq(env.payload.get("required_voter_seat_ids")) or ()
            raw_mode = _as_str(env.payload.get("consensus_mode"), "unanimous")
            mode = cast(
                TimeSkipConsensusMode,
                raw_mode if raw_mode in _TIME_SKIP_MODES else "unanimous",
            )
            auto_solo = _as_bool(env.payload.get("auto_commit_if_solo"), False)
            res = propose_time_skip(
                self.ruleset,
                queue.state,
                entity_id,
                label,
                duration,
                proposer_seat_id=env.seat_id,
                required_voter_seat_ids=raw_voters,
                consensus_mode=mode,
                auto_commit_if_solo=auto_solo,
            )
            queue.state = res.state
            self._sync_world_clock_and_proposal(queue.state)
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in res.events),
                new_event_seq=queue.state.event_seq,
                result_data={
                    "proposal_status": res.proposal.status if res.proposal else None,
                    "elapsed_world_seconds": self.world_elapsed_seconds,
                },
            )

        if env.kind == "time_skip_vote":
            raw_choice = _as_str(env.payload.get("choice"))
            if raw_choice not in _TIME_SKIP_CHOICES:
                return self._reject(
                    env,
                    f"Invalid time-skip vote choice '{raw_choice}'.",
                    event_seq=queue.state.event_seq,
                )
            choice = cast(TimeSkipVoteChoice, raw_choice)
            auto_commit = _as_bool(env.payload.get("auto_commit_on_consensus"), True)
            res = vote_on_time_skip(
                self.ruleset,
                queue.state,
                env.seat_id,
                choice,
                auto_commit_on_consensus=auto_commit,
            )
            queue.state = res.state
            self._sync_world_clock_and_proposal(queue.state)
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in res.events),
                new_event_seq=queue.state.event_seq,
                result_data={
                    "proposal_status": res.proposal.status if res.proposal else None,
                    "elapsed_world_seconds": self.world_elapsed_seconds,
                },
            )

        if env.kind == "time_skip_schedule":
            entity_id = env.entity_id or _as_str(env.payload.get("entity_id"))
            label = _as_str(env.payload.get("activity_label"), "Rest")
            raw_cat = _as_str(env.payload.get("category"), "custom")
            cat = cast(
                TimedActivityCategory,
                raw_cat if raw_cat in _TIME_SKIP_CATEGORIES else "custom",
            )
            res = schedule_concurrent_activity(
                self.ruleset,
                queue.state,
                entity_id,
                label,
                category=cat,
                action_id=_as_optional_str(env.payload.get("action_id")),
                notes=_as_str(env.payload.get("notes")),
                actor_seat_id=env.seat_id,
            )
            queue.state = res.state
            self._sync_world_clock_and_proposal(queue.state)
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in res.events),
                new_event_seq=queue.state.event_seq,
                result_data={
                    "concurrent_activities": (
                        len(res.proposal.concurrent_activities) if res.proposal else 0
                    )
                },
            )

        if not perms.can_trigger_time_skip:
            return self._reject(
                env,
                f"Seat '{env.seat_id}' lacks GM permission to trigger/interrupt time skips.",
                event_seq=queue.state.event_seq,
            )

        if env.kind == "time_skip_gm_trigger":
            duration = _as_int(env.payload.get("duration_seconds"), 60)
            label = _as_str(env.payload.get("label"), "GM Time Skip")
            prompt_players = _as_bool(env.payload.get("prompt_players"), False)
            voters = _as_str_seq(env.payload.get("required_voter_seat_ids")) or ()
            res = gm_trigger_time_skip(
                self.ruleset,
                queue.state,
                duration,
                label=label,
                gm_seat_id=env.seat_id,
                seat_role=seat.seat_role,
                prompt_players=prompt_players,
                required_voter_seat_ids=voters,
            )
            queue.state = res.state
            self._sync_world_clock_and_proposal(queue.state)
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                emitted_event_ids=tuple(e.event_id for e in res.events),
                new_event_seq=queue.state.event_seq,
                result_data={"elapsed_world_seconds": self.world_elapsed_seconds},
            )

        elapsed_before = _as_int(env.payload.get("elapsed_before_interrupt"), 0)
        reason = _as_str(env.payload.get("reason"), "Interrupted")
        res = interrupt_time_skip(
            self.ruleset,
            queue.state,
            elapsed_before,
            reason=reason,
            actor_seat_id=env.seat_id,
        )
        queue.state = res.state
        self._sync_world_clock_and_proposal(queue.state)
        return CommandDispatchResult(
            accepted=True,
            command_id=env.command_id,
            room_id=env.room_id,
            scene_id=queue.state.scene_id,
            emitted_event_ids=tuple(e.event_id for e in res.events),
            new_event_seq=queue.state.event_seq,
            result_data={"elapsed_world_seconds": self.world_elapsed_seconds},
        )

    def submit_command(
        self,
        env: RoomCommandEnvelope,
        *,
        now_ms: int | None = None,
    ) -> CommandDispatchResult:
        """Route a command deterministically through the target room's isolated serial queue."""
        queue = self._require_room(env.room_id)
        seat = self.lobby.seats.get(env.seat_id)
        if seat is None:
            return self._reject(
                env,
                f"Unknown seat '{env.seat_id}'.",
                event_seq=queue.state.event_seq,
            )
        perms = resolve_seat_permissions(seat, self.lobby.policy)

        if env.kind == "chat":
            if not perms.can_send_chat:
                return self._reject(
                    env,
                    "Spectators and disconnected/banned seats cannot send chat messages.",
                    event_seq=queue.state.event_seq,
                )
            text = _as_str(env.payload.get("text"))
            queue.room_log.append(f"[{seat.display_name}] {text}")
            return CommandDispatchResult(
                accepted=True,
                command_id=env.command_id,
                room_id=env.room_id,
                scene_id=queue.state.scene_id,
                new_event_seq=queue.state.event_seq,
                result_data={"chat_posted": True},
            )

        if not perms.can_send_intents:
            return self._reject(
                env,
                f"Seat '{env.seat_id}' is read-only and cannot submit gameplay intents.",
                event_seq=queue.state.event_seq,
            )

        if (
            env.source == "ai_proposal"
            and env.expected_event_seq is not None
            and env.expected_event_seq != queue.state.event_seq
        ):
            return self._reject(
                env,
                "stale_event_seq",
                event_seq=queue.state.event_seq,
                stale=True,
            )

        if queue.state.pending_reaction is not None and env.kind != "reaction_response":
            return self._reject(
                env,
                "pending_reaction_window",
                event_seq=queue.state.event_seq,
            )

        ts_ms = env.timestamp_ms if now_ms is None else now_ms

        try:
            if env.kind == "freeform":
                return self._handle_freeform(queue, env, ts_ms)
            if env.kind == "action":
                return self._handle_action(queue, env, ts_ms)
            if env.kind == "reaction_response":
                return self._handle_reaction_response(queue, env)
            if env.kind == "sheet_override":
                return self._handle_sheet_override(queue, env, ts_ms)
            if env.kind == "covert_action":
                return self._handle_covert_action(queue, env, ts_ms)
            return self._handle_time_skip(queue, env, ts_ms)
        except (PermissionError, ValueError, KeyError) as exc:
            return self._reject(env, str(exc), event_seq=queue.state.event_seq)

    def sync_pvp_covert_policy(
        self,
        actor_seat_id: str,
        policy_value: PvpCovertPolicy,
        *,
        reason: str = "",
    ) -> None:
        """Synchronize pvp_covert_policy across table policy and every active room SceneState."""
        seat = self.lobby.seats.get(actor_seat_id)
        if seat is None or seat.seat_role not in {"host", "gm", "co_gm"}:
            raise PermissionError(
                f"Seat '{actor_seat_id}' lacks host/GM authority to change pvp_covert_policy."
            )
        self.lobby.policy = self.lobby.policy.model_copy(update={"pvp_covert_policy": policy_value})
        for room_id, queue in self.rooms.items():
            res = set_pvp_covert_policy(
                self.ruleset,
                queue.state,
                policy_value,
                actor_seat_id=actor_seat_id,
                reason=reason,
            )
            self.rooms[room_id].state = res.state

    def handle_seat_disconnect(
        self,
        seat_id: str,
        *,
        fallback_override: DisconnectFallbackMode | None = None,
        handoff_seat_id: str | None = None,
    ) -> DisconnectHandoffState:
        """Mark seat disconnected and activate deterministic leader/companion/GM handoff."""
        if seat_id not in self.lobby.seats:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        seat = self.lobby.seats[seat_id]
        fallback = fallback_override or seat.disconnect_fallback

        room_id = seat.room_id
        if room_id is None:
            locs = self.get_entity_locations()
            for eid in seat.controlled_entity_ids:
                if eid in locs:
                    room_id = locs[eid].room_id
                    break

        disconnected_seq = 0
        if room_id and room_id in self.rooms:
            queue = self.rooms[room_id]
            disconnected_seq = queue.state.event_seq
            queue.disconnect_log_cursors[seat_id] = len(queue.room_log)

        self.lobby.seats[seat_id] = seat.model_copy(
            update={
                "connected": False,
                "last_seen_event_seq": disconnected_seq,
            }
        )
        handoff = DisconnectHandoffState(
            seat_id=seat_id,
            entity_ids=seat.controlled_entity_ids,
            fallback_mode=fallback,
            active=True,
            disconnected_at_event_seq=disconnected_seq,
            missed_event_count=0,
            controlled_by_seat_id=handoff_seat_id,
        )
        self.handoffs[seat_id] = handoff
        return handoff

    def handle_seat_reconnect(
        self,
        seat_id: str,
        *,
        last_seen_event_seq: int | None = None,
    ) -> tuple[DisconnectHandoffState | None, tuple[str, ...]]:
        """Restore seat connection, deactivate handoff, and collect missed room logs."""
        if seat_id not in self.lobby.seats:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        seat = self.lobby.seats[seat_id]

        room_id = seat.room_id
        if room_id is None:
            locs = self.get_entity_locations()
            for eid in seat.controlled_entity_ids:
                if eid in locs:
                    room_id = locs[eid].room_id
                    break

        missed_logs: tuple[str, ...] = ()
        current_seq = seat.last_seen_event_seq
        if room_id and room_id in self.rooms:
            queue = self.rooms[room_id]
            current_seq = queue.state.event_seq
            cursor = queue.disconnect_log_cursors.pop(seat_id, len(queue.room_log))
            missed_logs = tuple(queue.room_log[cursor:])

        prev_handoff = self.handoffs.pop(seat_id, None)
        if prev_handoff is not None:
            baseline_seq = (
                last_seen_event_seq
                if last_seen_event_seq is not None
                else prev_handoff.disconnected_at_event_seq
            )
            prev_handoff = prev_handoff.model_copy(
                update={
                    "active": False,
                    "missed_event_count": max(0, current_seq - baseline_seq),
                }
            )

        self.lobby.seats[seat_id] = seat.model_copy(
            update={"connected": True, "last_seen_event_seq": current_seq}
        )
        return prev_handoff, missed_logs

    def resolve_comm_delivery_mode(
        self,
        same_timeline: bool,
        medium_topology: str,
    ) -> Literal["live_synchronous", "queue_until_settlement"]:
        """Delegate cross-branch vs same-timeline synchronous comms routing (ADR-0135)."""
        return resolve_cross_branch_comm_delivery_mode(same_timeline, medium_topology)
