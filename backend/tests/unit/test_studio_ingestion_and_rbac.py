"""Unit tests for Phase 1-2 Studio ingestion, VM sandbox, RBAC & spoiler scrubbing."""

from __future__ import annotations

import json
import urllib.error
from collections.abc import Callable
from pathlib import Path

import pytest

from app.cli import HeadlessLibraryStore, HeadlessRpcClient, MeddahHeadlessServer
from app.cli.models import QuestStageSpec
from app.cli.starter_adventure import build_neutral_sandbox_adventure
from app.ruleset_vm import RulesetSchema
from tests.unit.test_cli_server_and_admin import _start_server_thread, _stop_server_thread

pytestmark = pytest.mark.zero_ai


def _seed_two_stage_ruleset_bundle(tmp_path: Path, rs_dict: dict[str, object]) -> Path:
    mod_dir = tmp_path / "custom_module"
    mod_dir.mkdir(parents=True, exist_ok=True)
    ruleset = RulesetSchema.model_validate(rs_dict)
    rs_path = mod_dir / "ruleset.json"
    rs_path.write_text(ruleset.model_dump_json(indent=2), encoding="utf-8")

    adv = build_neutral_sandbox_adventure(ruleset)
    stage_one = adv.quest_stages[0]
    stage_two = QuestStageSpec(
        stage_id="secret_epilogue",
        title="Secret Second Objective",
        objective="Should remain hidden until earlier stage completes.",
        hint="GM-scrubbed future objective.",
        complete_if_flags=("final_calibrated",),
        completion_narrative="Second calibration objective verified.",
    )
    adv_two = adv.model_copy(update={"quest_stages": (stage_one, stage_two)})
    (mod_dir / "adventure.json").write_text(adv_two.model_dump_json(indent=2), encoding="utf-8")
    return rs_path


