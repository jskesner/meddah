"""Server-side per-observer FoW, disguise, and spoiler-shield state filter (ADR-0058/0105/0134)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.multiplayer.contracts import (
    DelayedSpectatorFrame,
    FilteredEntityView,
    FilteredSeatStateView,
    RoomLocationTag,
    SeatRecord,
    TablePolicyConfig,
)
from app.multiplayer.seat_rbac_and_lobby import resolve_seat_permissions
from app.ruleset_vm import (
    MeddahModuleManifest,
    ModuleProvides,
    RulesetSchema,
    ScalarValue,
    SceneState,
)
from app.ruleset_vm.covert_ops import (
    check_pvp_covert_allowed,
    get_awareness_level,
    is_target_visible_to_observer,
    resolve_perceived_identity,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="multiplayer_fow_filter",
    spec_section="1.6",
    label="Per-Observer FoW, Disguise & Spoiler-Shield State Filter",
    requires_primitives=(),
    provides=ModuleProvides(
        ui_panels=("fog_of_war_observer_filter", "spectator_delay_monitor"),
        schema_blocks=("FilteredSeatStateView", "FilteredEntityView", "RoomLocationTag"),
    ),
    scope="campaign",
    ai_dependency="none",
)


def _stealth_active(ruleset: RulesetSchema) -> bool:
    return ruleset.covert_ops is not None and ruleset.covert_ops.stealth is not None


def _resolve_active_location(
    state: SceneState,
    seat: SeatRecord,
    observers: Sequence[str],
    entity_locations: Mapping[str, RoomLocationTag],
) -> RoomLocationTag:
    for obs_id in observers:
        loc = entity_locations.get(obs_id)
        if loc is not None:
            return loc
    if seat.room_id:
        for loc in entity_locations.values():
            if loc.room_id == seat.room_id:
                return loc
        return RoomLocationTag(room_id=seat.room_id, party_id=seat.party_id)
    return RoomLocationTag(room_id=state.scene_id, party_id=seat.party_id)


def _select_best_observer_identity(
    ruleset: RulesetSchema,
    state: SceneState,
    target_id: str,
    observers: Sequence[str],
) -> tuple[str | None, bool]:
    """Return (best_observer_id, any_seen_through) for identity and awareness queries."""
    if not observers:
        return None, False
    best_obs = observers[0]
    for obs_id in observers:
        identity = resolve_perceived_identity(ruleset, state, target_id, observer_id=obs_id)
        if identity.seen_through:
            return obs_id, True
    return best_obs, False


def filter_scene_state_for_seat(
    ruleset: RulesetSchema,
    state: SceneState,
    seat: SeatRecord,
    policy: TablePolicyConfig,
    *,
    entity_locations: Mapping[str, RoomLocationTag],
    room_log_messages: Mapping[str, Sequence[str]] | None = None,
    gm_secrets: Sequence[str] = (),
    party_entity_ids: Mapping[str, Sequence[str]] | None = None,
) -> FilteredSeatStateView:
    """Filter SceneState server-side so secrets, unseen foes, and remote rooms never leak."""
    perms = resolve_seat_permissions(seat, policy)
    has_spoilers = perms.can_view_gm_spoilers
    stealth_on = _stealth_active(ruleset)

    if has_spoilers:
        gm_entities: list[FilteredEntityView] = []
        for eid, entity in sorted(state.entities.items()):
            identity = resolve_perceived_identity(ruleset, state, eid, observer_id=None)
            gm_entities.append(
                FilteredEntityView(
                    entity_id=eid,
                    perceived_name=entity.name,
                    perceived_alias_id=identity.perceived_alias_id,
                    is_disguised=identity.is_disguised,
                    seen_through=True,
                    awareness_level=None,
                    visible=True,
                    is_player_controlled=entity.is_player_controlled,
                    presented_tags=identity.presented_tags,
                    portrait_override_ref=identity.portrait_override_ref,
                    token_override_ref=identity.token_override_ref,
                    pools=dict(entity.pools),
                    base_properties=dict(entity.base_properties),
                    conditions=dict(entity.conditions),
                    stealth_score=entity.stealth_score,
                )
            )

        if room_log_messages is not None:
            combined_logs = [line for lines in room_log_messages.values() for line in lines]
        else:
            combined_logs = list(state.log_messages)

        prompts = (
            tuple(p.model_dump(mode="json") for p in state.pending_reaction.prompts)
            if state.pending_reaction is not None
            else ()
        )
        gm_loc = _resolve_active_location(state, seat, seat.controlled_entity_ids, entity_locations)
        return FilteredSeatStateView(
            seat_id=seat.seat_id,
            seat_role=seat.seat_role,
            is_server_admin=perms.can_manage_server,
            spoiler_shielded=False,
            scene_id=state.scene_id,
            room_id=gm_loc.room_id,
            floor_id=gm_loc.floor_id,
            z_stratum=gm_loc.z_stratum,
            event_seq=state.event_seq,
            elapsed_world_seconds=state.elapsed_world_seconds,
            disable_player_facing_rolls=policy.disable_player_facing_rolls,
            pvp_covert_policy=state.pvp_covert_policy,
            entities=tuple(gm_entities),
            visible_log_messages=tuple(combined_logs),
            pending_reaction_prompts=prompts,
            pending_time_skip=state.pending_time_skip,
            active_timed_activities=tuple(state.active_timed_activities.values()),
            gm_secrets=tuple(gm_secrets),
        )

    is_spectator = seat.seat_role == "spectator"
    if is_spectator:
        observers: tuple[str, ...] = (
            tuple(party_entity_ids.get(seat.spectator_party_id, ()))
            if seat.spectator_audience == "party" and seat.spectator_party_id and party_entity_ids
            else ()
        )
    else:
        observers = tuple(seat.controlled_entity_ids)

    active_loc = _resolve_active_location(state, seat, observers, entity_locations)

    filtered_entities: list[FilteredEntityView] = []
    hidden_conds = (
        set(ruleset.covert_ops.stealth.hidden_condition_ids)
        if ruleset.covert_ops is not None and ruleset.covert_ops.stealth is not None
        else set()
    )

    for eid, entity in sorted(state.entities.items()):
        is_self = not is_spectator and eid in seat.controlled_entity_ids
        loc = entity_locations.get(eid)
        same_space = loc is None or (
            loc.room_id == active_loc.room_id
            and loc.floor_id == active_loc.floor_id
            and loc.z_stratum == active_loc.z_stratum
        )
        if not same_space and not is_self:
            continue

        if not is_self and stealth_on:
            if observers:
                visible = any(
                    is_target_visible_to_observer(ruleset, state, obs, eid) for obs in observers
                )
            else:
                visible = not any(cond in entity.conditions for cond in hidden_conds)
            if not visible:
                continue

        best_obs, _ = _select_best_observer_identity(ruleset, state, eid, observers)
        if is_self:
            identity = resolve_perceived_identity(ruleset, state, eid, observer_id=eid)
            display_name = entity.name
            awareness_level = None
            pools_view: dict[str, int] | None = dict(entity.pools)
            props_view: dict[str, ScalarValue] | None = dict(entity.base_properties)
            stealth_view = entity.stealth_score
        else:
            identity = resolve_perceived_identity(ruleset, state, eid, observer_id=best_obs)
            display_name = identity.perceived_name
            awareness_level = (
                get_awareness_level(ruleset, state, best_obs, eid)
                if stealth_on and best_obs is not None
                else None
            )
            allow_spec_sheets = is_spectator and policy.spectator_can_view_sheets
            pools_view = dict(entity.pools) if allow_spec_sheets else None
            props_view = dict(entity.base_properties) if allow_spec_sheets else None
            stealth_view = None

        filtered_entities.append(
            FilteredEntityView(
                entity_id=eid,
                perceived_name=display_name,
                perceived_alias_id=identity.perceived_alias_id,
                is_disguised=identity.is_disguised,
                seen_through=identity.seen_through,
                awareness_level=awareness_level,
                visible=True,
                is_player_controlled=entity.is_player_controlled,
                presented_tags=identity.presented_tags,
                portrait_override_ref=identity.portrait_override_ref,
                token_override_ref=identity.token_override_ref,
                pools=pools_view,
                base_properties=props_view,
                conditions=dict(entity.conditions),
                stealth_score=stealth_view,
            )
        )

    if room_log_messages is not None:
        visible_logs = tuple(room_log_messages.get(active_loc.room_id, ()))
    else:
        visible_logs = tuple(state.log_messages)

    if is_spectator or state.pending_reaction is None:
        reaction_prompts: tuple[dict[str, object], ...] = ()
    else:
        reaction_prompts = tuple(
            p.model_dump(mode="json")
            for p in state.pending_reaction.prompts
            if p.target_id in seat.controlled_entity_ids
        )

    return FilteredSeatStateView(
        seat_id=seat.seat_id,
        seat_role=seat.seat_role,
        is_server_admin=perms.can_manage_server,
        spoiler_shielded=True,
        scene_id=state.scene_id,
        room_id=active_loc.room_id,
        floor_id=active_loc.floor_id,
        z_stratum=active_loc.z_stratum,
        event_seq=state.event_seq,
        elapsed_world_seconds=state.elapsed_world_seconds,
        disable_player_facing_rolls=policy.disable_player_facing_rolls,
        pvp_covert_policy=state.pvp_covert_policy,
        entities=tuple(filtered_entities),
        visible_log_messages=visible_logs,
        pending_reaction_prompts=reaction_prompts,
        pending_time_skip=state.pending_time_skip,
        active_timed_activities=tuple(state.active_timed_activities.values()),
        gm_secrets=(),
    )


def validate_covert_intent(
    ruleset: RulesetSchema,
    state: SceneState,
    seat: SeatRecord,
    policy: TablePolicyConfig,
    actor_id: str,
    target_id: str,
    *,
    gm_approved: bool = False,
) -> tuple[bool, str | None]:
    """Validate seat authority and table pvp_covert_policy for a covert intent (ADR-0134)."""
    del ruleset
    perms = resolve_seat_permissions(seat, policy)
    if not perms.can_send_intents:
        return False, f"Seat '{seat.seat_id}' is not permitted to submit gameplay intents."
    is_gm_seat = seat.seat_role in {"host", "gm", "co_gm"}
    if not is_gm_seat and actor_id not in seat.controlled_entity_ids:
        return False, f"Seat '{seat.seat_id}' does not control actor '{actor_id}'."
    return check_pvp_covert_allowed(
        state,
        actor_id,
        target_id,
        gm_approved=gm_approved or is_gm_seat,
    )


class SpectatorDelayBuffer:
    """Deterministic time-delay buffer preventing spectator stream spoilers (0..120s, ADR-0105)."""

    def __init__(self, delay_seconds: int = 0) -> None:
        if delay_seconds < 0 or delay_seconds > 120:
            raise ValueError("Spectator delay_seconds must be within [0, 120].")
        self.delay_seconds = delay_seconds
        self._frames: list[DelayedSpectatorFrame] = []

    def enqueue(self, now_ms: int, view: FilteredSeatStateView) -> DelayedSpectatorFrame:
        """Schedule a filtered spectator frame for release after delay_seconds."""
        frame = DelayedSpectatorFrame(
            deliver_at_ms=max(0, now_ms) + self.delay_seconds * 1000,
            event_seq=view.event_seq,
            view=view,
        )
        self._frames.append(frame)
        return frame

    def flush_due(self, now_ms: int) -> list[FilteredSeatStateView]:
        """Release and return all frames whose deliver_at_ms <= now_ms in arrival order."""
        due: list[FilteredSeatStateView] = []
        remaining: list[DelayedSpectatorFrame] = []
        for frame in self._frames:
            if frame.deliver_at_ms <= now_ms:
                due.append(frame.view)
            else:
                remaining.append(frame)
        self._frames = remaining
        return due

    def pending_count(self) -> int:
        """Return number of buffered frames awaiting delay expiry."""
        return len(self._frames)
