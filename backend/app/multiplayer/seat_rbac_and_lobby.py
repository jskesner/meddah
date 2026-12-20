"""Seat RBAC, Host Waiting Room, Invite Tokens & Connection Tiers (ADR-0095/0097/0105/0122)."""

from __future__ import annotations

from collections.abc import Sequence

from app.multiplayer.contracts import (
    PROTOCOL_VERSION,
    ConnectionTierConfig,
    HandshakeRequest,
    HandshakeResponse,
    InviteTokenSpec,
    SeatPermissions,
    SeatRecord,
    SpectatorAudienceMode,
    TablePolicyConfig,
    WaitingRoomRequest,
)
from app.multiplayer.wire_protocol import check_protocol_compatibility
from app.ruleset_vm import (
    DeterministicRngStream,
    MeddahModuleManifest,
    ModuleProvides,
    SeatRole,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="multiplayer_rbac_lobby",
    spec_section="1.6",
    label="Multiplayer Seat RBAC, Waiting Room & Connection Tiers",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("invite", "kick", "ban", "approve_guest", "reject_guest"),
        ui_panels=("waiting_room_drawer", "seat_permissions_panel", "connection_tiers_modal"),
        schema_blocks=("SeatRecord", "InviteTokenSpec", "ConnectionTierConfig"),
    ),
    scope="campaign",
    ai_dependency="none",
)

INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_invite_code(rng: DeterministicRngStream) -> str:
    """Generate a deterministic short invite code in 'RPG-XXXX-YYYY' format."""
    chars = [INVITE_ALPHABET[rng.randint(0, len(INVITE_ALPHABET) - 1)] for _ in range(8)]
    return f"RPG-{''.join(chars[:4])}-{''.join(chars[4:])}"


def resolve_seat_permissions(seat: SeatRecord, policy: TablePolicyConfig) -> SeatPermissions:
    """Resolve effective table & admin permissions using orthogonal admin + seat role rules."""
    if seat.kicked or seat.banned:
        return SeatPermissions(
            can_manage_server=False,
            can_use_admin_drawer=False,
            can_approve_waiting_room=False,
            can_kick_or_ban=False,
            can_toggle_campaign_modules=False,
            can_direct_edit_sheet=False,
            can_trigger_time_skip=False,
            can_view_gm_spoilers=False,
            can_send_intents=False,
            can_send_chat=False,
        )

    is_admin = seat.is_server_admin or seat.seat_role == "host"
    is_gm_role = seat.seat_role in {"host", "gm", "co_gm"}

    if is_admin:
        can_toggle_modules = True
    elif seat.seat_role in {"gm", "co_gm"}:
        can_toggle_modules = seat.can_toggle_campaign_modules
    else:
        can_toggle_modules = False

    if is_gm_role:
        can_edit_sheet = True
    elif seat.seat_role in {"player", "host_player"}:
        can_edit_sheet = policy.allow_player_sheet_override or seat.can_direct_edit_sheet
    else:
        can_edit_sheet = False

    can_view_spoilers = is_gm_role or (
        seat.seat_role == "host_player" and seat.spoiler_peek_enabled
    )

    is_active_actor = seat.seat_role != "spectator"

    return SeatPermissions(
        can_manage_server=is_admin,
        can_use_admin_drawer=is_admin,
        can_approve_waiting_room=is_admin,
        can_kick_or_ban=is_admin,
        can_toggle_campaign_modules=can_toggle_modules,
        can_direct_edit_sheet=can_edit_sheet,
        can_trigger_time_skip=is_gm_role,
        can_view_gm_spoilers=can_view_spoilers,
        can_send_intents=is_active_actor,
        can_send_chat=is_active_actor,
    )


