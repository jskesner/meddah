"""Authoritative 2.5D Grid/Hex Spatial Engine: distances, LoS, FoW, cover, AoE & pathing."""

from __future__ import annotations

import math
from collections.abc import Sequence

from app.ruleset_vm import MeddahModuleManifest, ModuleProvides
from app.vtt.contracts import (
    AoeStencilSpec,
    CoverEvaluation,
    CoverGrade,
    FogCellState,
    MapAnnotation,
    MapPingEvent,
    MovementBand,
    OccluderWall,
    PathTraceResult,
    PathTraceSegment,
    SpatialDistanceReport,
    SpatialScaleConfig,
    SpatialSceneMap,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="vtt_spatial_engine",
    spec_section="1.9",
    label="2.5D Tactical Grid/Hex Spatial Engine, LoS, FoW & AoE",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("ping", "measure", "move_token"),
        ui_panels=("vtt_25d_canvas", "scale_caliper_pill", "cover_badge"),
        schema_blocks=("SpatialSceneMap", "OccluderWall", "AoeStencilSpec"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_COVER_BONUS_BY_GRADE: dict[CoverGrade, int] = {
    "none": 0,
    "half": 2,
    "three_quarters": 5,
    "total": 99,
}


def compute_distance_cells(
    scale: SpatialScaleConfig,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
) -> float:
    """Compute grid or euclidean distance in cell units honoring topology and diagonal metrics."""
    dx = abs(x2 - x1)
    dy = abs(y2 - y1)

    if scale.topology == "gridless_euclidean":
        return math.hypot(dx, dy)

    if scale.topology in {"hex_pointy", "hex_flat"}:
        q1, r1 = round(x1), round(y1)
        q2, r2 = round(x2), round(y2)
        dq = q2 - q1
        dr = r2 - r1
        return float((abs(dq) + abs(dq + dr) + abs(dr)) / 2.0)

    if scale.diagonal_metric == "manhattan":
        return float(dx + dy)
    if scale.diagonal_metric == "euclidean":
        return math.hypot(dx, dy)
    if scale.diagonal_metric == "alternating_diagonal":
        short_leg = min(dx, dy)
        long_leg = max(dx, dy)
        extra = math.floor(short_leg / 2.0)
        return float(long_leg + extra)
    return float(max(dx, dy))


def compute_3d_metrics(
    scene: SpatialSceneMap,
    actor_id: str,
    target_id: str,
) -> SpatialDistanceReport:
    """Calculate horizontal, vertical delta, 3D distance & high-ground flags for `@spatial.*`."""
    if actor_id not in scene.tokens or target_id not in scene.tokens:
        raise KeyError("Both actor_id and target_id must exist in scene.tokens.")
    actor = scene.tokens[actor_id]
    target = scene.tokens[target_id]

    horiz_cells = compute_distance_cells(scene.scale, actor.x, actor.y, target.x, target.y)
    horiz_world = horiz_cells * scene.scale.cell_distance
    elev_delta = actor.z_elevation - target.z_elevation
    dist_3d = math.hypot(horiz_world, elev_delta)
    return SpatialDistanceReport(
        horizontal_cells=round(horiz_cells, 4),
        horizontal_world=round(horiz_world, 4),
        distance_3d_world=round(dist_3d, 4),
        elevation_delta=round(elev_delta, 4),
        has_high_ground=actor.z_elevation > target.z_elevation,
        distance_unit=scene.scale.distance_unit,
    )


def calibrate_scale_from_caliper(
    scale: SpatialScaleConfig,
    p1: tuple[float, float],
    p2: tuple[float, float],
    known_world_distance: float,
    *,
    distance_unit: str | None = None,
) -> SpatialScaleConfig:
    """Rescale cell_distance dynamically from a two-point interactive caliper measurement."""
    if known_world_distance <= 0.0:
        raise ValueError("known_world_distance must be > 0.")
    cell_span = compute_distance_cells(scale, p1[0], p1[1], p2[0], p2[1])
    if cell_span <= 1e-6:
        raise ValueError("Caliper endpoints must have non-zero separation.")
    new_cell_distance = known_world_distance / cell_span
    return scale.model_copy(
        update={
            "cell_distance": round(new_cell_distance, 6),
            "distance_unit": distance_unit or scale.distance_unit,
        }
    )


def _orientation(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(ax: float, ay: float, bx: float, by: float, px: float, py: float) -> bool:
    eps = 1e-9
    return (
        min(ax, bx) - eps <= px <= max(ax, bx) + eps
        and min(ay, by) - eps <= py <= max(ay, by) + eps
    )


def segments_intersect_2d(
    ax: float,
    ay: float,
    bx: float,
    by: float,
    cx: float,
    cy: float,
    dx: float,
    dy: float,
) -> bool:
    """Return True if closed 2D segments AB and CD intersect (robustly handles collinearity)."""
    eps = 1e-9
    o1 = _orientation(ax, ay, bx, by, cx, cy)
    o2 = _orientation(ax, ay, bx, by, dx, dy)
    o3 = _orientation(cx, cy, dx, dy, ax, ay)
    o4 = _orientation(cx, cy, dx, dy, bx, by)

    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    if abs(o1) <= eps and _on_segment(ax, ay, bx, by, cx, cy):
        return True
    if abs(o2) <= eps and _on_segment(ax, ay, bx, by, dx, dy):
        return True
    if abs(o3) <= eps and _on_segment(cx, cy, dx, dy, ax, ay):
        return True
    return abs(o4) <= eps and _on_segment(cx, cy, dx, dy, bx, by)


def _wall_blocks_ray_25d(
    wall: OccluderWall,
    x1: float,
    y1: float,
    z1: float,
    x2: float,
    y2: float,
    z2: float,
    *,
    for_light: bool = False,
) -> bool:
    if wall.door_state == "open":
        return False
    if for_light:
        if not wall.light_block:
            return False
    elif wall.sight_block == "none":
        return False

    if not segments_intersect_2d(x1, y1, x2, y2, wall.x1, wall.y1, wall.x2, wall.y2):
        return False

    # Interpolate Z at midpoint parameter of ray/wall intersection bounds cleanly:
    # if both endpoints sit cleanly above wall.z_top or cleanly below wall.z_bottom, ray clears.
    if min(z1, z2) > wall.z_top or max(z1, z2) < wall.z_bottom:
        return False

    # Approximate parameter t along ray toward midpoint when ray slopes across wall height.
    ray_dx = x2 - x1
    ray_dy = y2 - y1
    wall_dx = wall.x2 - wall.x1
    wall_dy = wall.y2 - wall.y1
    denom = ray_dx * wall_dy - ray_dy * wall_dx
    if abs(denom) > 1e-9:
        t = ((wall.x1 - x1) * wall_dy - (wall.y1 - y1) * wall_dx) / denom
        t = max(0.0, min(1.0, t))
        z_at_hit = z1 + t * (z2 - z1)
        return wall.z_bottom <= z_at_hit <= wall.z_top
    return True


def has_line_of_sight(
    scene: SpatialSceneMap,
    x1: float,
    y1: float,
    z1: float,
    x2: float,
    y2: float,
    z2: float,
) -> bool:
    """Return True if a 2.5D sight ray between two 3D points is unobstructed by walls."""
    return all(not _wall_blocks_ray_25d(wall, x1, y1, z1, x2, y2, z2) for wall in scene.walls)


def _point_illuminated(scene: SpatialSceneMap, x: float, y: float, z: float) -> bool:
    for light in scene.lights:
        if not light.enabled:
            continue
        dist = compute_distance_cells(scene.scale, light.x, light.y, x, y)
        if dist > max(light.bright_radius_cells, light.dim_radius_cells):
            continue
        if light.cone_angle_deg is not None and dist > 1e-6:
            angle = math.degrees(math.atan2(y - light.y, x - light.x))
            diff = abs((angle - light.facing_deg + 180.0) % 360.0 - 180.0)
            if diff > light.cone_angle_deg / 2.0:
                continue
        blocked = any(
            _wall_blocks_ray_25d(w, light.x, light.y, light.z, x, y, z, for_light=True)
            for w in scene.walls
        )
        if not blocked:
            return True
    return False


def compute_visible_cells(
    scene: SpatialSceneMap,
    observer_ids: Sequence[str],
) -> set[str]:
    """Compute currently visible integer cell keys ('x,y') for the observer token group."""
    visible: set[str] = set()
    has_active_lights = any(light.enabled for light in scene.lights)

    for obs_id in observer_ids:
        token = scene.tokens.get(obs_id)
        if token is None:
            continue
        eye_z = token.z_elevation + token.height
        max_sight = max(token.vision_range_cells, token.darkvision_range_cells)
        for cy in range(scene.scale.height_cells):
            for cx in range(scene.scale.width_cells):
                dist = compute_distance_cells(scene.scale, token.x, token.y, float(cx), float(cy))
                if dist > max_sight:
                    continue
                cell_key = f"{cx},{cy}"
                target_z = scene.cell_elevations.get(cell_key, 0.0) + 2.5
                if not has_line_of_sight(
                    scene, token.x, token.y, eye_z, float(cx), float(cy), target_z
                ):
                    continue
                if (
                    dist <= token.darkvision_range_cells
                    or not has_active_lights
                    or (
                        dist <= token.vision_range_cells
                        and _point_illuminated(scene, float(cx), float(cy), target_z)
                    )
                ):
                    visible.add(cell_key)
    return visible


def update_fow_memory(
    scene: SpatialSceneMap,
    seat_id: str,
    observer_ids: Sequence[str],
) -> tuple[SpatialSceneMap, dict[str, FogCellState]]:
    """Update seat explored memory and return per-cell 3-state Fog of War classification."""
    prior_explored = set(scene.explored_by_seat.get(seat_id, ()))
    now_visible = compute_visible_cells(scene, observer_ids)
    updated_explored = tuple(sorted(prior_explored | now_visible))

    grid_states: dict[str, FogCellState] = {}
    explored_set = set(updated_explored)
    for cy in range(scene.scale.height_cells):
        for cx in range(scene.scale.width_cells):
            key = f"{cx},{cy}"
            if key in now_visible:
                grid_states[key] = "visible"
            elif key in explored_set:
                grid_states[key] = "explored_memory"
            else:
                grid_states[key] = "unexplored"

    updated_map = scene.model_copy(
        update={"explored_by_seat": {**scene.explored_by_seat, seat_id: updated_explored}}
    )
    return updated_map, grid_states


def evaluate_cover(
    scene: SpatialSceneMap,
    attacker_id: str,
    target_id: str,
) -> CoverEvaluation:
    """Evaluate 4-corner-to-4-corner LoS rays to compute directional cover grade & bonus."""
    if attacker_id not in scene.tokens or target_id not in scene.tokens:
        raise KeyError("Both attacker_id and target_id must exist in scene.tokens.")
    att = scene.tokens[attacker_id]
    tgt = scene.tokens[target_id]

    att_eye_z = att.z_elevation + att.height
    tgt_mid_z = tgt.z_elevation + tgt.height * 0.5
    offsets = ((-0.35, -0.35), (0.35, -0.35), (-0.35, 0.35), (0.35, 0.35))

    best_grade: CoverGrade = "total"
    lowest_blocked = len(offsets)

    for ax_off, ay_off in offsets:
        blocked = 0
        for tx_off, ty_off in offsets:
            clear = has_line_of_sight(
                scene,
                att.x + ax_off,
                att.y + ay_off,
                att_eye_z,
                tgt.x + tx_off,
                tgt.y + ty_off,
                tgt_mid_z,
            )
            if not clear:
                blocked += 1
        if blocked < lowest_blocked:
            lowest_blocked = blocked

    if lowest_blocked == 0:
        best_grade = "none"
    elif lowest_blocked <= 2:
        best_grade = "half"
    elif lowest_blocked == 3:
        best_grade = "three_quarters"
    else:
        best_grade = "total"

    return CoverEvaluation(
        cover_grade=best_grade,
        cover_bonus=_COVER_BONUS_BY_GRADE[best_grade],
        blocked_rays=lowest_blocked,
        total_rays=len(offsets),
    )


def _point_in_stencil(
    scale: SpatialScaleConfig,
    stencil: AoeStencilSpec,
    tx: float,
    ty: float,
    tz: float,
    target_height: float,
) -> bool:
    if tz + target_height < stencil.origin_z or tz > stencil.origin_z + stencil.height_cells:
        return False

    dx = tx - stencil.origin_x
    dy = ty - stencil.origin_y
    dist = compute_distance_cells(scale, stencil.origin_x, stencil.origin_y, tx, ty)

    if stencil.shape == "circle":
        return dist <= stencil.radius_or_length_cells + 1e-9

    if stencil.shape == "ring":
        return stencil.inner_radius_cells - 1e-9 <= dist <= stencil.radius_or_length_cells + 1e-9

    if stencil.shape == "cube":
        half = stencil.radius_or_length_cells / 2.0
        return abs(dx) <= half + 1e-9 and abs(dy) <= half + 1e-9

    if stencil.shape == "cone":
        if dist > stencil.radius_or_length_cells + 1e-9:
            return False
        if dist <= 1e-6:
            return True
        angle = math.degrees(math.atan2(dy, dx))
        diff = abs((angle - stencil.direction_deg + 180.0) % 360.0 - 180.0)
        return diff <= stencil.aperture_deg / 2.0 + 1e-9

    # Line / ray / beam rotated along direction_deg
    rad = math.radians(stencil.direction_deg)
    along = dx * math.cos(rad) + dy * math.sin(rad)
    perp = abs(-dx * math.sin(rad) + dy * math.cos(rad))
    return (
        -1e-9 <= along <= stencil.radius_or_length_cells + 1e-9
        and perp <= stencil.width_cells / 2.0 + 1e-9
    )


def evaluate_aoe_targets(
    scene: SpatialSceneMap,
    stencil: AoeStencilSpec,
) -> tuple[str, ...]:
    """Select all tokens intersecting a 3D AoE stencil, clipped against walls when configured."""
    hit_ids: list[str] = []
    for eid, token in sorted(scene.tokens.items()):
        if not _point_in_stencil(
            scene.scale,
            stencil,
            token.x,
            token.y,
            token.z_elevation,
            token.height,
        ):
            continue
        if stencil.wall_clipped and not has_line_of_sight(
            scene,
            stencil.origin_x,
            stencil.origin_y,
            stencil.origin_z + 1.0,
            token.x,
            token.y,
            token.z_elevation + token.height * 0.5,
        ):
            continue
        hit_ids.append(eid)
    return tuple(hit_ids)


def _classify_band(cumulative_cells: float, move_speed: float) -> MovementBand:
    if cumulative_cells <= move_speed + 1e-9:
        return "single_move"
    if cumulative_cells <= move_speed * 2.0 + 1e-9:
        return "dash"
    return "exceeds"


def trace_movement_path(
    scene: SpatialSceneMap,
    token_id: str,
    waypoints: Sequence[tuple[float, float]],
) -> PathTraceResult:
    """Trace multi-waypoint movement accounting for difficult terrain, elevation & threat zones."""
    if token_id not in scene.tokens:
        raise KeyError(f"Unknown token '{token_id}'.")
    mover = scene.tokens[token_id]
    difficult_set = set(scene.difficult_cells)

    hostiles = [
        t
        for t in scene.tokens.values()
        if t.entity_id != token_id and t.faction_disposition == "hostile"
    ]

    cur_x, cur_y = mover.x, mover.y
    cumulative = 0.0
    segments: list[PathTraceSegment] = []
    threatened: set[str] = set()

    for wx, wy in waypoints:
        base_step = compute_distance_cells(scene.scale, cur_x, cur_y, wx, wy)
        dest_key = f"{round(wx)},{round(wy)}"
        src_key = f"{round(cur_x)},{round(cur_y)}"
        mult = 2.0 if dest_key in difficult_set else 1.0
        elev_diff = max(
            0.0,
            scene.cell_elevations.get(dest_key, 0.0) - scene.cell_elevations.get(src_key, 0.0),
        )
        climb_penalty = elev_diff / scene.scale.cell_distance
        step_cost = base_step * mult + climb_penalty
        cumulative += step_cost
        band = _classify_band(cumulative, mover.move_speed_cells)

        step_threats: list[str] = []
        for foe in sorted(hostiles, key=lambda h: h.entity_id):
            d_start = compute_distance_cells(scene.scale, cur_x, cur_y, foe.x, foe.y)
            d_end = compute_distance_cells(scene.scale, wx, wy, foe.x, foe.y)
            if d_start <= foe.reach_cells + 1e-9 or d_end <= foe.reach_cells + 1e-9:
                step_threats.append(foe.entity_id)
                threatened.add(foe.entity_id)

        segments.append(
            PathTraceSegment(
                from_x=cur_x,
                from_y=cur_y,
                to_x=wx,
                to_y=wy,
                step_cost_cells=round(step_cost, 4),
                cumulative_cells=round(cumulative, 4),
                band=band,
                enters_threat_of=tuple(step_threats),
            )
        )
        cur_x, cur_y = wx, wy

    final_band = _classify_band(cumulative, mover.move_speed_cells)
    return PathTraceResult(
        segments=tuple(segments),
        total_cost_cells=round(cumulative, 4),
        total_world_distance=round(cumulative * scene.scale.cell_distance, 4),
        distance_unit=scene.scale.distance_unit,
        final_band=final_band,
        threatened_by=tuple(sorted(threatened)),
    )


def create_map_ping(
    scene: SpatialSceneMap,
    *,
    ping_id: str,
    seat_id: str,
    display_name: str,
    x: float,
    y: float,
    color: str = "#38bdf8",
    camera_pull: bool = False,
) -> tuple[SpatialSceneMap, MapPingEvent]:
    """Record a map ping or GM camera-pull focus ping onto the scene map."""
    ping = MapPingEvent(
        ping_id=ping_id,
        seat_id=seat_id,
        display_name=display_name,
        x=x,
        y=y,
        room_id=scene.room_id,
        floor_id=scene.floor_id,
        color=color,
        camera_pull=camera_pull,
    )
    updated = scene.model_copy(update={"pings": (*scene.pings, ping)})
    return updated, ping


def add_map_annotation(
    scene: SpatialSceneMap,
    annotation: MapAnnotation,
) -> SpatialSceneMap:
    """Append a sticky pin, tactical arrow, or freehand annotation onto the scene map."""
    return scene.model_copy(update={"annotations": (*scene.annotations, annotation)})


def filter_annotations_for_seat(
    scene: SpatialSceneMap,
    *,
    is_gm_or_spoiler_view: bool,
) -> tuple[MapAnnotation, ...]:
    """Filter GM-only map pins/annotations so non-GM seats never receive hidden notes."""
    if is_gm_or_spoiler_view:
        return scene.annotations
    return tuple(ann for ann in scene.annotations if not ann.gm_only)
