"""Zero-AI unit tests for 2.5D VTT spatial engine & Layer-4 web client static/API bridge."""

from __future__ import annotations

import asyncio
import json
import urllib.request
from collections.abc import Callable
from pathlib import Path

import pytest

from app.api import (
    BUILTIN_THEME_IDS,
    build_web_bootstrap_payload,
    resolve_static_asset,
)
from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.server_daemon import MeddahHeadlessServer
from app.vtt import (
    SPATIAL_MODULE_MANIFEST,
    VTT_MODULE_MANIFESTS,
    AoeStencilSpec,
    LightSourceSpec,
    MapAnnotation,
    OccluderWall,
    SpatialScaleConfig,
    SpatialSceneMap,
    TokenSpatialState,
    add_map_annotation,
    calibrate_scale_from_caliper,
    compute_3d_metrics,
    compute_distance_cells,
    create_map_ping,
    evaluate_aoe_targets,
    evaluate_cover,
    filter_annotations_for_seat,
    has_line_of_sight,
    trace_movement_path,
    update_fow_memory,
)

pytestmark = pytest.mark.zero_ai


def _make_scene() -> SpatialSceneMap:
    return SpatialSceneMap(
        scene_id="scene_vault",
        room_id="vault_hall",
        scale=SpatialScaleConfig(
            topology="square",
            diagonal_metric="chebyshev",
            cell_distance=5.0,
            distance_unit="ft",
            width_cells=12,
            height_cells=12,
        ),
        cell_elevations={"2,2": 10.0, "3,1": 0.0},
        difficult_cells=("2,1",),
        walls=(
            # Low wall blocking ground-level cover (z 0..4) between (3, 1) and (6, 1)
            OccluderWall(
                wall_id="low_parapet",
                x1=4.5,
                y1=0.6,
                x2=4.5,
                y2=1.4,
                z_bottom=0.0,
                z_top=4.0,
            ),
            # Full wall separating (5, 5) behind solid stone
            OccluderWall(
                wall_id="north_wall",
                x1=0.0,
                y1=4.0,
                x2=8.0,
                y2=4.0,
                z_bottom=0.0,
                z_top=12.0,
            ),
            # Closed door at (8.5, 4.0) -> (9.5, 4.0)
            OccluderWall(
                wall_id="east_door",
                x1=8.0,
                y1=4.0,
                x2=10.0,
                y2=4.0,
                door_state="open",
            ),
        ),
        lights=(
            LightSourceSpec(
                light_id="brazier_1",
                x=2.0,
                y=2.0,
                bright_radius_cells=4.0,
                dim_radius_cells=6.0,
            ),
        ),
        tokens={
            "hero": TokenSpatialState(
                entity_id="hero",
                x=1.0,
                y=1.0,
                z_elevation=0.0,
                height=5.0,
                faction_disposition="ally",
                vision_range_cells=8.0,
                move_speed_cells=4.0,
            ),
            "perched_scout": TokenSpatialState(
                entity_id="perched_scout",
                x=2.0,
                y=2.0,
                z_elevation=10.0,
                height=5.0,
                faction_disposition="ally",
            ),
            "target_behind_parapet": TokenSpatialState(
                entity_id="target_behind_parapet",
                x=6.0,
                y=1.0,
                z_elevation=0.0,
                height=5.0,
                faction_disposition="hostile",
                reach_cells=1.0,
            ),
            "hidden_behind_wall": TokenSpatialState(
                entity_id="hidden_behind_wall",
                x=3.0,
                y=6.0,
                z_elevation=0.0,
                height=5.0,
                faction_disposition="hostile",
            ),
        },
    )


