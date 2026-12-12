"""Unit tests for Phase 3A Packages, Offline Sheets, Session Lifecycle & Usage Ledger."""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

import pytest

from app.ingestion import SystemWizardConfig, run_deterministic_system_wizard
from app.ruleset_vm import (
    CapacityRule,
    EntityState,
    InventoryGraphState,
    ItemNode,
    RulesetSchema,
    add_item,
    execute_action,
    initialize_scene_state,
    state_hash,
)
from app.storage import (
    BudgetConfig,
    CampaignEventStore,
    CampaignPins,
    ChronicleLogEntry,
    ChronicleStore,
    HandoutBlock,
    HandoutJournalCodexStore,
    SessionLifecycleManager,
    UsageLedgerStore,
    estimate_tokens,
    export_campaign_package,
    export_character_package,
    export_character_sheet,
    export_ruleset_package,
    export_world_package,
    import_campaign_package,
    import_character_package,
    import_ruleset_package,
    import_world_package,
)

pytestmark = pytest.mark.zero_ai


def _fixture_setup() -> tuple[RulesetSchema, EntityState, InventoryGraphState]:
    ruleset, _ = run_deterministic_system_wizard(
        SystemWizardConfig(
            package_id="p3a_pkg_sys",
            name="P3A Universal Rules",
            paradigm="tiered_2d6",
        )
    )
    inv = InventoryGraphState(root_capacity=CapacityRule(mode="unlimited"))
    inv = add_item(
        inv,
        ItemNode(
            item_id="lantern_01",
            template_id="lantern",
            name="Brass Lantern",
            unit_weight=2.0,
            tags=("light_source",),
        ),
    )
    inv = add_item(
        inv,
        ItemNode(
            item_id="sun_relic",
            template_id="sun_relic",
            name="Crown Signet",
            unit_weight=0.5,
            tags=("quest", "relic"),
        ),
    )
    ent = EntityState(
        entity_id="pc_scout",
        name="Clara",
        base_properties={
            k: (v.default_value if isinstance(v.default_value, int) else 2)
            for k, v in ruleset.properties.items()
            if v.formula is None
        },
        pools={
            k: (v.default_current if isinstance(v.default_current, int) else 10)
            for k, v in ruleset.resource_pools.items()
        },
        is_player_controlled=True,
    )
    return ruleset, ent, inv


