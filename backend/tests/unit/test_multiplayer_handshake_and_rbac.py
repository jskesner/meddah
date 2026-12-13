"""Unit tests for Phase 5A wire protocol, handshake, threat model, RBAC & lobby."""

from __future__ import annotations

import pytest

from app.multiplayer import (
    MULTIPLAYER_MODULE_MANIFESTS,
    PROTOCOL_VERSION,
    ConnectionTierConfig,
    HandshakeRequest,
    LobbyManager,
    MultiplayerGateway,
    SeatRecord,
    TablePolicyConfig,
    build_connection_descriptor,
    check_protocol_compatibility,
    compute_canonical_hash,
    decode_jsonrpc_request,
    encode_jsonrpc_message,
    find_forbidden_guest_fields,
    generate_invite_code,
    make_jsonrpc_result,
    parse_protocol_version,
    resolve_seat_permissions,
)
from app.ruleset_vm import (
    ActionBlock,
    DeterministicRngStream,
    EntityState,
    PackageManifest,
    RulesetSchema,
    initialize_scene_state,
)

pytestmark = pytest.mark.zero_ai


def _minimal_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="mp_rbac_test",
            name="Multiplayer RBAC Test",
            version="0.1.0",
        ),
        actions={
            "stride": ActionBlock(action_id="stride", label="Stride", category="action"),
        },
    )


def _setup_gateway(
    *,
    require_waiting_room: bool = True,
    spectator_cap: int = 2,
    spectator_delay_seconds: int = 0,
    policy: TablePolicyConfig | None = None,
) -> MultiplayerGateway:
    ruleset = _minimal_ruleset()
    lobby = LobbyManager(
        rng=DeterministicRngStream(seed="rbac_test", stream_name="invites"),
        policy=policy or TablePolicyConfig(),
        connection=ConnectionTierConfig(
            require_waiting_room=require_waiting_room,
            spectator_cap=spectator_cap,
            spectator_delay_seconds=spectator_delay_seconds,
        ),
    )
    lobby.register_seat(
        SeatRecord(
            seat_id="host_seat",
            display_name="Table Host",
            seat_role="host",
            is_server_admin=True,
            connected=True,
            room_id="hall",
        )
    )
    gw = MultiplayerGateway(ruleset, world_hash="world_abc", lobby=lobby)
    scene = initialize_scene_state(
        ruleset,
        "scene_hall",
        entities=(
            EntityState(
                entity_id="pc_1",
                name="Rowan",
                is_player_controlled=True,
                pools={"stamina": 10},
            ),
        ),
    )
    gw.engine.register_room("hall", scene, gm_secrets=("Trapdoor under the rug",))
    return gw


def test_module_manifests_and_wire_protocol_versioning() -> None:
    assert len(MULTIPLAYER_MODULE_MANIFESTS) == 4
    for manifest in MULTIPLAYER_MODULE_MANIFESTS:
        assert manifest.ai_dependency == "none"

    assert parse_protocol_version(PROTOCOL_VERSION) == (1, 0)
    ok_exact, drift_exact, _ = check_protocol_compatibility("1.0", "1.0")
    assert ok_exact is True
    assert drift_exact is False

    ok_minor, drift_minor, _ = check_protocol_compatibility("1.3", "1.0")
    assert ok_minor is True
    assert drift_minor is True

    ok_major, drift_major, detail = check_protocol_compatibility("2.0", "1.0")
    assert ok_major is False
    assert drift_major is False
    assert "upgrade" in detail.lower()

    with pytest.raises(ValueError, match="Malformed protocol_version"):
        parse_protocol_version("v1")


def test_jsonrpc_codec_and_guest_state_injection_guard() -> None:
    req = decode_jsonrpc_request(
        '{"jsonrpc":"2.0","id":7,"method":"intent.action","params":{"action_id":"stride"}}'
    )
    assert req.id == 7
    assert req.method == "intent.action"

    resp_json = encode_jsonrpc_message(make_jsonrpc_result(7, {"ok": True}))
    assert '"ok": true' in resp_json

    bad = find_forbidden_guest_fields(
        {
            "action_id": "stride",
            "nested": [{"rng_streams": {"main": 99}, "gm_secrets": ["x"]}],
        }
    )
    assert bad == ("gm_secrets", "rng_streams")

    gw = _setup_gateway(require_waiting_room=False)
    invite = gw.lobby.issue_invite("host_seat", seat_role="player")
    join_resp = gw.connect_client(
        HandshakeRequest(
            invite_code=invite.invite_code,
            display_name="Guest One",
            ruleset_hash=gw.ruleset_hash,
            world_hash=gw.world_hash,
        )
    )
    assert join_resp.seat_id is not None

    blocked = gw.handle_rpc_message(
        join_resp.seat_id,
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "intent.action",
            "params": {"action_id": "stride", "event_seq": 999},
        },
    )
    assert blocked.error is not None
    assert blocked.error.code == -32602
    assert blocked.error.data is not None
    assert blocked.error.data["code"] == "FORBIDDEN_STATE_INJECTION"


