"""End-to-end Phase 5 live wiring tests (G5.1-G5.4: WS push, split-party, safety, media)."""

from __future__ import annotations

import asyncio
import io
import json
import threading
import urllib.error
from pathlib import Path
from typing import cast

import pytest

from app.cli import (
    HeadlessLibraryStore,
    HeadlessRpcClient,
    MeddahHeadlessServer,
    WsMudClient,
)
from app.cli.server_daemon import _read_ws_frame_sync, dispatch_rpc_method
from app.cli.tunnel_manager import TunnelProcessManager
from app.media import GpuInventorySpec

pytestmark = pytest.mark.zero_ai


def _start_server_thread(
    server: MeddahHeadlessServer,
) -> tuple[asyncio.AbstractEventLoop, threading.Thread]:
    ready_evt = threading.Event()
    loop_holder: list[asyncio.AbstractEventLoop] = []

    def _runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop_holder.append(loop)
        loop.run_until_complete(server.start())
        ready_evt.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    assert ready_evt.wait(timeout=5.0)
    return loop_holder[0], thread


def _stop_server_thread(
    server: MeddahHeadlessServer,
    loop: asyncio.AbstractEventLoop,
    thread: threading.Thread,
) -> None:
    fut = asyncio.run_coroutine_threadsafe(server.shutdown(), loop)
    fut.result(timeout=5.0)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5.0)


def _seed_ruleset_file(tmp_path: Path, rs_dict: dict[str, object], name: str) -> Path:
    dest = tmp_path / f"{name}.json"
    dest.write_text(json.dumps(rs_dict, indent=2), encoding="utf-8")
    return dest


def _read_ws_json(ws: WsMudClient, timeout: float = 2.0) -> dict[str, object]:
    assert ws._sock is not None
    ws._sock.settimeout(timeout)
    frame = _read_ws_frame_sync(ws._sock)
    assert frame is not None
    opcode, data = frame
    assert opcode == 0x1
    return cast(dict[str, object], json.loads(data.decode("utf-8")))