def test_vtt_manifest_topologies_metrics_caliper_and_3d_elevation() -> None:
    assert len(VTT_MODULE_MANIFESTS) == 1
    assert SPATIAL_MODULE_MANIFEST.ai_dependency == "none"

    sq_cheb = SpatialScaleConfig(topology="square", diagonal_metric="chebyshev")
    sq_alt = SpatialScaleConfig(topology="square", diagonal_metric="alternating_diagonal")
    sq_man = SpatialScaleConfig(topology="square", diagonal_metric="manhattan")
    sq_euc = SpatialScaleConfig(topology="square", diagonal_metric="euclidean")
    hex_cfg = SpatialScaleConfig(topology="hex_pointy")
    gridless = SpatialScaleConfig(topology="gridless_euclidean")

    assert compute_distance_cells(sq_cheb, 0, 0, 2, 2) == 2.0
    assert compute_distance_cells(sq_alt, 0, 0, 2, 2) == 3.0
    assert compute_distance_cells(sq_man, 0, 0, 2, 2) == 4.0
    assert compute_distance_cells(sq_euc, 0, 0, 3, 4) == 5.0
    assert compute_distance_cells(hex_cfg, 0, 0, 1, 1) == 2.0
    assert compute_distance_cells(gridless, 0, 0, 3, 4) == 5.0

    # 2-point interactive caliper sets 2 cells = 30m -> 15m/cell.
    rescaled = calibrate_scale_from_caliper(
        sq_cheb, (0.0, 0.0), (2.0, 2.0), 30.0, distance_unit="m"
    )
    assert rescaled.cell_distance == 15.0
    assert rescaled.distance_unit == "m"

    with pytest.raises(ValueError, match="> 0"):
        calibrate_scale_from_caliper(sq_cheb, (0, 0), (1, 0), 0.0)

    scene = _make_scene()
    metrics = compute_3d_metrics(scene, "perched_scout", "hero")
    assert metrics.has_high_ground is True
    assert metrics.elevation_delta == 10.0
    assert metrics.distance_3d_world > metrics.horizontal_world


def test_los_3_state_fow_cover_aoe_pathing_and_annotations() -> None:
    scene = _make_scene()

    # Open door lets sight pass; closed north wall blocks sight to (3, 6).
    assert has_line_of_sight(scene, 9.0, 2.0, 5.0, 9.0, 6.0, 5.0) is True
    assert has_line_of_sight(scene, 2.0, 2.0, 5.0, 3.0, 6.0, 3.0) is False

    # Elevated perched scout looks cleanly OVER the 4ft parapet to (6, 1)!
    assert has_line_of_sight(scene, 2.0, 2.0, 15.0, 6.0, 1.0, 3.0) is True

    # Corner-to-corner Cover Calculator evaluates parapet vs clear high ground.
    cover_from_high = evaluate_cover(scene, "perched_scout", "target_behind_parapet")
    assert cover_from_high.cover_grade == "none"
    cover_flat = evaluate_cover(
        scene.model_copy(
            update={
                "tokens": {
                    **scene.tokens,
                    "flat_archer": TokenSpatialState(
                        entity_id="flat_archer", x=3.0, y=1.0, z_elevation=0.0, height=2.0
                    ),
                }
            }
        ),
        "flat_archer",
        "target_behind_parapet",
    )
    assert cover_flat.cover_grade in {"half", "three_quarters", "total"}
    assert cover_flat.cover_bonus >= 2

    # 3-State FoW memory records explored_memory when observer moves/removed.
    scene_fow, states1 = update_fow_memory(scene, "seat_a", ("hero",))
    assert states1["2,2"] == "visible"
    assert states1["3,6"] == "unexplored"
    _, states2 = update_fow_memory(scene_fow, "seat_a", ())
    assert states2["2,2"] == "explored_memory"

    # Wall-clipped AoE circle excludes target_behind_wall even when within radius.
    circle_hits = evaluate_aoe_targets(
        scene,
        AoeStencilSpec(
            stencil_id="blast_1",
            shape="circle",
            origin_x=2.0,
            origin_y=2.0,
            origin_z=0.0,
            radius_or_length_cells=6.0,
            height_cells=20.0,
            wall_clipped=True,
        ),
    )
    assert "hero" in circle_hits
    assert "hidden_behind_wall" not in circle_hits

    # Cone, cube, ring, line stencils execute deterministically.
    cone_hits = evaluate_aoe_targets(
        scene,
        AoeStencilSpec(
            stencil_id="cone_1",
            shape="cone",
            origin_x=1.0,
            origin_y=1.0,
            radius_or_length_cells=6.0,
            direction_deg=0.0,
            aperture_deg=60.0,
            wall_clipped=False,
        ),
    )
    assert "target_behind_parapet" in cone_hits

    # Waypoint Path Tracer detects difficult terrain (2,1), dash band & hostile threat reach.
    trace = trace_movement_path(scene, "hero", [(2.0, 1.0), (5.0, 1.0)])
    assert trace.total_cost_cells == 5.0
    assert trace.final_band == "dash"
    assert "target_behind_parapet" in trace.threatened_by

    # Pings and GM-only annotation filtering.
    scene_p, ping = create_map_ping(
        scene,
        ping_id="ping_1",
        seat_id="gm",
        display_name="Director",
        x=4.0,
        y=4.0,
        camera_pull=True,
    )
    assert ping.camera_pull is True
    scene_a = add_map_annotation(
        scene_p,
        MapAnnotation(
            annotation_id="ann_gm",
            author_seat_id="gm",
            label="Secret Trap",
            x=4.0,
            y=4.0,
            gm_only=True,
        ),
    )
    scene_a = add_map_annotation(
        scene_a,
        MapAnnotation(
            annotation_id="ann_pub",
            author_seat_id="p1",
            label="Locked Chest",
            x=1.0,
            y=2.0,
            gm_only=False,
        ),
    )
    assert len(filter_annotations_for_seat(scene_a, is_gm_or_spoiler_view=False)) == 1
    assert len(filter_annotations_for_seat(scene_a, is_gm_or_spoiler_view=True)) == 2