def test_studio_wizard_ingest_workbench_formula_and_balance(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """System Wizard, Document Ingestion, 14 Probes, Diff Workbench & Formula/Balance RPCs work."""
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
                "package_id": "homebrew_wizard_d20",
                "name": "Homebrew Wizard D20",
                "paradigm": "roll_over",
                "flow_mode": "round_initiative",
                "creation_paradigm": "lifepath",
                "enable_reactions": True,
                "enable_forms": True,
                "covert_pillars": ["stealth"],
                "save_to_library": True,
            },
        )
        assert isinstance(wiz, dict)
        assert wiz["package_id"] == "homebrew_wizard_d20"
        assert "ruleset" in wiz
        assert "creation_graph" in wiz
        assert "lint_report" in wiz

        loaded = gm_rpc.call("ruleset.get", {"ruleset_id": "homebrew_wizard_d20"})
        assert isinstance(loaded, dict)
        probes = loaded["probes"]
        assert isinstance(probes, list)
        assert len(probes) == 14
        assert loaded["graph_errors"] == []

        rs_payload = dict(loaded["ruleset"])
        manifest = dict(rs_payload["manifest"])
        manifest["name"] = "Homebrew Wizard D20 Revised"
        rs_payload["manifest"] = manifest
        saved = gm_rpc.call("ruleset.save", {"ruleset": rs_payload})
        assert isinstance(saved, dict)
        assert saved["name"] == "Homebrew Wizard D20 Revised"

        reloaded = gm_rpc.call("ruleset.get", {"ruleset_id": "homebrew_wizard_d20"})
        assert isinstance(reloaded, dict)
        assert reloaded["ruleset"]["manifest"]["name"] == "Homebrew Wizard D20 Revised"

        sample_md = (
            "# Frontier Ruleset\n\n"
            "## Core Attributes\n"
            "- Grit (grit): integer default 2\n"
            "- Reflex (reflex): integer default 1\n\n"
            "## Resource Pools\n"
            "- Stamina (stamina): default 12 max 12\n\n"
            "## Actions\n"
            "- Quick Draw: Roll 1d20 + @self.reflex against target 12.\n"
        )
        ingested = gm_rpc.call(
            "ruleset.ingest_document",
            {
                "filename": "frontier.md",
                "content_text": sample_md,
                "package_id": "frontier_ingested",
                "name": "Frontier Ingested",
            },
        )
        assert isinstance(ingested, dict)
        job = ingested["job"]
        assert isinstance(job, dict)
        job_id = str(job["job_id"])
        assert len(job["probe_results"]) == 14
        proposals = list(job["proposals"])
        assert len(proposals) >= 1

        got_job = gm_rpc.call("ruleset.workbench_get", {"job_id": job_id})
        assert isinstance(got_job, dict)
        assert got_job["job"]["job_id"] == job_id

        bulk = gm_rpc.call(
            "ruleset.workbench_bulk_accept",
            {"job_id": job_id, "min_confidence": 0.5, "exclude_conflicts": True},
        )
        assert isinstance(bulk, dict)

        first_prop_id = str(proposals[0]["proposal_id"])
        reviewed = gm_rpc.call(
            "ruleset.workbench_review",
            {
                "job_id": job_id,
                "proposal_id": first_prop_id,
                "decision": "accepted",
                "notes": "Verified in studio test",
            },
        )
        assert isinstance(reviewed, dict)

        preview = gm_rpc.call("ruleset.workbench_preview", {"job_id": job_id})
        assert isinstance(preview, dict)
        assert "valid" in preview["preview"]

        committed = gm_rpc.call("ruleset.workbench_commit", {"job_id": job_id})
        assert isinstance(committed, dict)
        assert committed["package_id"] == "frontier_ingested"
        committed_file = store.rulesets_dir / "frontier_ingested.json"
        assert committed_file.is_file()
        assert json.loads(committed_file.read_text(encoding="utf-8"))["manifest"]["package_id"] == (
            "frontier_ingested"
        )

        eval_a = gm_rpc.call(
            "ruleset.evaluate_formula",
            {
                "ruleset_id": "homebrew_wizard_d20",
                "formula": "2 + 3",
                "dice_formula": "1d20",
                "seed": "deterministic-99",
            },
        )
        eval_b = gm_rpc.call(
            "ruleset.evaluate_formula",
            {
                "ruleset_id": "homebrew_wizard_d20",
                "formula": "2 + 3",
                "dice_formula": "1d20",
                "seed": "deterministic-99",
            },
        )
        assert isinstance(eval_a, dict)
        assert isinstance(eval_b, dict)
        assert eval_a["value"] == 5
        assert eval_a["explanation"]["value"] == 5
        assert eval_a["roll_result"] == eval_b["roll_result"]

        balance = gm_rpc.call("ruleset.simulate_balance", {"ruleset_id": "homebrew_wizard_d20"})
        assert isinstance(balance, dict)
        assert len(balance["available_mechanisms"]) >= 1
        assert balance["probability_curve"] is not None
        assert "diagnostics" in balance["lint_report"]
    finally:
        _stop_server_thread(server, loop, thread)


