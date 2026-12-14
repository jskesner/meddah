"""End-to-end live RPC & runtime wiring tests for Phase 2 (G2.1-G2.6) & RBAC."""

from __future__ import annotations

import base64
import json
import urllib.error
import zlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import pytest

from app.cli import HeadlessLibraryStore, HeadlessRpcClient, MeddahHeadlessServer
from app.cli.server_daemon import dispatch_rpc_method
from app.cli.starter_adventure import build_neutral_sandbox_adventure
from app.ingestion import HttpFetchResponse, PoliteUrlIngestor
from app.ruleset_vm import RulesetSchema
from tests.unit.test_cli_server_and_admin import _start_server_thread, _stop_server_thread

pytestmark = pytest.mark.zero_ai


def _build_minimal_two_page_pdf(page1_text: str, page2_text: str) -> bytes:
    stream1 = f"BT\n({page1_text}) Tj\nET\n".encode("latin-1")
    stream2_plain = f"BT\n[({page2_text}) -20 (!!)] TJ\nET\n".encode("latin-1")
    stream2_zip = zlib.compress(stream2_plain)
    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>\nendobj\n",
        (
            f"4 0 obj\n<< /Length {len(stream1)} >>\nstream\n".encode("ascii")
            + stream1
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Page /Parent 2 0 R /Contents 6 0 R >>\nendobj\n",
        (
            f"6 0 obj\n<< /Filter /FlateDecode /Length {len(stream2_zip)} >>\nstream\n".encode(
                "ascii"
            )
            + stream2_zip
            + b"\nendstream\nendobj\n"
        ),
    ]
    buf = bytearray(b"%PDF-1.4\n")
    for obj in objects:
        buf.extend(obj)
    buf.extend(b"%%EOF\n")
    return bytes(buf)


def _seed_ruleset_bundle(tmp_path: Path, rs_dict: dict[str, object], slug: str) -> Path:
    mod_dir = tmp_path / slug
    mod_dir.mkdir(parents=True, exist_ok=True)
    rs = RulesetSchema.model_validate(rs_dict)
    rs_path = mod_dir / "ruleset.json"
    rs_path.write_text(rs.model_dump_json(indent=2), encoding="utf-8")
    adv = build_neutral_sandbox_adventure(rs)
    (mod_dir / "adventure.json").write_text(adv.model_dump_json(indent=2), encoding="utf-8")
    return rs_path


def _fake_http_fetch(
    url: str,
    _headers: Mapping[str, str],
    _timeout: float,
    _max_bytes: int,
) -> HttpFetchResponse:
    if url.endswith("/robots.txt"):
        return HttpFetchResponse(url=url, status_code=200, body=b"User-agent: *\nAllow: /\n")
    if url == "https://srd.example.org/rules":
        html = (
            b"<html><head><title>Universal Core SRD</title></head><body>"
            b"<h1>Core Attributes</h1>"
            b"<p>Attributes determine modifiers.</p>"
            b"<table><tr><th>Stat</th><th>Base</th></tr>"
            b"<tr><td>Vigor</td><td>2</td></tr></table>"
            b'<a href="/rules/actions">Combat Actions</a>'
            b'<a href="/rules/blocked">Protected Annex</a>'
            b'<a href="https://offsite.example.com/ad">Offsite Link</a>'
            b"</body></html>"
        )
        return HttpFetchResponse(
            url=url,
            status_code=200,
            headers={"Content-Type": "text/html"},
            body=html,
        )
    if url == "https://srd.example.org/rules/actions":
        html = (
            b"<html><head><title>Actions &amp; Techniques</title></head><body>"
            b"<h2>Standard Strike</h2>"
            b"<p>Roll 1d20 + @self.vigor against target 12.</p>"
            b"<h3>Kinetic Surge</h3>"
            b"<p>Spend 1 focus point for +2 impact damage.</p>"
            b"</body></html>"
        )
        return HttpFetchResponse(
            url=url,
            status_code=200,
            headers={"Content-Type": "text/html"},
            body=html,
        )
    if url == "https://srd.example.org/rules/blocked":
        return HttpFetchResponse(
            url=url,
            status_code=403,
            headers={"Content-Type": "text/html"},
            body=b"<html><body>Checking your browser cf-challenge captcha gate</body></html>",
        )
    return HttpFetchResponse(url=url, status_code=404, body=b"Not found")


