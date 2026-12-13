"""Host-authoritative multiplayer gateway, RBAC, FoW filter, and split-party engine."""

from __future__ import annotations

from app.multiplayer.contracts import (
    FORBIDDEN_GUEST_MUTATION_FIELDS,
    PROTOCOL_MAJOR,
    PROTOCOL_MINOR,
    PROTOCOL_VERSION,
    ClientKind,
    CommandDispatchResult,
    CommandSource,
    ConnectionTier,
    ConnectionTierConfig,
    DelayedSpectatorFrame,
    DisconnectFallbackMode,
    DisconnectHandoffState,
    FilteredEntityView,
    FilteredSeatStateView,
    HandshakeRequest,
    HandshakeResponse,
    InviteTokenSpec,
    JsonRpcError,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcResponse,
    RoomCommandEnvelope,
    RoomCommandKind,
    RoomLocationTag,
    SeatPermissions,
    SeatRecord,
    SpectatorAudienceMode,
    TablePolicyConfig,
    TunnelProvider,
    WaitingRoomRequest,
    WaitingRoomStatus,
)
from app.multiplayer.fow_state_filter import (
    MODULE_MANIFEST as FOW_MODULE_MANIFEST,
)
from app.multiplayer.fow_state_filter import (
    SpectatorDelayBuffer,
    filter_scene_state_for_seat,
    validate_covert_intent,
)
from app.multiplayer.gateway import (
    MODULE_MANIFEST as GATEWAY_MODULE_MANIFEST,
)
from app.multiplayer.gateway import (
    MultiplayerGateway,
)
from app.multiplayer.seat_rbac_and_lobby import (
    INVITE_ALPHABET,
    LobbyManager,
    build_connection_descriptor,
    generate_invite_code,
    resolve_seat_permissions,
)
from app.multiplayer.seat_rbac_and_lobby import (
    MODULE_MANIFEST as LOBBY_MODULE_MANIFEST,
)
from app.multiplayer.split_party_engine import (
    MODULE_MANIFEST as SPLIT_PARTY_MODULE_MANIFEST,
)
from app.multiplayer.split_party_engine import (
    RoomSceneQueue,
    SplitPartyEngine,
)
from app.multiplayer.wire_protocol import (
    check_protocol_compatibility,
    compute_canonical_hash,
    decode_jsonrpc_request,
    encode_jsonrpc_message,
    find_forbidden_guest_fields,
    make_jsonrpc_error,
    make_jsonrpc_notification,
    make_jsonrpc_result,
    parse_protocol_version,
)

MULTIPLAYER_MODULE_MANIFESTS = (
    LOBBY_MODULE_MANIFEST,
    FOW_MODULE_MANIFEST,
    SPLIT_PARTY_MODULE_MANIFEST,
    GATEWAY_MODULE_MANIFEST,
)

__all__ = [
    "FORBIDDEN_GUEST_MUTATION_FIELDS",
    "FOW_MODULE_MANIFEST",
    "GATEWAY_MODULE_MANIFEST",
    "INVITE_ALPHABET",
    "LOBBY_MODULE_MANIFEST",
    "MULTIPLAYER_MODULE_MANIFESTS",
    "PROTOCOL_MAJOR",
    "PROTOCOL_MINOR",
    "PROTOCOL_VERSION",
    "SPLIT_PARTY_MODULE_MANIFEST",
    "ClientKind",
    "CommandDispatchResult",
    "CommandSource",
    "ConnectionTier",
    "ConnectionTierConfig",
    "DelayedSpectatorFrame",
    "DisconnectFallbackMode",
    "DisconnectHandoffState",
    "FilteredEntityView",
    "FilteredSeatStateView",
    "HandshakeRequest",
    "HandshakeResponse",
    "InviteTokenSpec",
    "JsonRpcError",
    "JsonRpcNotification",
    "JsonRpcRequest",
    "JsonRpcResponse",
    "LobbyManager",
    "MultiplayerGateway",
    "RoomCommandEnvelope",
    "RoomCommandKind",
    "RoomLocationTag",
    "RoomSceneQueue",
    "SeatPermissions",
    "SeatRecord",
    "SpectatorAudienceMode",
    "SpectatorDelayBuffer",
    "SplitPartyEngine",
    "TablePolicyConfig",
    "TunnelProvider",
    "WaitingRoomRequest",
    "WaitingRoomStatus",
    "build_connection_descriptor",
    "check_protocol_compatibility",
    "compute_canonical_hash",
    "decode_jsonrpc_request",
    "encode_jsonrpc_message",
    "filter_scene_state_for_seat",
    "find_forbidden_guest_fields",
    "generate_invite_code",
    "make_jsonrpc_error",
    "make_jsonrpc_notification",
    "make_jsonrpc_result",
    "parse_protocol_version",
    "resolve_seat_permissions",
    "validate_covert_intent",
]
