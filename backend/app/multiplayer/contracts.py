"""Wire protocol, RBAC, FoW filtering, and split-party multiplayer contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm import (
    ActiveCondition,
    ActiveTimedActivity,
    PvpCovertPolicy,
    ScalarValue,
    SeatRole,
    TimeSkipProposal,
)

PROTOCOL_VERSION = "1.0"
PROTOCOL_MAJOR = 1
PROTOCOL_MINOR = 0

FORBIDDEN_GUEST_MUTATION_FIELDS: frozenset[str] = frozenset(
    {
        "state_hash",
        "rng_streams",
        "event_seq",
        "gm_secrets",
        "entities",
        "awareness_map",
        "elapsed_world_seconds",
        "active_modules",
        "pvp_covert_policy",
    }
)

ConnectionTier = Literal["lan_direct", "one_click_tunnel", "vpn"]
TunnelProvider = Literal["none", "cloudflare_tunnel", "custom"]
SpectatorAudienceMode = Literal["public", "party"]
DisconnectFallbackMode = Literal[
    "follow_party_leader",
    "ai_companion_autopilot",
    "host_gm_manual_control",
]
WaitingRoomStatus = Literal["pending", "approved", "rejected", "kicked", "banned"]
ClientKind = Literal["desktop", "web", "cli"]
RoomCommandKind = Literal[
    "action",
    "freeform",
    "sheet_override",
    "reaction_response",
    "time_skip_propose",
    "time_skip_vote",
    "time_skip_schedule",
    "time_skip_gm_trigger",
    "time_skip_interrupt",
    "covert_action",
    "chat",
]
CommandSource = Literal["player", "ai_proposal", "gm", "system"]


class InviteTokenSpec(BaseModel):
    """Per-session invite link and short code issued by the host (ADR-0095 / ADR-0097)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token_id: str = Field(min_length=1)
    invite_code: str = Field(min_length=1)
    seat_role: SeatRole = "player"
    single_use: bool = False
    max_uses: int | None = Field(default=None, ge=1)
    uses_consumed: int = Field(default=0, ge=0)
    expires_at_epoch_seconds: int | None = None
    revoked: bool = False
    target_seat_id: str | None = None
    spectator_audience: SpectatorAudienceMode = "public"
    spectator_party_id: str | None = None


class ConnectionTierConfig(BaseModel):
    """Host connectivity configuration without any central server dependency (ADR-0095)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tier: ConnectionTier = "lan_direct"
    bind_host: str = Field(default="127.0.0.1", min_length=1)
    port: int = Field(default=8765, ge=1, le=65535)
    tls_enabled: bool = True
    tunnel_provider: TunnelProvider = "none"
    public_url: str | None = None
    require_waiting_room: bool = True
    spectator_cap: int = Field(default=10, ge=0)
    spectator_delay_seconds: int = Field(default=0, ge=0, le=120)


class TablePolicyConfig(BaseModel):
    """Host/GM authoritative table policies governing rolls, overrides, covert ops, and batching."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    disable_player_facing_rolls: bool = False
    allow_player_sheet_override: bool = False
    pvp_covert_policy: PvpCovertPolicy = "npc_only"
    default_disconnect_fallback: DisconnectFallbackMode = "follow_party_leader"
    freeform_batch_window_ms: int = Field(default=150, ge=0, le=2000)
    reaction_timeout_seconds: int = Field(default=30, ge=1, le=300)
    spectator_can_view_sheets: bool = False


class SeatPermissions(BaseModel):
    """Effective capability matrix derived from orthogonal admin flag and table role."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    can_manage_server: bool
    can_use_admin_drawer: bool
    can_approve_waiting_room: bool
    can_kick_or_ban: bool
    can_toggle_campaign_modules: bool
    can_direct_edit_sheet: bool
    can_trigger_time_skip: bool
    can_view_gm_spoilers: bool
    can_send_intents: bool
    can_send_chat: bool


class SeatRecord(BaseModel):
    """Registered seat binding identity, permissions, controlled entities, and presence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seat_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    seat_role: SeatRole = "player"
    is_server_admin: bool = False
    controlled_entity_ids: tuple[str, ...] = ()
    party_id: str | None = None
    room_id: str | None = None
    device_token: str | None = None
    remembered_device: bool = False
    can_toggle_campaign_modules: bool = False
    can_direct_edit_sheet: bool = False
    spoiler_peek_enabled: bool = False
    spectator_audience: SpectatorAudienceMode = "public"
    spectator_party_id: str | None = None
    connected: bool = False
    last_seen_event_seq: int = Field(default=0, ge=0)
    disconnect_fallback: DisconnectFallbackMode = "follow_party_leader"
    kicked: bool = False
    banned: bool = False


class WaitingRoomRequest(BaseModel):
    """Pending or resolved guest admission entry held in the Host Waiting Room."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    device_token: str | None = None
    invite_code: str = Field(min_length=1)
    requested_role: SeatRole = "player"
    status: WaitingRoomStatus = "pending"
    assigned_seat_id: str | None = None
    reason: str = ""


class HandshakeRequest(BaseModel):
    """Initial client WebSocket JSON-RPC handshake payload (ADR-0085)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    protocol_version: str = Field(default=PROTOCOL_VERSION, min_length=1)
    client_kind: ClientKind = "web"
    invite_code: str | None = None
    device_token: str | None = None
    seat_id: str | None = None
    display_name: str = Field(default="Guest", min_length=1)
    ruleset_hash: str | None = None
    world_hash: str | None = None
    last_event_seq: int = Field(default=0, ge=0)