def build_connection_descriptor(
    config: ConnectionTierConfig,
    invite_code: str,
) -> dict[str, object]:
    """Build client join URLs and connection guidance for the active hosting tier (ADR-0095)."""
    scheme = "https" if config.tls_enabled else "http"
    if config.tier == "one_click_tunnel":
        if not config.public_url:
            raise ValueError(
                "one_click_tunnel tier requires ConnectionTierConfig.public_url to be set."
            )
        base = config.public_url.rstrip("/")
        return {
            "tier": config.tier,
            "tunnel_provider": config.tunnel_provider,
            "join_url": f"{base}/join?code={invite_code}",
            "invite_code": invite_code,
            "requires_port_forwarding": False,
            "guidance": (
                "Share the tunnel link or invite code; valid HTTPS is terminated at tunnel."
            ),
        }

    if config.tier == "vpn":
        join_url = f"{scheme}://{config.bind_host}:{config.port}/join?code={invite_code}"
        return {
            "tier": config.tier,
            "tunnel_provider": "none",
            "join_url": join_url,
            "invite_code": invite_code,
            "requires_port_forwarding": False,
            "guidance": (
                "Ensure host and guests are connected to the same Tailscale/ZeroTier overlay."
            ),
        }

    join_url = f"{scheme}://{config.bind_host}:{config.port}/join?code={invite_code}"
    return {
        "tier": config.tier,
        "tunnel_provider": "none",
        "join_url": join_url,
        "invite_code": invite_code,
        "requires_port_forwarding": False,
        "guidance": (
            "Accept the host's locally trusted or self-signed TLS certificate on first visit."
            if config.tls_enabled
            else "Local HTTP LAN binding active; recommended only on trusted LAN segments."
        ),
    }


