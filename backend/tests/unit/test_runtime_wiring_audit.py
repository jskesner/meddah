"""Permanent anti-stranded-module AST audit & unified runtime/multiplayer E2E tests."""

from __future__ import annotations

import ast
import contextlib
import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from app.cli import HeadlessLibraryStore, HeadlessRpcClient, MeddahHeadlessServer
from tests.unit.test_cli_server_and_admin import _start_server_thread, _stop_server_thread

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_all_layer0_to_layer3_packages_wired_into_cli_runtime() -> None:
    """Fail CI immediately if any core Layer 0-3 backend package is stranded from app.cli."""
    cli_dir = REPO_ROOT / "backend" / "app" / "cli"
    imported_roots: set[str] = set()
    for py_file in sorted(cli_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
                parts = node.module.split(".")
                imported_roots.add(".".join(parts[:2]))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app."):
                        parts = alias.name.split(".")
                        imported_roots.add(".".join(parts[:2]))

    expected_packages = {
        "app.ruleset_vm",
        "app.mud_parser",
        "app.storage",
        "app.world_gen",
        "app.ingestion",
        "app.agents",
        "app.multiplayer",
        "app.vtt",
        "app.safety",
        "app.media",
    }
    missing = sorted(expected_packages - imported_roots)
    assert not missing, f"Stranded backend packages not wired into app.cli: {missing}"


def test_headless_server_unified_runtime_and_phase5a_multiplayer(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Exercise all Layer 0-3 engines & Phase 5A multiplayer live over HTTP/RPC."""
    data_dir = tmp_path / "data"
    store = HeadlessLibraryStore(data_dir, server_mode="table", ai_provider="none")
    admin_token = store.ensure_admin_token()
    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread = _start_server_thread(server)
    allow_loopback_port(server.bound_port)
    base_url = f"http://127.0.0.1:{server.bound_port}"
    gm_rpc = HeadlessRpcClient(server_url=base_url, token=admin_token)

    try:
        # 1. Health, CORS preflight & bootstrap
        with urllib.request.urlopen(f"{base_url}/api/health", timeout=5.0) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        assert health["version"] == "0.6.0"

        conn = http.client.HTTPConnection("127.0.0.1", server.bound_port, timeout=5.0)
        conn.request("OPTIONS", "/api/rpc")
        opt_resp = conn.getresponse()
        assert opt_resp.status == 204
        assert opt_resp.getheader("Access-Control-Allow-Origin") == "*"
        conn.close()

        # 2. GPU check + campaign create & start
        gpu_info = cast(dict[str, object], gm_rpc.call("system.gpu_check"))
        assert "allocation_plan" in gpu_info

        gm_rpc.call(
            "campaign.create",
            {
                "campaign_id": "ashfall_e2e",
                "name": "Ashfall Live",
                "ruleset": "classic_d20_fantasy",
            },
        )
        gm_rpc.call("session.start", {"campaign_id": "ashfall_e2e"})

        # 3. MUD turn -> Chronicle/Deed/VTT sync + full snapshot
        gm_rpc.call("mud.command", {"command": "look"})
        gm_snap = cast(dict[str, object], gm_rpc.call("session.snapshot"))
        assert "<svg" in str(cast(dict[str, object], gm_snap["character"])["portrait_svg"])
        assert "<svg" in str(cast(dict[str, object], gm_snap["media"])["scene_card_svg"])
        assert cast(dict[str, object], gm_snap["studios"])["ruleset_id"] == "classic_d20_fantasy"

        # 4. VTT actions (caliper rescale, GM-only pin, AoE)
        scale_res = cast(
            dict[str, object],
            gm_rpc.call(
                "vtt.action",
                {
                    "action": "caliper_rescale",
                    "x1": 1,
                    "y1": 2,
                    "x2": 3,
                    "y2": 2,
                    "known_distance": 20,
                    "distance_unit": "m",
                },
            ),
        )
        assert cast(dict[str, object], scale_res["scale"])["cell_distance"] == 10.0

        gm_rpc.call(
            "vtt.action",
            {
                "action": "add_annotation",
                "x": 2,
                "y": 3,
                "label": "GM Trap Secret",
                "gm_only": True,
            },
        )
        aoe_res = cast(
            dict[str, object],
            gm_rpc.call(
                "vtt.action",
                {
                    "action": "evaluate_aoe",
                    "shape": "circle",
                    "origin_x": 1,
                    "origin_y": 2,
                    "radius": 3,
                },
            ),
        )
        assert "pc_lead" in cast(list[str], aoe_res["hit_token_ids"])

        # 5. Sheet actions (SHEET_OVERRIDE, disguise, reaction policy, roll-bypass)
        gm_rpc.call(
            "sheet.action",
            {"action": "sheet_override", "property_overrides": {"might": 18}, "reason": "gm_boon"},
        )
        # Golden Rule #4 dormancy: classic_d20_fantasy does not declare covert_ops/disguise
        with pytest.raises(RuntimeError, match="dormant"):
            gm_rpc.call(
                "sheet.action",
                {
                    "action": "don_disguise",
                    "preset_id": "acolyte",
                    "apparent_name": "Brother Corvus",
                },
            )
        gm_rpc.call(
            "sheet.action",
            {
                "action": "set_reaction_policy",
                "capability_id": "ward_shield",
                "policy": "smart_ask",
            },
        )
        bypass_res = cast(
            dict[str, object],
            gm_rpc.call("sheet.action", {"action": "toggle_roll_bypass"}),
        )
        assert bypass_res["disable_player_facing_rolls"] is True

        # 6. Handout & Chronicle FTS5 Export
        md_exp = cast(
            dict[str, object],
            gm_rpc.call("handout.action", {"action": "export_chronicle", "format": "markdown"}),
        )
        assert "Ashfall" in str(md_exp["content"])
        search_res = cast(
            dict[str, object],
            gm_rpc.call("handout.action", {"action": "search_chronicle", "query": "courtyard"}),
        )
        assert "entries" in search_res

        # 7. Director (Fate Oracle, Meaning Table, Consistency Linter, Session Recap, Time-Skip)
        oracle = cast(
            dict[str, object],
            gm_rpc.call(
                "director.action", {"action": "fate_oracle", "question": "Is the door barred?"}
            ),
        )
        assert "verdict" in oracle
        meaning = cast(
            dict[str, object],
            gm_rpc.call("director.action", {"action": "meaning_table"}),
        )
        assert "action" in meaning
        assert "theme" in meaning
        lint = cast(
            dict[str, object],
            gm_rpc.call("director.action", {"action": "run_linter"}),
        )
        assert "ruleset_diagnostics" in lint
        recap = cast(
            dict[str, object],
            gm_rpc.call("director.action", {"action": "session_recap"}),
        )
        assert "Ashfall" in str(recap["recap"])

        # 8. Studios (Custom command, execute custom command, CoW World room + bake, balance sim)
        cmd_reg = cast(
            dict[str, object],
            gm_rpc.call(
                "studio.action",
                {"action": "register_custom_command", "verb": "salute_warden"},
            ),
        )
        assert cmd_reg["registered"] == "salute_warden"
        cmd_exec = cast(
            dict[str, object],
            gm_rpc.call(
                "studio.action",
                {"action": "execute_custom_command", "verb": "salute_warden"},
            ),
        )
        assert cmd_exec["status"] == "executed"
        gm_rpc.call(
            "studio.action",
            {"action": "add_world_room", "node_id": "hidden_catacomb", "name": "Hidden Catacomb"},
        )
        bake = cast(
            dict[str, object],
            gm_rpc.call("studio.action", {"action": "bake_world_overlay"}),
        )
        assert bake["overlay_version"] == 2
        assert bake["pending_overrides"] == 0
        assert bool(bake["world_hash"])
        sim = cast(
            dict[str, object],
            gm_rpc.call("studio.action", {"action": "simulate_balance"}),
        )
        assert "probability_curve" in sim

        # 9. Safety Lines & Veils + X-Card
        scrub = cast(
            dict[str, object],
            gm_rpc.call("safety.action", {"action": "update_contract", "lines": ["spider"]}),
        )
        assert int(cast(int, scrub["line_count"])) >= 1
        xcard = cast(
            dict[str, object],
            gm_rpc.call("safety.action", {"action": "trigger_xcard", "excluded_topic": "grief"}),
        )
        assert "xcard_id" in xcard

        # 10. Phase 5A Multiplayer: Tier, RPG-XXXX-YYYY invite, Waiting Room, FoW & Guard
        gm_rpc.call(
            "lobby.configure",
            {
                "tier": "one_click_tunnel",
                "public_url": "https://ashfall.example.test",
                "require_waiting_room": True,
            },
        )
        inv_res = cast(
            dict[str, object],
            gm_rpc.call("lobby.create_invite", {"seat_role": "player"}),
        )
        code = str(cast(dict[str, object], inv_res["invite"])["invite_code"])
        assert code.startswith("RPG-")
        join_url = str(cast(dict[str, object], inv_res["connection_descriptor"])["join_url"])
        assert f"code={code}" in join_url

        anon_rpc = HeadlessRpcClient(server_url=base_url)
        hs_res = cast(
            dict[str, object],
            anon_rpc.call("lobby.handshake", {"invite_code": code, "display_name": "Guest Lyra"}),
        )
        wait_req_id = str(cast(dict[str, object], hs_res["handshake"])["waiting_request_id"])
        assert cast(dict[str, object], hs_res["handshake"])["status"] == "waiting_room"

        approved = cast(
            dict[str, object],
            gm_rpc.call("lobby.approve_request", {"request_id": wait_req_id}),
        )
        guest_token = str(approved["seat_token"])
        guest_rpc = HeadlessRpcClient(server_url=base_url, token=guest_token)

        guest_snap = cast(dict[str, object], guest_rpc.call("session.snapshot"))
        pin_labels = [
            str(a["label"])
            for a in cast(
                list[dict[str, object]], cast(dict[str, object], guest_snap["vtt"])["annotations"]
            )
        ]
        assert "GM Trap Secret" not in pin_labels
        assert cast(dict[str, object], guest_snap["filtered_seat_view"])["spoiler_shielded"] is True

        # Untrusted guest attempting to inject forbidden fields is blocked (ADR-0058)
        with pytest.raises((RuntimeError, urllib.error.HTTPError)):
            guest_rpc.call("director.action", {"action": "fate_oracle", "gm_secrets": ["leak"]})
    finally:
        with contextlib.suppress(Exception):
            gm_rpc.call("session.end")
        _stop_server_thread(server, loop, thread)


def test_covert_disguise_pillar_when_enabled_over_rpc(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Verify don_disguise and blow_disguise succeed when covert_ops.disguise is enabled."""
    base_ruleset_path = (
        REPO_ROOT / "sample_rulesets" / "showcase" / "classic_d20_fantasy" / "ruleset.json"
    )
    ruleset_data = json.loads(base_ruleset_path.read_text(encoding="utf-8"))
    ruleset_data["manifest"]["package_id"] = "covert_d20_test"
    ruleset_data["covert_ops"] = {"disguise": {}}
    custom_ruleset_path = tmp_path / "covert_d20_test.json"
    custom_ruleset_path.write_text(json.dumps(ruleset_data), encoding="utf-8")

    store = HeadlessLibraryStore(tmp_path / "data", server_mode="table", ai_provider="none")
    admin_token = store.ensure_admin_token()
    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread = _start_server_thread(server)
    allow_loopback_port(server.bound_port)
    base_url = f"http://127.0.0.1:{server.bound_port}"
    gm_rpc = HeadlessRpcClient(server_url=base_url, token=admin_token)

    try:
        imported = cast(
            dict[str, object],
            gm_rpc.call("ruleset.import", {"path": str(custom_ruleset_path)}),
        )
        assert imported["package_id"] == "covert_d20_test"

        gm_rpc.call(
            "campaign.create",
            {
                "campaign_id": "covert_test",
                "name": "Covert Test",
                "ruleset": "covert_d20_test",
            },
        )
        gm_rpc.call("session.start", {"campaign_id": "covert_test"})

        don_res = cast(
            dict[str, object],
            gm_rpc.call(
                "sheet.action",
                {
                    "action": "don_disguise",
                    "preset_id": "acolyte",
                    "apparent_name": "Brother Corvus",
                },
            ),
        )
        assert don_res["active_disguise"] is not None

        blow_res = cast(
            dict[str, object],
            gm_rpc.call("sheet.action", {"action": "blow_disguise"}),
        )
        assert blow_res["disguise_cleared"] is True
    finally:
        with contextlib.suppress(Exception):
            gm_rpc.call("session.end")
        _stop_server_thread(server, loop, thread)
