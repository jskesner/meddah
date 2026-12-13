"""2.5D Tactical Grid/Hex Spatial Engine, LoS, FoW, Cover, AoE & Path contracts (§1.9)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GridTopology = Literal["square", "hex_pointy", "hex_flat", "gridless_euclidean"]
DiagonalMetric = Literal["chebyshev", "alternating_diagonal", "manhattan", "euclidean"]
WallBlockMode = Literal["none", "normal", "ethereal"]
SightBlockMode = Literal["none", "normal", "one_way", "terrain_ledge"]
DoorState = Literal["none", "open", "closed", "locked"]
FogCellState = Literal["unexplored", "explored_memory", "visible"]
CoverGrade = Literal["none", "half", "three_quarters", "total"]
AoeShape = Literal["circle", "cone", "line", "cube", "ring"]
MovementBand = Literal["single_move", "dash", "exceeds"]
ScalePreset = Literal["skirmish", "battlefield", "fleet", "abstract_zones"]


class SpatialScaleConfig(BaseModel):
    """Ruleset & live-rescalable spatial topology, cell metric, and unit scale."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    topology: GridTopology = "square"
    diagonal_metric: DiagonalMetric = "chebyshev"
    cell_distance: float = Field(default=5.0, gt=0.0)
    distance_unit: str = Field(default="ft", min_length=1)
    scale_preset: ScalePreset = "skirmish"
    width_cells: int = Field(default=20, ge=1)
    height_cells: int = Field(default=20, ge=1)


class OccluderWall(BaseModel):
    """2.5D ray-cast occluder wall or portal with independent movement/sight/height bounds."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    wall_id: str = Field(min_length=1)
    x1: float
    y1: float
    x2: float
    y2: float
    movement_block: WallBlockMode = "normal"
    sight_block: SightBlockMode = "normal"
    light_block: bool = True
    z_bottom: float = 0.0
    z_top: float = 10.0
    door_state: DoorState = "none"
    cover_grade: CoverGrade = "total"


class LightSourceSpec(BaseModel):
    """Dynamic spatial light emitter with bright/dim radii and optional directional cone."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    light_id: str = Field(min_length=1)
    x: float
    y: float
    z: float = 0.0
    bright_radius_cells: float = Field(default=4.0, ge=0.0)
    dim_radius_cells: float = Field(default=8.0, ge=0.0)
    color_tint: str = "#ffd27d"
    cone_angle_deg: float | None = Field(default=None, gt=0.0, le=360.0)
    facing_deg: float = 0.0
    enabled: bool = True


class TokenSpatialState(BaseModel):
    """Authoritative spatial token state synchronized between 2.5D VTT and Ruleset VM."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1)
    x: float
    y: float
    z_elevation: float = 0.0
    height: float = Field(default=5.0, gt=0.0)
    faction_disposition: Literal["ally", "hostile", "neutral"] = "neutral"
    vision_range_cells: float = Field(default=12.0, ge=0.0)
    darkvision_range_cells: float = Field(default=0.0, ge=0.0)
    reach_cells: float = Field(default=1.0, ge=0.0)
    move_speed_cells: float = Field(default=6.0, ge=0.0)
    perceived_name: str = ""
    awareness_badge: str | None = None
    disguise_badge: str | None = None


class AoeStencilSpec(BaseModel):
    """Interactive area-of-effect template specification with optional wall clipping."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stencil_id: str = Field(min_length=1)
    shape: AoeShape
    origin_x: float
    origin_y: float
    origin_z: float = 0.0
    radius_or_length_cells: float = Field(gt=0.0)
    inner_radius_cells: float = Field(default=0.0, ge=0.0)
    width_cells: float = Field(default=1.0, gt=0.0)
    direction_deg: float = 0.0
    aperture_deg: float = Field(default=60.0, gt=0.0, le=360.0)
    height_cells: float = Field(default=4.0, gt=0.0)
    wall_clipped: bool = True
    persistent: bool = False
    hazard_tag: str | None = None


class MapPingEvent(BaseModel):
    """Seat-originated map ping or GM camera-pull focus beacon."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ping_id: str = Field(min_length=1)
    seat_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    x: float
    y: float
    room_id: str = Field(min_length=1)
    floor_id: str = "floor_0"
    color: str = "#38bdf8"
    camera_pull: bool = False


class MapAnnotation(BaseModel):
    """Persistent sticky pin, tactical arrow, or freehand stroke layered onto a scene map."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    annotation_id: str = Field(min_length=1)
    author_seat_id: str = Field(min_length=1)
    kind: Literal["sticky_pin", "arrow", "freehand"] = "sticky_pin"
    x: float
    y: float
    x2: float | None = None
    y2: float | None = None
    label: str = ""
    gm_only: bool = False


class CoverEvaluation(BaseModel):
    """Corner-to-corner directional cover result exposed to `@spatial.*` formulas."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cover_grade: CoverGrade
    cover_bonus: int = Field(ge=0)
    blocked_rays: int = Field(ge=0)
    total_rays: int = Field(ge=1)


class SpatialDistanceReport(BaseModel):
    """3D distance & elevation differential report for vertical tactical rules."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    horizontal_cells: float = Field(ge=0.0)
    horizontal_world: float = Field(ge=0.0)
    distance_3d_world: float = Field(ge=0.0)
    elevation_delta: float
    has_high_ground: bool
    distance_unit: str = Field(min_length=1)


class PathTraceSegment(BaseModel):
    """Single waypoint step inside a movement path trace."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    from_x: float
    from_y: float
    to_x: float
    to_y: float
    step_cost_cells: float = Field(ge=0.0)
    cumulative_cells: float = Field(ge=0.0)
    band: MovementBand
    enters_threat_of: tuple[str, ...] = ()


class PathTraceResult(BaseModel):
    """Complete waypoint movement trace with difficult terrain, elevation, and threat detection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    segments: tuple[PathTraceSegment, ...] = ()
    total_cost_cells: float = Field(ge=0.0)
    total_world_distance: float = Field(ge=0.0)
    distance_unit: str = Field(min_length=1)
    final_band: MovementBand
    threatened_by: tuple[str, ...] = ()


class SpatialSceneMap(BaseModel):
    """Authoritative 2.5D scene map state storing grid geometry, FoW memory, and overlays."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_id: str = Field(min_length=1)
    room_id: str = Field(min_length=1)
    floor_id: str = "floor_0"
    scale: SpatialScaleConfig = Field(default_factory=SpatialScaleConfig)
    cell_elevations: dict[str, float] = Field(default_factory=dict)
    difficult_cells: tuple[str, ...] = ()
    walls: tuple[OccluderWall, ...] = ()
    lights: tuple[LightSourceSpec, ...] = ()
    tokens: dict[str, TokenSpatialState] = Field(default_factory=dict)
    stencils: tuple[AoeStencilSpec, ...] = ()
    explored_by_seat: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    annotations: tuple[MapAnnotation, ...] = ()
    pings: tuple[MapPingEvent, ...] = ()
