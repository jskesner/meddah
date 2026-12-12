"""Arbitrary-depth local multi-floor dungeon & ship-deck traversal without changing Z-Strata."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.world_gen.contracts import (
    EntityFloorLocation,
    FloorTraversalMode,
    MultiFloorDungeonGraph,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="multi_floor_dungeon_graph",
    spec_section="1.25.5",
    label="Multi-Floor Dungeon, Tower & Ship-Deck Vertical Topology",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("up", "down", "floor_view"),
        ui_panels=("LocalFloorDeckPill",),
        schema_blocks=("MultiFloorDungeonGraph", "FloorNode", "VerticalConnector"),
        studio_editors=("WorldAndDungeonCanvas",),
    ),
    scope="campaign",
    ai_dependency="none",
)


class FloorTraversalResult(BaseModel):
    """Result of moving an entity across dungeon/deck floors or local micro-elevations."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    graph: MultiFloorDungeonGraph
    location: EntityFloorLocation | None = None
    traversal_mode: FloorTraversalMode
    global_canvas_xy: tuple[int, int] | None = None
    scene_reload_required: bool = False
    z_stratum_changed: bool = False
    reason: str = ""


class CrossFloorPerceptionResult(BaseModel):
    """Line-of-Sight and audio bleed across floors via open shafts, balconies, and stairs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    observer_entity_id: str
    target_entity_id: str
    same_floor: bool
    has_los: bool
    has_audio: bool
    vertical_delta_ft: int
    via_connector_id: str | None = None


class DungeonFloorLintIssue(BaseModel):
    """Static validation diagnostic for multi-floor connectors, shafts, and chasms."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    severity: Literal["error", "warning"]
    code: str
    connector_id: str | None = None
    floor_index: int | None = None
    message: str


def place_entity_on_floor(
    graph: MultiFloorDungeonGraph,
    entity_id: str,
    floor_index: int,
    room_id: str,
    x: int,
    y: int,
    *,
    local_elevation_offset: int | None = None,
) -> MultiFloorDungeonGraph:
    """Place an entity onto a floor inside the dungeon's fixed macro world_z_stratum."""
    floor = graph.floors.get(floor_index)
    if floor is None:
        raise KeyError(f"Unknown floor_index {floor_index} in dungeon '{graph.dungeon_id}'")
    if (x, y) in floor.solid_wall_cells:
        raise ValueError(f"Cell ({x}, {y}) on floor {floor_index} is a solid wall.")

    eff_elev = (
        local_elevation_offset
        if local_elevation_offset is not None
        else floor.local_elevations.get(f"{x},{y}", 0)
    )
    loc = EntityFloorLocation(
        entity_id=entity_id,
        world_z_stratum=graph.world_z_stratum,
        floor_index=floor_index,
        room_id=room_id,
        x=x,
        y=y,
        local_elevation_offset=eff_elev,
    )
    locs = dict(graph.entity_locations)
    locs[entity_id] = loc
    return graph.model_copy(update={"entity_locations": locs})


def move_within_floor(
    graph: MultiFloorDungeonGraph,
    entity_id: str,
    to_room_id: str,
    x: int,
    y: int,
    *,
    local_elevation_offset: int | None = None,
) -> FloorTraversalResult:
    """Step within the same floor_index, updating intra-floor 2.5D elevation offset."""
    cur = graph.entity_locations.get(entity_id)
    if cur is None:
        raise KeyError(f"Entity '{entity_id}' is not placed in '{graph.dungeon_id}'")
    floor = graph.floors[cur.floor_index]
    if (x, y) in floor.solid_wall_cells:
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Target cell ({x}, {y}) on floor {cur.floor_index} is blocked by a solid wall.",
        )

    eff_elev = (
        local_elevation_offset
        if local_elevation_offset is not None
        else floor.local_elevations.get(f"{x},{y}", cur.local_elevation_offset)
    )
    next_loc = cur.model_copy(
        update={
            "room_id": to_room_id,
            "x": x,
            "y": y,
            "local_elevation_offset": eff_elev,
        }
    )
    locs = dict(graph.entity_locations)
    locs[entity_id] = next_loc
    next_graph = graph.model_copy(update={"entity_locations": locs})
    return FloorTraversalResult(
        allowed=True,
        graph=next_graph,
        location=next_loc,
        traversal_mode=graph.traversal_mode,
        global_canvas_xy=(floor.canvas_offset_x + x, floor.canvas_offset_y + y),
        scene_reload_required=False,
        z_stratum_changed=False,
    )


