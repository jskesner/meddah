"""Universal DoD performance benchmarks (<50ms diff, 100k replay <5s, 60fps 100x100 VTT)."""

from __future__ import annotations

import resource
import time

import pytest

from app.ruleset_vm import (
    EntityState,
    PackageManifest,
    PropertyBlock,
    RulesetSchema,
    SceneState,
    VmEvent,
    apply_event,
    compute_entity_view,
)
from app.vtt import (
    AoeStencilSpec,
    OccluderWall,
    SpatialScaleConfig,
    SpatialSceneMap,
    TokenSpatialState,
    compute_3d_metrics,
    evaluate_aoe_targets,
    evaluate_cover,
    trace_movement_path,
)

pytestmark = pytest.mark.zero_ai


def _make_bench_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="bench_rs",
            package_type="ruleset",
            name="Benchmark Ruleset",
            version="1.0.0",
        ),
        properties={
            "vigor": PropertyBlock(
                prop_id="vigor", label="Vigor", value_kind="int", default_value=12
            ),
            "agility": PropertyBlock(
                prop_id="agility", label="Agility", value_kind="int", default_value=14
            ),
            "defense_score": PropertyBlock(
                prop_id="defense_score",
                label="Defense Score",
                value_kind="int",
                default_value=10,
                formula="10 + @self.agility",
            ),
        },
    )


def test_state_diff_and_snapshot_under_50ms() -> None:
    """20 consecutive apply_event + compute_entity_view diff cycles stay under 50ms p95."""
    rs = _make_bench_ruleset()
    state = SceneState(
        scene_id="diff_bench",
        entities={
            f"ent_{i}": EntityState(
                entity_id=f"ent_{i}",
                name=f"Actor {i}",
                base_properties={"vigor": 10 + i, "agility": 8 + (i % 5)},
            )
            for i in range(10)
        },
    )

    durations_ms: list[float] = []
    cur = state
    for step in range(20):
        t0 = time.perf_counter()
        ev = VmEvent(
            event_id=f"ev_diff_{step}",
            event_type="WORLD_TIME_ADVANCED",
            payload={"delta_seconds": 6},
        )
        cur = apply_event(rs, cur, ev)
        for eid, ent in cur.entities.items():
            del eid
            _ = compute_entity_view(rs, ent)
        durations_ms.append((time.perf_counter() - t0) * 1000.0)

    durations_ms.sort()
    median_ms = durations_ms[len(durations_ms) // 2]
    p95_ms = durations_ms[int(len(durations_ms) * 0.95) - 1]
    assert median_ms < 50.0, f"Median state diff too slow: {median_ms:.2f}ms"
    assert p95_ms < 50.0, f"P95 state diff too slow: {p95_ms:.2f}ms"


def test_100k_event_replay_under_5s_and_memory_under_1_5gb() -> None:
    """Replaying 100,000 VmEvents completes in <5s and keeps RSS well under 1.5 GB."""
    rs = _make_bench_ruleset()
    state = SceneState(
        scene_id="replay_100k",
        entities={
            "e1": EntityState(
                entity_id="e1",
                name="Runner",
                base_properties={"vigor": 12, "agility": 14},
            )
        },
    )
    events = [
        VmEvent(
            event_id=f"ev_{i}",
            event_type="WORLD_TIME_ADVANCED",
            payload={"delta_seconds": 1},
        )
        for i in range(100_000)
    ]

    t0 = time.perf_counter()
    cur = state
    for ev in events:
        cur = apply_event(rs, cur, ev)
    elapsed_s = time.perf_counter() - t0
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0

    assert cur.event_seq == 100_000
    assert elapsed_s < 5.0, f"100k replay exceeded 5s budget: {elapsed_s:.3f}s"
    assert rss_mb < 1536.0, f"RSS exceeded 1.5GB budget: {rss_mb:.1f} MB"


def test_100x100_vtt_spatial_update_60fps_budget() -> None:
    """100x100 Tactical VTT AoE/metrics/cover/path queries stay within 16.6ms (60 FPS) budget."""
    tokens = {
        f"tok_{i}": TokenSpatialState(
            entity_id=f"tok_{i}",
            perceived_name=f"Unit {i}",
            x=40.0 + (i % 5) * 4.0,
            y=40.0 + (i // 5) * 4.0,
            vision_range_cells=8.0,
        )
        for i in range(20)
    }
    walls = tuple(
        OccluderWall(
            wall_id=f"w_{i}",
            x1=42.0 + i * 2.0,
            y1=38.0,
            x2=42.0 + i * 2.0,
            y2=52.0,
        )
        for i in range(8)
    )
    scene = SpatialSceneMap(
        scene_id="vtt_100x100",
        room_id="arena",
        scale=SpatialScaleConfig(width_cells=100, height_cells=100),
        tokens=tokens,
        walls=walls,
    )
    stencil = AoeStencilSpec(
        stencil_id="aoe_bench",
        shape="circle",
        origin_x=48.0,
        origin_y=48.0,
        radius_or_length_cells=6.0,
        wall_clipped=True,
    )

    frames = 30
    t0 = time.perf_counter()
    for _ in range(frames):
        _ = evaluate_aoe_targets(scene, stencil)
        _ = compute_3d_metrics(scene, "tok_0", "tok_19")
        _ = evaluate_cover(scene, "tok_0", "tok_19")
        _ = trace_movement_path(scene, "tok_0", [(44.0, 44.0), (50.0, 46.0)])
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / frames

    assert avg_ms < 16.6, f"100x100 VTT spatial frame exceeded 16.6ms (60 FPS): {avg_ms:.2f}ms"