def test_web_client_static_resolver_bootstrap_and_server_integration(
    tmp_path: Path,
    allow_loopback_port: Callable[[int], None],
) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>Meddah Web</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('meddah');", encoding="utf-8")

    # Root, explicit asset, SPA fallback route, and traversal protection.
    root_res = resolve_static_asset(dist_dir, "/")
    assert root_res is not None
    assert b"Meddah Web" in root_res[0]
    assert "text/html" in root_res[1]

    js_res = resolve_static_asset(dist_dir, "/assets/app.js")
    assert js_res is not None
    assert "javascript" in js_res[1]

    spa_res = resolve_static_asset(dist_dir, "/table/lobby")
    assert spa_res is not None
    assert b"Meddah Web" in spa_res[0]

    assert resolve_static_asset(dist_dir, "/../../etc/passwd") is None
    assert resolve_static_asset(dist_dir, "/missing.css") is None

    bootstrap = build_web_bootstrap_payload(server_mode="table", ai_provider="none")
    assert len(BUILTIN_THEME_IDS) == 6
    assert bootstrap["themes"] == list(BUILTIN_THEME_IDS)
    assert bootstrap["hardware_tier"] == "tier_a"

    async def _run_http_check() -> tuple[dict[str, object], str]:
        store = HeadlessLibraryStore(tmp_path / "data", ai_provider="none")
        srv = MeddahHeadlessServer(
            store,
            host="127.0.0.1",
            port=0,
            serve_web_client=True,
            web_client_dir=dist_dir,
        )
        await srv.start()
        allow_loopback_port(srv.bound_port)
        try:

            def _fetch() -> tuple[dict[str, object], str]:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{srv.bound_port}/api/v1/bootstrap", timeout=2.0
                ) as resp:
                    boot = json.loads(resp.read().decode("utf-8"))
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{srv.bound_port}/", timeout=2.0
                ) as resp2:
                    html = resp2.read().decode("utf-8")
                return boot, html

            return await asyncio.to_thread(_fetch)
        finally:
            await srv.shutdown()

    boot_data, html_body = asyncio.run(_run_http_check())
    assert boot_data["hardware_tier"] == "tier_a"
    assert "Meddah Web" in html_body