def test_handshake_version_and_hash_sync_flags() -> None:
    gw = _setup_gateway(require_waiting_room=False)
    invite = gw.lobby.issue_invite("host_seat", seat_role="player")

    rejected_major = gw.connect_client(
        HandshakeRequest(protocol_version="2.0", invite_code=invite.invite_code)
    )
    assert rejected_major.accepted is False
    assert rejected_major.requires_upgrade is True
    assert rejected_major.error_code == "PROTOCOL_MAJOR_MISMATCH"

    mismatch_resp = gw.connect_client(
        HandshakeRequest(
            protocol_version="1.2",
            invite_code=invite.invite_code,
            display_name="Drifting Guest",
            ruleset_hash="stale_rules",
            world_hash="stale_world",
        )
    )
    assert mismatch_resp.accepted is True
    assert mismatch_resp.negotiated_minor_drift is True
    assert mismatch_resp.needs_ruleset_sync is True
    assert mismatch_resp.needs_world_sync is True
    assert mismatch_resp.ruleset_hash == gw.ruleset_hash
    assert mismatch_resp.world_hash == "world_abc"
    assert compute_canonical_hash(gw.ruleset) == gw.ruleset_hash


def test_invite_lifecycle_waiting_room_remember_kick_and_ban() -> None:
    rng1 = DeterministicRngStream(seed="seed_a", stream_name="inv")
    rng2 = DeterministicRngStream(seed="seed_a", stream_name="inv")
    assert generate_invite_code(rng1) == generate_invite_code(rng2)

    gw = _setup_gateway(require_waiting_room=True)
    single_inv = gw.lobby.issue_invite(
        "host_seat",
        seat_role="player",
        single_use=True,
        expires_at_epoch_seconds=1000,
    )
    expired = gw.connect_client(
        HandshakeRequest(invite_code=single_inv.invite_code, display_name="Late"),
        now_epoch_seconds=1001,
    )
    assert expired.accepted is False
    assert expired.error_code == "INVITE_EXPIRED"

    wait_resp = gw.connect_client(
        HandshakeRequest(
            invite_code=single_inv.invite_code,
            device_token="dev_alice",
            display_name="Alice",
            ruleset_hash=gw.ruleset_hash,
            world_hash=gw.world_hash,
        ),
        now_epoch_seconds=500,
    )
    assert wait_resp.accepted is True
    assert wait_resp.status == "waiting_room"
    assert wait_resp.waiting_request_id is not None

    seat = gw.lobby.approve_waiting_request(
        "host_seat",
        wait_resp.waiting_request_id,
        controlled_entity_ids=("pc_1",),
        room_id="hall",
        remember_device=True,
    )
    assert seat.remembered_device is True

    exhausted = gw.connect_client(
        HandshakeRequest(invite_code=single_inv.invite_code, display_name="Bob"),
        now_epoch_seconds=500,
    )
    assert exhausted.accepted is False
    assert exhausted.error_code == "INVITE_EXHAUSTED"

    # Remembered device token reconnects immediately without invite code.
    rejoin = gw.connect_client(
        HandshakeRequest(device_token="dev_alice", ruleset_hash=gw.ruleset_hash, world_hash="w"),
        now_epoch_seconds=510,
    )
    assert rejoin.accepted is True
    assert rejoin.status == "connected"
    assert rejoin.seat_id == seat.seat_id

    # Revoke invite stops subsequent use; reject/kick/ban work cleanly.
    multi_inv = gw.lobby.issue_invite("host_seat", seat_role="player")
    wait_bob = gw.connect_client(
        HandshakeRequest(
            invite_code=multi_inv.invite_code,
            device_token="dev_bob",
            display_name="Bob",
        )
    )
    assert wait_bob.waiting_request_id is not None
    rejected_bob = gw.lobby.reject_waiting_request(
        "host_seat", wait_bob.waiting_request_id, reason="Full table"
    )
    assert rejected_bob.status == "rejected"

    gw.lobby.revoke_invite("host_seat", multi_inv.invite_code)
    revoked_attempt = gw.connect_client(HandshakeRequest(invite_code=multi_inv.invite_code))
    assert revoked_attempt.error_code == "INVITE_REVOKED"

    kicked = gw.lobby.kick_seat("host_seat", seat.seat_id)
    assert kicked.kicked is True
    banned = gw.lobby.ban_seat("host_seat", seat.seat_id)
    assert banned.banned is True
    ban_retry = gw.connect_client(HandshakeRequest(device_token="dev_alice"))
    assert ban_retry.accepted is False
    assert ban_retry.error_code == "DEVICE_BANNED"


