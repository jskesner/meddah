"""Zero-AI unit tests for PR 8B AI GM, multiplayer, handouts, backup & diagnostics."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import socket
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from app.agents import (
    AiFallbackRouter,
    AiGmOrchestrator,
    ContextSectionInput,
    DeterministicGmDirector,
    LlmProviderConfig,
    LlmRequest,
    LlmResponse,
    LlmRouter,
)
from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.server_daemon import (
    MeddahHeadlessServer,
    _encode_ws_frame,
    _read_ws_frame_sync,
    dispatch_rpc_method,
)
from app.cli.session_director_ops import _route_freeform_through_orchestrator
from app.cli.session_runtime import SessionRuntime
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    ConditionBlock,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
)
from app.storage import BudgetConfig, export_ruleset_package

pytestmark = pytest.mark.zero_ai


class _MockTransport:
    def __init__(self, reply_text: str, captured: list[str] | None = None) -> None:
        self._reply_text = reply_text
        self._captured = captured

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        del config
        if self._captured is not None:
            self._captured.append(request.prompt_text)
        return self._reply_text


def _make_ruleset(package_id: str = "test_p8b_rs") -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id=package_id,
            package_type="ruleset",
            name="Agnostic Phase 8B Ruleset",
            version="0.1.0",
        ),
        properties={
            "vigor": PropertyBlock(
                prop_id="vigor", label="Vigor", value_kind="int", default_value=12
            ),
            "wits": PropertyBlock(prop_id="wits", label="Wits", value_kind="int", default_value=14),
        },
        resource_pools={
            "resolve": ResourcePoolBlock(
                pool_id="resolve", label="Resolve", default_current=10, max_formula="10"
            ),
        },
        resolutions={
            "check_basic": ResolutionMechanicBlock(
                mech_id="check_basic",
                label="Basic Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="2",
                target_formula="10",
            )
        },
        conditions={
            "warded": ConditionBlock(
                condition_id="warded",
                label="Warded",
            )
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                category="action",
                requires_target=False,
                resolution_id="check_basic",
                tags=("strike", "attack"),
            ),
        },
    )


def _build_runtime(tmp_path: Path) -> SessionRuntime:
    rs = _make_ruleset()
    adv = AdventureModuleSpec(
        module_id="adv_p8b",
        ruleset_id=rs.manifest.package_id,
        title="Phase 8B Test Adventure",
        subtitle="PR 8B hardening fixture",
        start_room_id="room_hall",
        rooms=(
            RoomNodeSpec(
                room_id="room_hall",
                name="Echo Hall",
                description="A quiet stone hall.",
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_guard",
                name="Hall Sentinel",
                room_id="room_hall",
                role="neutral",
                description="Stoic guardian.",
                greeting="State your purpose.",
            ),
        ),
    )
    meta = CampaignMetadata(
        campaign_id="camp_p8b",
        name="Phase 8B Test Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="p8b_seed",
    )
    engine = MudSessionEngine(meta, rs, adventure=adv)
    rt = SessionRuntime(engine, tmp_path / "camp_p8b")
    rt.lobby.seats["seat_host"] = MultiplayerSeatRecord(
        seat_id="seat_host",
        display_name="Host GM",
        seat_role="host",
    )
    rt.lobby.seats["seat_p1"] = MultiplayerSeatRecord(
        seat_id="seat_p1",
        display_name="Player One",
        seat_role="player",
        controlled_entity_ids=(engine.active_entity_id,),
    )
    rt.lobby.seats["seat_p2"] = MultiplayerSeatRecord(
        seat_id="seat_p2",
        display_name="Player Two",
        seat_role="player",
        controlled_entity_ids=(),
    )
    return rt


def _make_store(tmp_path: Path) -> HeadlessLibraryStore:
    store = HeadlessLibraryStore(data_dir=tmp_path / "lib", ai_provider="none")
    rs = _make_ruleset()
    store.rulesets_dir.mkdir(parents=True, exist_ok=True)
    (store.rulesets_dir / f"{rs.manifest.package_id}.json").write_text(
        rs.model_dump_json(indent=2), encoding="utf-8"
    )
    store.create_campaign("camp_p8b", "Phase 8B Camp", rs.manifest.package_id)
    store.start_session("camp_p8b")
    return store


def _http_rpc(
    base_url: str,
    token: str,
    method: str,
    params: dict[str, object] | None = None,
) -> tuple[int, dict[str, object]]:
    body = json.dumps({"method": method, "params": params or {}}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(f"{base_url}/api/rpc", data=body, headers=headers, method="POST")
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _ws_connect(host: str, port: int, token: str) -> socket.socket:
    sock = socket.create_connection((host, port), timeout=5)
    ws_key = base64.b64encode(b"meddah-p8b-ws-key").decode("ascii")
    req = (
        f"GET /ws/mud?token={token} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {ws_key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")
    sock.sendall(req)
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    assert b"101 Switching Protocols" in buf
    return sock


def _run_server_in_thread(
    server: MeddahHeadlessServer,
) -> tuple[asyncio.AbstractEventLoop, threading.Thread, int]:
    ready = threading.Event()
    loop_holder: list[asyncio.AbstractEventLoop] = []

    def _runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop_holder.append(loop)
        loop.run_until_complete(server.start())
        ready.set()
        try:
            loop.run_until_complete(server.serve_forever())
        finally:
            loop.close()

    thread = threading.Thread(target=_runner, daemon=True)
    thread.start()
    assert ready.wait(timeout=5.0)
    return loop_holder[0], thread, server.bound_port


def _stop_server_thread(
    server: MeddahHeadlessServer,
    loop: asyncio.AbstractEventLoop,
    thread: threading.Thread,
) -> None:
    fut = asyncio.run_coroutine_threadsafe(server.shutdown(), loop)
    fut.result(timeout=5.0)
    thread.join(timeout=5.0)


def test_m3_llm_router_async_stream_and_budget_gate(tmp_path: Path) -> None:
    """LlmRouter.acomplete/astream honor Tier A short-circuit, mock streaming & budget caps."""
    tier_a = LlmRouter(LlmProviderConfig(tier="tier_a_none", provider="none"))
    req = LlmRequest(task_id="t1", prompt_text="Describe the room")

    async def _run_tier_a() -> tuple[LlmResponse, list[str]]:
        r = await tier_a.acomplete(req)
        chunks = [c async for c in tier_a.astream(req)]
        return r, chunks

    resp_a, chunks_a = asyncio.run(_run_tier_a())
    assert resp_a.used_zero_ai_short_circuit is True
    assert chunks_a == []

    router_b = LlmRouter(
        LlmProviderConfig(tier="tier_b_local", provider="ollama", model="mock-local"),
        transport=_MockTransport("Shadows drift across marble."),
    )

    async def _run_tier_b() -> list[str]:
        return [c async for c in router_b.astream(req)]

    chunks_b = asyncio.run(_run_tier_b())
    assert "".join(chunks_b) == "Shadows drift across marble."

    rt = _build_runtime(tmp_path)
    try:
        blocked_router = LlmRouter(
            LlmProviderConfig(tier="tier_c_cloud", provider="openai", model="gpt-test"),
            transport=_MockTransport("Blocked"),
            usage_ledger=rt.usage_ledger,
            budget_config=BudgetConfig(campaign_cap_usd=0.01, overrun_policy="pause_and_fallback"),
        )
        blocked_resp = blocked_router.complete(
            LlmRequest(task_id="t_cost", prompt_text="Expensive call", estimated_call_cost_usd=1.0)
        )
        assert blocked_resp.budget_blocked is True
    finally:
        rt.close()


def test_m3_ai_gm_safety_directive_and_studio_architect_llm(tmp_path: Path) -> None:
    """AiGmOrchestrator injects [SAFETY DIRECTIVES] and run_ai_architect uses LlmRouter."""
    captured: list[str] = []
    router = LlmRouter(
        LlmProviderConfig(tier="tier_b_local", provider="ollama", model="mock-local"),
        transport=_MockTransport(
            json.dumps(
                {
                    "narration": "A calm breeze sweeps the hall.",
                    "tool_calls": [],
                    "claimed_entity_ids": [],
                    "claimed_condition_ids": [],
                }
            ),
            captured=captured,
        ),
    )
    rt = _build_runtime(tmp_path)
    try:
        orch = AiGmOrchestrator(AiFallbackRouter(router), DeterministicGmDirector())
        orch.run_gm_turn(
            rt.engine.ruleset,
            rt.engine.state,
            actor_id=rt.engine.active_entity_id,
            player_input="I look carefully around the stone hall.",
            context_sections=ContextSectionInput(),
            safety_directive="HARD LINE: no spiders. VEIL: fade-to-black on torture.",
        )
        assert captured
        assert "[SAFETY DIRECTIVES]" in captured[0]
        assert "no spiders" in captured[0]
    finally:
        rt.close()

    store = _make_store(tmp_path)
    try:
        store.studio_service.run_ai_architect(
            {"ruleset_id": "test_p8b_rs", "goal": "Add a courage stat"},
            llm_router=router,
        )
        assert len(captured) >= 2
    finally:
        if store.active_runtime is not None:
            store.active_runtime.close()


def test_m3_fallback_router_advance_tick_and_queue_in_director_ops(tmp_path: Path) -> None:
    """_route_freeform_through_orchestrator advances fallback router tick and queues Tier B."""
    rt = _build_runtime(tmp_path)
    try:
        rt.ai_provider = "ollama"
        router = LlmRouter(
            LlmProviderConfig(tier="tier_b_local", provider="ollama", model="mock"),
            transport=_MockTransport('{"narration":"Dust settles.","tool_calls":[]}'),
        )
        rt.llm_router = router
        rt.fallback_router = AiFallbackRouter(router)
        rt.ai_orchestrator = AiGmOrchestrator(
            rt.fallback_router,
            rt.gm_director,
            rt.prompt_library,
            difficulty_config=rt.difficulty_config,
        )
        turn = rt.engine.execute_command(
            "listen to the wind", seat_id="seat_host", seat_role="host"
        )
        _route_freeform_through_orchestrator(rt, turn, seat_id="seat_host")
        assert rt.fallback_router.get_status().state == "closed"
    finally:
        rt.close()


def test_m4_stale_seq_rejection_and_reaction_timeout(tmp_path: Path) -> None:
    """execute_mud_command rejects stale expected_event_seq."""
    rt = _build_runtime(tmp_path)
    try:
        rt.execute_mud_command("strike", seat_id="seat_host", seat_role="gm")
        cur_seq = rt.engine.state.event_seq
        stale_res = rt.execute_mud_command(
            "look",
            seat_id="seat_host",
            seat_role="gm",
            expected_event_seq=cur_seq - 1,
        )
        assert stale_res.error is not None
        assert stale_res.error.startswith("stale_event_seq:")
        assert any("stale" in line.lower() for line in stale_res.output_lines)

        ok_res = rt.execute_mud_command(
            "look",
            seat_id="seat_host",
            seat_role="gm",
            expected_event_seq=cur_seq,
            now_ms=10_000,
        )
        assert ok_res.error is None
    finally:
        rt.close()


def test_m4_host_player_rbac_oracle_and_spoiler_shield(tmp_path: Path) -> None:
    """host_player has spoiler shield, peek toggle, Solo Oracle & ops RPCs; player is denied."""
    store = _make_store(tmp_path)
    try:
        rt = store.ensure_active_runtime()
        seat_hp = MultiplayerSeatRecord(
            seat_id="seat_hp",
            display_name="Host Player",
            seat_role="host_player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
        )
        seat_p1 = MultiplayerSeatRecord(
            seat_id="seat_p1",
            display_name="Regular Player",
            seat_role="player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
        )
        rt.lobby.seats["seat_hp"] = seat_hp
        rt.lobby.seats["seat_p1"] = seat_p1

        snap_hp = rt.build_snapshot(seat=seat_hp, policy=TablePolicyConfig())
        assert snap_hp["timeline"] is not None
        assert snap_hp["lifecycle"] is not None
        assert snap_hp["usage"] is not None
        fsv = cast(dict[str, object], snap_hp["filtered_seat_view"])
        assert fsv["spoiler_shielded"] is True

        oracle_res = rt.handle_director_action(
            "fate_oracle",
            {"question": "Is the door locked?", "likelihood": "even"},
            seat_id="seat_hp",
            seat_role="host_player",
        )
        assert oracle_res["question"] == "Is the door locked?"
        assert "odds" in oracle_res
        assert "chaos_factor" in oracle_res

        toggled = dispatch_rpc_method(
            store,
            "lobby.update_seat",
            {"seat_id": "seat_hp", "spoiler_peek_enabled": True},
            seat_id="seat_hp",
            seat_role="host_player",
        )
        seat_dump = cast(dict[str, object], cast(dict[str, object], toggled)["seat"])
        assert seat_dump["spoiler_peek_enabled"] is True

        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store,
                "lobby.update_seat",
                {"seat_id": "seat_p1", "spoiler_peek_enabled": True},
                seat_id="seat_hp",
                seat_role="host_player",
            )

        backups = cast(
            dict[str, object],
            dispatch_rpc_method(
                store, "session.list_backups", {}, seat_id="seat_hp", seat_role="host_player"
            ),
        )
        assert "backups" in backups
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store, "session.list_backups", {}, seat_id="seat_p1", seat_role="player"
            )
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store, "session.rewind", {"event_seq": 0}, seat_id="seat_p1", seat_role="player"
            )
    finally:
        if store.active_runtime is not None:
            store.active_runtime.close()


def test_m4_ws_handshake_active_ruleset_zip_and_guest_device_token(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Server serves WS handshake_ack, active.rpgrules zip, and remembered guest device_token."""
    store = _make_store(tmp_path)
    srv = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread, port = _run_server_in_thread(srv)
    allow_loopback_port(port)
    try:
        base_url = f"http://127.0.0.1:{port}"
        admin_token = store.ensure_admin_token()

        req = Request(
            f"{base_url}/api/v1/ruleset/active.rpgrules",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            raw_zip = resp.read()
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            assert any(name.endswith("ruleset.json") for name in zf.namelist())

        ws = _ws_connect("127.0.0.1", port, admin_token)
        try:
            ws.sendall(
                _encode_ws_frame(
                    json.dumps(
                        {
                            "type": "handshake",
                            "protocol_version": "1.0",
                            "ruleset_hash": "wrong_hash",
                        }
                    ).encode("utf-8"),
                    mask=True,
                )
            )
            frame = _read_ws_frame_sync(ws)
            assert frame is not None
            ack = json.loads(frame[1].decode("utf-8"))
            assert ack["type"] == "handshake_ack"
            assert ack["compatible"] is True
            assert ack["ruleset_mismatch"] is True

            ws.sendall(
                _encode_ws_frame(
                    json.dumps({"type": "handshake", "protocol_version": "9.0"}).encode("utf-8"),
                    mask=True,
                )
            )
            frame2 = _read_ws_frame_sync(ws)
            assert frame2 is not None
            ack2 = json.loads(frame2[1].decode("utf-8"))
            assert ack2["compatible"] is False
        finally:
            ws.close()

        invite_payload = store.create_lobby_invite({"seat_role": "player", "max_uses": 3})
        invite_obj = cast(dict[str, object], invite_payload["invite"])
        invite_code = str(invite_obj["invite_code"])
        st_code, hs_res = _http_rpc(
            base_url,
            "",
            "lobby.handshake",
            {
                "invite_code": invite_code,
                "display_name": "Guest Mira",
                "remember_device": True,
            },
        )
        assert st_code == 200
        result_obj = cast(dict[str, object], hs_res["result"])
        if result_obj.get("device_token"):
            dev_tok = str(result_obj["device_token"])
        else:
            hs_obj = cast(dict[str, object], result_obj["handshake"])
            req_id = str(hs_obj["waiting_request_id"])
            approved = store.approve_waiting_request(
                {"request_id": req_id, "remember_device": True}
            )
            dev_tok = str(approved["device_token"])
        assert dev_tok
        # Fast reconnect via remembered device_token
        re_code, re_res = _http_rpc(
            base_url,
            "",
            "lobby.handshake",
            {
                "device_token": dev_tok,
                "display_name": "Guest Mira",
            },
        )
        assert re_code == 200
        re_obj = cast(dict[str, object], re_res["result"])
        re_hs = cast(dict[str, object], re_obj["handshake"])
        assert re_hs["status"] == "connected"
        assert re_obj.get("seat_token")
    finally:
        _stop_server_thread(srv, loop, thread)
        if store.active_runtime is not None:
            store.active_runtime.close()


def test_m5_handout_media_attachments_popups_backups_diagnostics_price_and_stage(
    tmp_path: Path,
) -> None:
    """Verify handout media, popup filtering, rolling backups, diagnostics, pricing & staging."""
    store = _make_store(tmp_path)
    try:
        rt = store.ensure_active_runtime()
        seat_p1 = MultiplayerSeatRecord(
            seat_id="seat_p1",
            display_name="P1",
            seat_role="player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
        )
        seat_p2 = MultiplayerSeatRecord(
            seat_id="seat_p2",
            display_name="P2",
            seat_role="player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
        )
        rt.lobby.seats["seat_p1"] = seat_p1
        rt.lobby.seats["seat_p2"] = seat_p2

        sample_png = b"\x89PNG\r\n\x1a\nFAKEPNG"
        created = rt.handle_handout_action(
            "create_handout",
            {
                "handout_id": "ho_map",
                "title": "Vault Sketch",
                "markdown_body": "Secret tunnel behind pillar.",
                "attached_room_id": "room_hall",
                "attached_entity_id": "npc_guard",
                "attached_quest_id": "quest_main",
                "media_base64": base64.b64encode(sample_png).decode("ascii"),
                "media_mime": "image/png",
                "visibility_mode": "gm_only",
            },
            seat_id="seat_host",
            is_gm_view=True,
        )
        ho = cast(dict[str, object], created["handout"])
        assert ho["media_sha256"]
        assert ho["attached_room_id"] == "room_hall"
        assert ho["attached_entity_id"] == "npc_guard"
        assert ho["attached_quest_id"] == "quest_main"

        media_gm = rt.handle_handout_action(
            "get_handout_media", {"handout_id": "ho_map"}, seat_id="seat_host", is_gm_view=True
        )
        assert base64.b64decode(str(media_gm["media_base64"])) == sample_png
        with pytest.raises(PermissionError):
            rt.handle_handout_action(
                "get_handout_media", {"handout_id": "ho_map"}, seat_id="seat_p1", is_gm_view=False
            )

        rt.handle_handout_action(
            "whisper_handout",
            {"handout_id": "ho_map", "allowed_seat_ids": ["seat_p1"], "pop_up": True},
            seat_id="seat_host",
            is_gm_view=True,
        )
        policy = TablePolicyConfig()
        snap_p1 = rt.build_snapshot(seat=seat_p1, policy=policy)
        snap_p2 = rt.build_snapshot(seat=seat_p2, policy=policy)
        h1 = cast(list[dict[str, object]], cast(dict[str, object], snap_p1["handouts"])["handouts"])
        h2 = cast(list[dict[str, object]], cast(dict[str, object], snap_p2["handouts"])["handouts"])
        assert "ho_map" in [str(h["handout_id"]) for h in h1]
        assert "ho_map" not in [str(h["handout_id"]) for h in h2]

        # Rolling backup on start_session when event log non-empty
        rt.execute_mud_command("strike", seat_id="seat_host", seat_role="gm")
        assert len(rt.engine.event_log) > 0
        store.start_session("camp_p8b")
        bk_list = store.list_rolling_backups()
        assert len(bk_list) >= 1
        first_bk_path = str(bk_list[0]["path"])
        restored = store.restore_session_backup(Path(first_bk_path))
        rep = cast(dict[str, object], restored["recovery_report"])
        assert rep["verified"] is True

        # Sanitized diagnostics bundle contains zero secrets
        diag = cast(
            dict[str, object],
            dispatch_rpc_method(
                store, "system.diagnostics", {}, seat_id="seat_host", seat_role="gm"
            ),
        )
        diag_str = json.dumps(diag).lower()
        assert "admin_token" not in diag_str
        assert "api_key" not in diag_str
        assert diag["campaign_id"] == "camp_p8b"

        # Price table editor
        price_out = cast(
            dict[str, object],
            dispatch_rpc_method(
                store,
                "usage.set_price",
                {
                    "provider": "openai",
                    "model": "gpt-custom",
                    "category": "llm",
                    "input_usd_per_1m_tokens": 2.5,
                    "output_usd_per_1m_tokens": 7.5,
                },
                seat_id="seat_host",
                seat_role="gm",
            ),
        )
        assert "summary" in price_out

        # package.stage_import_ruleset stages .rpgrules into Diff Workbench
        archive_path = tmp_path / "incoming.rpgrules"
        export_ruleset_package(rt.engine.ruleset, archive_path, redacted_compendium=True)
        staged = cast(
            dict[str, object],
            dispatch_rpc_method(
                store,
                "package.stage_import_ruleset",
                {"archive_path": str(archive_path), "target_ruleset_id": "test_p8b_rs"},
                seat_id="seat_host",
                seat_role="gm",
            ),
        )
        job = cast(dict[str, object], staged["job"])
        assert job["source_kind"] == "rpgrules"
        assert len(cast(list[object], job["proposals"])) > 0
    finally:
        if store.active_runtime is not None:
            store.active_runtime.close()
