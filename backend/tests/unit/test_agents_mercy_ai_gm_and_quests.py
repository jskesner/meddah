"""Unit tests for RAW-Default Mercy Director, AI GM Orchestrator & Quest Director."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agents import (
    AiFallbackRouter,
    AiGmOrchestrator,
    ClueSourceSpec,
    ContextSectionInput,
    DeterministicGmDirector,
    EpisodeBlueprint,
    FrontThreatSpec,
    GmDifficultyConfig,
    LlmProviderConfig,
    LlmRequest,
    LlmRouter,
    MysteryClueMatrix,
    MysteryRevelationSpec,
    QuestGraph,
    QuestObjectiveSpec,
    QuestStageSpec,
    advance_episode_beat,
    advance_front_threat,
    build_gm_preset_config,
    discover_clue_source,
    evaluate_anti_tpk,
    evaluate_behind_screen_roll,
    evaluate_blunder_and_hints,
    evaluate_encounter_scaling,
    evaluate_enemy_targeting_doctrine,
    evaluate_quest_trigger,
    finalize_quest_abandonment,
    gm_override_abandonment,
    lint_three_clue_matrix,
    player_safe_quest_view,
    propose_emergent_quest,
    propose_quest_abandonment,
    resolve_companion_confrontation,
    vote_quest_abandonment,
)
from app.ruleset_vm import (
    EntityState,
    RulesetSchema,
    initialize_scene_state,
    replay_events,
    state_hash,
)
from app.world_gen import CampaignWorldOverlay, WorldNode, WorldTemplate


class _ScriptedAiTransport:
    def __init__(self, payloads: list[str]) -> None:
        self._payloads = list(payloads)

    def complete(self, config: LlmProviderConfig, request: LlmRequest) -> str:
        _ = (config, request)
        return self._payloads.pop(0) if self._payloads else "{}"


def _d20_ruleset() -> RulesetSchema:
    path = (
        Path(__file__).resolve().parents[3]
        / "sample_rulesets"
        / "showcase"
        / "classic_d20_fantasy"
        / "ruleset.json"
    )
    return RulesetSchema.model_validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.zero_ai
def test_raw_default_difficulty_mercy_and_ai_vm_consistency() -> None:
    """Verify strict RAW defaults, opt-in presets & ADR-0057 retry/fallback consistency."""
    raw = GmDifficultyConfig()
    assert raw.preset_id == "rules_as_written"
    assert raw.fudge_rolls is False
    assert raw.anti_tpk_override is False
    assert (
        evaluate_encounter_scaling(raw, base_threat_tier=6, party_tier=1).effective_threat_tier == 6
    )
    roll_raw = evaluate_behind_screen_roll(
        raw,
        is_boss=False,
        is_lethal_crit=True,
        consecutive_party_failures=6,
        would_instant_kill=True,
        has_min_survivable_state=True,
    )
    assert roll_raw.fudged is False
    assert roll_raw.reveal_roll_breakdown is True
    assert (
        evaluate_blunder_and_hints(
            raw, target_threat_tier=9, party_tier=1, hazard_tags=("lava",), requested_stage=2
        ).trigger_are_you_sure_warning
        is False
    )
    assert evaluate_anti_tpk(raw, incapacitated_ratio=0.90).intervened is False

    # Story-first merciful opt-in unlocks dampening, warnings, hints & capture TPK pivot
    mercy = build_gm_preset_config("story_first_merciful")
    assert mercy.fudge_rolls is True
    assert mercy.anti_tpk_override is True
    roll_mercy = evaluate_behind_screen_roll(
        mercy,
        is_boss=False,
        is_lethal_crit=True,
        consecutive_party_failures=5,
        would_instant_kill=False,
        has_min_survivable_state=True,
    )
    assert roll_mercy.fudged is True
    assert roll_mercy.downgrade_crit is True
    assert roll_mercy.nudge_luck_delta == -2

    blunder = evaluate_blunder_and_hints(
        mercy,
        target_threat_tier=8,
        party_tier=2,
        hint_ladder=("Look at the bronze sun dial.", "Turn the third ring east."),
        turns_stalled=4,
    )
    assert blunder.trigger_are_you_sure_warning is True
    assert blunder.hint_stage_revealed == 1
    assert "bronze sun dial" in blunder.hint_text

    assert (
        evaluate_anti_tpk(mercy, incapacitated_ratio=0.80).pivot_outcome == "surrender_or_capture"
    )
    wargame = build_gm_preset_config("tactical_challenge")
    doc = evaluate_enemy_targeting_doctrine(
        wargame, candidate_ids=("pc_1", "pc_2"), incapacitated_ids=("pc_1",)
    )
    assert doc.confirm_downed_targets is True
    assert doc.ordered_target_ids[0] == "pc_1"

    # AI GM Orchestrator: rejects hallucinated action/entity, retries, commits valid VM call!
    ruleset = _d20_ruleset()
    pc = EntityState(entity_id="pc_1", name="Rowan", is_player_controlled=True)
    foe = EntityState(entity_id="npc_1", name="Sentinel", is_player_controlled=False)
    state = initialize_scene_state(ruleset, "crypt_sc", [pc, foe], scene_seed="gm_seed")

    bad_then_good = _ScriptedAiTransport(
        [
            json.dumps(
                {
                    "narration": "You cast Meteor!",
                    "tool_calls": [
                        {
                            "tool_name": "execute_action",
                            "arguments": {"actor_id": "pc_1", "action_id": "nonexistent_spell"},
                        }
                    ],
                }
            ),
            json.dumps(
                {
                    "narration": "Rowan chants the Ward Litany and raises a shimmering barrier.",
                    "tool_calls": [
                        {
                            "tool_name": "execute_action",
                            "arguments": {"actor_id": "pc_1", "action_id": "ward_shield"},
                        },
                        {
                            "tool_name": "advance_clock",
                            "arguments": {"clock_id": "crypt_alarm", "delta": 1},
                        },
                    ],
                    "claimed_entity_ids": ["pc_1"],
                    "claimed_condition_ids": ["warded_shield"],
                }
            ),
        ]
    )
    orch = AiGmOrchestrator(
        AiFallbackRouter(
            LlmRouter(
                LlmProviderConfig(
                    tier="tier_b_local", provider="ollama", model="qwen2.5:7b-instruct"
                ),
                transport=bad_then_good,
            )
        ),
        DeterministicGmDirector(),
    )
    turn = orch.run_gm_turn(
        ruleset,
        state,
        actor_id="pc_1",
        player_input="raise my ward shield",
        context_sections=ContextSectionInput(
            scene_text="The Bone Sentinel blocks the vaulted arch.",
            chronology_stamp="[Date: Frostfall 4 | Night]",
            rules_slice="ward_shield grants warded_shield.",
        ),
    )
    assert turn.used_deterministic_fallback is False
    assert turn.retry_count == 1
    assert any("unknown action_id" in err for err in turn.rejected_reasons)
    assert "warded_shield" in turn.scene_state.entities["pc_1"].conditions
    assert turn.scene_state.clocks["crypt_alarm"] == 1
    assert state_hash(replay_events(ruleset, state, turn.vm_events)) == state_hash(turn.scene_state)


@pytest.mark.zero_ai
def test_quest_director_three_clue_matrix_episodes_and_abandonment() -> None:
    """Verify QuestGraph, FoW view, POI spawn, 3-Clue Matrix, 5-beat Episode & Abandonment."""
    q = QuestGraph(
        quest_id="q_ashfall",
        title="Rekindle the Sun-Relic",
        tier="major_quest",
        current_stage_id="s1",
        stages={
            "s1": QuestStageSpec(
                stage_id="s1",
                title="Learn the Ward",
                player_summary="Seek the Archivist Shade in the watchtower.",
                hidden_gm_notes="SECRET: Warden betrays Shade on stage 2.",
                objectives=(
                    QuestObjectiveSpec(
                        objective_id="o1",
                        description="Enter watchtower",
                        trigger_kind="room",
                        trigger_target="watchtower_ruin",
                    ),
                ),
                next_stage_id="s2",
            ),
            "s2": QuestStageSpec(
                stage_id="s2",
                title="Defeat Bone Sentinel",
                player_summary="Shatter the Bone Sentinel.",
                hidden_gm_notes="SECRET REWARD: Sun-Crest.",
                objectives=(
                    QuestObjectiveSpec(
                        objective_id="o2",
                        description="Defeat sentinel",
                        trigger_kind="kill",
                        trigger_target="npc_sentinel",
                    ),
                ),
                is_terminal_success=True,
            ),
        },
    )
    view = player_safe_quest_view(q)
    assert "hidden_gm_notes" not in json.dumps(view)
    assert "Defeat Bone Sentinel" not in json.dumps(view)

    q_s2, advanced = evaluate_quest_trigger(q, "room", "watchtower_ruin")
    assert advanced is True
    assert q_s2.current_stage_id == "s2"
    q_done, finished = evaluate_quest_trigger(q_s2, "kill", "npc_sentinel")
    assert finished is True
    assert q_done.status == "completed"

    # Emergent quest + POI stub spawned in CampaignWorldOverlay without mutating base world
    world = WorldTemplate(
        world_id="w_q",
        name="Reach",
        nodes={"town": WorldNode(node_id="town", name="Oakhaven", scale=4)},
    )
    ov = CampaignWorldOverlay(campaign_id="c_q", base_world_id="w_q")
    eq, next_ov = propose_emergent_quest(
        "Apprentice vanished near the Old Quarry.",
        quest_id="q_quarry",
        title="The Missing Apprentice",
        giver_npc_id="npc_smith",
        target_poi_id="poi_old_quarry",
        target_poi_name="Old Quarry",
        anchor_node_id="town",
        world=world,
        overlay=ov,
    )
    assert eq.linked_poi_node_ids == ("poi_old_quarry",)
    assert next_ov.node_overrides["poi_old_quarry"].is_stub is True

    # 3-Clue Matrix bottleneck detection
    bad_matrix = MysteryClueMatrix(
        matrix_id="m1",
        title="Cult Ledger",
        revelations={
            "rev_culprit": MysteryRevelationSpec(
                revelation_id="rev_culprit",
                title="Magistrate Identity",
                clue_sources=(
                    ClueSourceSpec(source_id="c1", kind="room_prop", label="Signet"),
                    ClueSourceSpec(source_id="c2", kind="npc_dialogue", label="Guard confession"),
                ),
            )
        },
    )
    assert lint_three_clue_matrix(bad_matrix)[0].code == "CLUE-BOTTLENECK"
    good_matrix = MysteryClueMatrix(
        matrix_id="m1",
        title="Cult Ledger",
        revelations={
            "rev_culprit": MysteryRevelationSpec(
                revelation_id="rev_culprit",
                title="Magistrate Identity",
                clue_sources=(
                    ClueSourceSpec(source_id="c1", kind="room_prop", label="Signet"),
                    ClueSourceSpec(source_id="c2", kind="npc_dialogue", label="Guard confession"),
                    ClueSourceSpec(source_id="c3", kind="handout", label="Coded ledger"),
                ),
            )
        },
    )
    assert lint_three_clue_matrix(good_matrix) == ()
    revealed = discover_clue_source(good_matrix, "rev_culprit", "c3")
    assert revealed.revelations["rev_culprit"].revealed is True

    # 5-Beat Episode & Front threat progression
    ep = EpisodeBlueprint(episode_id="ep1", title="Devil's Reef", target_turns=20)
    ep = advance_episode_beat(ep, turns_delta=12)
    assert ep.current_beat == "climax_showdown"
    ep = advance_episode_beat(ep, force_next_beat=True)
    assert ep.current_beat == "epilogue_bridge"
    front = advance_front_threat(
        FrontThreatSpec(
            front_id="f1",
            title="Cult Tide",
            impending_doom="Flood the harbor",
            clock_id="clk_f1",
            segments=3,
        ),
        steps=3,
    )
    assert front.resolved is True

    # Multiplayer Quest Abandonment vote + companion high-stake confrontation + GM override
    prop = propose_quest_abandonment(
        eq,
        "seat_1",
        required_voters=("seat_1", "seat_2", "seat_3"),
        companion_stake_tier="high",
    )
    assert prop.status == "voting"
    prop = vote_quest_abandonment(
        prop, "seat_2", "abandon", required_voters=("seat_1", "seat_2", "seat_3")
    )
    assert prop.status == "pending_confrontation"
    lost_confrontation = resolve_companion_confrontation(prop, winner="companion")
    assert lost_confrontation.status == "kept_vetoed"
    forced = gm_override_abandonment(lost_confrontation, gm_seat_id="seat_gm", approve=True)
    abandoned_q = finalize_quest_abandonment(eq, forced)
    assert abandoned_q.status == "abandoned"