class LobbyManager:
    """Authoritative seat registry, invite issuer, RBAC enforcer, and waiting room queue."""

    def __init__(
        self,
        *,
        rng: DeterministicRngStream | None = None,
        policy: TablePolicyConfig | None = None,
        connection: ConnectionTierConfig | None = None,
    ) -> None:
        self.rng = rng or DeterministicRngStream(seed="multiplayer_lobby", stream_name="invites")
        self.policy = policy or TablePolicyConfig()
        self.connection = connection or ConnectionTierConfig()
        self.seats: dict[str, SeatRecord] = {}
        self.invites: dict[str, InviteTokenSpec] = {}
        self.waiting_room: dict[str, WaitingRoomRequest] = {}
        self.banned_device_tokens: set[str] = set()
        self.remembered_devices: dict[str, str] = {}
        self._req_counter = 0
        self._seat_counter = 0
        self._token_counter = 0

    def register_seat(self, seat: SeatRecord) -> SeatRecord:
        """Register or update a seat directly (e.g., host startup or campaign load)."""
        self.seats[seat.seat_id] = seat
        if seat.remembered_device and seat.device_token:
            self.remembered_devices[seat.device_token] = seat.seat_id
        return seat

    def _require_seat(self, seat_id: str) -> SeatRecord:
        if seat_id not in self.seats:
            raise KeyError(f"Unknown seat '{seat_id}'.")
        return self.seats[seat_id]

    def _require_admin(self, actor_seat_id: str) -> SeatRecord:
        seat = self._require_seat(actor_seat_id)
        perms = resolve_seat_permissions(seat, self.policy)
        if not perms.can_manage_server:
            raise PermissionError(
                f"Seat '{actor_seat_id}' lacks server admin permission for lobby management."
            )
        return seat

    def active_spectator_count(self) -> int:
        """Count non-kicked, non-banned spectator seats registered at the table."""
        return sum(
            1
            for seat in self.seats.values()
            if seat.seat_role == "spectator" and not seat.kicked and not seat.banned
        )

    def issue_invite(
        self,
        actor_seat_id: str,
        *,
        seat_role: SeatRole = "player",
        single_use: bool = False,
        max_uses: int | None = None,
        expires_at_epoch_seconds: int | None = None,
        target_seat_id: str | None = None,
        spectator_audience: SpectatorAudienceMode = "public",
        spectator_party_id: str | None = None,
    ) -> InviteTokenSpec:
        """Issue a scoped per-session invite token and short code."""
        self._require_admin(actor_seat_id)
        self._token_counter += 1
        code = generate_invite_code(self.rng)
        while code in self.invites:
            code = generate_invite_code(self.rng)
        spec = InviteTokenSpec(
            token_id=f"tok_{self._token_counter:04d}",
            invite_code=code,
            seat_role=seat_role,
            single_use=single_use,
            max_uses=1 if single_use else max_uses,
            expires_at_epoch_seconds=expires_at_epoch_seconds,
            target_seat_id=target_seat_id,
            spectator_audience=spectator_audience,
            spectator_party_id=spectator_party_id,
        )
        self.invites[code] = spec
        return spec

    def revoke_invite(self, actor_seat_id: str, invite_code: str) -> InviteTokenSpec:
        """Revoke an active invite code immediately."""
        self._require_admin(actor_seat_id)
        if invite_code not in self.invites:
            raise KeyError(f"Unknown invite code '{invite_code}'.")
        updated = self.invites[invite_code].model_copy(update={"revoked": True})
        self.invites[invite_code] = updated
        return updated

    def _allocate_seat_id(self, prefix: str = "seat") -> str:
        self._seat_counter += 1
        candidate = f"{prefix}_{self._seat_counter:03d}"
        while candidate in self.seats:
            self._seat_counter += 1
            candidate = f"{prefix}_{self._seat_counter:03d}"
        return candidate

    def _find_reconnect_seat(self, req: HandshakeRequest) -> SeatRecord | None:
        if req.device_token and req.device_token in self.remembered_devices:
            remembered_id = self.remembered_devices[req.device_token]
            seat = self.seats.get(remembered_id)
            if seat is not None and not seat.kicked and not seat.banned:
                return seat

        if req.seat_id and req.seat_id in self.seats:
            seat = self.seats[req.seat_id]
            if seat.kicked or seat.banned:
                return None
            is_privileged = seat.is_server_admin or seat.seat_role in {
                "host",
                "gm",
                "co_gm",
                "host_player",
            }
            if is_privileged:
                if seat.device_token is not None and req.device_token == seat.device_token:
                    return seat
                return None
            if (seat.device_token is not None and req.device_token == seat.device_token) or (
                req.invite_code and req.invite_code in self.invites
            ):
                return seat
        return None

    def request_join(
        self,
        req: HandshakeRequest,
        *,
        ruleset_hash: str,
        world_hash: str,
        current_event_seq: int,
        now_epoch_seconds: int = 0,
    ) -> HandshakeResponse:
        """Validate handshake version, hashes, bans, device tokens, invites, and waiting room."""
        try:
            compatible, minor_drift, msg = check_protocol_compatibility(
                req.protocol_version, PROTOCOL_VERSION
            )
        except ValueError as exc:
            return HandshakeResponse(
                accepted=False,
                requires_upgrade=True,
                error_code="MALFORMED_PROTOCOL_VERSION",
                error_message=str(exc),
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                current_event_seq=current_event_seq,
            )

        if not compatible:
            return HandshakeResponse(
                accepted=False,
                requires_upgrade=True,
                error_code="PROTOCOL_MAJOR_MISMATCH",
                error_message=msg,
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                current_event_seq=current_event_seq,
            )

        needs_ruleset_sync = req.ruleset_hash != ruleset_hash
        needs_world_sync = req.world_hash != world_hash

        if req.device_token and req.device_token in self.banned_device_tokens:
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="DEVICE_BANNED",
                error_message="This device token has been banned from the table.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        reconnect_seat = self._find_reconnect_seat(req)
        if reconnect_seat is not None:
            updated_seat = reconnect_seat.model_copy(
                update={
                    "connected": True,
                    "device_token": req.device_token or reconnect_seat.device_token,
                }
            )
            self.seats[updated_seat.seat_id] = updated_seat
            perms = resolve_seat_permissions(updated_seat, self.policy)
            return HandshakeResponse(
                accepted=True,
                negotiated_minor_drift=minor_drift,
                status="connected",
                seat_id=updated_seat.seat_id,
                seat_role=updated_seat.seat_role,
                is_server_admin=perms.can_manage_server,
                permissions=perms,
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
                spectator_delay_seconds=(
                    self.connection.spectator_delay_seconds
                    if updated_seat.seat_role == "spectator"
                    else 0
                ),
            )

        if not req.invite_code or req.invite_code not in self.invites:
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="INVALID_INVITE",
                error_message="Missing or unknown invite code.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        invite = self.invites[req.invite_code]
        if invite.revoked:
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="INVITE_REVOKED",
                error_message="Invite code has been revoked by the host.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        if (
            invite.expires_at_epoch_seconds is not None
            and now_epoch_seconds > invite.expires_at_epoch_seconds
        ):
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="INVITE_EXPIRED",
                error_message="Invite code has expired.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        if (invite.single_use and invite.uses_consumed >= 1) or (
            invite.max_uses is not None and invite.uses_consumed >= invite.max_uses
        ):
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="INVITE_EXHAUSTED",
                error_message="Invite code usage limit reached.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        if (
            invite.seat_role == "spectator"
            and self.active_spectator_count() >= self.connection.spectator_cap
        ):
            return HandshakeResponse(
                accepted=False,
                negotiated_minor_drift=minor_drift,
                error_code="SPECTATOR_CAP_REACHED",
                error_message="Spectator capacity for this session has been reached.",
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
            )

        if self.connection.require_waiting_room and invite.seat_role != "host":
            self._req_counter += 1
            request_id = f"wait_{self._req_counter:04d}"
            wait_req = WaitingRoomRequest(
                request_id=request_id,
                display_name=req.display_name,
                device_token=req.device_token,
                invite_code=invite.invite_code,
                requested_role=invite.seat_role,
                status="pending",
            )
            self.waiting_room[request_id] = wait_req
            return HandshakeResponse(
                accepted=True,
                negotiated_minor_drift=minor_drift,
                status="waiting_room",
                waiting_request_id=request_id,
                seat_role=invite.seat_role,
                ruleset_hash=ruleset_hash,
                world_hash=world_hash,
                needs_ruleset_sync=needs_ruleset_sync,
                needs_world_sync=needs_world_sync,
                current_event_seq=current_event_seq,
                spectator_delay_seconds=(
                    self.connection.spectator_delay_seconds
                    if invite.seat_role == "spectator"
                    else 0
                ),
            )

        seat = self._admit_invite(
            invite,
            display_name=req.display_name,
            device_token=req.device_token,
            remember_device=False,
        )
        perms = resolve_seat_permissions(seat, self.policy)
        return HandshakeResponse(
            accepted=True,
            negotiated_minor_drift=minor_drift,
            status="connected",
            seat_id=seat.seat_id,
            seat_role=seat.seat_role,
            is_server_admin=perms.can_manage_server,
            permissions=perms,
            ruleset_hash=ruleset_hash,
            world_hash=world_hash,
            needs_ruleset_sync=needs_ruleset_sync,
            needs_world_sync=needs_world_sync,
            current_event_seq=current_event_seq,
            spectator_delay_seconds=(
                self.connection.spectator_delay_seconds if seat.seat_role == "spectator" else 0
            ),
        )

    def _admit_invite(
        self,
        invite: InviteTokenSpec,
        *,
        display_name: str,
        device_token: str | None,
        controlled_entity_ids: Sequence[str] = (),
        party_id: str | None = None,
        room_id: str | None = None,
        remember_device: bool = False,
    ) -> SeatRecord:
        self.invites[invite.invite_code] = invite.model_copy(
            update={"uses_consumed": invite.uses_consumed + 1}
        )
        seat_id = invite.target_seat_id or self._allocate_seat_id()
        seat = SeatRecord(
            seat_id=seat_id,
            display_name=display_name,
            seat_role=invite.seat_role,
            is_server_admin=(invite.seat_role == "host"),
            controlled_entity_ids=tuple(controlled_entity_ids),
            party_id=party_id,
            room_id=room_id,
            device_token=device_token,
            remembered_device=bool(remember_device and device_token),
            spectator_audience=invite.spectator_audience,
            spectator_party_id=invite.spectator_party_id,
            connected=True,
            disconnect_fallback=self.policy.default_disconnect_fallback,
        )
        return self.register_seat(seat)

    def approve_waiting_request(
        self,
        actor_seat_id: str,
        request_id: str,
        *,
        controlled_entity_ids: Sequence[str] = (),
        party_id: str | None = None,
        room_id: str | None = None,
        remember_device: bool = False,
    ) -> SeatRecord:
        """Approve a guest waiting in the Host Waiting Room and assign a seat."""
        self._require_admin(actor_seat_id)
        if request_id not in self.waiting_room:
            raise KeyError(f"Unknown waiting room request '{request_id}'.")
        wait_req = self.waiting_room[request_id]
        if wait_req.status != "pending":
            raise ValueError(
                f"Waiting request '{request_id}' already resolved as {wait_req.status}."
            )
        invite = self.invites[wait_req.invite_code]
        if (
            invite.seat_role == "spectator"
            and self.active_spectator_count() >= self.connection.spectator_cap
        ):
            raise PermissionError(
                "Spectator capacity reached; cannot approve additional spectator."
            )

        seat = self._admit_invite(
            invite,
            display_name=wait_req.display_name,
            device_token=wait_req.device_token,
            controlled_entity_ids=controlled_entity_ids,
            party_id=party_id,
            room_id=room_id,
            remember_device=remember_device,
        )
        self.waiting_room[request_id] = wait_req.model_copy(
            update={"status": "approved", "assigned_seat_id": seat.seat_id}
        )
        return seat

    def reject_waiting_request(
        self,
        actor_seat_id: str,
        request_id: str,
        *,
        reason: str = "",
    ) -> WaitingRoomRequest:
        """Reject a guest waiting in the Host Waiting Room."""
        self._require_admin(actor_seat_id)
        if request_id not in self.waiting_room:
            raise KeyError(f"Unknown waiting room request '{request_id}'.")
        updated = self.waiting_room[request_id].model_copy(
            update={"status": "rejected", "reason": reason}
        )
        self.waiting_room[request_id] = updated
        return updated

    def kick_seat(self, actor_seat_id: str, target_seat_id: str) -> SeatRecord:
        """Disconnect and mark a seat as kicked (cannot silently reconnect without reinvite)."""
        self._require_admin(actor_seat_id)
        target = self._require_seat(target_seat_id)
        updated = target.model_copy(update={"connected": False, "kicked": True})
        self.seats[target_seat_id] = updated
        return updated

    def ban_seat(self, actor_seat_id: str, target_seat_id: str) -> SeatRecord:
        """Disconnect and permanently ban a seat and its device token."""
        self._require_admin(actor_seat_id)
        target = self._require_seat(target_seat_id)
        if target.device_token:
            self.banned_device_tokens.add(target.device_token)
            self.remembered_devices.pop(target.device_token, None)
        updated = target.model_copy(
            update={"connected": False, "kicked": True, "banned": True, "remembered_device": False}
        )
        self.seats[target_seat_id] = updated
        return updated

    def set_seat_module_toggle_permission(
        self,
        actor_seat_id: str,
        target_seat_id: str,
        enabled: bool,
    ) -> SeatRecord:
        """Host/Admin RBAC gate controlling which GM/Co-GM seats may toggle campaign modules."""
        self._require_admin(actor_seat_id)
        target = self._require_seat(target_seat_id)
        if enabled and target.seat_role not in {"host", "gm", "co_gm"}:
            raise PermissionError(
                f"Role '{target.seat_role}' cannot be granted campaign module toggling."
            )
        updated = target.model_copy(update={"can_toggle_campaign_modules": enabled})
        self.seats[target_seat_id] = updated
        return updated

    def set_seat_sheet_override_permission(
        self,
        actor_seat_id: str,
        target_seat_id: str,
        enabled: bool,
    ) -> SeatRecord:
        """Grant or revoke per-seat direct SHEET_OVERRIDE permission (ADR-0094)."""
        actor = self._require_seat(actor_seat_id)
        perms = resolve_seat_permissions(actor, self.policy)
        if not (perms.can_manage_server or actor.seat_role in {"host", "gm", "co_gm"}):
            raise PermissionError(
                f"Seat '{actor_seat_id}' cannot grant sheet override permissions."
            )
        target = self._require_seat(target_seat_id)
        if enabled and target.seat_role == "spectator":
            raise PermissionError("Spectator seats cannot edit character sheets.")
        updated = target.model_copy(update={"can_direct_edit_sheet": enabled})
        self.seats[target_seat_id] = updated
        return updated

    def toggle_host_player_spoiler_peek(self, seat_id: str, enabled: bool) -> SeatRecord:
        """Allow a Host-as-Player seat to opt in/out of peeking at GM spoiler content."""
        seat = self._require_seat(seat_id)
        if seat.seat_role != "host_player":
            raise PermissionError("Only 'host_player' seats use the Spoiler-Shield peek toggle.")
        updated = seat.model_copy(update={"spoiler_peek_enabled": enabled})
        self.seats[seat_id] = updated
        return updated

    def update_table_policy(
        self,
        actor_seat_id: str,
        policy: TablePolicyConfig,
    ) -> TablePolicyConfig:
        """Update table-wide multiplayer policies (admin or GM/Co-GM)."""
        actor = self._require_seat(actor_seat_id)
        perms = resolve_seat_permissions(actor, self.policy)
        if not (perms.can_manage_server or actor.seat_role in {"host", "gm", "co_gm"}):
            raise PermissionError(f"Seat '{actor_seat_id}' cannot update table policy.")
        self.policy = policy
        return self.policy

    def can_edit_entity_sheet(self, seat_id: str, entity_id: str) -> bool:
        """Return True if the seat is permitted to commit a direct SHEET_OVERRIDE on entity_id."""
        seat = self.seats.get(seat_id)
        if seat is None:
            return False
        perms = resolve_seat_permissions(seat, self.policy)
        if not perms.can_direct_edit_sheet:
            return False
        if seat.seat_role in {"host", "gm", "co_gm"}:
            return True
        return entity_id in seat.controlled_entity_ids
