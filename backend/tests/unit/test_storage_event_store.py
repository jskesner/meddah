"""Unit tests for Phase 3A WAL SQLite event store, timeline forks, repairs & backups."""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

import pytest

from app.ingestion import SystemWizardConfig, run_deterministic_system_wizard
from app.ruleset_vm import (
    EntityState,
    RulesetSchema,
    SceneState,
    VmEvent,
    apply_sheet_override,
    execute_action,
    initialize_scene_state,
    state_hash,
)
from app.storage import (
    CampaignEventStore,
    CampaignPins,
)

pytestmark = pytest.mark.zero_ai


def _make_ruleset_and_state() -> tuple[RulesetSchema, SceneState]:
    ruleset, _ = run_deterministic_system_wizard(
        SystemWizardConfig(
            package_id="p3a_store_test",
            name="P3A Store Ruleset",
            paradigm="roll_over",
            covert_pillars=("stealth", "theft", "disguise"),
        )
    )
    lead = EntityState(
        entity_id="pc_hero",
        name="Rowan",
        base_properties={
            k: (v.default_value if isinstance(v.default_value, int) else 2)
            for k, v in ruleset.properties.items()
            if v.formula is None
        },
        pools={
            k: (v.default_current if isinstance(v.default_current, int) else 12)
            for k, v in ruleset.resource_pools.items()
        },
        is_player_controlled=True,
    )
    foe = EntityState(
        entity_id="npc_guard",
        name="Watchman",
        base_properties=dict(lead.base_properties),
        pools=dict(lead.pools),
        is_player_controlled=False,
    )
    init = initialize_scene_state(ruleset, "camp_p3a", [lead, foe], scene_seed="p3a_seed")
    return ruleset, init


def test_event_store_wal_append_rewind_fork_repair_and_rolling_backups(tmp_path: Path) -> None:
    """Verify WAL persistence, undo/rewind, timeline branching, corruption repair & rolling zip."""
    ruleset, init = _make_ruleset_and_state()
    camp_dir = tmp_path / "campaign_alpha"
    store = CampaignEventStore(camp_dir)
    pins = CampaignPins(
        campaign_id="camp_p3a",
        name="Alpha Campaign",
        ruleset_id=ruleset.manifest.package_id,
        ruleset_hash=ruleset.content_hash(),
        scene_seed="p3a_seed",
    )
    init_cp = store.initialize_campaign(pins, ruleset, init)
    assert init_cp.event_seq == 0
    assert (camp_dir / "pins.json").is_file()
    assert (camp_dir / "campaign.sqlite").is_file()

    # Check WAL mode is active
    conn = sqlite3.connect(str(camp_dir / "campaign.sqlite"))
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()
    assert str(mode).lower() == "wal"

    # Append 2 events sequentially with optimistic seq check
    act_id = sorted(ruleset.actions)[0]
    res1 = execute_action(
        ruleset, init, "pc_hero", act_id, target_id="npc_guard", bypass_reactions=True
    )
    state1 = store.append_events(ruleset, res1.events, expected_seq=0)
    assert state1.event_seq == len(res1.events)

    _, ov_evt = apply_sheet_override(
        ruleset,
        state1,
        entity_id="pc_hero",
        add_tags=("scouted",),
        actor_seat_id="seat_host",
        reason="field_test",
    )
    state2 = store.append_events(ruleset, (ov_evt,), expected_seq=state1.event_seq)
    assert "scouted" in state2.entities["pc_hero"].tags
    with pytest.raises(ValueError, match="Optimistic concurrency"):
        store.append_events(ruleset, (ov_evt,), expected_seq=0)

    cp1 = store.create_checkpoint(ruleset, label="mid_scene")
    assert cp1.event_seq == state2.event_seq

    # Fork timeline at seq 1 BEFORE the override, then switch branches
    branch = store.fork_timeline(
        ruleset,
        "what_if_stealth",
        "Negotiate Branch",
        from_branch_id="main",
        fork_event_seq=state1.event_seq,
    )
    assert branch.head_event_seq == state1.event_seq
    fork_state = store.load_state(ruleset, branch_id="what_if_stealth")
    assert "scouted" not in fork_state.entities["pc_hero"].tags

    # Corrupt main projection intentionally -> verify_and_repair_projection fixes automatically
    conn_corrupt = sqlite3.connect(str(camp_dir / "campaign.sqlite"))
    conn_corrupt.execute(
        "UPDATE campaign_projections SET state_hash = 'deadbeef', state_json = '{}' "
        "WHERE branch_id = 'main'"
    )
    conn_corrupt.commit()
    conn_corrupt.close()

    rep = store.verify_and_repair_projection(ruleset, branch_id="main")
    assert rep.verified is True
    assert rep.repaired is True
    assert rep.expected_state_hash == state_hash(state2)
    assert store.load_state(ruleset, branch_id="main").event_seq == state2.event_seq

    # Undo 1 event back to state1 hash parity
    undo_cp = store.undo_last_events(ruleset, count=1, branch_id="main")
    assert undo_cp.event_seq == state1.event_seq
    assert undo_cp.state_hash == state_hash(state1)

    # Crash detection & media store
    store.mark_session_dirty("sess_crash")
    assert store.has_unclean_shutdown() is True
    digest = store.store_media_bytes(b"binary-map-bytes", subdir="assets")
    assert store.read_media_bytes(digest, subdir="assets") == b"binary-map-bytes"

    # Rolling backups prune beyond max_backups=3 and restore cleanly
    backup_dir = tmp_path / "backups"
    manifests = [
        store.create_rolling_backup(backup_dir, max_backups=3, reason=f"rot_{i}") for i in range(5)
    ]
    zips_left = sorted(backup_dir.glob("*.zip"))
    assert len(zips_left) == 3

    restore_dir = tmp_path / "restored_alpha"
    rec = CampaignEventStore.restore_from_backup(
        Path(manifests[-1].archive_path), restore_dir, ruleset
    )
    assert rec.verified is True
    assert rec.expected_state_hash == state_hash(state1)

    # Zip-Slip path traversal in backup archive is rejected
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../etc/passwd", "evil")
    with pytest.raises(ValueError, match="Unsafe path"):
        CampaignEventStore.restore_from_backup(bad_zip, tmp_path / "evil_dest", ruleset)

    _ = VmEvent
