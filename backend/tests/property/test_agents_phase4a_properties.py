"""Hypothesis property invariants for Solo Oracle, Stunts & Canonical Deed Ledger."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.agents import (
    CanonicalDeedLedger,
    DeedFact,
    OracleOdds,
    match_freeform_intent,
    roll_fate_oracle,
)
from app.ruleset_vm import EntityState, PackageManifest, RulesetSchema
from app.ruleset_vm.rng import DeterministicRngStream


@pytest.mark.zero_ai
@given(
    odds=st.sampled_from(
        ("impossible", "unlikely", "fifty_fifty", "likely", "very_likely", "near_certain")
    ),
    chaos=st.integers(min_value=-2, max_value=14),
    seed=st.text(
        min_size=1,
        max_size=12,
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    ),
)
def test_fate_oracle_bounds_and_determinism(
    odds: OracleOdds,
    chaos: int,
    seed: str,
) -> None:
    """Solo Fate Oracle clamps chaos factor 1..9 and stays strictly bounded & deterministic."""
    r1 = roll_fate_oracle(
        "Does the patrol turn back?",
        odds=odds,
        chaos_factor=chaos,
        rng=DeterministicRngStream(seed, "fate"),
    )
    r2 = roll_fate_oracle(
        "Does the patrol turn back?",
        odds=odds,
        chaos_factor=chaos,
        rng=DeterministicRngStream(seed, "fate"),
    )
    assert r1 == r2
    assert 1 <= r1.chaos_factor <= 9
    assert 1 <= r1.roll_d100 <= 100
    assert 5 <= r1.threshold_yes <= 95


@pytest.mark.zero_ai
@given(raw_text=st.text(min_size=0, max_size=80))
def test_freeform_intent_never_raises_on_arbitrary_text(raw_text: str) -> None:
    """Arbitrary player freeform text always maps cleanly into a valid RollPromptProposal."""
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="prop_stunt", name="Prop Stunt", version="0.1.0"
        )
    )
    actor = EntityState(entity_id="pc_1", name="Scout", is_player_controlled=True)
    proposal = match_freeform_intent(ruleset, actor, raw_text)
    assert 0.0 <= proposal.confidence <= 1.0
    assert len(proposal.available_outcomes) == 4


@pytest.mark.zero_ai
@given(
    deed_tag=st.text(
        min_size=2,
        max_size=12,
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    )
)
def test_deed_ledger_soft_delete_and_tag_query(deed_tag: str) -> None:
    """Tagged deeds are always retrievable unless soft_deleted (or include_deleted=True)."""
    with CanonicalDeedLedger(":memory:") as ledger:
        ledger.record_deed(
            DeedFact(
                deed_id="d_prop",
                campaign_id="camp_p",
                session_id="s1",
                scene_id="sc1",
                event_seq=1,
                tags=(deed_tag,),
                summary=f"Performed deed with tag {deed_tag}.",
            )
        )
        found = ledger.query_deeds(campaign_id="camp_p", tag=deed_tag)
        assert [d.deed_id for d in found] == ["d_prop"]
        ledger.delete_deed("d_prop")
        assert ledger.query_deeds(campaign_id="camp_p", tag=deed_tag) == []
        restored = ledger.query_deeds(campaign_id="camp_p", tag=deed_tag, include_deleted=True)
        assert [d.deed_id for d in restored] == ["d_prop"]
