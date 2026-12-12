"""Latency budget benchmarks proving <5ms p95 JIT stub expansion, chronology & ticker."""

from __future__ import annotations

import time

import pytest

from app.world_gen import (
    AmbientEntrySpec,
    AmbientTickContext,
    AmbientTickerEngine,
    CampaignWorldOverlay,
    SettingOntologyBlock,
    WorldNode,
    WorldTemplate,
    evaluate_chronology,
    expand_stub_node,
)


def _p95_ms(durations_sec: list[float]) -> float:
    ordered = sorted(durations_sec)
    idx = min(len(ordered) - 1, int(0.95 * len(ordered)))
    return ordered[idx] * 1000.0


@pytest.mark.zero_ai
@pytest.mark.perf
def test_world_gen_hot_paths_under_5ms_p95() -> None:
    """Assert p95 latency stays < 5.0 ms for expand_stub_node, chronology & ambient tick."""
    world = WorldTemplate(
        world_id="perf_world",
        name="Perf World",
        default_ontology=SettingOntologyBlock(
            era_and_genre_profile="cyber_spire",
            local_vehicle_catalog=("hover_taxi", "mag_shuttle"),
            forbidden_anachronisms=("ox_cart",),
            sensory_palette=("ozone", "wet synth-concrete"),
        ),
        nodes={
            "stub_perf": WorldNode(
                node_id="stub_perf",
                name="Dock Yard",
                scale=3,
                is_stub=True,
                stub_hook="Busy orbital transfer pier.",
            ),
            "courtyard": WorldNode(
                node_id="courtyard",
                name="Market Yard",
                scale=4,
                is_stub=False,
            ),
        },
    )
    ov = CampaignWorldOverlay(campaign_id="perf_c", base_world_id="perf_world")

    jit_times: list[float] = []
    for idx in range(200):
        t0 = time.perf_counter()
        expand_stub_node(world, ov, "stub_perf", seed=f"s_{idx}")
        jit_times.append(time.perf_counter() - t0)

    chrono_times: list[float] = []
    for idx in range(250):
        t0 = time.perf_counter()
        evaluate_chronology(world, idx * 4321, seed="perf_chr")
        chrono_times.append(time.perf_counter() - t0)

    snap = evaluate_chronology(world, 36000)
    pools = {
        "courtyard": tuple(
            AmbientEntrySpec(
                entry_id=f"a_{i}",
                pool="room_micro",
                text="Crowd murmurs across {room_name} under {weather_noun} skies.",
            )
            for i in range(12)
        )
    }
    ticker = AmbientTickerEngine(seed="perf_tick", max_idle_consecutive_ticks=1000)
    ctx = AmbientTickContext(room=world.nodes["courtyard"], chronology=snap, preset="normal")

    tick_times: list[float] = []
    for _ in range(250):
        t0 = time.perf_counter()
        ticker.tick(ctx, world_pools=pools)
        tick_times.append(time.perf_counter() - t0)

    assert _p95_ms(jit_times) < 5.0
    assert _p95_ms(chrono_times) < 5.0
    assert _p95_ms(tick_times) < 5.0