def traverse_vertical_connector(
    graph: MultiFloorDungeonGraph,
    entity_id: str,
    connector_id: str,
    *,
    held_keys: Sequence[str] = (),
) -> FloorTraversalResult:
    """Traverse stairs, ladder, elevator, pit, chasm, or teleporter across floor_index."""
    cur = graph.entity_locations.get(entity_id)
    if cur is None:
        raise KeyError(f"Entity '{entity_id}' is not placed in '{graph.dungeon_id}'")
    conn = graph.connectors.get(connector_id)
    if conn is None:
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Unknown vertical connector '{connector_id}'.",
        )

    if conn.locked and (not conn.key_item_id or conn.key_item_id not in set(held_keys)):
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Connector '{connector_id}' is locked.",
        )

    forward = cur.floor_index == conn.from_floor and cur.room_id == conn.from_room_id
    reverse = (
        conn.bidirectional and cur.floor_index == conn.to_floor and cur.room_id == conn.to_room_id
    )
    if not forward and not reverse:
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Entity '{entity_id}' is not at either valid entrance of '{connector_id}'.",
        )

    dest_floor_idx = conn.to_floor if forward else conn.from_floor
    dest_room_id = conn.to_room_id if forward else conn.from_room_id
    dest_xy = conn.to_xy if forward else conn.from_xy
    dest_floor = graph.floors.get(dest_floor_idx)
    if dest_floor is None:
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Destination floor {dest_floor_idx} missing from dungeon '{graph.dungeon_id}'.",
        )
    if dest_xy in dest_floor.solid_wall_cells:
        return FloorTraversalResult(
            allowed=False,
            graph=graph,
            location=cur,
            traversal_mode=graph.traversal_mode,
            reason=f"Destination cell {dest_xy} on floor {dest_floor_idx} is a solid wall.",
        )

    next_z_stratum = (
        conn.breaches_world_z_stratum
        if forward and conn.breaches_world_z_stratum
        else cur.world_z_stratum
    )
    z_changed = next_z_stratum != cur.world_z_stratum
    dest_elev = dest_floor.local_elevations.get(f"{dest_xy[0]},{dest_xy[1]}", 0)

    next_loc = cur.model_copy(
        update={
            "world_z_stratum": next_z_stratum,
            "floor_index": dest_floor_idx,
            "room_id": dest_room_id,
            "x": dest_xy[0],
            "y": dest_xy[1],
            "local_elevation_offset": dest_elev,
        }
    )
    locs = dict(graph.entity_locations)
    locs[entity_id] = next_loc
    next_graph = graph.model_copy(update={"entity_locations": locs})

    return FloorTraversalResult(
        allowed=True,
        graph=next_graph,
        location=next_loc,
        traversal_mode=graph.traversal_mode,
        global_canvas_xy=(
            dest_floor.canvas_offset_x + dest_xy[0],
            dest_floor.canvas_offset_y + dest_xy[1],
        ),
        scene_reload_required=False,
        z_stratum_changed=z_changed,
    )


