"""End-to-end live wiring tests for Phase 2.5 & Phase 3 (G2.5.1-G2.5.4, G3.1-G3.5 & RBAC)."""

from __future__ import annotations

import io
import json
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from app.cli import HeadlessLibraryStore, HeadlessRpcClient, MeddahHeadlessServer, main
from app.cli.main import build_parser
from app.cli.server_daemon import dispatch_rpc_method
from app.cli.starter_adventure import build_neutral_sandbox_adventure, resolve_sample_rulesets_dir
from app.ruleset_vm import RulesetSchema
from app.storage import CampaignEventStore, ChronicleStore
from tests.unit.test_cli_server_and_admin import _start_server_thread, _stop_server_thread

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]


def _seed_bundle(tmp_path: Path, rs_dict: dict[str, object], slug: str) -> Path:
    mod_dir = tmp_path / slug
    mod_dir.mkdir(parents=True, exist_ok=True)
    rs = RulesetSchema.model_validate(rs_dict)
    rs_path = mod_dir / "ruleset.json"
    rs_path.write_text(rs.model_dump_json(indent=2), encoding="utf-8")
    adv = build_neutral_sandbox_adventure(rs)
    (mod_dir / "adventure.json").write_text(adv.model_dump_json(indent=2), encoding="utf-8")
    return rs_path