def test_orthogonal_admin_and_seat_role_rbac_matrix() -> None:
    gw = _setup_gateway(policy=TablePolicyConfig(disable_player_facing_rolls=True))
    host_player = SeatRecord(
        seat_id="hp_seat",
        display_name="Host Player",
        seat_role="host_player",
        is_server_admin=True,
        controlled_entity_ids=("pc_1",),
        can_direct_edit_sheet=True,
        room_id="hall",
    )
    remote_gm = SeatRecord(
        seat_id="gm_seat",
        display_name="Guest GM",
        seat_role="gm",
        is_server_admin=False,
        can_toggle_campaign_modules=False,
    )
    player_seat = SeatRecord(
        seat_id="p_seat",
        display_name="Guest Player",
        seat_role="player",
        is_server_admin=False,
        controlled_entity_ids=("pc_1",),
    )
    spectator_seat = SeatRecord(
        seat_id="spec_seat",
        display_name="Viewer",
        seat_role="spectator",
    )
    for s in (host_player, remote_gm, player_seat, spectator_seat):
        gw.lobby.register_seat(s)

    hp_perms = resolve_seat_permissions(host_player, gw.lobby.policy)
    assert hp_perms.can_manage_server is True
    assert hp_perms.can_use_admin_drawer is True
    assert hp_perms.can_toggle_campaign_modules is True
    assert hp_perms.can_view_gm_spoilers is False
    assert hp_perms.can_direct_edit_sheet is True

    gw.lobby.toggle_host_player_spoiler_peek("hp_seat", True)
    hp_peek_perms = resolve_seat_permissions(gw.lobby.seats["hp_seat"], gw.lobby.policy)
    assert hp_peek_perms.can_view_gm_spoilers is True

    gm_perms = resolve_seat_permissions(remote_gm, gw.lobby.policy)
    assert gm_perms.can_manage_server is False
    assert gm_perms.can_view_gm_spoilers is True
    assert gm_perms.can_trigger_time_skip is True
    assert gm_perms.can_toggle_campaign_modules is False

    gw.lobby.set_seat_module_toggle_permission("hp_seat", "gm_seat", True)
    assert (
        resolve_seat_permissions(
            gw.lobby.seats["gm_seat"], gw.lobby.policy
        ).can_toggle_campaign_modules
        is True
    )

    with pytest.raises(PermissionError):
        gw.lobby.set_seat_module_toggle_permission("hp_seat", "p_seat", True)

    p_perms = resolve_seat_permissions(player_seat, gw.lobby.policy)
    assert p_perms.can_direct_edit_sheet is False
    assert p_perms.can_trigger_time_skip is False

    gw.lobby.set_seat_sheet_override_permission("gm_seat", "p_seat", True)
    assert gw.lobby.can_edit_entity_sheet("p_seat", "pc_1") is True
    assert gw.lobby.can_edit_entity_sheet("p_seat", "npc_other") is False

    spec_perms = resolve_seat_permissions(spectator_seat, gw.lobby.policy)
    assert spec_perms.can_send_intents is False
    assert spec_perms.can_send_chat is False
    assert gw.lobby.can_edit_entity_sheet("spec_seat", "pc_1") is False