def evaluate_cross_floor_perception(
    graph: MultiFloorDungeonGraph,
    observer_entity_id: str,
    target_entity_id: str,
    *,
    floor_height_ft: int = 15,
) -> CrossFloorPerceptionResult:
    """Evaluate LoS, audio bleed, and vertical offset across floors via open shafts/stairs."""
    obs = graph.entity_locations[observer_entity_id]
    tgt = graph.entity_locations[target_entity_id]
    delta_ft = (
        (tgt.floor_index - obs.floor_index) * floor_height_ft
        + tgt.local_elevation_offset
        - obs.local_elevation_offset
    )
    if obs.floor_index == tgt.floor_index:
        return CrossFloorPerceptionResult(
            observer_entity_id=observer_entity_id,
            target_entity_id=target_entity_id,
            same_floor=True,
            has_los=True,
            has_audio=True,
            vertical_delta_ft=delta_ft,
        )

    for conn in sorted(graph.connectors.values(), key=lambda c: c.connector_id):
        connects_pair = (
            conn.from_floor == obs.floor_index and conn.to_floor == tgt.floor_index
        ) or (
            conn.bidirectional
            and conn.to_floor == obs.floor_index
            and conn.from_floor == tgt.floor_index
        )
        if not connects_pair:
            continue
        if conn.open_los or conn.open_audio:
            return CrossFloorPerceptionResult(
                observer_entity_id=observer_entity_id,
                target_entity_id=target_entity_id,
                same_floor=False,
                has_los=conn.open_los,
                has_audio=conn.open_audio or conn.open_los,
                vertical_delta_ft=delta_ft,
                via_connector_id=conn.connector_id,
            )

    return CrossFloorPerceptionResult(
        observer_entity_id=observer_entity_id,
        target_entity_id=target_entity_id,
        same_floor=False,
        has_los=False,
        has_audio=False,
        vertical_delta_ft=delta_ft,
    )


def entities_by_floor(
    graph: MultiFloorDungeonGraph,
) -> dict[int, tuple[EntityFloorLocation, ...]]:
    """Group split-party entities deterministically by floor_index for Deck Pill UI."""
    grouped: dict[int, list[EntityFloorLocation]] = {idx: [] for idx in sorted(graph.floors)}
    for eid in sorted(graph.entity_locations):
        loc = graph.entity_locations[eid]
        grouped.setdefault(loc.floor_index, []).append(loc)
    return {idx: tuple(items) for idx, items in sorted(grouped.items())}


def lint_dungeon_floors(graph: MultiFloorDungeonGraph) -> tuple[DungeonFloorLintIssue, ...]:
    """Verify multi-floor connector targets never fall into solid walls or missing floors."""
    issues: list[DungeonFloorLintIssue] = []
    connected_floors: set[int] = set()
    for conn in sorted(graph.connectors.values(), key=lambda c: c.connector_id):
        from_floor = graph.floors.get(conn.from_floor)
        to_floor = graph.floors.get(conn.to_floor)
        if from_floor is None or to_floor is None:
            issues.append(
                DungeonFloorLintIssue(
                    severity="error",
                    code="FLOOR-MISSING",
                    connector_id=conn.connector_id,
                    message=(
                        f"Connector '{conn.connector_id}' links missing floor "
                        f"{conn.from_floor} -> {conn.to_floor}."
                    ),
                )
            )
            continue
        connected_floors.add(conn.from_floor)
        connected_floors.add(conn.to_floor)
        if conn.to_xy in to_floor.solid_wall_cells:
            issues.append(
                DungeonFloorLintIssue(
                    severity="error",
                    code="FLOOR-WALL-LANDING",
                    connector_id=conn.connector_id,
                    floor_index=conn.to_floor,
                    message=(
                        f"Connector '{conn.connector_id}' lands inside solid wall "
                        f"at {conn.to_xy} on floor {conn.to_floor}."
                    ),
                )
            )
        if conn.from_xy in from_floor.solid_wall_cells:
            issues.append(
                DungeonFloorLintIssue(
                    severity="error",
                    code="FLOOR-WALL-ORIGIN",
                    connector_id=conn.connector_id,
                    floor_index=conn.from_floor,
                    message=(
                        f"Connector '{conn.connector_id}' originates inside solid wall "
                        f"at {conn.from_xy} on floor {conn.from_floor}."
                    ),
                )
            )

    if len(graph.floors) > 1:
        for fidx in sorted(graph.floors):
            if fidx not in connected_floors:
                issues.append(
                    DungeonFloorLintIssue(
                        severity="warning",
                        code="FLOOR-ISOLATED",
                        floor_index=fidx,
                        message=f"Floor {fidx} has no vertical connectors linking it.",
                    )
                )
    return tuple(issues)
