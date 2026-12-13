"""Hypothesis property tests verifying Phase 6A 2.5D spatial invariants (Zero-AI)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.vtt import (
    SpatialScaleConfig,
    SpatialSceneMap,
    TokenSpatialState,
    calibrate_scale_from_caliper,
    compute_3d_metrics,
    compute_distance_cells,
)

pytestmark = pytest.mark.zero_ai


@given(
    topology=st.sampled_from(["square", "hex_pointy", "hex_flat", "gridless_euclidean"]),
    metric=st.sampled_from(["chebyshev", "alternating_diagonal", "manhattan", "euclidean"]),
    x1=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    y1=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    x2=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    y2=st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
)
def test_distance_metrics_are_non_negative_and_symmetric(
    topology: str,
    metric: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> None:
    cfg = SpatialScaleConfig(topology=topology, diagonal_metric=metric)  # type: ignore[arg-type]
    d12 = compute_distance_cells(cfg, x1, y1, x2, y2)
    d21 = compute_distance_cells(cfg, x2, y2, x1, y1)
    assert d12 >= 0.0
    assert d12 == pytest.approx(d21, abs=1e-9)


@given(
    dx=st.integers(min_value=1, max_value=20),
    z1=st.floats(min_value=-30.0, max_value=30.0, allow_nan=False, allow_infinity=False),
    z2=st.floats(min_value=-30.0, max_value=30.0, allow_nan=False, allow_infinity=False),
    known_world=st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False),
)
def test_3d_distance_and_caliper_scaling_invariants(
    dx: int,
    z1: float,
    z2: float,
    known_world: float,
) -> None:
    scene = SpatialSceneMap(
        scene_id="s_prop",
        room_id="r_prop",
        tokens={
            "a": TokenSpatialState(entity_id="a", x=0.0, y=0.0, z_elevation=z1),
            "b": TokenSpatialState(entity_id="b", x=float(dx), y=0.0, z_elevation=z2),
        },
    )
    report = compute_3d_metrics(scene, "a", "b")
    assert report.distance_3d_world >= report.horizontal_world - 1e-4

    rescaled = calibrate_scale_from_caliper(scene.scale, (0.0, 0.0), (float(dx), 0.0), known_world)
    measured_world = (
        compute_distance_cells(rescaled, 0.0, 0.0, float(dx), 0.0) * rescaled.cell_distance
    )
    assert measured_world == pytest.approx(known_world, rel=1e-4, abs=1e-3)
