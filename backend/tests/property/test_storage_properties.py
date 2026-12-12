"""Hypothesis property tests for Phase 3A event-sourced storage invariants."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.ingestion import SystemWizardConfig, run_deterministic_system_wizard
from app.ruleset_vm import (
    EntityState,
    apply_sheet_override,
    initialize_scene_state,
    state_hash,
)
from app.storage import CampaignEventStore, CampaignPins

pytestmark = pytest.mark.zero_ai

_RULESET, _ = run_deterministic_system_wizard(
    SystemWizardConfig(
        package_id="prop_p3a_storage",
        name="Property P3A Storage",
        paradigm="roll_over",
    )
)
_PC = EntityState(
    entity_id="pc_prop",
    name="PropHero",
    base_properties={
        k: (v.default_value if isinstance(v.default_value, int) else 2)
        for k, v in _RULESET.properties.items()
        if v.formula is None
    },
    pools={
        k: (v.default_current if isinstance(v.default_current, int) else 10)
        for k, v in _RULESET.resource_pools.items()
    },
    is_player_controlled=True,
)
_INIT = initialize_scene_state(_RULESET, "camp_prop", [_PC], scene_seed="prop_seed")
_PINS = CampaignPins(
    campaign_id="camp_prop",
    name="Property Campaign",
    ruleset_id=_RULESET.manifest.package_id,
    ruleset_hash=_RULESET.content_hash(),
    scene_seed="prop_seed",
)


@given(
    values=st.lists(st.integers(min_value=1, max_value=20), min_size=1, max_size=8),
    rewind_offset=st.integers(min_value=0, max_value=8),
)
@settings(max_examples=20)
def test_append_rewind_and_repair_always_preserve_replay_hash(
    values: list[int],
    rewind_offset: int,
) -> None:
    """Property: appending events, rewinding, and repair always preserve state_hash."""
    pool_key = sorted(_RULESET.resource_pools)[0]
    with tempfile.TemporaryDirectory() as tmp:
        store = CampaignEventStore(Path(tmp))
        store.initialize_campaign(_PINS, _RULESET, _INIT)
        state = _INIT
        seq_hashes: list[str] = [state_hash(state)]
        for idx, val in enumerate(values):
            state, evt = apply_sheet_override(
                _RULESET,
                state,
                entity_id="pc_prop",
                pool_overrides={pool_key: val},
                actor_seat_id="seat_host",
                reason=f"prop_{idx}",
            )
            persisted = store.append_events(_RULESET, (evt,))
            assert state_hash(persisted) == state_hash(state)
            seq_hashes.append(state_hash(persisted))

        rep = store.verify_and_repair_projection(_RULESET)
        assert rep.verified is True
        assert rep.repaired is False
        assert rep.expected_state_hash == seq_hashes[-1]

        target_seq = min(rewind_offset, len(values))
        cp = store.rewind_to_event(_RULESET, target_seq)
        assert cp.state_hash == seq_hashes[target_seq]
        assert state_hash(store.load_state(_RULESET)) == seq_hashes[target_seq]
