"""Unit tests for CanonicalDeedLedger & DeterministicDialogueBroker (Zero-AI)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agents import (
    CanonicalDeedLedger,
    DeedFact,
    DeterministicDialogueBroker,
    DialogueOutcomeSpec,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    disposition_tier_for_score,
)
from app.mud_parser import resolve_emote
from app.ruleset_vm import (
    ActionBlock,
    EffectSpec,
    EntityState,
    OutcomeTier,
    PackageManifest,
    RandomizerSpec,
    ResolutionMechanicBlock,
    RulesetSchema,
    VmEvent,
    initialize_scene_state,
)


@pytest.mark.zero_ai
def test_canonical_deed_ledger_persistence_fts_rollup_and_hot_swap(tmp_path: Path) -> None:
    """Verify file-backed WAL DeedLedger, 50+ deed FTS search, rollups & hot-swap context."""
    db_file = tmp_path / "campaign_deeds.sqlite"
    with CanonicalDeedLedger(db_file) as ledger:
        events = (
            VmEvent(
                event_id="e1",
                event_type="ACTION_EXECUTED",
                actor_id="pc_rowan",
                payload={
                    "action_id": "strike",
                    "target_id": "cult_warden",
                    "tier_id": "success",
                    "total": 18,
                },
            ),
            VmEvent(
                event_id="e2",
                event_type="CONDITION_CHANGED",
                actor_id="pc_rowan",
                payload={"entity_id": "cult_warden", "op": "add", "condition_id": "prone"},
            ),
            VmEvent(
                event_id="e3",
                event_type="CLOCK_ADVANCED",
                actor_id="gm",
                payload={"clock_id": "ritual_alert", "new_value": 4},
            ),
        )
        deeds, scene_sum = ledger.record_scene_digest_from_events(
            "camp_1",
            "sess_01",
            "crypt_hall",
            events,
            location_id="sunken_crypt",
            faction_ids=("iron_order",),
            base_tags=("combat",),
        )
        assert len(deeds) == 3
        assert scene_sum.tier == "scene"

        # Add 50+ historical session deeds across long campaign history
        for idx in range(55):
            ledger.record_deed(
                DeedFact(
                    deed_id=f"hist_{idx:03d}",
                    campaign_id="camp_1",
                    session_id=f"sess_{idx:02d}",
                    scene_id=f"scene_{idx:02d}",
                    event_seq=idx + 10,
                    actor_id="pc_rowan",
                    location_id="harbor_ward" if idx % 2 == 0 else "ash_ridge",
                    faction_ids=("harbor_guild",) if idx % 2 == 0 else ("smugglers",),
                    tags=("smuggling", "beacon") if idx == 42 else ("patrol",),
                    importance=9 if idx == 42 else 4,
                    summary=(
                        "Sealed the hidden smuggling beacon beneath Lantern Pier."
                        if idx == 42
                        else f"Routine frontier patrol leg #{idx}."
                    ),
                )
            )

        # Pin, edit & soft-delete
        ledger.pin_deed("hist_042", pinned=True)
        ledger.edit_deed_summary("hist_001", "Edited watch note at north gate.")
        ledger.delete_deed("hist_002")
        assert ledger.get_deed("hist_001") is not None
        assert ledger.get_deed("hist_001").provenance == "user_edit"  # type: ignore[union-attr]
        assert all(
            d.deed_id != "hist_002" for d in ledger.query_deeds(campaign_id="camp_1", limit=100)
        )

        # Hierarchical rollup decays non-pinned summaries while protecting pinned summaries
        sess_sum = ledger.roll_up_summaries(
            "camp_1",
            source_tier="scene",
            target_tier="session",
            scope_id="sess_01",
            decay_factor=0.8,
        )
        assert sess_sum.tier == "session"
        scene_rows = ledger.list_summaries("camp_1", tier="scene")
        assert scene_rows[0].decay_score == pytest.approx(0.8)

    # Re-open from disk and confirm persistence + FTS5 + hot-swap export
    with CanonicalDeedLedger(db_file) as reopened:
        hits = reopened.query_deeds(
            campaign_id="camp_1",
            query="beacon",
            faction_id="harbor_guild",
            tag="smuggling",
        )
        assert [h.deed_id for h in hits] == ["hist_042"]
        hot_ctx = reopened.export_hot_swap_context("camp_1", max_deeds=10, max_summaries=5)
        assert hot_ctx["campaign_id"] == "camp_1"
        assert isinstance(hot_ctx["canonical_deeds"], list)
        assert len(hot_ctx["canonical_deeds"]) == 10


@pytest.mark.zero_ai
def test_dialogue_broker_chips_fts_valence_and_social_contest() -> None:
    """Verify Topic Chips, gates, FTS5 synonym lookup, emote valence & Layer-0 contest."""
    assert disposition_tier_for_score(-40, 0, 0) == "hostile"
    assert disposition_tier_for_score(0, 0, 0) == "neutral"
    assert disposition_tier_for_score(30, 10, 0) == "friendly"
    assert disposition_tier_for_score(60, 0, 0) == "trusted"

    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="dlg_sys", name="Dialogue Test", version="0.1.0"
        ),
        resolutions={
            "social_check": ResolutionMechanicBlock(
                mech_id="social_check",
                label="Social Sway",
                randomizer=RandomizerSpec(kind="none", base_value=1),
                tiers=(OutcomeTier(tier_id="success", label="Success", condition="true"),),
            )
        },
        actions={
            "sway_npc": ActionBlock(
                action_id="sway_npc",
                label="Persuade",
                resolution_id="social_check",
                default_effects=(
                    EffectSpec(kind="emit_message", target_scope="scene", formula="1"),
                ),
            )
        },
    )
    pc = EntityState(entity_id="pc_1", name="Mara", is_player_controlled=True)
    state = initialize_scene_state(ruleset, "dlg_scene", [pc], scene_seed="dlg_seed")

    broker = DeterministicDialogueBroker()
    broker.register_npc(
        NpcDialogueProfile(
            npc_id="npc_smith",
            name="Garrick",
            temperament="pragmatic",
            trust=5,
            social_action_bindings={"persuade": "sway_npc"},
            knowledge_entries=(
                NpcKnowledgeEntry(
                    entry_id="topic_cult",
                    topic_label="Where the cultists fled",
                    keywords=("quarry", "tracks", "smoke"),
                    required_clue_ids=("clue_ash_boot",),
                    default_response="A masked band hauled crates east toward the Old Quarry.",
                    outcome=DialogueOutcomeSpec(
                        reveal_clue_ids=("clue_quarry_map",),
                        trust_delta=4,
                    ),
                ),
                NpcKnowledgeEntry(
                    entry_id="topic_rumor",
                    topic_label="Harbor rumors",
                    keywords=("harbor", "rumor"),
                    is_rumor=True,
                    responses_by_tier={
                        "neutral": "Ships have been docking late without lantern signals.",
                        "friendly": "Between friends, the harbormaster takes silver to look away.",
                    },
                    default_response="Something stirs by the harbor.",
                ),
            ),
        )
    )

    # Without clue_ash_boot, topic_cult is locked; freeform query should skip locked & fallback
    chips_locked = broker.list_topic_chips("npc_smith")
    cult_chip = next(c for c in chips_locked if c.entry_id == "topic_cult")
    assert cult_chip.unlocked is False
    locked_reply = broker.select_topic_chip("npc_smith", "topic_cult")
    assert locked_reply.matched_via == "fallback"

    # With clue_ash_boot, synonym query ("where did the sect hide?") matches topic_cult via FTS5!
    fts_reply = broker.ask_freeform(
        "npc_smith",
        "where did the sect hide?",
        discovered_clues=("clue_ash_boot",),
    )
    assert fts_reply.matched_via == "fts5_query"
    assert fts_reply.matched_entry_id == "topic_cult"
    assert "Old Quarry" in fts_reply.reply_text
    assert fts_reply.outcome.reveal_clue_ids == ("clue_quarry_map",)

    # Unknown topic returns temperament bark cleanly
    unknown_reply = broker.ask_freeform("npc_smith", "tell me about astronomical constellations")
    assert unknown_reply.matched_via == "fallback"
    assert "confirm" in unknown_reply.reply_text

    # mud_parser emote valence reaction shifts NPC trust/respect deterministically
    bow = resolve_emote("bow")
    assert bow is not None
    val_res = broker.react_to_social_valence("npc_smith", (bow.valence,))
    assert val_res.matched_via == "social_valence"
    assert val_res.trust_after > fts_reply.trust_after

    # Bound social contest executes Layer-0 action & advances persuasion clock
    contest_res, next_state, events = broker.attempt_social_contest(
        "npc_smith",
        "persuade",
        ruleset=ruleset,
        state=state,
        actor_id="pc_1",
        clock_id="smith_trust",
    )
    assert contest_res.matched_via == "social_contest"
    assert broker.get_profile("npc_smith").persuasion_clocks["smith_trust"] == 1
    assert len(events) >= 1
    assert next_state.event_seq > state.event_seq
    broker.close()