def test_portable_packages_and_offline_printable_sheets(tmp_path: Path) -> None:
    """Verify `.rpgrules`, `.rpgworld`, `.rpgcampaign`, `.rpgcharacter` & offline sheets."""
    ruleset, ent, inv = _fixture_setup()

    # 1. Ruleset package export/import with default redaction & YAML blocks
    rpgrules = tmp_path / "sys.rpgrules"
    rs_man = export_ruleset_package(ruleset, rpgrules)
    assert rs_man.redacted_compendium is True
    with zipfile.ZipFile(rpgrules, "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert "REDACTION_NOTICE.txt" in names
        assert any(n.startswith("blocks/properties/") and n.endswith(".yaml") for n in names)
    imported_rs, imported_rs_man = import_ruleset_package(rpgrules)
    assert imported_rs.content_hash() == imported_rs_man.content_hash

    # 2. World package export/import with player_safe stripping of GM secrets
    rpgworld = tmp_path / "reef.rpgworld"
    world_data = {
        "world_id": "devils_reef",
        "regions": {"north_bay": {"name": "North Bay", "gm_secrets": "Hidden cult shrine"}},
    }
    w_man = export_world_package(
        world_data,
        rpgworld,
        package_id="devils_reef",
        name="Devil's Reef",
        assets={"coast_map": b"PNGDATA"},
        bundled_ruleset=ruleset,
        player_safe=True,
    )
    assert w_man.player_safe is True
    loaded_world, loaded_w_man, loaded_bundled = import_world_package(rpgworld)
    assert loaded_w_man.package_id == "devils_reef"
    assert loaded_bundled is not None
    assert "gm_secrets" not in str(loaded_world)

    # 3. Portable .rpgcharacter export/import & quest item stripping + printable sheets
    rpgchar = tmp_path / "clara.rpgcharacter"
    char_payload = export_character_package(
        ruleset,
        ent,
        rpgchar,
        inventory=inv,
        biography="Veteran investigator.",
        advancement_history=("session_1_advance",),
    )
    assert char_payload.character_id == "pc_scout"
    c_report = import_character_package(
        rpgchar,
        ruleset,
        require_host_approval=True,
        strip_quest_items=True,
    )
    assert c_report.hash_match == "exact"
    assert c_report.pending_host_approval is True
    assert c_report.stripped_quest_items == ("sun_relic",)
    assert c_report.character.inventory is not None
    assert "lantern_01" in c_report.character.inventory.items
    assert "sun_relic" not in c_report.character.inventory.items

    # Printable Markdown / @media print HTML / PDF sheets (filled & blank)
    md_sheet = export_character_sheet(
        ruleset, ent, inventory=inv, fmt="markdown", variant="filled"
    ).decode("utf-8")
    assert "Brass Lantern" in md_sheet
    blank_html = export_character_sheet(ruleset, ent, fmt="html", variant="blank").decode("utf-8")
    assert "@media print" in blank_html
    assert "[ ___ ]" in blank_html
    pdf_sheet = export_character_sheet(ruleset, ent, inventory=inv, fmt="pdf", variant="full")
    assert pdf_sheet.startswith(b"%PDF-1.4")

    # 4. Campaign package export/import (player_safe stripping + replay auto-repair)
    camp_src = tmp_path / "camp_src"
    ev_store = CampaignEventStore(camp_src)
    foe = ent.model_copy(
        update={"entity_id": "npc_foe", "name": "Sentinel", "is_player_controlled": False}
    )
    init_state = initialize_scene_state(ruleset, "camp_pkg", [ent, foe], scene_seed="pkg_seed")
    ev_store.initialize_campaign(
        CampaignPins(
            campaign_id="camp_pkg",
            name="Package Test",
            ruleset_id=ruleset.manifest.package_id,
            ruleset_hash=ruleset.content_hash(),
            scene_seed="pkg_seed",
        ),
        ruleset,
        init_state,
    )
    act_id = sorted(ruleset.actions)[0]
    res = execute_action(
        ruleset, init_state, "pc_scout", act_id, target_id="npc_foe", bypass_reactions=True
    )
    ev_store.append_events(ruleset, res.events)

    h_store = HandoutJournalCodexStore(camp_src)
    h_store.upsert_handout(
        HandoutBlock(handout_id="h_gm", title="GM Secret", visibility_mode="gm_only", gm_notes="X")
    )
    h_store.upsert_handout(
        HandoutBlock(
            handout_id="h_party",
            title="Public Clue",
            visibility_mode="all_party",
            gm_notes="Strip this note",
        )
    )
    c_store = ChronicleStore(camp_src)
    c_store.append_log(
        ChronicleLogEntry(
            log_id="l_gm",
            campaign_id="camp_pkg",
            event_seq=1,
            channel="comms_whispers",
            speaker_name="GM",
            text="Secret plot",
            gm_only=True,
            created_at_iso="2026-12-11T00:00:00Z",
        )
    )

    # Corrupt projection on disk to prove import repairs rather than failing
    conn = sqlite3.connect(str(camp_src / "campaign.sqlite"))
    conn.execute("UPDATE campaign_projections SET state_hash = 'broken', state_json = '{}'")
    conn.commit()
    conn.close()

    rpgcamp = tmp_path / "camp_pkg.rpgcampaign"
    c_man = export_campaign_package(ev_store, rpgcamp, player_safe=True)
    assert c_man.player_safe is True

    camp_dst = tmp_path / "camp_dst"
    rec_report, imp_c_man = import_campaign_package(rpgcamp, camp_dst, ruleset)
    assert imp_c_man.package_id == "camp_pkg"
    assert rec_report.verified is True
    assert rec_report.repaired is True
    assert rec_report.expected_state_hash == state_hash(res.state)

    dst_handouts = HandoutJournalCodexStore(camp_dst)
    assert dst_handouts.get_handout_for_seat("h_gm", seat_id="seat_host", is_gm=True) is None
    pub = dst_handouts.get_handout_for_seat("h_party", seat_id="seat_host", is_gm=True)
    assert pub is not None
    assert pub.gm_notes == ""
    assert ChronicleStore(camp_dst).search_logs(seat_id="seat_host", is_gm=True) == []


def test_session_lifecycle_end_of_session_pipeline_and_usage_ledger(tmp_path: Path) -> None:
    """Verify Session Lifecycle + 6-step reports + replay-isolated Usage Ledger & budgets."""
    ruleset, ent, _ = _fixture_setup()
    camp_dir = tmp_path / "camp_life"
    backup_dir = tmp_path / "life_backups"
    ev_store = CampaignEventStore(camp_dir)
    foe = ent.model_copy(
        update={"entity_id": "npc_foe", "name": "Sentinel", "is_player_controlled": False}
    )
    init_state = initialize_scene_state(ruleset, "camp_life", [ent, foe], scene_seed="life_seed")
    ev_store.initialize_campaign(
        CampaignPins(
            campaign_id="camp_life",
            name="Lifecycle Test",
            ruleset_id=ruleset.manifest.package_id,
            ruleset_hash=ruleset.content_hash(),
            scene_seed="life_seed",
        ),
        ruleset,
        init_state,
    )

    # Usage Ledger & Budget controls must NOT change Game SceneState hash!
    hash_before_usage = state_hash(ev_store.load_state(ruleset))
    ledger = UsageLedgerStore(camp_dir, campaign_id="camp_life")
    local_entry = ledger.record_call(
        provider="ollama",
        model="default-local",
        category="llm",
        task_id="narrate_room",
        session_id="sess_01",
        prompt_text="You enter the foggy lighthouse pier.",
        completion_text="The lantern creaks in the salt wind.",
    )
    assert local_entry.token_source == "estimated"
    assert local_entry.prompt_tokens == estimate_tokens("You enter the foggy lighthouse pier.")
    assert local_entry.estimated_cost_usd == 0.0

    cloud_entry = ledger.record_call(
        provider="openai",
        model="gpt-image-1",
        category="image",
        task_id="scene_backdrop",
        session_id="sess_01",
        images_count=2,
        prompt_tokens=100,
        completion_tokens=0,
    )
    assert cloud_entry.estimated_cost_usd == pytest.approx(0.08)

    budget = BudgetConfig(
        session_cap_usd=0.10,
        confirm_threshold_usd=0.05,
        overrun_policy="pause_and_fallback",
    )
    warn_check = ledger.check_budget(
        budget, category="image", estimated_call_cost_usd=0.0, session_id="sess_01"
    )
    assert warn_check.warning_80_pct is True
    assert warn_check.allowed is True

    block_check = ledger.check_budget(
        budget, category="image", estimated_call_cost_usd=0.05, session_id="sess_01"
    )
    assert block_check.exceeded_100_pct is True
    assert block_check.requires_confirmation is True
    assert block_check.allowed is False
    assert state_hash(ev_store.load_state(ruleset)) == hash_before_usage

    # Session Lifecycle: active -> crash detection -> resume -> wrap-up -> end pipeline
    lifecycle = SessionLifecycleManager(camp_dir)
    rec = lifecycle.start_session(ev_store, ruleset, session_id="sess_01")
    assert rec.phase == "active"

    # Simulate unclean crash detection & resume
    interrupted = lifecycle.detect_interrupted_sessions(ev_store)
    assert len(interrupted) == 1
    assert interrupted[0].phase == "interrupted"
    resumed = lifecycle.resume_interrupted_session(ev_store, "sess_01")
    assert resumed.phase == "active"

    suggested = lifecycle.suggest_wrap_up("sess_01", reason="scene_cleared")
    assert suggested.phase == "active"
    assert suggested.wrap_up_suggested is True

    act_id = sorted(ruleset.actions)[0]
    res = execute_action(
        ruleset, init_state, "pc_scout", act_id, target_id="npc_foe", bypass_reactions=True
    )
    ev_store.append_events(ruleset, res.events)

    c_store = ChronicleStore(camp_dir)
    c_store.append_log(
        ChronicleLogEntry(
            log_id="cl_1",
            campaign_id="camp_life",
            session_id="sess_01",
            event_seq=1,
            channel="ic_narrative",
            speaker_name="Clara",
            text="Slips past the sentinel.",
            created_at_iso="2026-12-11T00:00:00Z",
        )
    )
    c_store.append_log(
        ChronicleLogEntry(
            log_id="cl_gm",
            campaign_id="camp_life",
            session_id="sess_01",
            event_seq=2,
            channel="comms_whispers",
            speaker_name="GM",
            text="GM secret note omitted from player summary.",
            gm_only=True,
            created_at_iso="2026-12-11T00:01:00Z",
        )
    )

    wrapping = lifecycle.begin_wrap_up(ev_store, ruleset, "sess_01")
    assert wrapping.phase == "wrapping_up"

    ended, bundle = lifecycle.end_session(
        ev_store,
        ruleset,
        "sess_01",
        backup_dir=backup_dir,
        chronicle_store=c_store,
        tier_a_only=True,
        export_pdf=True,
    )
    assert ended.phase == "ended"
    assert ev_store.has_unclean_shutdown() is False
    assert any(s.step_id == "narrative_recap" and s.status == "skipped" for s in bundle.steps)
    assert Path(bundle.player_report_paths["pdf"]).read_bytes().startswith(b"%PDF-1.4")
    player_md = Path(bundle.player_report_paths["markdown"]).read_text(encoding="utf-8")
    gm_md = Path(bundle.gm_report_paths["markdown"]).read_text(encoding="utf-8")
    assert "GM secret note" not in player_md
    assert "GM secret note" in gm_md