def test_connection_tiers_and_spectator_cap_no_chat_and_delay() -> None:
    lan_desc = build_connection_descriptor(
        ConnectionTierConfig(tier="lan_direct", bind_host="192.168.1.42", port=9000),
        "RPG-ABCD-2345",
    )
    assert lan_desc["join_url"] == "https://192.168.1.42:9000/join?code=RPG-ABCD-2345"

    tunnel_desc = build_connection_descriptor(
        ConnectionTierConfig(
            tier="one_click_tunnel",
            tunnel_provider="cloudflare_tunnel",
            public_url="https://table.example.trycloudflare.com",
        ),
        "RPG-ABCD-2345",
    )
    assert (
        tunnel_desc["join_url"] == "https://table.example.trycloudflare.com/join?code=RPG-ABCD-2345"
    )
    assert tunnel_desc["requires_port_forwarding"] is False

    with pytest.raises(ValueError, match="public_url"):
        build_connection_descriptor(ConnectionTierConfig(tier="one_click_tunnel"), "RPG-1111-2222")

    vpn_desc = build_connection_descriptor(
        ConnectionTierConfig(tier="vpn", bind_host="100.64.0.9", port=8765),
        "RPG-ABCD-2345",
    )
    assert "Tailscale/ZeroTier" in str(vpn_desc["guidance"])

    gw = _setup_gateway(
        require_waiting_room=False,
        spectator_cap=1,
        spectator_delay_seconds=15,
    )
    spec_inv = gw.lobby.issue_invite("host_seat", seat_role="spectator")
    spec1 = gw.connect_client(
        HandshakeRequest(
            invite_code=spec_inv.invite_code,
            display_name="Spectator 1",
            ruleset_hash=gw.ruleset_hash,
            world_hash=gw.world_hash,
        )
    )
    assert spec1.accepted is True
    assert spec1.spectator_delay_seconds == 15
    assert spec1.seat_id is not None

    spec2 = gw.connect_client(
        HandshakeRequest(invite_code=spec_inv.invite_code, display_name="Two")
    )
    assert spec2.accepted is False
    assert spec2.error_code == "SPECTATOR_CAP_REACHED"

    chat_deny = gw.handle_rpc_message(
        spec1.seat_id,
        {"jsonrpc": "2.0", "id": 1, "method": "chat.send", "params": {"text": "spoiler!"}},
    )
    assert chat_deny.error is not None
    assert chat_deny.error.code == -32003

    # Delay buffer withholds state until now_ms + 15_000ms.
    assert gw.get_seat_view(spec1.seat_id, now_ms=1000) is None
    assert gw.flush_spectator_frames(spec1.seat_id, now_ms=15999) == []
    released = gw.flush_spectator_frames(spec1.seat_id, now_ms=16000)
    assert len(released) == 1
    assert released[0].gm_secrets == ()