def test_session_studios_compendium_dialogue_world_and_rbac_scrubbing(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Session studios wire FTS5 Compendium, Dialogue Broker, COW World, RBAC & spoiler shield."""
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
                "package_id": "rbac_test_rules",
                "name": "RBAC Test Rules",
                "paradigm": "roll_over",
                "flow_mode": "freeform",
                "creation_paradigm": "point_buy",
                "save_to_library": True,
            },
        )
        assert isinstance(wiz, dict)
        bundle_rs_path = _seed_two_stage_ruleset_bundle(tmp_path, dict(wiz["ruleset"]))

        gm_rpc.call(
            "campaign.create",
            {
                "campaign_id": "studio_session_camp",
                "name": "Studio Session Camp",
                "ruleset": str(bundle_rs_path),
            },
        )
        gm_rpc.call("session.start", {"campaign_id": "studio_session_camp"})

        # Add GM-only pin and player-visible pin to verify snapshot scrubbing
        gm_rpc.call(
            "vtt.action",
            {"action": "add_annotation", "x": 1, "y": 1, "label": "Open Brazier", "gm_only": False},
        )
        gm_rpc.call(
            "vtt.action",
            {
                "action": "add_annotation",
                "x": 5,
                "y": 5,
                "label": "GM Hidden Vault",
                "gm_only": True,
            },
        )

        # Compendium live FTS5 upsert, search, delete
        upserted = gm_rpc.call(
            "studio.action",
            {
                "action": "compendium_upsert",
                "title": "Longsword",
                "category": "equipment",
                "body": "Martial melee blade dealing 1d8 slashing damage.",
            },
        )
        assert isinstance(upserted, dict)
        entry_id = str(upserted["entry"]["entry_id"])
        assert int(upserted["total_count"]) >= 1

        searched = gm_rpc.call(
            "studio.action",
            {"action": "compendium_search", "query": "Longsword", "category": "all", "limit": 20},
        )
        assert isinstance(searched, dict)
        assert any(item["title"] == "Longsword" for item in searched["entries"])

        deleted = gm_rpc.call(
            "studio.action",
            {"action": "compendium_delete", "entry_id": entry_id},
        )
        assert isinstance(deleted, dict)
        assert deleted["deleted"] is True

        # NPC Dialogue Broker live topic add + disposition-gated preview
        npcs_resp = gm_rpc.call("studio.action", {"action": "dialogue_list_npcs"})
        assert isinstance(npcs_resp, dict)
        assert any(npc["npc_id"] == "npc_guide" for npc in npcs_resp["npcs"])

        topic_added = gm_rpc.call(
            "studio.action",
            {
                "action": "dialogue_add_topic",
                "npc_id": "npc_guide",
                "topic_label": "Calibration Secret",
                "default_response": "The calibration seal unlocks when the lower beacon hums.",
                "min_disposition_tier": "friendly",
            },
        )
        assert isinstance(topic_added, dict)
        topic_id = str(topic_added["entry"]["entry_id"])

        hostile_preview = gm_rpc.call(
            "studio.action",
            {
                "action": "dialogue_preview",
                "npc_id": "npc_guide",
                "entry_id": topic_id,
                "disposition": "hostile",
            },
        )
        friendly_preview = gm_rpc.call(
            "studio.action",
            {
                "action": "dialogue_preview",
                "npc_id": "npc_guide",
                "entry_id": topic_id,
                "disposition": "friendly",
            },
        )
        assert isinstance(hostile_preview, dict)
        assert isinstance(friendly_preview, dict)
        assert hostile_preview["reply_text"] != friendly_preview["reply_text"]
        assert "calibration seal" in str(friendly_preview["reply_text"]).lower()

        # World COW overlay room creation with floor_index & bidirectional exit
        room_added = gm_rpc.call(
            "studio.action",
            {
                "action": "add_world_room",
                "node_id": "crypt_cellar",
                "name": "Crypt Cellar",
                "floor_index": -2,
                "connect_to_node_id": "sandbox_lower",
            },
        )
        assert isinstance(room_added, dict)
        assert int(room_added["floor_index"]) == -2
        assert int(room_added["overlay_version"]) >= 1

        # In-session studio formula, balance & ruleset property update
        rs_get = gm_rpc.call("studio.action", {"action": "get_ruleset"})
        assert isinstance(rs_get, dict)
        assert "ruleset" in rs_get

        prop_update = gm_rpc.call(
            "studio.action",
            {
                "action": "update_ruleset_property",
                "prop_id": "studio_bonus",
                "label": "Studio Updated Attribute",
                "value_kind": "int",
                "default_value": 3,
            },
        )
        assert isinstance(prop_update, dict)
        assert (
            prop_update["ruleset"]["properties"]["studio_bonus"]["label"]
            == "Studio Updated Attribute"
        )

        eval_in_session = gm_rpc.call(
            "studio.action",
            {
                "action": "evaluate_formula",
                "formula": "@self.studio_bonus + 7",
                "seed": "42",
            },
        )
        assert isinstance(eval_in_session, dict)
        assert eval_in_session["value"] == 10

        sim = gm_rpc.call("studio.action", {"action": "simulate_balance"})
        assert isinstance(sim, dict)
        assert "probability_curve" in sim

        # Invite player, spectator, and host_player seats
        _, player_token = store.invite_seat(
            role="player", label="Alice Player", auto_approve=True, entity_id="pc_lead"
        )
        _, spectator_token = store.invite_seat(
            role="spectator", label="Bob Spectator", auto_approve=True, entity_id=None
        )
        _, host_player_token = store.invite_seat(
            role="host_player", label="Host Player", auto_approve=True, entity_id="pc_lead"
        )

        player_rpc = HeadlessRpcClient(server_url=base_url, token=player_token)
        spectator_rpc = HeadlessRpcClient(server_url=base_url, token=spectator_token)
        host_player_rpc = HeadlessRpcClient(server_url=base_url, token=host_player_token)

        # Verify GM snapshot sees all spoilers/studios/stages
        gm_snap = gm_rpc.call("session.snapshot", {})
        assert isinstance(gm_snap, dict)
        assert gm_snap["studios"]["gm_access"] is True
        assert any(n["node_id"] == "crypt_cellar" for n in gm_snap["studios"]["world_nodes"])
        assert len(gm_snap["studios"]["npcs"]) >= 1
        assert len(gm_snap["quests"]["stages"]) == 2
        assert any(a["label"] == "GM Hidden Vault" for a in gm_snap["vtt"]["annotations"])

        # Player snapshot scrubs gm_only pins, studio GM internals, NPCs & future quest stages
        player_snap = player_rpc.call("session.snapshot", {})
        assert isinstance(player_snap, dict)
        assert player_snap["filtered_seat_view"]["seat_role"] == "player"
        assert player_snap["studios"]["gm_access"] is False
        assert player_snap["studios"]["world_nodes"] == []
        assert player_snap["studios"]["npcs"] == []
        assert len(player_snap["quests"]["stages"]) == 1
        assert player_snap["quests"]["stages"][0]["stage_id"] == "sandbox_explore"
        assert all(a["label"] != "GM Hidden Vault" for a in player_snap["vtt"]["annotations"])
        assert any(a["label"] == "Open Brazier" for a in player_snap["vtt"]["annotations"])

        # Host-player keeps role == 'host_player' while remaining spoiler-shielded by default
        hp_snap = host_player_rpc.call("session.snapshot", {})
        assert isinstance(hp_snap, dict)
        assert hp_snap["filtered_seat_view"]["seat_role"] == "host_player"
        assert hp_snap["studios"]["gm_access"] is False
        assert len(hp_snap["quests"]["stages"]) == 1

        # Server-side RBAC enforcement for player seat
        for method, params in (
            ("studio.action", {"action": "compendium_search", "query": "blade"}),
            ("ruleset.wizard", {"package_id": "x", "name": "X"}),
            ("ruleset.ingest_document", {"filename": "a.md", "content_text": "# A"}),
            ("director.action", {"action": "fate_oracle", "odds": "even", "chaos": 5}),
            ("director.action", {"action": "run_linter"}),
        ):
            with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                player_rpc.call(method, params)

        # Server-side RBAC enforcement for spectator seat (read-only + safety only)
        for method, params in (
            ("mud.command", {"command": "look"}),
            ("sheet.action", {"action": "set_reaction_policy", "enabled": True}),
            ("vtt.action", {"action": "move_token", "entity_id": "pc_lead", "x": 1, "y": 1}),
            ("director.action", {"action": "award_hero_point", "reason": "nice"}),
        ):
            with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                spectator_rpc.call(method, params)
    finally:
        _stop_server_thread(server, loop, thread)
