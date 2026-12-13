"""Latency budget benchmarks proving <5ms p95 across Phase 4A Zero-AI engines."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from app.agents import (
    CanonicalDeedLedger,
    DeterministicDialogueBroker,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    match_freeform_intent,
    score_tactical_actions,
)
from app.ruleset_vm import EntityState, RulesetSchema, VmEvent, initialize_scene_state


def _p95_ms(durations_sec: list[float]) -> float:
    ordered = sorted(durations_sec)
    idx = min(len(ordered) - 1, int(0.95 * len(ordered)))
    return ordered[idx] * 1000.0


@pytest.mark.zero_ai
@pytest.mark.perf
def test_agents_phase4a_hot_paths_under_5ms_p95() -> None:
    """Assert p95 latency stays strictly < 5.0 ms for deeds, dialogue, intent & tactics."""
    d20_path = (
        Path(__file__).resolve().parents[3]
        / "sample_rulesets"
        / "showcase"
        / "classic_d20_fantasy"
        / "ruleset.json"
    )
    ruleset = RulesetSchema.model_validate(json.loads(d20_path.read_text(encoding="utf-8")))
    pc = EntityState(entity_id="pc_1", name="Rowan", is_player_controlled=True)
    foe = EntityState(entity_id="npc_1", name="Sentry", is_player_controlled=False)
    state = initialize_scene_state(ruleset, "perf_scene", [pc, foe], scene_seed="p4a_perf")

    vm_events = (
        VmEvent(
            event_id="ev_1",
            event_type="ACTION_EXECUTED",
            actor_id="pc_1",
            payload={"action_id": "melee_strike", "target_id": "npc_1", "total": 16},
        ),
        VmEvent(
            event_id="ev_2",
            event_type="CONDITION_CHANGED",
            actor_id="pc_1",
            payload={"entity_id": "npc_1", "op": "add", "condition_id": "proned"},
        ),
    )

    digest_times: list[float] = []
    with CanonicalDeedLedger(":memory:") as ledger:
        for idx in range(200):
            t0 = time.perf_counter()
            ledger.record_scene_digest_from_events(
                "camp_perf", "s1", f"scene_{idx}", vm_events, location_id="hall"
            )
            digest_times.append(time.perf_counter() - t0)

    broker = DeterministicDialogueBroker()
    broker.register_npc(
        NpcDialogueProfile(
            npc_id="npc_perf",
            name="Quartermaster",
            knowledge_entries=tuple(
                NpcKnowledgeEntry(
                    entry_id=f"entry_{i}",
                    topic_label=f"Harbor Topic {i}",
                    keywords=("pier", "crate", "manifest", f"code_{i}"),
                    default_response=f"Cargo crate {i} was unloaded on the north pier.",
                )
                for i in range(16)
            ),
        )
    )
    dialogue_times: list[float] = []
    for _ in range(250):
        t0 = time.perf_counter()
        broker.ask_freeform("npc_perf", "where was the cargo crate unloaded on the pier?")
        dialogue_times.append(time.perf_counter() - t0)
    broker.close()

    intent_times: list[float] = []
    for idx in range(250):
        t0 = time.perf_counter()
        match_freeform_intent(
            ruleset, pc, "vault over the table and strike the sentinel", prompt_seq=idx + 1
        )
        intent_times.append(time.perf_counter() - t0)

    tactics_times: list[float] = []
    for _ in range(250):
        t0 = time.perf_counter()
        score_tactical_actions(ruleset, state, "npc_1")
        tactics_times.append(time.perf_counter() - t0)

    assert _p95_ms(digest_times) < 5.0
    assert _p95_ms(dialogue_times) < 5.0
    assert _p95_ms(intent_times) < 5.0
    assert _p95_ms(tactics_times) < 5.0
