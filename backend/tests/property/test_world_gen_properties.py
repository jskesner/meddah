"""Hypothesis property-based invariants for Phase 3B world_gen engines."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.world_gen import (
    CalendarMonthSpec,
    CalendarSpec,
    CampaignWorldOverlay,
    FloorNode,
    MultiFloorDungeonGraph,
    SettingOntologyBlock,
    VerticalConnector,
    WorldNode,
    WorldOverlayEngine,
    WorldTemplate,
    evaluate_chronology,
    expand_stub_node,
    place_entity_on_floor,
    traverse_vertical_connector,
)


@pytest.mark.zero_ai
@given(
    elapsed=st.integers(min_value=0, max_value=50_000_000),
    hours_per_day=st.integers(min_value=8, max_value=48),
)
def test_chronology_property_bounds_and_determinism(
    elapsed: int,
    hours_per_day: int,
) -> None:
    """Chronology evaluation stays bounded and deterministic across arbitrary day lengths."""
    cal = CalendarSpec(
        calendar_id="prop_cal",
        hours_per_day=hours_per_day,
        months=(
            CalendarMonthSpec(month_id="m1", name="Alpha", days=20, season_id="spring"),
            CalendarMonthSpec(month_id="m2", name="Beta", days=20, season_id="winter"),
        ),
    )
    world = WorldTemplate(world_id="w_prop", name="Prop World", calendar=cal)
    snap_a = evaluate_chronology(world, elapsed, seed="prop_seed")
    snap_b = evaluate_chronology(world, elapsed, seed="prop_seed")
    assert snap_a == snap_b
    assert 0 <= snap_a.hour < hours_per_day
    assert 0 <= snap_a.minute < 60
    assert 1 <= snap_a.day_of_month <= 20
    assert snap_a.lut_hex_tint.startswith("#")


@pytest.mark.zero_ai
@given(
    seed=st.text(
        min_size=1,
        max_size=16,
        alphabet=st.characters(min_codepoint=97, max_codepoint=122),
    ),
    scale=st.sampled_from((3, 4)),
)
def test_jit_expansion_and_cow_invariance_properties(seed: str, scale: int) -> None:
    """Seeded JIT expansion is deterministic, anti-anachronistic, and never mutates base world."""
    world = WorldTemplate(
        world_id="w_jit_prop",
        name="JIT Prop World",
        default_ontology=SettingOntologyBlock(
            era_and_genre_profile="sci_fi",
            local_vehicle_catalog=("maglev_pod", "hover_skiff"),
            forbidden_anachronisms=("ox_cart",),
            sensory_palette=("cool recycled air", "soft neon hum"),
        ),
        nodes={
            "stub_0": WorldNode(
                node_id="stub_0",
                name="Sector Node",
                scale=scale,  # type: ignore[arg-type]
                is_stub=True,
                stub_hook="Uncharted platform.",
            )
        },
    )
    base_hash = world.content_hash()
    cow = WorldOverlayEngine(world, campaign_id="camp_p")
    res_1 = expand_stub_node(world, cow.overlay, "stub_0", seed=seed)
    res_2 = expand_stub_node(world, cow.overlay, "stub_0", seed=seed)
    assert res_1.expanded_node == res_2.expanded_node
    assert world.content_hash() == base_hash
    assert res_1.expanded_node.is_stub is False
    assert "ox_cart" not in res_1.expanded_node.sensory_tags


@pytest.mark.zero_ai
@given(steps=st.integers(min_value=1, max_value=8))
def test_multi_floor_z_stratum_invariance_property(steps: int) -> None:
    """Repeated vertical floor movement without breach never alters macro world_z_stratum."""
    dungeon = MultiFloorDungeonGraph(
        dungeon_id="prop_tower",
        name="Tower",
        world_z_stratum="z0_surface",
        floors={
            1: FloorNode(floor_index=1, label="1F", room_ids=("r1",)),
            2: FloorNode(floor_index=2, label="2F", room_ids=("r2",)),
        },
        connectors={
            "stairs": VerticalConnector(
                connector_id="stairs",
                kind="stairs",
                from_floor=1,
                from_room_id="r1",
                from_xy=(2, 2),
                to_floor=2,
                to_room_id="r2",
                to_xy=(2, 2),
                bidirectional=True,
            )
        },
    )
    cur = place_entity_on_floor(dungeon, "hero", 1, "r1", 2, 2)
    for _ in range(steps):
        res = traverse_vertical_connector(cur, "hero", "stairs")
        assert res.allowed is True
        assert res.z_stratum_changed is False
        assert res.location is not None
        assert res.location.world_z_stratum == "z0_surface"
        cur = res.graph
    ov = CampaignWorldOverlay(campaign_id="c", base_world_id="w")
    assert ov.overlay_version == 0
