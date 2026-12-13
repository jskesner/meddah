"""Host-authoritative WebSocket JSON-RPC multiplayer gateway (ADR-0058 / ADR-0082 / ADR-0085)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from pydantic import ValidationError

from app.multiplayer.contracts import (
    CommandSource,
    DisconnectFallbackMode,
    DisconnectHandoffState,
    FilteredSeatStateView,
    HandshakeRequest,
    HandshakeResponse,
    JsonRpcRequest,
    JsonRpcResponse,
    RoomCommandEnvelope,
    RoomCommandKind,
    SpectatorAudienceMode,
    TablePolicyConfig,
)
from app.multiplayer.fow_state_filter import (
    SpectatorDelayBuffer,
    filter_scene_state_for_seat,
)
from app.multiplayer.seat_rbac_and_lobby import (
    LobbyManager,
    build_connection_descriptor,
    resolve_seat_permissions,
)
from app.multiplayer.split_party_engine import SplitPartyEngine
from app.multiplayer.wire_protocol import (
    compute_canonical_hash,
    decode_jsonrpc_request,
    find_forbidden_guest_fields,
    make_jsonrpc_error,
    make_jsonrpc_result,
)
from app.ruleset_vm import (
    MeddahModuleManifest,
    ModuleProvides,
    RulesetSchema,
    SeatRole,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="multiplayer_gateway",
    spec_section="1.6",
    label="Host-Authoritative WebSocket JSON-RPC Multiplayer Gateway",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("connect", "join", "reconnect"),
        ui_panels=("multiplayer_status_pill",),
        schema_blocks=("HandshakeRequest", "HandshakeResponse", "JsonRpcRequest"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_RPC_METHOD_TO_COMMAND: dict[str, RoomCommandKind] = {
    "intent.action": "action",
    "intent.freeform": "freeform",
    "intent.sheet_override": "sheet_override",
    "intent.reaction_response": "reaction_response",
    "intent.covert_action": "covert_action",
    "timeskip.propose": "time_skip_propose",
    "timeskip.vote": "time_skip_vote",
    "timeskip.schedule": "time_skip_schedule",
    "timeskip.gm_trigger": "time_skip_gm_trigger",
    "timeskip.interrupt": "time_skip_interrupt",
    "chat.send": "chat",
}

_SEAT_ROLES: frozenset[str] = frozenset(
    {"host", "gm", "co_gm", "host_player", "player", "spectator"}
)
_DISCONNECT_FALLBACKS: frozenset[str] = frozenset(
    {"follow_party_leader", "ai_companion_autopilot", "host_gm_manual_control"}
)


def _str_param(params: Mapping[str, object], key: str, default: str = "") -> str:
    val = params.get(key)
    return val if isinstance(val, str) else default


def _opt_str_param(params: Mapping[str, object], key: str) -> str | None:
    val = params.get(key)
    return val if isinstance(val, str) and val else None


def _opt_int_param(params: Mapping[str, object], key: str) -> int | None:
    val = params.get(key)
    return val if isinstance(val, int) and not isinstance(val, bool) else None


def _bool_param(params: Mapping[str, object], key: str, default: bool = False) -> bool:
    val = params.get(key)
    return val if isinstance(val, bool) else default


def _str_tuple_param(params: Mapping[str, object], key: str) -> tuple[str, ...]:
    val = params.get(key)
    if isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
        return tuple(str(item) for item in val)
    return ()


class MultiplayerGateway:
    """In-process and WebSocket-ready authoritative multiplayer session gateway."""

    def __init__(
        self,
        ruleset: RulesetSchema,
        *,
        world_hash: str = "world_default",
        lobby: LobbyManager | None = None,
    ) -> None:
        self.ruleset = ruleset
        self.ruleset_hash = compute_canonical_hash(ruleset)
        self.world_hash = world_hash
        self.lobby = lobby or LobbyManager()
        self.engine = SplitPartyEngine(ruleset, self.lobby)
        self.spectator_buffers: dict[str, SpectatorDelayBuffer] = {}
        self._cmd_counter = 0

    def _highest_event_seq(self) -> int:
        if not self.engine.rooms:
            return 0
        return max(q.state.event_seq for q in self.engine.rooms.values())

    def connect_client(
        self,
        req: HandshakeRequest,
        *,
        now_epoch_seconds: int = 0,
    ) -> HandshakeResponse:
        """Process initial client handshake and initialize any spectator delay buffer."""
        resp = self.lobby.request_join(
            req,
            ruleset_hash=self.ruleset_hash,
            world_hash=self.world_hash,
            current_event_seq=self._highest_event_seq(),
            now_epoch_seconds=now_epoch_seconds,
        )
        if (
            resp.accepted
            and resp.status == "connected"
            and resp.seat_id is not None
            and resp.seat_role == "spectator"
            and resp.seat_id not in self.spectator_buffers
        ):
            self.spectator_buffers[resp.seat_id] = SpectatorDelayBuffer(
                delay_seconds=self.lobby.connection.spectator_delay_seconds
            )
        return resp

    def _resolve_target_room_id(self, seat_id: str, room_id: str | None = None) -> str:
        if room_id is not None:
            if room_id not in self.engine.rooms:
                raise KeyError(f"Unknown room '{room_id}'.")
            return room_id
        seat = self.lobby.seats[seat_id]
        if seat.room_id and seat.room_id in self.engine.rooms:
            return seat.room_id
        locs = self.engine.get_entity_locations()
        for eid in seat.controlled_entity_ids:
            if eid in locs:
                return locs[eid].room_id
        if self.engine.rooms:
            return next(iter(self.engine.rooms))
        raise KeyError("No rooms registered in SplitPartyEngine.")

    def _party_entity_map(self) -> dict[str, tuple[str, ...]]:
        grouped: dict[str, list[str]] = {}
        for seat in self.lobby.seats.values():
            if seat.party_id:
                grouped.setdefault(seat.party_id, []).extend(seat.controlled_entity_ids)
        return {pid: tuple(eids) for pid, eids in grouped.items()}

    def get_seat_view(
        self,
        seat_id: str,
        *,
        now_ms: int = 0,
        room_id: str | None = None,
    ) -> FilteredSeatStateView | None:
        """Return server-filtered state for seat_id, applying spectator delay if configured."""
        if seat_id not in self.lobby.seats:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        seat = self.lobby.seats[seat_id]
        target_room_id = self._resolve_target_room_id(seat_id, room_id=room_id)
        queue = self.engine.rooms[target_room_id]

        view = filter_scene_state_for_seat(
            self.ruleset,
            queue.state,
            seat,
            self.lobby.policy,
            entity_locations=self.engine.get_entity_locations(),
            room_log_messages=self.engine.get_room_logs(),
            gm_secrets=queue.gm_secrets,
            party_entity_ids=self._party_entity_map(),
        )

        delay_s = self.lobby.connection.spectator_delay_seconds
        if seat.seat_role == "spectator" and delay_s > 0:
            buf = self.spectator_buffers.setdefault(
                seat_id,
                SpectatorDelayBuffer(delay_seconds=delay_s),
            )
            buf.enqueue(now_ms, view)
            due = buf.flush_due(now_ms)
            return due[-1] if due else None
        return view

    def flush_spectator_frames(
        self,
        seat_id: str,
        now_ms: int,
    ) -> list[FilteredSeatStateView]:
        """Release buffered spectator views whose spoiler delay window has elapsed."""
        buf = self.spectator_buffers.get(seat_id)
        if buf is None:
            return []
        return buf.flush_due(now_ms)

    def disconnect_client(
        self,
        seat_id: str,
        *,
        fallback_override: DisconnectFallbackMode | None = None,
        handoff_seat_id: str | None = None,
    ) -> DisconnectHandoffState:
        """Disconnect client and trigger deterministic handoff policy."""
        return self.engine.handle_seat_disconnect(
            seat_id,
            fallback_override=fallback_override,
            handoff_seat_id=handoff_seat_id,
        )

    def reconnect_client(
        self,
        seat_id: str,
        *,
        last_seen_event_seq: int | None = None,
        now_ms: int = 0,
    ) -> dict[str, object]:
        """Reconnect client, recover handoff state, and return missed logs + current view."""
        prev_handoff, missed_logs = self.engine.handle_seat_reconnect(
            seat_id,
            last_seen_event_seq=last_seen_event_seq,
        )
        view = self.get_seat_view(seat_id, now_ms=now_ms)
        return {
            "seat_id": seat_id,
            "previous_handoff": prev_handoff.model_dump(mode="json") if prev_handoff else None,
            "missed_logs": list(missed_logs),
            "view": view.model_dump(mode="json") if view else None,
        }

    def _require_connected_seat(self, seat_id: str | None) -> str:
        if not seat_id or seat_id not in self.lobby.seats:
            raise PermissionError("Unauthenticated or unknown multiplayer seat.")
        return seat_id

    def _dispatch_lobby_rpc(
        self,
        req: JsonRpcRequest,
        actor_seat_id: str,
    ) -> dict[str, object]:
        params = req.params
        if req.method == "lobby.issue_invite":
            raw_role = _str_param(params, "seat_role", "player")
            role = cast(SeatRole, raw_role if raw_role in _SEAT_ROLES else "player")
            raw_audience = _str_param(params, "spectator_audience", "public")
            audience: SpectatorAudienceMode = "party" if raw_audience == "party" else "public"
            spec = self.lobby.issue_invite(
                actor_seat_id,
                seat_role=role,
                single_use=_bool_param(params, "single_use", False),
                max_uses=_opt_int_param(params, "max_uses"),
                expires_at_epoch_seconds=_opt_int_param(params, "expires_at_epoch_seconds"),
                target_seat_id=_opt_str_param(params, "target_seat_id"),
                spectator_audience=audience,
                spectator_party_id=_opt_str_param(params, "spectator_party_id"),
            )
            return spec.model_dump(mode="json")

        if req.method == "lobby.revoke_invite":
            spec = self.lobby.revoke_invite(actor_seat_id, _str_param(params, "invite_code"))
            return spec.model_dump(mode="json")

        if req.method == "lobby.approve_guest":
            seat = self.lobby.approve_waiting_request(
                actor_seat_id,
                _str_param(params, "request_id"),
                controlled_entity_ids=_str_tuple_param(params, "controlled_entity_ids"),
                party_id=_opt_str_param(params, "party_id"),
                room_id=_opt_str_param(params, "room_id"),
                remember_device=_bool_param(params, "remember_device", False),
            )
            if seat.seat_role == "spectator" and seat.seat_id not in self.spectator_buffers:
                self.spectator_buffers[seat.seat_id] = SpectatorDelayBuffer(
                    delay_seconds=self.lobby.connection.spectator_delay_seconds
                )
            return seat.model_dump(mode="json")

        if req.method == "lobby.reject_guest":
            wait_req = self.lobby.reject_waiting_request(
                actor_seat_id,
                _str_param(params, "request_id"),
                reason=_str_param(params, "reason"),
            )
            return wait_req.model_dump(mode="json")

        if req.method == "lobby.kick_seat":
            seat = self.lobby.kick_seat(actor_seat_id, _str_param(params, "target_seat_id"))
            return seat.model_dump(mode="json")

        if req.method == "lobby.ban_seat":
            seat = self.lobby.ban_seat(actor_seat_id, _str_param(params, "target_seat_id"))
            return seat.model_dump(mode="json")

        if req.method == "lobby.update_policy":
            policy_raw = params.get("policy")
            if isinstance(policy_raw, Mapping):
                policy_map = dict(cast(Mapping[str, object], policy_raw))
                policy = TablePolicyConfig.model_validate(policy_map)
            else:
                policy = TablePolicyConfig.model_validate(dict(params))
            prev_pvp = self.lobby.policy.pvp_covert_policy
            updated = self.lobby.update_table_policy(actor_seat_id, policy)
            if updated.pvp_covert_policy != prev_pvp:
                self.engine.sync_pvp_covert_policy(actor_seat_id, updated.pvp_covert_policy)
            return updated.model_dump(mode="json")

        if req.method == "lobby.toggle_spoiler_peek":
            seat = self.lobby.toggle_host_player_spoiler_peek(
                actor_seat_id,
                _bool_param(params, "enabled", False),
            )
            return seat.model_dump(mode="json")

        if req.method == "lobby.set_module_toggle_permission":
            seat = self.lobby.set_seat_module_toggle_permission(
                actor_seat_id,
                _str_param(params, "target_seat_id"),
                _bool_param(params, "enabled", False),
            )
            return seat.model_dump(mode="json")

        if req.method == "lobby.set_sheet_override_permission":
            seat = self.lobby.set_seat_sheet_override_permission(
                actor_seat_id,
                _str_param(params, "target_seat_id"),
                _bool_param(params, "enabled", False),
            )
            return seat.model_dump(mode="json")

        raise KeyError(f"Unknown lobby RPC method '{req.method}'.")

    def handle_rpc_message(
        self,
        seat_id: str | None,
        raw: str | Mapping[str, object],
        *,
        now_ms: int = 0,
        now_epoch_seconds: int = 0,
    ) -> JsonRpcResponse:
        """Validate, authorize, and dispatch a single JSON-RPC 2.0 WebSocket frame."""
        try:
            req = decode_jsonrpc_request(raw)
        except ValueError as exc:
            code = -32700 if "Malformed JSON" in str(exc) else -32600
            return make_jsonrpc_error(None, code, str(exc))

        if req.method == "session.handshake":
            try:
                hs_req = HandshakeRequest.model_validate(req.params)
            except ValidationError as exc:
                return make_jsonrpc_error(req.id, -32602, f"Invalid handshake params: {exc}")
            hs_resp = self.connect_client(hs_req, now_epoch_seconds=now_epoch_seconds)
            if not hs_resp.accepted:
                return make_jsonrpc_error(
                    req.id,
                    -32001,
                    hs_resp.error_message or "Handshake rejected.",
                    data=hs_resp.model_dump(mode="json"),
                )
            return make_jsonrpc_result(req.id, hs_resp.model_dump(mode="json"))

        try:
            active_seat_id = self._require_connected_seat(seat_id)
        except PermissionError as exc:
            return make_jsonrpc_error(req.id, -32003, str(exc))

        seat = self.lobby.seats[active_seat_id]
        perms = resolve_seat_permissions(seat, self.lobby.policy)
        if not (perms.can_manage_server or seat.seat_role in {"host", "gm", "co_gm"}):
            forbidden = find_forbidden_guest_fields(req.params)
            if forbidden:
                return make_jsonrpc_error(
                    req.id,
                    -32602,
                    "Guest payloads cannot mutate authoritative state fields.",
                    data={"code": "FORBIDDEN_STATE_INJECTION", "fields": list(forbidden)},
                )

        if req.method == "session.get_state":
            try:
                view = self.get_seat_view(
                    active_seat_id,
                    now_ms=now_ms,
                    room_id=_opt_str_param(req.params, "room_id"),
                )
            except (KeyError, ValueError) as exc:
                return make_jsonrpc_error(req.id, -32602, str(exc))
            return make_jsonrpc_result(
                req.id,
                {"view": view.model_dump(mode="json") if view is not None else None},
            )

        if req.method == "session.connection_info":
            invite_code = _str_param(req.params, "invite_code", "RPG-0000-0000")
            try:
                desc = build_connection_descriptor(self.lobby.connection, invite_code)
            except ValueError as exc:
                return make_jsonrpc_error(req.id, -32602, str(exc))
            return make_jsonrpc_result(req.id, desc)

        if req.method == "session.disconnect":
            raw_fb = _opt_str_param(req.params, "fallback_override")
            fb_override: DisconnectFallbackMode | None = (
                cast(DisconnectFallbackMode, raw_fb) if raw_fb in _DISCONNECT_FALLBACKS else None
            )
            handoff = self.disconnect_client(
                active_seat_id,
                fallback_override=fb_override,
                handoff_seat_id=_opt_str_param(req.params, "handoff_seat_id"),
            )
            return make_jsonrpc_result(req.id, handoff.model_dump(mode="json"))

        if req.method == "session.reconnect":
            payload = self.reconnect_client(
                active_seat_id,
                last_seen_event_seq=_opt_int_param(req.params, "last_seen_event_seq"),
                now_ms=now_ms,
            )
            return make_jsonrpc_result(req.id, payload)

        if req.method in _RPC_METHOD_TO_COMMAND:
            cmd_kind = _RPC_METHOD_TO_COMMAND[req.method]
            try:
                target_room = self._resolve_target_room_id(
                    active_seat_id,
                    room_id=_opt_str_param(req.params, "room_id"),
                )
            except KeyError as exc:
                return make_jsonrpc_error(req.id, -32602, str(exc))

            queue = self.engine.rooms[target_room]
            self._cmd_counter += 1
            raw_source = _str_param(req.params, "source", "player")
            source = (
                raw_source if raw_source in {"player", "ai_proposal", "gm", "system"} else "player"
            )
            env = RoomCommandEnvelope(
                command_id=_str_param(req.params, "command_id") or f"cmd_{self._cmd_counter:06d}",
                room_id=target_room,
                scene_id=queue.state.scene_id,
                seat_id=active_seat_id,
                entity_id=_opt_str_param(req.params, "entity_id"),
                kind=cmd_kind,
                payload=dict(req.params),
                expected_event_seq=_opt_int_param(req.params, "expected_event_seq"),
                timestamp_ms=max(0, now_ms),
                source=cast(CommandSource, source),
            )
            res = self.engine.submit_command(env, now_ms=now_ms)
            if not res.accepted:
                err_code = -32003 if "cannot" in (res.rejected_reason or "").lower() else -32602
                return make_jsonrpc_error(
                    req.id,
                    err_code,
                    res.rejected_reason or "Command rejected.",
                    data=res.model_dump(mode="json"),
                )
            return make_jsonrpc_result(req.id, res.model_dump(mode="json"))

        if req.method.startswith("lobby."):
            try:
                result = self._dispatch_lobby_rpc(req, active_seat_id)
            except PermissionError as exc:
                return make_jsonrpc_error(req.id, -32003, str(exc))
            except (KeyError, ValueError, ValidationError) as exc:
                return make_jsonrpc_error(req.id, -32602, str(exc))
            return make_jsonrpc_result(req.id, result)

        return make_jsonrpc_error(req.id, -32601, f"Method '{req.method}' not found.")
