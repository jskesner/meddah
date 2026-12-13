"""Phase 4 Dual-Track Acceptance Gate: Track 1 (Tier A Zero-AI) + Track 2 (Tier B Ollama)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.agents import (
    AiFallbackRouter,
    AiGmOrchestrator,
    CanonicalDeedLedger,
    ClueSourceSpec,
    ContextBudgetConfig,
    ContextSectionInput,
    DeterministicDialogueBroker,
    DeterministicGmDirector,
    GmDifficultyConfig,
    LlmProviderConfig,
    LlmRequest,
    LlmRouter,
    MysteryClueMatrix,
    MysteryRevelationSpec,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    PromptLibrary,
    QuestGraph,
    QuestObjectiveSpec,
    QuestStageSpec,
    compile_session_recap,
    discover_clue_source,
    evaluate_quest_trigger,
    lint_three_clue_matrix,
)
from app.ruleset_vm import (
    EntityState,
    RulesetSchema,
    initialize_scene_state,
    replay_events,
    state_hash,
)


class _TierBMockOllamaTransport:
    """Simulated Tier-B 7-14B schema-constrained Ollama client for deterministic CI gate."""

    def __init__(self) -> None:
        self.call_count = 0
        self.schemas_seen: list[dict[str, object] | None] = []
        self._turn = 0

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        _ = config
        self.call_count += 1
        self.schemas_seen.append(request.json_schema)
        self._turn += 1
        if self._turn == 1:
            # Inject 1 hallucinated action on first try to verify ADR-0057 retry recovery!
            return json.dumps(
                {
                    "narration": "Illegal try.",
                    "tool_calls": [
                        {
                            "tool_name": "execute_action",
                            "arguments": {"actor_id": "pc_hero", "action_id": "fly_away"},
                        }
                    ],
                }
            )
        if self._turn == 2:
            return json.dumps(
                {
                    "narration": "You recite the Ward Litany and invoke solar protection.",
                    "tool_calls": [
                        {
                            "tool_name": "execute_action",
                            "arguments": {"actor_id": "pc_hero", "action_id": "ward_shield"},
                        }
                    ],
                    "claimed_entity_ids": ["pc_hero"],
                    "claimed_condition_ids": ["warded_shield"],
                }
            )
        return json.dumps(
            {
                "narration": "You lunge forward and strike the Bone Sentinel cleanly.",
                "tool_calls": [
                    {
                        "tool_name": "execute_action",
                        "arguments": {
                            "actor_id": "pc_hero",
                            "action_id": "melee_strike",
                            "target_id": "npc_sentinel",
                        },
                    }
                ],
                "claimed_entity_ids": ["pc_hero", "npc_sentinel"],
            }
        )


def _load_classic_d20() -> RulesetSchema:
    path = (
        Path(__file__).resolve().parents[3]
        / "sample_rulesets"
        / "showcase"
        / "classic_d20_fantasy"
        / "ruleset.json"
    )
    return RulesetSchema.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _build_ashfall_quest_and_clues() -> tuple[QuestGraph, MysteryClueMatrix]:
    quest = QuestGraph(
        quest_id="q_ashfall_crypt",
        title="The Sunken Crypt of Ashfall",
        tier="major_quest",
        current_stage_id="learn_ward",
        stages={
            "learn_ward": QuestStageSpec(
                stage_id="learn_ward",
                title="Master the Ward Litany",
                player_summary="Speak with the Archivist Shade and survive the Astrolabe trial.",
                objectives=(
                    QuestObjectiveSpec(
                        objective_id="obj_ward",
                        description="Activate Ward Shield",
                        trigger_kind="rp_milestone",
                        trigger_target="ward_litany_active",
                    ),
                ),
                next_stage_id="defeat_sentinel",
            ),
            "defeat_sentinel": QuestStageSpec(
                stage_id="defeat_sentinel",
                title="Shatter the Bone Sentinel",
                player_summary="Rekindle the Sun-Relic beneath Ashfall.",
                objectives=(
                    QuestObjectiveSpec(
                        objective_id="obj_boss",
                        description="Defeat Bone Sentinel",
                        trigger_kind="kill",
                        trigger_target="npc_sentinel",
                    ),
                ),
                is_terminal_success=True,
            ),
        },
    )
    matrix = MysteryClueMatrix(
        matrix_id="mat_ashfall",
        title="Secrets of the Ward Litany",
        revelations={
            "rev_ward": MysteryRevelationSpec(
                revelation_id="rev_ward",
                title="How to Break the Sentinel's Shell",
                secret_summary="Invoke ward_shield before entering the vault.",
                clue_sources=(
                    ClueSourceSpec(source_id="src_board", kind="room_prop", label="Notice Board"),
                    ClueSourceSpec(source_id="src_shade", kind="npc_dialogue", label="Archivist"),
                    ClueSourceSpec(source_id="src_diary", kind="handout", label="Warden Scroll"),
                ),
            )
        },
    )
    return quest, matrix


@pytest.mark.zero_ai
@pytest.mark.conformance
def test_phase4_dual_track_tier_a_deterministic_and_tier_b_gate() -> None:
    """Execute Track 1 (Tier A Zero-AI) and Track 2 (Tier B grammar-constrained) d20 gates."""
    ruleset = _load_classic_d20()
    hero = EntityState(
        entity_id="pc_hero",
        name="Rowan",
        is_player_controlled=True,
        pools=dict.fromkeys(ruleset.resource_pools, 20),
    )
    sentinel = EntityState(
        entity_id="npc_sentinel",
        name="Bone Sentinel",
        is_player_controlled=False,
        pools=dict.fromkeys(ruleset.resource_pools, 20),
    )
    init_state = initialize_scene_state(
        ruleset, "ashfall_crypt", [hero, sentinel], scene_seed="p4_dual_track"
    )

    # Strict RAW default verification
    raw_cfg = GmDifficultyConfig()
    assert raw_cfg.fudge_rolls is False
    assert raw_cfg.anti_tpk_override is False

    # === TRACK 1: Tier A (AI_PROVIDER=none, 0 LLM calls) ===
    quest_a, matrix_a = _build_ashfall_quest_and_clues()
    assert lint_three_clue_matrix(matrix_a) == ()
    matrix_a = discover_clue_source(matrix_a, "rev_ward", "src_shade")
    assert matrix_a.revelations["rev_ward"].revealed is True

    broker = DeterministicDialogueBroker()
    broker.register_npc(
        NpcDialogueProfile(
            npc_id="npc_archivist_shade",
            name="Archivist Shade",
            knowledge_entries=(
                NpcKnowledgeEntry(
                    entry_id="k_ward",
                    topic_label="Ward Litany",
                    keywords=("seal", "ward", "sentinel"),
                    default_response="Speak the Ward Litany at the Fallen Astrolabe.",
                ),
            ),
        )
    )
    director = DeterministicGmDirector()
    dlg = director.handle_dialogue(broker, "npc_archivist_shade", "Tell me about the seal")
    assert dlg.dialogue_reply is not None
    assert "Ward Litany" in dlg.dialogue_reply.reply_text
    broker.close()

    tier_a_router = AiFallbackRouter(
        LlmRouter(LlmProviderConfig(tier="tier_a_none", provider="none"))
    )
    orch_a = AiGmOrchestrator(
        tier_a_router,
        director,
        PromptLibrary(),
        budget_config=ContextBudgetConfig(max_total_tokens=4096),
    )
    t1_a = orch_a.run_gm_turn(
        ruleset,
        init_state,
        actor_id="pc_hero",
        player_input="invoke the ward shield and disarm the trap",
        context_sections=ContextSectionInput(scene_text="Moonlit Watchtower"),
        target_id="npc_sentinel",
    )
    assert t1_a.used_deterministic_fallback is True
    assert len(t1_a.roll_prompts) == 1
    quest_a, _ = evaluate_quest_trigger(quest_a, "rp_milestone", "ward_litany_active")
    quest_a, _ = evaluate_quest_trigger(quest_a, "kill", "npc_sentinel")
    assert quest_a.status == "completed"

    # === TRACK 2: Tier B Local 7-14B Grammar-Constrained Gate ===
    transport_b = _TierBMockOllamaTransport()
    orch_b = AiGmOrchestrator(
        AiFallbackRouter(
            LlmRouter(
                LlmProviderConfig(
                    tier="tier_b_local", provider="ollama", model="qwen2.5:7b-instruct"
                ),
                transport=transport_b,
            )
        ),
        director,
        PromptLibrary(),
        budget_config=ContextBudgetConfig(max_total_tokens=4096),
    )
    events_b = []
    turn1_b = orch_b.run_gm_turn(
        ruleset,
        init_state,
        actor_id="pc_hero",
        player_input="chant ward_shield",
        context_sections=ContextSectionInput(
            scene_text="Watchtower Battlements",
            chronology_stamp="[Day 1 | Dusk | Clear]",
            rules_slice="Actions: ward_shield, melee_strike",
        ),
    )
    assert turn1_b.used_deterministic_fallback is False
    assert turn1_b.retry_count == 1
    assert turn1_b.prompt_tokens <= 4096
    assert len(turn1_b.prompt_hash) == 64
    assert "warded_shield" in turn1_b.scene_state.entities["pc_hero"].conditions
    events_b.extend(turn1_b.vm_events)

    turn2_b = orch_b.run_gm_turn(
        ruleset,
        turn1_b.scene_state,
        actor_id="pc_hero",
        player_input="strike the Bone Sentinel",
        context_sections=ContextSectionInput(scene_text="Ossuary Vault"),
        target_id="npc_sentinel",
    )
    assert turn2_b.used_deterministic_fallback is False
    events_b.extend(turn2_b.vm_events)
    assert all(s is not None for s in transport_b.schemas_seen)
    assert state_hash(replay_events(ruleset, init_state, events_b)) == state_hash(
        turn2_b.scene_state
    )

    with CanonicalDeedLedger(":memory:") as ledger:
        deeds, summ = ledger.record_scene_digest_from_events(
            "camp_dual", "sess_01", "ashfall_crypt", events_b, location_id="vault"
        )
        recap = compile_session_recap(
            deeds, (summ,), active_quest_titles=(quest_a.title,), episode_title="Ashfall Gate"
        )
        assert "Ashfall Gate" in recap
        assert len(deeds) >= 2


@pytest.mark.tier_b_eval
def test_phase4_live_ollama_tier_b_eval() -> None:
    """Opt-in live Ollama Tier-B evaluation gate enabled when OLLAMA_BASE_URL is configured."""
    base_url = os.environ.get("OLLAMA_BASE_URL", "").strip()
    if not base_url:
        pytest.skip(
            "Set OLLAMA_BASE_URL (and optionally OLLAMA_MODEL) to run live Ollama Tier-B eval."
        )

    model = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b-instruct").strip() or "qwen2.5:7b-instruct"
    ruleset = _load_classic_d20()
    hero = EntityState(
        entity_id="pc_hero",
        name="Vesper",
        is_player_controlled=True,
        base_properties={"might": 14, "agility": 12, "tier": 1},
        pools={"hp": 22, "spell_slots": 2},
    )
    sentinel = EntityState(
        entity_id="npc_sentinel",
        name="Bone Sentinel",
        base_properties={"might": 14, "armor_class": 13, "tier": 1},
        pools={"hp": 18},
    )
    init_state = initialize_scene_state(ruleset, "live_tier_b", [hero, sentinel])
    orch = AiGmOrchestrator(
        AiFallbackRouter(
            LlmRouter(
                LlmProviderConfig(
                    tier="tier_b_local",
                    provider="ollama",
                    model=model,
                    base_url=base_url,
                    timeout_seconds=30.0,
                )
            )
        ),
        DeterministicGmDirector(),
        PromptLibrary(),
        budget_config=ContextBudgetConfig(max_total_tokens=4096),
    )
    turn = orch.run_gm_turn(
        ruleset,
        init_state,
        actor_id="pc_hero",
        player_input="inspect the ancient archway carefully",
        context_sections=ContextSectionInput(scene_text="Sunken Crypt"),
    )
    assert isinstance(turn.narration, str)
    assert len(turn.narration) > 0