def test_g5_multiplayer_ws_push_split_party_delay_tunnel_safety_and_media(
    tmp_path: Path,
    allow_loopback_port,
) -> None:
    """Verify G5.1-G5.4 end-to-end through HeadlessLibraryStore, server_daemon, and runtime."""
    data_dir = tmp_path / "meddah_p5_data"
    store = HeadlessLibraryStore(data_dir)
    admin_tok = store.ensure_admin_token()

    # Custom mock tunnel spawner for deterministic offline test
    class _FakeProc:
        pid = 42424

        def __init__(self) -> None:
            self.stdout = io.StringIO(
                "INF | +------------------------------------------------------------+\n"
                "INF | Your quick Tunnel has been created! Visit it at:\n"
                "INF | https://meddah-demo.trycloudflare.com\n"
            )
            self.stderr = io.StringIO("")
            self.terminated = False

        def poll(self) -> int | None:
            return 0 if self.terminated else None

        def terminate(self) -> None:
            self.terminated = True

        def kill(self) -> None:
            self.terminated = True

        def wait(self, timeout: float | None = None) -> int:
            _ = timeout
            return 0

    store.tunnel_manager = TunnelProcessManager(
        spawner=lambda argv: _FakeProc(),
        startup_timeout_seconds=1.0,
    )

    sandbox_rs_dict = cast(
        dict[str, object],
        store.studio_service.run_wizard(
            {
                "package_id": "p5_sandbox",
                "name": "Phase 5 Sandbox Rules",
                "paradigm": "roll_over",
                "flow_mode": "round_initiative",
                "creation_paradigm": "point_buy",
                "save_to_library": True,
            }
        )["ruleset"],
    )
    rs_file = _seed_ruleset_file(tmp_path, sandbox_rs_dict, "p5_sandbox")
    store.create_campaign("p5_camp", "Phase 5 Live Campaign", str(rs_file))
    store.start_session("p5_camp")

    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread = _start_server_thread(server)
    allow_loopback_port(server.bound_port)
    base_url = f"http://127.0.0.1:{server.bound_port}"

    try:
        gm_rpc = HeadlessRpcClient(server_url=base_url, token=admin_tok)

        # G5.2: 1-Click Tunnel start & stop updates Lobby ConnectionTierConfig
        tun_start = cast(
            dict[str, object],
            gm_rpc.call("lobby.start_tunnel", {"tunnel_provider": "cloudflare_tunnel"}),
        )
        tun_info = cast(dict[str, object], tun_start["tunnel"])
        assert tun_info["status"] == "running"
        assert tun_info["public_url"] == "https://meddah-demo.trycloudflare.com"
        lobby_conn = cast(
            dict[str, object], cast(dict[str, object], tun_start["lobby"])["connection"]
        )
        assert lobby_conn["public_url"] == "https://meddah-demo.trycloudflare.com"

        # G5.1: Create invite & admit 2 distinct players (auto-spawning separate PC entities!)
        inv = cast(
            dict[str, object],
            gm_rpc.call("lobby.create_invite", {"seat_role": "player", "max_uses": 5}),
        )
        inv_code = str(cast(dict[str, object], inv["invite"])["invite_code"])
        gm_rpc.call(
            "lobby.configure", {"require_waiting_room": True, "spectator_delay_seconds": 30}
        )

        hs1 = cast(
            dict[str, object],
            gm_rpc.call(
                "lobby.handshake",
                {"invite_code": inv_code, "display_name": "Alice Ranger"},
            ),
        )
        req1 = str(cast(dict[str, object], hs1["handshake"])["waiting_request_id"])
        adm1 = cast(dict[str, object], gm_rpc.call("lobby.approve_request", {"request_id": req1}))
        seat1_id = str(cast(dict[str, object], adm1["seat"])["seat_id"])
        seat1_tok = str(adm1["seat_token"])
        seat1_ents = cast(list[str], cast(dict[str, object], adm1["seat"])["controlled_entity_ids"])
        assert len(seat1_ents) == 1
        assert seat1_ents[0] != "pc_lead"

        hs2 = cast(
            dict[str, object],
            gm_rpc.call(
                "lobby.handshake",
                {"invite_code": inv_code, "display_name": "Bram Scholar"},
            ),
        )
        req2 = str(cast(dict[str, object], hs2["handshake"])["waiting_request_id"])
        adm2 = cast(dict[str, object], gm_rpc.call("lobby.approve_request", {"request_id": req2}))
        seat2_tok = str(adm2["seat_token"])
        seat2_ents = cast(list[str], cast(dict[str, object], adm2["seat"])["controlled_entity_ids"])
        assert len(seat2_ents) == 1
        assert seat2_ents[0] != seat1_ents[0]

        p1_rpc = HeadlessRpcClient(server_url=base_url, token=seat1_tok)
        p2_rpc = HeadlessRpcClient(server_url=base_url, token=seat2_tok)

        # Move Seat 1 down into sandbox_lower while Seat 2 stays in sandbox_origin (split party!)
        move_p1 = cast(dict[str, object], p1_rpc.call("mud.command", {"command": "down"}))
        assert move_p1["current_room_id"] == "sandbox_lower"
        room_a = str(move_p1["current_room_id"])

        snap1 = cast(dict[str, object], p1_rpc.call("session.snapshot"))
        snap2 = cast(dict[str, object], p2_rpc.call("session.snapshot"))
        assert cast(dict[str, object], snap1["character"])["entity_id"] == seat1_ents[0]
        assert cast(dict[str, object], snap2["character"])["entity_id"] == seat2_ents[0]
        assert cast(dict[str, object], snap1["campaign"])["active_room_id"] == room_a
        assert cast(dict[str, object], snap2["campaign"])["active_room_id"] == "sandbox_origin"

        # Verify split-party chronicle isolation: Room A action is absent from Seat 2's snapshot
        p1_rpc.call("mud.command", {"command": "say Secret whisper in northern hall"})
        snap2_after = cast(dict[str, object], p2_rpc.call("session.snapshot"))
        p2_texts = [
            str(m["text"])
            for m in cast(
                list[dict[str, object]], cast(dict[str, object], snap2_after["mud"])["logs"]
            )
        ]
        assert not any("Secret whisper in northern hall" in t for t in p2_texts)

        # G5.1 Real-time WebSocket broadcast push & room filtering
        ws_gm = WsMudClient(base_url, token=admin_tok)
        ws_p1 = WsMudClient(base_url, token=seat1_tok)
        ws_p2 = WsMudClient(base_url, token=seat2_tok)
        ws_gm.connect()
        ws_p1.connect()
        ws_p2.connect()
        try:
            # P1 acts in Room A while P2 remains in sandbox_origin; GM receives Room A push.
            turn_gm_read = ws_p1.send_command("say Signal from room A")
            assert any("Signal from room A" in ln for ln in turn_gm_read.output_lines)

            gm_pushed = _read_ws_json(ws_gm)
            assert gm_pushed["type"] == "mud_turn"
            assert gm_pushed["room_id"] == room_a

            # HTTP RPC mutation on P2 broadcasts snapshot_updated to GM
            p2_rpc.call("mud.command", {"command": "look"})
            gm_http_push = _read_ws_json(ws_gm)
            assert gm_http_push["type"] == "snapshot_updated"
            assert gm_http_push["method"] == "mud.command"

            # Verify P2 (in sandbox_origin) did NOT receive Room A's mud_turn!
            p2_rpc.call("mud.command", {"command": "look"})
            p2_ws_msg = _read_ws_json(ws_p2)
            assert p2_ws_msg["type"] == "snapshot_updated"
            assert p2_ws_msg["room_id"] == "sandbox_origin"
        finally:
            ws_p1.close()
            ws_p2.close()
            ws_gm.close()

        # Closing P1 WS triggers SplitPartyEngine disconnect handoff cleanly
        mp_status = cast(dict[str, object], gm_rpc.call("multiplayer.status"))
        assert len(cast(list[object], mp_status["handoffs"])) >= 1
        rec_p1 = cast(
            dict[str, object],
            gm_rpc.call("multiplayer.reconnect_seat", {"seat_id": seat1_id}),
        )
        assert rec_p1["seat_id"] == seat1_id
        assert rec_p1["view"] is not None

        # G5.2 Spectator delay buffer gating
        spec_inv = cast(
            dict[str, object],
            gm_rpc.call("lobby.create_invite", {"seat_role": "spectator", "max_uses": 2}),
        )
        spec_code = str(cast(dict[str, object], spec_inv["invite"])["invite_code"])
        spec_hs = cast(
            dict[str, object],
            gm_rpc.call("lobby.handshake", {"invite_code": spec_code, "display_name": "Viewer"}),
        )
        spec_req = str(cast(dict[str, object], spec_hs["handshake"])["waiting_request_id"])
        spec_adm = cast(
            dict[str, object], gm_rpc.call("lobby.approve_request", {"request_id": spec_req})
        )
        spec_tok = str(spec_adm["seat_token"])
        spec_rpc = HeadlessRpcClient(server_url=base_url, token=spec_tok)

        spec_early = cast(dict[str, object], spec_rpc.call("session.snapshot", {"now_ms": 1000}))
        assert cast(dict[str, object], spec_early["multiplayer"])["spectator_buffering"] is True
        assert cast(dict[str, object], spec_early["mud"])["logs"] == []

        spec_later = cast(dict[str, object], spec_rpc.call("session.snapshot", {"now_ms": 35000}))
        assert cast(dict[str, object], spec_later["multiplayer"])["spectator_buffering"] is False
        assert len(cast(list[object], cast(dict[str, object], spec_later["mud"])["logs"])) >= 1

        # G5.3 Anonymous Multi-Seat Lines & Veils + X-Card Pause/Rewind & RBAC
        p1_rpc.call(
            "safety.action",
            {
                "action": "update_contract",
                "rating_axes": {"horror_dread": 1},
                "lines": ["spiders"],
                "veils": ["torture"],
            },
        )
        merged_res = cast(
            dict[str, object],
            p2_rpc.call(
                "safety.action",
                {
                    "action": "update_contract",
                    "rating_axes": {"combat_gore": 0},
                    "lines": ["body_horror"],
                    "veils": ["public_humiliation"],
                },
            ),
        )
        assert int(cast(int, merged_res["merged_seat_count"])) == 2
        assert set(cast(list[str], merged_res["lines"])) == {"spiders", "body_horror"}
        assert set(cast(list[str], merged_res["veils"])) == {"torture", "public_humiliation"}

        xc = cast(
            dict[str, object],
            p1_rpc.call(
                "safety.action",
                {"action": "trigger_xcard", "mode": "pause_and_rewrite", "anonymous": True},
            ),
        )
        assert xc["paused"] is True
        snap_paused = cast(dict[str, object], gm_rpc.call("session.snapshot"))
        pause_obj = cast(
            dict[str, object],
            cast(dict[str, object], snap_paused["safety"])["active_xcard_pause"],
        )
        assert pause_obj["paused"] is True
        cue_obj = cast(
            dict[str, object],
            cast(dict[str, object], snap_paused["media"])["audio_cue"],
        )
        assert cue_obj["mood"] == "silence"

        # Player cannot resolve X-Card pause
        with pytest.raises((RuntimeError, urllib.error.HTTPError)):
            p1_rpc.call("safety.action", {"action": "resolve_xcard", "rewind": True})
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store,
                "safety.action",
                {"action": "resolve_xcard", "rewind": False},
                seat_id=seat1_id,
                seat_role="player",
            )

        gm_resolved = cast(
            dict[str, object],
            gm_rpc.call("safety.action", {"action": "resolve_xcard", "rewind": True}),
        )
        assert gm_resolved["paused"] is False

        # G5.4 Progressive Image Cache, TTS, AudioDirector & GPU Hardware + RBAC
        media_status = cast(dict[str, object], gm_rpc.call("media.action", {"action": "status"}))
        gpu_inv = GpuInventorySpec.model_validate(media_status["gpu_inventory"])
        assert gpu_inv.cpu_cores >= 1

        gm_rpc.call("media.action", {"action": "set_tts_mode", "backend": "retro_mud_blip"})
        gm_rpc.call("mud.command", {"command": "look"})
        media_snap = cast(dict[str, object], gm_rpc.call("session.snapshot"))["media"]
        media_dict = cast(dict[str, object], media_snap)
        cache_stats = cast(dict[str, object], media_dict["cache_stats"])
        assert int(str(cache_stats["asset_count"])) >= 2
        assert media_dict["last_tts"] is not None
        assert (
            len(cast(list[object], cast(dict[str, object], media_dict["last_tts"])["audio_cues"]))
            >= 1
        )

        # Player can toggle local TTS mode, but cannot force GM audio mood
        p1_rpc.call("media.action", {"action": "set_tts_mode", "backend": "silent_subtitle"})
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store,
                "media.action",
                {"action": "transition_mood", "mood": "combat_boss"},
                seat_id=seat1_id,
                seat_role="player",
            )
        mood_res = cast(
            dict[str, object],
            gm_rpc.call("media.action", {"action": "transition_mood", "mood": "combat_boss"}),
        )
        assert cast(dict[str, object], mood_res["audio_cue"])["mood"] == "combat_boss"

        tun_stop = cast(dict[str, object], gm_rpc.call("lobby.stop_tunnel"))
        assert cast(dict[str, object], tun_stop["tunnel"])["status"] == "stopped"
    finally:
        _stop_server_thread(server, loop, thread)


def test_tunnel_manager_reports_missing_binary_cleanly() -> None:
    """TunnelProcessManager returns a structured non-raising error if binary is unavailable."""
    mgr = TunnelProcessManager(
        spawner=lambda argv: (_ for _ in ()).throw(FileNotFoundError(f"missing {argv[0]}")),
    )
    st = mgr.start(
        "custom", custom_command=("nonexistent-tunnel-bin", "--url", "http://127.0.0.1:8765")
    )
    assert st["status"] == "error"
    assert st["public_url"] is None
    assert "nonexistent-tunnel-bin" in str(st["error"])
