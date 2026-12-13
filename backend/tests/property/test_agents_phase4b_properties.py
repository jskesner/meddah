"""Hypothesis property invariants for Phase 4B Context Budget, RAW Mercy & 3-Clue Matrix."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.agents import (
    ClueSourceSpec,
    ContextBudgetConfig,
    ContextSectionInput,
    GmDifficultyConfig,
    MysteryClueMatrix,
    MysteryRevelationSpec,
    assemble_micro_prompt,
    evaluate_anti_tpk,
    evaluate_behind_screen_roll,
    evaluate_encounter_scaling,
    lint_three_clue_matrix,
)


@pytest.mark.zero_ai
@given(
    scene_rep=st.integers(min_value=1, max_value=800),
    facts_cnt=st.integers(min_value=0, max_value=40),
    max_tot=st.integers(min_value=512, max_value=4096),
)
def test_context_budget_never_exceeds_limit_property(
    scene_rep: int,
    facts_cnt: int,
    max_tot: int,
) -> None:
    """Assembled micro-prompts always obey configured max_total_tokens - reserve limit."""
    reserve = 128
    cfg = ContextBudgetConfig(max_total_tokens=max_tot, reserve_output_tokens=reserve)
    micro = assemble_micro_prompt(
        ContextSectionInput(
            scene_text="granite corridor " * scene_rep,
            chronology_stamp="[Day 3 | Dusk]",
            canonical_facts=tuple(f"fact_{i}" for i in range(facts_cnt)),
            deed_summaries=("deed_alpha", "deed_beta"),
            rules_slice="resolution clause " * (scene_rep // 2 + 1),
        ),
        cfg,
    )
    assert micro.within_budget is True
    assert micro.total_tokens <= (max_tot - reserve)


@pytest.mark.zero_ai
@given(
    base_tier=st.integers(min_value=1, max_value=20),
    party_tier=st.integers(min_value=1, max_value=20),
    failures=st.integers(min_value=0, max_value=15),
    incap_ratio=st.floats(min_value=0.0, max_value=1.0),
)
def test_raw_default_mercy_never_alters_outcomes_property(
    base_tier: int,
    party_tier: int,
    failures: int,
    incap_ratio: float,
) -> None:
    """Default GmDifficultyConfig never alters encounters, dice rolls, or TPK resolution."""
    raw = GmDifficultyConfig()
    assert (
        evaluate_encounter_scaling(
            raw, base_threat_tier=base_tier, party_tier=party_tier
        ).effective_threat_tier
        == base_tier
    )
    assert (
        evaluate_behind_screen_roll(
            raw,
            is_boss=False,
            is_lethal_crit=True,
            consecutive_party_failures=failures,
            would_instant_kill=True,
            has_min_survivable_state=True,
        ).fudged
        is False
    )
    assert evaluate_anti_tpk(raw, incapacitated_ratio=incap_ratio).intervened is False


@pytest.mark.zero_ai
@given(clue_count=st.integers(min_value=0, max_value=6))
def test_three_clue_matrix_linter_threshold_property(clue_count: int) -> None:
    """Revelations with <3 clue sources are flagged; >=3 sources pass cleanly."""
    sources = tuple(
        ClueSourceSpec(source_id=f"s_{i}", kind="handout", label=f"Lead {i}")
        for i in range(clue_count)
    )
    matrix = MysteryClueMatrix(
        matrix_id="prop_m",
        title="Mystery",
        revelations={
            "rev_1": MysteryRevelationSpec(
                revelation_id="rev_1",
                title="Target",
                clue_sources=sources,
            )
        },
    )
    issues = lint_three_clue_matrix(matrix)
    if clue_count < 3:
        assert len(issues) == 1
        assert issues[0].code == "CLUE-BOTTLENECK"
    else:
        assert issues == ()
