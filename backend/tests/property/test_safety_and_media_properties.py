"""Hypothesis property tests verifying Phase 5B safety & media invariants (Zero-AI)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.media import PortraitSpec, render_procedural_portrait_svg
from app.safety import (
    ContentRatingMatrix,
    PlayerSafetyPreferences,
    TriggerBoundaryEntry,
    merge_anonymous_safety_contract,
    scan_text_against_contract,
)

pytestmark = pytest.mark.zero_ai


@settings(max_examples=25)
@given(
    seats=st.lists(
        st.tuples(
            st.text(
                alphabet=st.characters(min_codepoint=97, max_codepoint=122),
                min_size=3,
                max_size=10,
            ),
            st.sampled_from(["everyone", "teen", "mature"]),
            st.sampled_from(["allow", "veil", "line"]),
        ),
        min_size=1,
        max_size=5,
    )
)
def test_anonymous_safety_contract_never_leaks_seats_and_keeps_strictest_bounds(
    seats: list[tuple[str, str, str]],
) -> None:
    prefs = [
        PlayerSafetyPreferences(
            seat_id=f"private_seat_{idx}_{sid}",
            rating_override=ContentRatingMatrix.from_preset(preset),  # type: ignore[arg-type]
            entries=(
                TriggerBoundaryEntry(
                    trigger_id="topic_x",
                    label="Topic X",
                    boundary=boundary,  # type: ignore[arg-type]
                    keywords=("forbidden_kw",),
                ),
            ),
        )
        for idx, (sid, preset, boundary) in enumerate(seats)
    ]
    contract = merge_anonymous_safety_contract(ContentRatingMatrix.from_preset("mature"), prefs)
    serialized = str(contract.model_dump(mode="json"))
    for idx, (sid, _, _) in enumerate(seats):
        assert f"private_seat_{idx}_{sid}" not in serialized

    expected_min_gore = min(ContentRatingMatrix.from_preset(p).combat_gore for _, p, _ in seats)  # type: ignore[arg-type]
    assert contract.rating.combat_gore == expected_min_gore

    boundaries = {b for _, _, b in seats}
    if "line" in boundaries:
        assert len(contract.lines) == 1
        assert contract.veils == ()
    elif "veil" in boundaries:
        assert contract.lines == ()
        assert len(contract.veils) == 1
    else:
        assert contract.lines == ()
        assert contract.veils == ()


@settings(max_examples=25)
@given(kw=st.from_regex(r"[a-z]{5,12}", fullmatch=True))
def test_keyword_scanner_always_flags_active_line_keyword(kw: str) -> None:
    contract = merge_anonymous_safety_contract(
        ContentRatingMatrix.from_preset("teen"),
        (
            PlayerSafetyPreferences(
                seat_id="s1",
                entries=(
                    TriggerBoundaryEntry(
                        trigger_id="dyn_line",
                        label="Dynamic Line",
                        boundary="line",
                        keywords=(kw,),
                    ),
                ),
            ),
        ),
    )
    trigs, terms, boundary = scan_text_against_contract(f"Narrative mentions {kw} here.", contract)
    assert "dyn_line" in trigs
    assert kw in terms
    assert boundary == "line"


@settings(max_examples=25)
@given(
    entity_id=st.from_regex(r"[a-z0-9_]{2,12}", fullmatch=True),
    name=st.text(min_size=1, max_size=24),
    seed=st.text(min_size=1, max_size=16),
)
def test_procedural_svg_portraits_are_deterministic_and_xss_safe(
    entity_id: str,
    name: str,
    seed: str,
) -> None:
    spec = PortraitSpec(entity_id=entity_id, display_name=name, seed=seed)
    svg_a = render_procedural_portrait_svg(spec)
    svg_b = render_procedural_portrait_svg(spec)
    assert svg_a == svg_b
    assert svg_a.startswith("<svg ")
    assert "<script" not in svg_a.lower()