def test_gateway_jsonrpc_full_method_dispatch() -> None:
    gw = _setup_gateway(require_waiting_room=True)
    gw.lobby.register_seat(
        SeatRecord(
            seat_id="hp_admin",
            display_name="HostPlayer",
            seat_role="host_player",
            is_server_admin=True,
            controlled_entity_ids=("pc_1",),
            room_id="hall",
            connected=True,
        )
    )
    gw.lobby.register_seat(
        SeatRecord(
            seat_id="guest_gm",
            display_name="GuestGM",
            seat_role="gm",
            is_server_admin=False,
            room_id="hall",
            connected=True,
        )
    )

    # Error codes: malformed JSON (-32700), unauthenticated seat (-32003), unknown method (-32601).
    bad_json = gw.handle_rpc_message(None, "{not-valid-json")
    assert bad_json.error is not None
    assert bad_json.error.code == -32700

    unauth = gw.handle_rpc_message(None, {"jsonrpc": "2.0", "id": 1, "method": "session.get_state"})
    assert unauth.error is not None
    assert unauth.error.code == -32003

    unknown = gw.handle_rpc_message("host_seat", {"jsonrpc": "2.0", "id": 2, "method": "no.such"})
    assert unknown.error is not None
    assert unknown.error.code == -32601

    # Lobby invite & connection info over JSON-RPC.
    inv_res = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "lobby.issue_invite",
            "params": {"seat_role": "player"},
        },
    )
    assert inv_res.result is not None
    invite_code = str(inv_res.result["invite_code"])

    conn_info = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "session.connection_info",
            "params": {"invite_code": invite_code},
        },
    )
    assert conn_info.result is not None
    assert invite_code in str(conn_info.result["join_url"])

    # JSON-string handshake (rejected on bad invite, accepted into waiting room on valid invite).
    bad_hs = gw.handle_rpc_message(
        None,
        '{"jsonrpc":"2.0","id":5,"method":"session.handshake","params":{"invite_code":"NOPE"}}',
    )
    assert bad_hs.error is not None

    hs_ok = gw.handle_rpc_message(
        None,
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "session.handshake",
            "params": {
                "invite_code": invite_code,
                "display_name": "Guest A",
                "device_token": "dev_a",
                "ruleset_hash": gw.ruleset_hash,
                "world_hash": gw.world_hash,
            },
        },
    )
    assert hs_ok.result is not None
    wait_req_id = str(hs_ok.result["waiting_request_id"])

    approved = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "lobby.approve_guest",
            "params": {
                "request_id": wait_req_id,
                "controlled_entity_ids": ["pc_1"],
                "room_id": "hall",
                "remember_device": True,
            },
        },
    )
    assert approved.result is not None
    guest_seat_id = str(approved.result["seat_id"])

    # Reject a second guest, grant permissions, toggle host_player peek, kick/ban & revoke invite.
    hs_b = gw.handle_rpc_message(
        None,
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "session.handshake",
            "params": {"invite_code": invite_code, "display_name": "Guest B"},
        },
    )
    assert hs_b.result is not None
    rejected = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "lobby.reject_guest",
            "params": {"request_id": hs_b.result["waiting_request_id"], "reason": "Full"},
        },
    )
    assert rejected.result is not None
    assert rejected.result["status"] == "rejected"

    mod_perm = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "lobby.set_module_toggle_permission",
            "params": {"target_seat_id": "guest_gm", "enabled": True},
        },
    )
    assert mod_perm.result is not None
    assert mod_perm.result["can_toggle_campaign_modules"] is True

    sheet_perm = gw.handle_rpc_message(
        "guest_gm",
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "lobby.set_sheet_override_permission",
            "params": {"target_seat_id": guest_seat_id, "enabled": True},
        },
    )
    assert sheet_perm.result is not None
    assert sheet_perm.result["can_direct_edit_sheet"] is True

    peek = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "lobby.toggle_spoiler_peek",
            "params": {"enabled": True},
        },
    )
    assert peek.result is not None
    assert peek.result["spoiler_peek_enabled"] is True

    state_res = gw.handle_rpc_message(
        "hp_admin",
        {"jsonrpc": "2.0", "id": 13, "method": "session.get_state", "params": {"room_id": "hall"}},
    )
    assert state_res.result is not None
    assert state_res.result["view"] is not None

    # Player blocked from GM timeskip trigger; GM triggers prompt + interrupts cleanly.
    ts_deny = gw.handle_rpc_message(
        guest_seat_id,
        {
            "jsonrpc": "2.0",
            "id": 14,
            "method": "timeskip.gm_trigger",
            "params": {"room_id": "hall", "duration_seconds": 120},
        },
    )
    assert ts_deny.error is not None

    ts_prompt = gw.handle_rpc_message(
        "guest_gm",
        {
            "jsonrpc": "2.0",
            "id": 15,
            "method": "timeskip.gm_trigger",
            "params": {
                "room_id": "hall",
                "duration_seconds": 300,
                "prompt_players": True,
                "required_voter_seat_ids": [guest_seat_id],
            },
        },
    )
    assert ts_prompt.error is None

    ts_interrupt = gw.handle_rpc_message(
        "guest_gm",
        {
            "jsonrpc": "2.0",
            "id": 16,
            "method": "timeskip.interrupt",
            "params": {
                "room_id": "hall",
                "elapsed_before_interrupt": 45,
                "reason": "Patrol ambush",
            },
        },
    )
    assert ts_interrupt.error is None
    assert gw.engine.world_elapsed_seconds == 45

    # Disconnect / reconnect / kick / ban / revoke over JSON-RPC.
    disc = gw.handle_rpc_message(
        guest_seat_id,
        {
            "jsonrpc": "2.0",
            "id": 17,
            "method": "session.disconnect",
            "params": {"fallback_override": "follow_party_leader"},
        },
    )
    assert disc.result is not None
    assert disc.result["active"] is True

    reconn = gw.handle_rpc_message(
        guest_seat_id,
        {"jsonrpc": "2.0", "id": 18, "method": "session.reconnect"},
    )
    assert reconn.result is not None
    assert reconn.result["previous_handoff"] is not None

    kicked = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 19,
            "method": "lobby.kick_seat",
            "params": {"target_seat_id": guest_seat_id},
        },
    )
    assert kicked.result is not None
    assert kicked.result["kicked"] is True

    banned = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 20,
            "method": "lobby.ban_seat",
            "params": {"target_seat_id": guest_seat_id},
        },
    )
    assert banned.result is not None
    assert banned.result["banned"] is True

    revoked = gw.handle_rpc_message(
        "hp_admin",
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "lobby.revoke_invite",
            "params": {"invite_code": invite_code},
        },
    )
    assert revoked.result is not None
    assert revoked.result["revoked"] is True