class HandshakeResponse(BaseModel):
    """Authoritative handshake verification result including sync flags and permissions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    accepted: bool
    server_protocol_version: str = PROTOCOL_VERSION
    negotiated_minor_drift: bool = False
    requires_upgrade: bool = False
    error_code: str | None = None
    error_message: str = ""
    status: Literal["connected", "waiting_room", "rejected"] = "rejected"
    seat_id: str | None = None
    waiting_request_id: str | None = None
    seat_role: SeatRole | None = None
    is_server_admin: bool = False
    permissions: SeatPermissions | None = None
    ruleset_hash: str = ""
    world_hash: str = ""
    needs_ruleset_sync: bool = False
    needs_world_sync: bool = False
    current_event_seq: int = Field(default=0, ge=0)
    spectator_delay_seconds: int = Field(default=0, ge=0, le=120)


class JsonRpcError(BaseModel):
    """JSON-RPC 2.0 structured error payload."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: int
    message: str = Field(min_length=1)
    data: dict[str, object] | None = None


class JsonRpcRequest(BaseModel):
    """JSON-RPC 2.0 request frame sent by guest or host clients."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    method: str = Field(min_length=1)
    params: dict[str, object] = Field(default_factory=dict)


class JsonRpcResponse(BaseModel):
    """JSON-RPC 2.0 response frame returned by the authoritative gateway."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    jsonrpc: Literal["2.0"] = "2.0"
    id: str | int | None = None
    result: dict[str, object] | None = None
    error: JsonRpcError | None = None


class JsonRpcNotification(BaseModel):
    """One-way JSON-RPC 2.0 broadcast notification frame."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    jsonrpc: Literal["2.0"] = "2.0"
    method: str = Field(min_length=1)
    params: dict[str, object] = Field(default_factory=dict)


class RoomLocationTag(BaseModel):
    """Authoritative spatial containment tag tying an entity or scene to room/floor/z-stratum."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    room_id: str = Field(min_length=1)
    floor_id: str = "floor_0"
    z_stratum: int = 0
    party_id: str | None = None


class FilteredEntityView(BaseModel):
    """Server-filtered entity projection tailored to a specific observer seat."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    perceived_name: str
    perceived_alias_id: str | None = None
    is_disguised: bool = False
    seen_through: bool = False
    awareness_level: str | None = None
    visible: bool = True
    is_player_controlled: bool = False
    presented_tags: tuple[str, ...] = ()
    portrait_override_ref: str | None = None
    token_override_ref: str | None = None
    pools: dict[str, int] | None = None
    base_properties: dict[str, ScalarValue] | None = None
    conditions: dict[str, ActiveCondition] = Field(default_factory=dict)
    stealth_score: int | float | None = None


class FilteredSeatStateView(BaseModel):
    """Observer-scoped scene view stripping FoW, hidden entities, and GM secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seat_id: str
    seat_role: SeatRole
    is_server_admin: bool
    spoiler_shielded: bool
    scene_id: str
    room_id: str | None = None
    floor_id: str = "floor_0"
    z_stratum: int = 0
    event_seq: int = Field(default=0, ge=0)
    elapsed_world_seconds: int = Field(default=0, ge=0)
    disable_player_facing_rolls: bool = False
    pvp_covert_policy: PvpCovertPolicy = "npc_only"
    entities: tuple[FilteredEntityView, ...] = ()
    visible_log_messages: tuple[str, ...] = ()
    pending_reaction_prompts: tuple[dict[str, object], ...] = ()
    pending_time_skip: TimeSkipProposal | None = None
    active_timed_activities: tuple[ActiveTimedActivity, ...] = ()
    gm_secrets: tuple[str, ...] = ()


class RoomCommandEnvelope(BaseModel):
    """Queued command envelope routed into a specific split-party room queue."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_id: str = Field(min_length=1)
    room_id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    seat_id: str = Field(min_length=1)
    entity_id: str | None = None
    kind: RoomCommandKind
    payload: dict[str, object] = Field(default_factory=dict)
    expected_event_seq: int | None = None
    timestamp_ms: int = Field(default=0, ge=0)
    source: CommandSource = "player"


class CommandDispatchResult(BaseModel):
    """Deterministic result from processing or rejecting a room command envelope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    accepted: bool
    command_id: str
    room_id: str
    scene_id: str
    rejected_reason: str | None = None
    stale_proposal_dropped: bool = False
    batched_command_ids: tuple[str, ...] = ()
    emitted_event_ids: tuple[str, ...] = ()
    new_event_seq: int = Field(default=0, ge=0)
    reaction_opened: bool = False
    result_data: dict[str, object] = Field(default_factory=dict)


class DisconnectHandoffState(BaseModel):
    """Tracks automated or GM fallback control while a seat is disconnected."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seat_id: str
    entity_ids: tuple[str, ...] = ()
    fallback_mode: DisconnectFallbackMode
    active: bool = True
    disconnected_at_event_seq: int = Field(default=0, ge=0)
    missed_event_count: int = Field(default=0, ge=0)
    controlled_by_seat_id: str | None = None


class DelayedSpectatorFrame(BaseModel):
    """Buffered spoiler-delayed state frame scheduled for spectator delivery."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    deliver_at_ms: int = Field(ge=0)
    event_seq: int = Field(ge=0)
    view: FilteredSeatStateView