def test_g2_url_discovery_captcha_pdf_compendium_jit_and_workbench(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Verify G2.1 (discovery, 3-option CAPTCHA recovery, PDF) + G2.2/G2.3 RPCs."""
    store = HeadlessLibraryStore(tmp_path / "data", server_mode="table", ai_provider="none")
    store.studio_service._url_ingestor_factory = lambda policy: PoliteUrlIngestor(
        policy=policy,
        http_fetch_fn=_fake_http_fetch,
        dns_resolver=lambda _host, _port: ["93.184.216.34"],
        sleep_fn=lambda _secs: None,
    )
    admin_token = store.ensure_admin_token()
    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    loop, thread = _start_server_thread(server)
    try:
        allow_loopback_port(server.bound_port)
        base_url = f"http://127.0.0.1:{server.bound_port}"
        gm_rpc = HeadlessRpcClient(server_url=base_url, token=admin_token)

        # G2.1: Discover same-origin scoped subpages
        disc = gm_rpc.call(
            "ruleset.discover_url",
            {"url": "https://srd.example.org/rules", "max_pages": 10, "max_depth": 1},
        )
        assert isinstance(disc, dict)
        cand_urls = {c["url"] for c in disc["candidates"]}
        assert "https://srd.example.org/rules/actions" in cand_urls
        assert "https://srd.example.org/rules/blocked" in cand_urls
        assert "https://offsite.example.com/ad" not in cand_urls

        # G2.1 Option A: paused CAPTCHA -> browser HTML capture resume
        paused_a = gm_rpc.call(
            "ruleset.ingest_url",
            {
                "url": "https://srd.example.org/rules",
                "selected_urls": [
                    "https://srd.example.org/rules",
                    "https://srd.example.org/rules/blocked",
                ],
                "package_id": "url_opt_a",
            },
        )
        assert isinstance(paused_a, dict)
        assert paused_a["paused_captcha"] is True
        job_id_a = str(paused_a["url_job_id"])

        resumed_a = gm_rpc.call(
            "ruleset.url_resume_browser_capture",
            {
                "job_id": job_id_a,
                "url": "https://srd.example.org/rules/blocked",
                "captured_html": "<h1>Recovered Annex</h1><p>Roll 1d20 vs 11.</p>",
            },
        )
        assert isinstance(resumed_a, dict)
        assert resumed_a["completed_staging"] is True
        assert resumed_a["paused_captcha"] is False

        # G2.1 Option B: paused CAPTCHA -> manual paste recovery
        paused_b = gm_rpc.call(
            "ruleset.ingest_url",
            {
                "url": "https://srd.example.org/rules",
                "selected_urls": ["https://srd.example.org/rules/blocked"],
                "package_id": "url_opt_b",
            },
        )
        assert isinstance(paused_b, dict)
        resumed_b = gm_rpc.call(
            "ruleset.url_submit_manual",
            {
                "job_id": str(paused_b["url_job_id"]),
                "url": "https://srd.example.org/rules/blocked",
                "raw_content": "# Manual Rule\n### Pulse Ward\nGrants +2 armor for 1 turn.",
                "content_kind": "markdown",
            },
        )
        assert isinstance(resumed_b, dict)
        assert resumed_b["completed_staging"] is True

        # G2.1 Option C: paused CAPTCHA -> skip subpage recovery
        paused_c = gm_rpc.call(
            "ruleset.ingest_url",
            {
                "url": "https://srd.example.org/rules",
                "selected_urls": [
                    "https://srd.example.org/rules/actions",
                    "https://srd.example.org/rules/blocked",
                ],
                "package_id": "url_opt_c",
            },
        )
        assert isinstance(paused_c, dict)
        resumed_c = gm_rpc.call(
            "ruleset.url_skip_subpage",
            {
                "job_id": str(paused_c["url_job_id"]),
                "url": "https://srd.example.org/rules/blocked",
            },
        )
        assert isinstance(resumed_c, dict)
        assert resumed_c["completed_staging"] is True

        # G2.1 PDF base64 upload with default sandboxed=True + G2.3 Tier-B & Review/Merge/Edit
        pdf_bytes = _build_minimal_two_page_pdf("Universal Chapter One", "Flate Chapter Two")
        pdf_ingest = gm_rpc.call(
            "ruleset.ingest_document",
            {
                "filename": "primer.pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
                "package_id": "pdf_sandboxed_rules",
                "name": "PDF Sandboxed Rules",
            },
        )
        assert isinstance(pdf_ingest, dict)
        assert int(pdf_ingest["sections_count"]) == 2
        pdf_job = pdf_ingest["job"]
        pdf_job_id = str(pdf_job["job_id"])

        tier_b = gm_rpc.call("ruleset.workbench_run_tier_b_probes", {"job_id": pdf_job_id})
        assert isinstance(tier_b, dict)
        assert "checkpoint" in tier_b
        assert len(tier_b["job"]["probe_results"]) == 14

        absent_domain = str(tier_b["job"]["probe_results"][0]["domain_id"])
        confirmed = gm_rpc.call(
            "ruleset.workbench_confirm_absence",
            {"job_id": pdf_job_id, "domain_id": absent_domain},
        )
        assert isinstance(confirmed, dict)
        domain_row = next(
            p for p in confirmed["job"]["probe_results"] if p["domain_id"] == absent_domain
        )
        assert domain_row["status"] == "absent"

        # Markdown ingestion with Compendium extraction + Merge/Edit review + Commit persistence
        md_doc = (
            "# Core Mechanics\n\n"
            "## Attributes\n"
            "- Precision (precision): default 2\n\n"
            "## Compendium\n"
            "### Aether Lance\n"
            "Ranged ray dealing 2d6 energy damage at range 60ft.\n\n"
            "### Iron Guard\n"
            "Reaction raising defense by 3 against one attack.\n"
        )
        md_ingest = gm_rpc.call(
            "ruleset.ingest_document",
            {
                "filename": "lance_manual.md",
                "content_text": md_doc,
                "package_id": "lance_rules",
                "name": "Lance Rules",
            },
        )
        assert isinstance(md_ingest, dict)
        md_job = md_ingest["job"]
        md_job_id = str(md_job["job_id"])
        props = list(md_job["proposals"])
        assert len(props) >= 1
        assert int(md_ingest["compendium_preview_count"]) >= 2

        merged = gm_rpc.call(
            "ruleset.workbench_review",
            {
                "job_id": md_job_id,
                "proposal_id": props[0]["proposal_id"],
                "decision": "merged",
                "notes": "Merged in Diff Workbench",
            },
        )
        assert isinstance(merged, dict)
        edited = gm_rpc.call(
            "ruleset.workbench_review",
            {
                "job_id": md_job_id,
                "proposal_id": props[0]["proposal_id"],
                "decision": "edited",
                "edited_payload": dict(props[0]["proposed_payload"]),
                "notes": "Edited block payload",
            },
        )
        assert isinstance(edited, dict)

        committed = gm_rpc.call("ruleset.workbench_commit", {"job_id": md_job_id})
        assert isinstance(committed, dict)
        comp_path = Path(str(committed["compendium_path"]))
        assert comp_path.is_file()
        persisted_comp = json.loads(comp_path.read_text(encoding="utf-8"))
        assert len(persisted_comp) >= 2
        assert int(committed["persisted_compendium_count"]) >= 2

        # G2.2 JIT single + batch compilation
        first_entry_id = str(md_ingest["compendium_entries"][0]["entry_id"])
        jit_one = gm_rpc.call(
            "ruleset.jit_compile_entry",
            {"ruleset_id": "lance_rules", "job_id": md_job_id, "entry_id": first_entry_id},
        )
        assert isinstance(jit_one, dict)
        assert jit_one["compiled"]["entry_id"] == first_entry_id

        jit_batch = gm_rpc.call(
            "ruleset.jit_batch_compile",
            {"ruleset_id": "lance_rules", "job_id": md_job_id},
        )
        assert isinstance(jit_batch, dict)
        assert int(jit_batch["compiled_count"]) >= 2
    finally:
        _stop_server_thread(server, loop, thread)


def test_g2_codesigner_hot_reload_ide_tools_live_compendium_and_rbac(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    """Verify G2.2 runtime compendium actions, G2.4 Co-Designer, G2.5 Hot-Reload, G2.6 & RBAC."""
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
                "package_id": "phase2_live_rs",
                "name": "Phase 2 Live Rules",
                "paradigm": "roll_over",
                "flow_mode": "round_initiative",
                "creation_paradigm": "point_buy",
                "save_to_library": True,
            },
        )
        assert isinstance(wiz, dict)
        rs_dict = cast(dict[str, object], dict(wiz["ruleset"]))
        bundle_path = _seed_ruleset_bundle(tmp_path, rs_dict, "phase2_bundle")

        gm_rpc.call(
            "campaign.create",
            {
                "campaign_id": "phase2_camp",
                "name": "Phase 2 Live Campaign",
                "ruleset": str(bundle_path),
            },
        )
        gm_rpc.call("session.start", {"campaign_id": "phase2_camp"})

        # G2.2 Live session Compendium CSV/MD export & import + JIT compile
        upserted = gm_rpc.call(
            "studio.action",
            {
                "action": "compendium_upsert",
                "title": "Kinetic Bolt",
                "category": "spell_power",
                "body": "Deals 1d10 damage at 60ft range.",
                "structured_fields": {"action_cost": "1 Action", "aoe_shape": "Line"},
            },
        )
        assert isinstance(upserted, dict)
        live_entry_id = str(upserted["entry"]["entry_id"])

        jit_rt = gm_rpc.call(
            "studio.action",
            {"action": "compendium_jit_compile", "entry_id": live_entry_id},
        )
        assert isinstance(jit_rt, dict)
        assert jit_rt["compiled"]["entry_id"] == live_entry_id

        jit_rt_batch = gm_rpc.call("studio.action", {"action": "compendium_batch_compile"})
        assert isinstance(jit_rt_batch, dict)
        assert int(jit_rt_batch["compiled_count"]) >= 1

        exported_csv = gm_rpc.call(
            "studio.action", {"action": "compendium_export", "format": "csv"}
        )
        assert isinstance(exported_csv, dict)
        assert "Kinetic Bolt" in str(exported_csv["content"])

        imported_md = gm_rpc.call(
            "studio.action",
            {
                "action": "compendium_import",
                "format": "markdown",
                "content": (
                    "| ID | Category | Title | Tags | Body |\n"
                    "|---|---|---|---|---|\n"
                    "| comp_shock | action | Shock Sphere | force | Burst dealing 2d6 damage. |\n"
                ),
            },
        )
        assert isinstance(imported_md, dict)
        assert int(imported_md["imported_count"]) >= 1

        imported_csv = gm_rpc.call(
            "studio.action",
            {
                "action": "compendium_import",
                "format": "csv",
                "content": str(exported_csv["content"]),
            },
        )
        assert isinstance(imported_csv, dict)
        assert int(imported_csv["imported_count"]) >= 1

        # G2.4 Pattern library, inject_pattern, Co-Designer, Visual Clause Builder & Monte Carlo
        patterns = gm_rpc.call("ruleset.list_patterns")
        assert isinstance(patterns, dict)
        assert len(patterns["patterns"]) >= 1
        first_pat = str(patterns["patterns"][0]["pattern_id"])

        injected = gm_rpc.call(
            "ruleset.inject_pattern",
            {"ruleset_id": "phase2_live_rs", "pattern_id": first_pat},
        )
        assert isinstance(injected, dict)
        assert len(injected["impacted_keys"]) >= 1

        arch = gm_rpc.call(
            "ruleset.ai_architect",
            {
                "ruleset_id": "phase2_live_rs",
                "prompt": "Add a tension clock subsystem",
            },
        )
        assert isinstance(arch, dict)
        assert "job" in arch
        assert "patch" in arch

        props_obj = cast(dict[str, dict[str, object]], rs_dict["properties"])
        sample_prop = next(
            pid for pid, meta in sorted(props_obj.items()) if meta.get("formula") is None
        )

        built = gm_rpc.call(
            "ruleset.build_formula",
            {
                "ruleset_id": "phase2_live_rs",
                "combine_op": "+",
                "clauses": [
                    {"left": f"@self.{sample_prop}", "operator": "+", "right": "2"},
                ],
            },
        )
        assert isinstance(built, dict)
        assert f"@self.{sample_prop}" in str(built["formula"])

        mc_a = gm_rpc.call(
            "ruleset.run_monte_carlo",
            {"ruleset_id": "phase2_live_rs", "trials": 20, "max_rounds": 15, "seed": "ttk-7"},
        )
        mc_b = gm_rpc.call(
            "ruleset.run_monte_carlo",
            {"ruleset_id": "phase2_live_rs", "trials": 20, "max_rounds": 15, "seed": "ttk-7"},
        )
        assert isinstance(mc_a, dict)
        assert mc_a == mc_b
        assert int(mc_a["trials_run"]) == 20

        # G2.5 Safe In-Campaign Hot-Reload
        modified_rs = dict(rs_dict)
        props_map = dict(cast(dict[str, object], modified_rs["properties"]))
        props_map["focus_rating"] = {
            "prop_id": "focus_rating",
            "label": "Focus Rating",
            "value_kind": "int",
            "default_value": 1,
            "formula": None,
            "category": "attribute",
        }
        modified_rs["properties"] = props_map

        reloaded = gm_rpc.call(
            "ruleset.hot_reload_campaign",
            {
                "ruleset": modified_rs,
                "default_overrides": {"focus_rating": 4},
            },
        )
        assert isinstance(reloaded, dict)
        assert reloaded["migration_report"]["compatible"] is True
        assert reloaded["lint_report"]["is_valid"] is True
        rt = store.ensure_active_runtime()
        assert rt.engine.event_log[-1].event_type == "RULESET_MIGRATED"
        assert rt.engine.state.entities["pc_lead"].base_properties["focus_rating"] == 4

        # G2.6 IDE Tools: Dependency Graph, Atomic Rename, 7-Paradigm Examples
        deps = gm_rpc.call("ruleset.analyze_dependencies", {"ruleset_id": "phase2_live_rs"})
        assert isinstance(deps, dict)
        assert "edges" in deps
        assert "module_readiness" in deps

        renamed = gm_rpc.call(
            "ruleset.rename_property",
            {
                "ruleset_id": "phase2_live_rs",
                "old_id": sample_prop,
                "new_id": "renamed_core_attr",
                "save_to_library": True,
            },
        )
        assert isinstance(renamed, dict)
        assert "renamed_core_attr" in renamed["ruleset"]["properties"]
        assert sample_prop not in renamed["ruleset"]["properties"]

        examples = gm_rpc.call("ruleset.list_paradigm_examples")
        assert isinstance(examples, dict)
        assert len(examples["examples"]) == 7

        # RBAC check: non-GM player seat cannot call any new Phase 2 RPC or compendium export/JIT
        _, player_token = store.invite_seat(
            role="player", label="Alice Player", auto_approve=True, entity_id="pc_lead"
        )
        player_rpc = HeadlessRpcClient(server_url=base_url, token=player_token)

        for method, params in (
            ("ruleset.discover_url", {"url": "https://srd.example.org/rules"}),
            ("ruleset.ingest_url", {"url": "https://srd.example.org/rules"}),
            (
                "ruleset.url_resume_browser_capture",
                {"job_id": "x", "url": "https://x.org", "captured_html": "<p>a</p>"},
            ),
            (
                "ruleset.url_submit_manual",
                {"job_id": "x", "url": "https://x.org", "raw_content": "a"},
            ),
            ("ruleset.url_skip_subpage", {"job_id": "x", "url": "https://x.org"}),
            ("ruleset.jit_compile_entry", {"ruleset_id": "phase2_live_rs", "entry": {}}),
            ("ruleset.jit_batch_compile", {"ruleset_id": "phase2_live_rs", "entries": []}),
            ("ruleset.workbench_confirm_absence", {"job_id": "x", "domain_id": "dice_core"}),
            ("ruleset.workbench_run_tier_b_probes", {"job_id": "x"}),
            ("ruleset.list_patterns", {}),
            (
                "ruleset.inject_pattern",
                {"ruleset_id": "phase2_live_rs", "pattern_id": first_pat},
            ),
            ("ruleset.ai_architect", {"ruleset_id": "phase2_live_rs", "prompt": "x"}),
            ("ruleset.build_formula", {"ruleset_id": "phase2_live_rs", "clauses": []}),
            ("ruleset.run_monte_carlo", {"ruleset_id": "phase2_live_rs"}),
            ("ruleset.hot_reload_campaign", {"ruleset": modified_rs}),
            ("ruleset.analyze_dependencies", {"ruleset_id": "phase2_live_rs"}),
            (
                "ruleset.rename_property",
                {"ruleset_id": "phase2_live_rs", "old_id": "might_score", "new_id": "x"},
            ),
            ("ruleset.list_paradigm_examples", {}),
        ):
            with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                player_rpc.call(method, params)
            with pytest.raises(PermissionError):
                dispatch_rpc_method(store, method, params, seat_role="player")

        for action in (
            "compendium_jit_compile",
            "compendium_batch_compile",
            "compendium_export",
            "compendium_import",
        ):
            with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                player_rpc.call("studio.action", {"action": action})
            with pytest.raises(PermissionError):
                dispatch_rpc_method(store, "studio.action", {"action": action}, seat_role="player")
    finally:
        _stop_server_thread(server, loop, thread)