def test_g25_docker_sample_dir_attach_routing_and_cli_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify G2.5.1 Docker/version sync/sample path, G2.5.2 attach runtime, G2.5.3 CLI parity."""
    pyproject_txt = (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "0.6.0"' in pyproject_txt
    dockerfile_txt = (REPO_ROOT / "docker" / "Dockerfile.server").read_text(encoding="utf-8")
    assert "AS web-builder" in dockerfile_txt
    assert "--web-client-dir" in dockerfile_txt
    compose_txt = (REPO_ROOT / "docker" / "docker-compose.server.yml").read_text(encoding="utf-8")
    assert "meddah-server:0.6.0" in compose_txt

    override_samples = tmp_path / "custom_samples"
    override_samples.mkdir()
    monkeypatch.setenv("MEDDAH_SAMPLE_RULESETS_DIR", str(override_samples))
    assert resolve_sample_rulesets_dir() == override_samples
    monkeypatch.delenv("MEDDAH_SAMPLE_RULESETS_DIR", raising=False)

    parsed_serve = build_parser().parse_args(
        ["serve", "--serve-web-client", "--web-client-dir", "/opt/meddah/web-client"]
    )
    assert parsed_serve.web_client_dir == "/opt/meddah/web-client"

    # G2.5.2: standalone meddah attach routes through SessionRuntime & populates SQLite stores
    data_dir = tmp_path / "cli_data"
    script_file = tmp_path / "script.txt"
    script_file.write_text("look\nrest\nquit\n", encoding="utf-8")
    out = io.StringIO()
    err = io.StringIO()
    rc = main(
        [
            "--data-dir",
            str(data_dir),
            "attach",
            "--ruleset",
            "classic_d20_fantasy",
            "--script",
            str(script_file),
        ],
        stdout=out,
        stderr=err,
    )
    assert rc == 0, err.getvalue()

    camp_dir = data_dir / "campaigns" / "classic_d20_fantasy_solo"
    assert (camp_dir / "campaign.sqlite").is_file()
    ev_store = CampaignEventStore(camp_dir)
    assert len(ev_store.list_events()) >= 1
    chron = ChronicleStore(camp_dir)
    assert len(chron.search_logs(query="rest", limit=20, is_gm=True)) >= 1

    # G2.5.3: meddah ruleset ingest --commit + meddah lobby status / create-invite
    sample_md = tmp_path / "pulse_rules.md"
    sample_md.write_text(
        "# Pulse Mechanics\n\n"
        "## Attributes\n"
        "- Reflex (reflex): default 2\n\n"
        "## Actions\n"
        "- Snap Shot: Roll 1d20 + @self.reflex against target 12.\n",
        encoding="utf-8",
    )
    ingest_out = io.StringIO()
    rc_ing = main(
        [
            "--data-dir",
            str(data_dir),
            "--json",
            "ruleset",
            "ingest",
            str(sample_md),
            "--package-id",
            "cli_pulse_rules",
            "--commit",
        ],
        stdout=ingest_out,
    )
    assert rc_ing == 0
    assert (data_dir / "rulesets" / "cli_pulse_rules.json").is_file()

    lobby_out = io.StringIO()
    rc_inv = main(
        [
            "--data-dir",
            str(data_dir),
            "--json",
            "lobby",
            "create-invite",
            "--role",
            "player",
            "--max-uses",
            "2",
        ],
        stdout=lobby_out,
    )
    assert rc_inv == 0
    assert "RPG-" in lobby_out.getvalue()


def test_g25_and_phase3_wal_timeline_lifecycle_usage_packages_living_world_and_rbac(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Verify G2.5.4 & G3.1-G3.5 RPCs/runtime behaviors end-to-end with RBAC enforcement."""
    store = HeadlessLibraryStore(tmp_path / "data", server_mode="table", ai_provider="none")
    admin_token = store.ensure_admin_token()
    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread = _start_server_thread(server)
    try:
        allow_loopback_port(server.bound_port)
        base_url = f"http://127.0.0.1:{server.bound_port}"
        gm_rpc = HeadlessRpcClient(server_url=base_url, token=admin_token)

        wiz = gm_rpc.call(
            "ruleset.wizard",
            {
                "package_id": "p3_live_rs",
                "name": "Phase 3 Live Rules",
                "paradigm": "roll_over",
                "flow_mode": "round_initiative",
                "creation_paradigm": "point_buy",
                "save_to_library": True,
            },
        )
        assert isinstance(wiz, dict)
        rs_dict = cast(dict[str, object], dict(wiz["ruleset"]))
        bundle_rs = _seed_bundle(tmp_path, rs_dict, "p3_bundle")

        gm_rpc.call(
            "campaign.create",
            {
                "campaign_id": "p3_camp",
                "name": "Phase 3 Living Camp",
                "ruleset": str(bundle_rs),
            },
        )
        gm_rpc.call("session.start", {"campaign_id": "p3_camp"})

        # Execute live commands -> WAL event persistence + recovery verification
        gm_rpc.call("mud.command", {"command": "look"})
        gm_rpc.call("mud.command", {"command": "rest"})

        rec = gm_rpc.call("timeline.verify_recovery")
        assert isinstance(rec, dict)
        assert rec["recovery_report"]["verified"] is True
        assert int(rec["recovery_report"]["replayed_events"]) >= 1

        # G3.1 Timeline fork & switch
        forked = gm_rpc.call(
            "timeline.fork",
            {"branch_id": "alt_branch", "label": "What-If Detour"},
        )
        assert isinstance(forked, dict)
        assert any(b["branch_id"] == "alt_branch" for b in forked["branches"])

        switched = gm_rpc.call("timeline.switch", {"branch_id": "alt_branch"})
        assert isinstance(switched, dict)
        assert switched["active_branch_id"] == "alt_branch"
        gm_rpc.call("timeline.switch", {"branch_id": "main"})

        # G3.2 Usage & Budget persistence
        budget_res = gm_rpc.call(
            "usage.set_budget",
            {"campaign_cap_usd": 3.5, "overrun_policy": "pause_and_fallback"},
        )
        assert isinstance(budget_res, dict)
        assert budget_res["budget"]["campaign_cap_usd"] == 3.5
        usage_res = gm_rpc.call("usage.summary")
        assert isinstance(usage_res, dict)
        assert usage_res["budget"]["overrun_policy"] == "pause_and_fallback"

        # G3.3 Persistent Chronicle Bookmark + FTS5 Search + Export
        bm = gm_rpc.call(
            "handout.action",
            {"action": "add_bookmark", "log_id": "log_000001_0", "tag": "milestone"},
        )
        assert isinstance(bm, dict)
        assert bm["bookmark"]["log_id"] == "log_000001_0"
        bm_list = gm_rpc.call("handout.action", {"action": "list_bookmarks"})
        assert isinstance(bm_list, dict)
        assert len(bm_list["bookmarks"]) >= 1

        # G3.4 & G3.5 World Seed Pins + Stub JIT Auto-Expansion + Faction Clocks + Time Advancement
        pin_res = gm_rpc.call(
            "studio.action",
            {
                "action": "world_add_seed_pin",
                "node_id": "mist_hollow",
                "name": "Mist Hollow",
                "stub_hook": "Winding mossy stones descending toward a hollow.",
                "parent_node_id": "sandbox_origin",
                "direction_label": "east",
            },
        )
        assert isinstance(pin_res, dict)
        assert "mist_hollow" in pin_res["world_state"]["stub_node_ids"]

        move_res = gm_rpc.call("mud.command", {"command": "east"})
        assert isinstance(move_res, dict)
        assert move_res["current_room_id"] == "mist_hollow"
        assert any("[World JIT Expanded]" in ln for ln in move_res["output_lines"])

        back_res = gm_rpc.call("mud.command", {"command": "go back"})
        assert isinstance(back_res, dict)
        assert back_res["current_room_id"] == "sandbox_origin"

        # Verify CLI `meddah lobby create-invite` + `lobby status` against live daemon
        cli_inv = io.StringIO()
        assert (
            main(
                [
                    "--server",
                    base_url,
                    "--token",
                    admin_token,
                    "--json",
                    "lobby",
                    "create-invite",
                    "--role",
                    "player",
                ],
                stdout=cli_inv,
            )
            == 0
        )
        assert "RPG-" in cli_inv.getvalue()
        cli_st = io.StringIO()
        assert (
            main(
                ["--server", base_url, "--token", admin_token, "--json", "lobby", "status"],
                stdout=cli_st,
            )
            == 0
        )
        assert len(json.loads(cli_st.getvalue())["invites"]) >= 1

        # Stamp settlement, lock/key edge blocking, faction clocks & encounter deploy
        settle_res = gm_rpc.call(
            "studio.action",
            {
                "action": "world_stamp_settlement",
                "settlement_name": "Ironbridge Outpost",
                "districts": "Foundry Row, High Gate",
                "establishments": "Supply Guild, Barracks",
            },
        )
        assert isinstance(settle_res, dict)
        assert int(settle_res["created_nodes"]) >= 4

        edge_res = gm_rpc.call(
            "studio.action",
            {
                "action": "world_update_ontology_and_edge",
                "node_id": "sandbox_origin",
                "era_and_genre_profile": "industrial_frontier",
                "edge_id": "edge_sandbox_origin_to_mist_hollow",
                "locked": True,
                "key_item_id": "brass_key",
            },
        )
        assert isinstance(edge_res, dict)
        blocked_move = gm_rpc.call("mud.command", {"command": "east"})
        assert isinstance(blocked_move, dict)
        assert blocked_move["current_room_id"] == "sandbox_origin"
        assert blocked_move["error"] is not None

        clk_res = gm_rpc.call(
            "studio.action",
            {
                "action": "world_upsert_faction_clock",
                "clock_id": "guild_convoy",
                "faction_id": "merchant_guild",
                "label": "Convoy Arrival",
                "segments": 4,
                "tick_interval_seconds": 60,
                "gm_only": False,
            },
        )
        assert isinstance(clk_res, dict)
        gm_rpc.call(
            "director.action",
            {
                "action": "timeskip_propose",
                "duration_seconds": 120,
                "auto_commit_if_solo": True,
            },
        )
        world_after = gm_rpc.call("studio.action", {"action": "world_get_state"})
        assert isinstance(world_after, dict)
        convoy = next(c for c in world_after["faction_clocks"] if c["clock_id"] == "guild_convoy")
        assert int(convoy["current_value"]) >= 2

        enc_res = gm_rpc.call(
            "studio.action",
            {
                "action": "world_estimate_and_deploy_encounter",
                "adversary_name": "Tunnel Warden",
                "count": 2,
                "threat_rating": 1.0,
                "deploy": True,
            },
        )
        assert isinstance(enc_res, dict)
        assert len(enc_res["deployed_entity_ids"]) == 2
        assert enc_res["threat"]["rating"] in {"trivial", "balanced", "challenging", "deadly"}

        # G3.2 Portable Package Exports & Imports (.rpgworld, .rpgrules, .rpgcampaign)
        world_zip = tmp_path / "test_world.rpgworld"
        rules_zip = tmp_path / "test_rules.rpgrules"
        camp_zip = tmp_path / "test_camp.rpgcampaign"
        gm_rpc.call(
            "package.export_world",
            {"output_path": str(world_zip), "include_overlay": True},
        )
        assert world_zip.is_file()
        imp_world = gm_rpc.call("package.import_world", {"archive_path": str(world_zip)})
        assert isinstance(imp_world, dict)

        gm_rpc.call(
            "package.export_ruleset",
            {"ruleset_id": "p3_live_rs", "output_path": str(rules_zip)},
        )
        assert rules_zip.is_file()
        imp_rs = gm_rpc.call("package.import_ruleset", {"archive_path": str(rules_zip)})
        assert isinstance(imp_rs, dict)

        gm_rpc.call(
            "package.export_campaign",
            {"campaign_id": "p3_camp", "output_path": str(camp_zip)},
        )
        assert camp_zip.is_file()
        imp_camp = gm_rpc.call(
            "package.import_campaign",
            {"archive_path": str(camp_zip), "campaign_id": "p3_camp_clone"},
        )
        assert isinstance(imp_camp, dict)
        assert imp_camp["campaign_id"] == "p3_camp_clone"

        # G2.5.4 + G3.2 Session Wrap-Up Recap & End-of-Session Report Bundle
        wrap = gm_rpc.call("session.wrap_up")
        assert isinstance(wrap, dict)
        assert "Session Recap" in str(wrap["recap"])
        assert wrap["session_record"]["phase"] == "wrapping_up"

        gm_rpc.call("session.end")
        gm_rpc.call("session.start", {"campaign_id": "p3_camp"})
        reports = gm_rpc.call("session.list_reports")
        assert isinstance(reports, dict)
        assert len(reports["reports"]) >= 1

        # Snapshot exposes bookmarks, timepiece chronology, world_state & GM ops
        gm_snap = gm_rpc.call("session.snapshot")
        assert isinstance(gm_snap, dict)
        assert len(gm_snap["mud"]["bookmarks"]) >= 1
        assert "chronology" in gm_snap["timepiece"]
        assert "world_state" in gm_snap["studios"]
        assert gm_snap["timeline"]["active_branch_id"] == "main"
        assert gm_snap["usage"]["budget"]["campaign_cap_usd"] == 3.5

        # RBAC check for non-GM player seat
        _, player_token = store.invite_seat(
            role="player", label="Alice Player", auto_approve=True, entity_id="pc_lead"
        )
        player_rpc = HeadlessRpcClient(server_url=base_url, token=player_token)
        player_snap = player_rpc.call("session.snapshot")
        assert isinstance(player_snap, dict)
        assert player_snap["studios"]["gm_access"] is False
        assert player_snap["usage"]["summary"] is None

        for method, params in (
            ("timeline.list", {}),
            ("timeline.fork", {"branch_id": "x", "label": "X"}),
            ("timeline.switch", {"branch_id": "main"}),
            ("timeline.verify_recovery", {}),
            ("usage.summary", {}),
            ("usage.set_budget", {"campaign_cap_usd": 1.0}),
            ("session.list_reports", {}),
            ("package.export_campaign", {"campaign_id": "p3_camp"}),
            ("package.export_world", {}),
            ("package.export_ruleset", {"ruleset_id": "p3_live_rs"}),
        ):
            with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                player_rpc.call(method, params)
            with pytest.raises(PermissionError):
                dispatch_rpc_method(store, method, params, seat_role="player")
    finally:
        _stop_server_thread(server, loop, thread)
