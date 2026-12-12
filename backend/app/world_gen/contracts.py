"""Shared Pydantic v2 schemas and pure data helpers for Layer-1 world generation."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

WorldScale = Literal[0, 1, 2, 3, 4]
CosmologyTopology = Literal[
    "single_world",
    "astrometric_sector",
    "planar_wheel",
    "coterminous_mirror",
    "hybrid",
]
DimensionCouplingMode = Literal[
    "prime",
    "independent",
    "coterminous_mirror",
    "transit_corridor",
]
ExposureType = Literal[
    "outdoor",
    "semi_sheltered",
    "windowed_indoor",
    "deep_indoor",
]
AmbientProfile = Literal["high_activity", "moderate", "quiet"]
NodeProvenance = Literal[
    "base_template",
    "procedural_jit",
    "gm_edit",
    "ai_enrichment",
]
TimepieceStyle = Literal[
    "theme_default",
    "sundial",
    "orrery",
    "analog_clock",
    "digital_chronometer",
    "hourglass_watch",
    "phosphor_ascii",
    "custom_svg",
    "masked_unknown",
]
TimeBand = Literal[
    "dawn",
    "morning",
    "midday",
    "afternoon",
    "dusk",
    "night",
    "dead_of_night",
]
CelestialBodyKind = Literal[
    "star",
    "planet",
    "moon",
    "gas_giant",
    "ring_belt",
    "comet",
    "rogue_body",
    "planar_realm",
]
MoonPhaseName = Literal[
    "new",
    "waxing_crescent",
    "first_quarter",
    "waxing_gibbous",
    "full",
    "waning_gibbous",
    "last_quarter",
    "waning_crescent",
]
FloorTraversalMode = Literal["same_canvas_side_by_side", "linked_deck_stack"]
VerticalConnectorKind = Literal[
    "stairs",
    "ladder",
    "ramp",
    "elevator",
    "chute",
    "pit_trap",
    "chasm",
    "teleporter",
]
CyclicalCategory = Literal[
    "cosmic",
    "geoactive",
    "oceanographic",
    "subterranean",
    "sky",
    "planar",
]
AmbientPoolKind = Literal[
    "room_micro",
    "neighbor_bleed",
    "district_crowd",
    "weather_season",
    "entity_idle",
    "environment_hum",
]
AmbientFrequencyPreset = Literal["frequent", "normal", "rare", "off"]


class ScaleBlock(BaseModel):
    """Ruleset-declared macro zoom scale configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scale: WorldScale
    label: str = Field(min_length=1)
    unit_label: str = ""
    enabled: bool = True


class ZStratumBlock(BaseModel):
    """Ruleset-declared vertical planetary or cosmological stratum (e.g. orbit, sky, surface)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stratum_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    z_order: int = 0
    exposure_default: ExposureType = "outdoor"
    environment_tags: tuple[str, ...] = ()
    required_capabilities: tuple[str, ...] = ()
    timepiece_masked: bool = False


class DimensionPhaseBlock(BaseModel):
    """Registered planar, mirror, or transit dimension phase at Scale 0."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dimension_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    coupling_mode: DimensionCouplingMode = "prime"
    coterminous_with_node_id: str | None = None
    mirror_style_modifier: str = ""
    environment_tags: tuple[str, ...] = ()
    timepiece_masked: bool = False


class TraversalRequirement(BaseModel):
    """Ruleset-grounded preconditions required to cross a world edge, stratum, or portal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    requires_all_tags: tuple[str, ...] = ()
    requires_any_tags: tuple[str, ...] = ()
    requires_vessel_class: str | None = None
    requires_vessel_capability: str | None = None
    required_item_id: str | None = None
    environment_tags: tuple[str, ...] = ()
    fuel_cost: int = Field(default=0, ge=0)
    travel_seconds: int = Field(default=0, ge=0)


class EnvironmentRuleBlock(BaseModel):
    """Modular environmental sustenance or hazard binding for a stratum or realm."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    environment_tags: tuple[str, ...] = ()
    required_protection_tags: tuple[str, ...] = ()
    hazard_condition_id: str | None = None


class SettingOntologyBlock(BaseModel):
    """Cascading genre, tech-tier, tileset, and anti-anachronism profile for world nodes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    era_and_genre_profile: str = "generic"
    transit_paradigm: tuple[str, ...] = ()
    local_vehicle_catalog: tuple[str, ...] = ()
    forbidden_anachronisms: tuple[str, ...] = ()
    default_tileset_id: str = "default_tileset"
    ambient_tags: tuple[str, ...] = ()
    sensory_palette: tuple[str, ...] = ()


def default_setting_ontology() -> SettingOntologyBlock:
    """Return an agnostic default SettingOntologyBlock."""
    return SettingOntologyBlock(
        era_and_genre_profile="generic_adventure",
        transit_paradigm=("pedestrian", "beast_drawn"),
        local_vehicle_catalog=("wooden_cart", "pack_mule", "ferry_skiff"),
        forbidden_anachronisms=("hover_car", "plasma_shuttle", "maglev_tram"),
        default_tileset_id="default_stone_tileset",
        ambient_tags=("wind", "footsteps", "hearth"),
        sensory_palette=("cool stone", "damp timber", "lantern smoke"),
    )


def cascade_ontology(
    base: SettingOntologyBlock,
    override: SettingOntologyBlock | None,
) -> SettingOntologyBlock:
    """Merge a child SettingOntologyBlock override deterministically onto a parent profile."""
    if override is None:
        return base
    return SettingOntologyBlock(
        era_and_genre_profile=(
            override.era_and_genre_profile
            if override.era_and_genre_profile != "generic"
            else base.era_and_genre_profile
        ),
        transit_paradigm=override.transit_paradigm or base.transit_paradigm,
        local_vehicle_catalog=override.local_vehicle_catalog or base.local_vehicle_catalog,
        forbidden_anachronisms=override.forbidden_anachronisms or base.forbidden_anachronisms,
        default_tileset_id=(
            override.default_tileset_id
            if override.default_tileset_id != "default_tileset"
            else base.default_tileset_id
        ),
        ambient_tags=tuple(sorted(set(base.ambient_tags) | set(override.ambient_tags))),
        sensory_palette=override.sensory_palette or base.sensory_palette,
    )


class WorldCoordinate(BaseModel):
    """Orthogonal 3-axis plus interior floor spatial coordinate for any entity or POI."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scale: WorldScale = 4
    node_id: str = Field(min_length=1)
    world_z_stratum: str = "z0_surface"
    dimension_id: str = "prime"
    floor_index: int = 1
    local_elevation_offset: int = 0


class PropPlacement(BaseModel):
    """Placed interactive prop or cover object inside a procedural or authored tactical grid."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prop_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    tags: tuple[str, ...] = ()
    blocks_movement: bool = True
    key_item_id: str | None = None


class TacticalRoomLayout(BaseModel):
    """Seeded procedural or authored 2D grid + 4-bit Wang wall auto-tile masks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    width: int = Field(ge=4)
    height: int = Field(ge=4)
    tile_rows: tuple[str, ...] = ()
    wang_bitmasks: dict[str, int] = Field(default_factory=dict)
    prop_placements: tuple[PropPlacement, ...] = ()
    exit_anchors: dict[str, tuple[int, int]] = Field(default_factory=dict)
    tileset_id: str = "default_tileset"


class WorldEdge(BaseModel):
    """Directed graph edge between two world nodes with optional lock/traversal gating."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str = Field(min_length=1)
    from_node_id: str = Field(min_length=1)
    to_node_id: str = Field(min_length=1)
    direction_label: str = "north"
    one_way: bool = False
    locked: bool = False
    key_item_id: str | None = None
    acoustic_bleed: bool = True
    emit_tags: tuple[str, ...] = ()
    cyclical_gate_tag: str | None = None
    traversal_requirement: TraversalRequirement | None = None
    provenance: NodeProvenance = "base_template"


class WorldNode(BaseModel):
    """Location node across Scales 0-4 supporting CoW stubs, variants, and exposure insulation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    scale: WorldScale = 4
    parent_node_id: str | None = None
    world_z_stratum: str = "z0_surface"
    dimension_id: str = "prime"
    biome: str = "temperate"
    exposure_type: ExposureType = "outdoor"
    ambient_profile: AmbientProfile = "moderate"
    mobile_vessel: bool = False
    is_stub: bool = False
    stub_hook: str = ""
    description: str = ""
    gm_notes: str = ""
    seasonal_variants: dict[str, str] = Field(default_factory=dict)
    time_variants: dict[str, str] = Field(default_factory=dict)
    sensory_tags: tuple[str, ...] = ()
    props: tuple[str, ...] = ()
    hazards: tuple[str, ...] = ()
    npc_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    ontology_override: SettingOntologyBlock | None = None
    tactical_layout: TacticalRoomLayout | None = None
    provenance: NodeProvenance = "base_template"


class CelestialBodySpec(BaseModel):
    """Sun, planet, navigable moon, gas giant, ring belt, comet, or planar body."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    body_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    kind: CelestialBodyKind
    parent_body_id: str | None = None
    linked_world_node_id: str | None = None
    orbital_period_days: float = Field(default=28.0, gt=0.0)
    phase_offset_days: float = Field(default=0.0, ge=0.0)
    eclipse_duration_seconds: int = Field(default=0, ge=0)
    color_hex: str = "#e8e8ff"
    environment_tags: tuple[str, ...] = ()
    z_strata_ids: tuple[str, ...] = ()


class FloorNode(BaseModel):
    """One interior deck or dungeon floor inside a fixed macro world_z_stratum."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    floor_index: int
    label: str = Field(min_length=1)
    room_ids: tuple[str, ...] = ()
    width: int = Field(default=20, ge=4)
    height: int = Field(default=20, ge=4)
    canvas_offset_x: int = 0
    canvas_offset_y: int = 0
    solid_wall_cells: tuple[tuple[int, int], ...] = ()
    local_elevations: dict[str, int] = Field(default_factory=dict)


class VerticalConnector(BaseModel):
    """Stair, ladder, ramp, elevator, pit, chasm, or teleporter connecting dungeon floors."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connector_id: str = Field(min_length=1)
    kind: VerticalConnectorKind
    from_floor: int
    from_room_id: str = Field(min_length=1)
    from_xy: tuple[int, int]
    to_floor: int
    to_room_id: str = Field(min_length=1)
    to_xy: tuple[int, int]
    bidirectional: bool = True
    locked: bool = False
    key_item_id: str | None = None
    open_los: bool = False
    open_audio: bool = False
    breaches_world_z_stratum: str | None = None


class EntityFloorLocation(BaseModel):
    """Tracked entity position inside a multi-floor dungeon without mutating Z-Stratum."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1)
    world_z_stratum: str = "z0_surface"
    floor_index: int
    room_id: str = Field(min_length=1)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    local_elevation_offset: int = 0


class MultiFloorDungeonGraph(BaseModel):
    """Arbitrary-depth local Scale 4 multi-floor / multi-deck spatial graph."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dungeon_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    world_z_stratum: str = "z0_surface"
    traversal_mode: FloorTraversalMode = "linked_deck_stack"
    floors: dict[int, FloorNode] = Field(default_factory=dict)
    connectors: dict[str, VerticalConnector] = Field(default_factory=dict)
    entity_locations: dict[str, EntityFloorLocation] = Field(default_factory=dict)


class CalendarMonthSpec(BaseModel):
    """Named month inside a configurable world calendar."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    month_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    days: int = Field(ge=1)
    season_id: str = Field(min_length=1)


class SeasonSpec(BaseModel):
    """Configurable seasonal profile modulating temperature, daylight, and prose."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    season_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    daylight_start_hour: int = Field(default=6, ge=0)
    daylight_end_hour: int = Field(default=19, ge=1)
    temperature_band: str = "mild"
    sensory_summary: str = ""


class FestivalSpec(BaseModel):
    """Scheduled calendar holiday or festival triggering regional atmosphere changes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    festival_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    month_id: str = Field(min_length=1)
    day_of_month: int = Field(ge=1)
    description: str = ""


class CalendarSpec(BaseModel):
    """Arbitrary-length custom planetary or realm calendar definition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    calendar_id: str = "standard_solar"
    seconds_per_minute: int = Field(default=60, ge=1)
    minutes_per_hour: int = Field(default=60, ge=1)
    hours_per_day: int = Field(default=24, ge=1)
    days_per_week: int = Field(default=7, ge=1)
    start_year: int = 1
    months: tuple[CalendarMonthSpec, ...] = ()
    seasons: dict[str, SeasonSpec] = Field(default_factory=dict)
    festivals: tuple[FestivalSpec, ...] = ()
    constellations: tuple[str, ...] = ("The Lantern", "The Serpent", "The Crown", "The Anvil")


def default_calendar_spec() -> CalendarSpec:
    """Build a 4-season, 12-month (360-day) neutral default world calendar."""
    seasons = {
        "spring": SeasonSpec(
            season_id="spring",
            name="Spring",
            daylight_start_hour=6,
            daylight_end_hour=19,
            temperature_band="cool_breeze",
            sensory_summary="thawed earth and budding shoots",
        ),
        "summer": SeasonSpec(
            season_id="summer",
            name="Summer",
            daylight_start_hour=5,
            daylight_end_hour=21,
            temperature_band="warm",
            sensory_summary="long sun-drenched afternoons",
        ),
        "autumn": SeasonSpec(
            season_id="autumn",
            name="Autumn",
            daylight_start_hour=7,
            daylight_end_hour=18,
            temperature_band="crisp",
            sensory_summary="fallen leaves and woodsmoke",
        ),
        "winter": SeasonSpec(
            season_id="winter",
            name="Winter",
            daylight_start_hour=8,
            daylight_end_hour=16,
            temperature_band="freezing",
            sensory_summary="frost-rimmed air and early twilight",
        ),
    }
    month_defs = (
        ("m01", "First Thaw", "spring"),
        ("m02", "Rainrise", "spring"),
        ("m03", "Blossomtide", "spring"),
        ("m04", "Highsun", "summer"),
        ("m05", "Goldfield", "summer"),
        ("m06", "Embermoon", "summer"),
        ("m07", "Reapfall", "autumn"),
        ("m08", "Mistwatch", "autumn"),
        ("m09", "Frostfall", "autumn"),
        ("m10", "Deepchill", "winter"),
        ("m11", "Starfreeze", "winter"),
        ("m12", "Yearsend", "winter"),
    )
    months = tuple(
        CalendarMonthSpec(month_id=mid, name=label, days=30, season_id=sid)
        for mid, label, sid in month_defs
    )
    return CalendarSpec(
        calendar_id="default_cycle",
        hours_per_day=24,
        days_per_week=7,
        start_year=100,
        months=months,
        seasons=seasons,
    )


class WeatherProfileSpec(BaseModel):
    """Biome- and season-aware Markov weather transition weights and mechanics tags."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    default_weather_by_biome: dict[str, str] = Field(
        default_factory=lambda: {"temperate": "clear", "coastal": "mist", "arctic": "snow"}
    )
    transitions_by_biome_season: dict[str, dict[str, dict[str, dict[str, int]]]] = Field(
        default_factory=dict
    )
    weather_effects: dict[str, dict[str, str | int]] = Field(
        default_factory=lambda: {
            "clear": {"visibility": "full", "wind_speed": 1},
            "overcast": {"visibility": "full", "wind_speed": 2},
            "rain": {"visibility": "reduced", "wind_speed": 3},
            "fog": {"visibility": "obscured", "wind_speed": 1},
            "storm": {"visibility": "obscured", "wind_speed": 5},
            "blizzard": {"visibility": "severely_obscured", "wind_speed": 6},
            "mist": {"visibility": "reduced", "wind_speed": 1},
            "snow": {"visibility": "reduced", "wind_speed": 2},
        }
    )


class CyclicalPhaseSpec(BaseModel):
    """Single phase inside a recurring cosmic, geoactive, marine, or planar cycle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    phase_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    weight_days: int = Field(default=1, ge=1)
    description: str = ""
    blocks_edge_tags: tuple[str, ...] = ()
    opens_edge_tags: tuple[str, ...] = ()
    vm_modifiers: dict[str, str | int | bool] = Field(default_factory=dict)


class CyclicalPhenomenonBlock(BaseModel):
    """Configurable world cycle active across Scales 0-4 and specific Z-strata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cycle_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    category: CyclicalCategory
    scale: WorldScale = 1
    z_stratum: str = "z0_surface"
    period_days: int = Field(ge=1)
    phase_offset_days: int = Field(default=0, ge=0)
    phases: tuple[CyclicalPhaseSpec, ...] = Field(min_length=1)


class ChronologySnapshot(BaseModel):
    """Deterministic evaluated calendar, timepiece, sky, weather, and cyclical state."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    elapsed_world_seconds: int = Field(ge=0)
    year: int
    month_id: str
    month_name: str
    day_of_month: int
    day_of_year: int
    hour: int
    minute: int
    time_band: TimeBand
    is_daylight: bool
    season_id: str
    season_name: str
    active_festivals: tuple[str, ...] = ()
    weather_state: str
    wind_speed: int = 1
    sky_visibility: str = "full"
    moon_phases: dict[str, MoonPhaseName] = Field(default_factory=dict)
    is_eclipse: bool = False
    eclipse_body_ids: tuple[str, ...] = ()
    ascendant_constellation: str = ""
    cyclical_states: dict[str, str] = Field(default_factory=dict)
    blocked_edge_tags: tuple[str, ...] = ()
    opened_edge_tags: tuple[str, ...] = ()
    timepiece_style: TimepieceStyle = "theme_default"
    timepiece_masked: bool = False
    lut_hex_tint: str = "#ffffff"
    micro_prompt_stamp: str = ""
    vm_context: dict[str, dict[str, object]] = Field(default_factory=dict)


class AmbientEntrySpec(BaseModel):
    """Single authored or generated atmospheric/sensory MUD ticker line."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    pool: AmbientPoolKind
    text: str = Field(min_length=1)
    weight: int = Field(default=1, ge=1)
    allowed_time_bands: tuple[TimeBand, ...] = ()
    allowed_seasons: tuple[str, ...] = ()
    allowed_weather: tuple[str, ...] = ()
    allowed_exposures: tuple[ExposureType, ...] = ()
    allowed_z_strata: tuple[str, ...] = ()
    required_tags: tuple[str, ...] = ()


class AmbientTickResult(BaseModel):
    """Outcome of a single AmbientTickerEngine evaluation (emitted line or suppression)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    emitted: bool
    suppression_reason: str | None = None
    entry_id: str | None = None
    pool: AmbientPoolKind | None = None
    rendered_text: str = ""
    next_interval_seconds: int = Field(ge=0)


class FactionClockSpec(BaseModel):
    """Living-world faction progress clock that advances via time or event triggers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clock_id: str = Field(min_length=1)
    faction_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    segments: int = Field(default=6, ge=1)
    initial_value: int = Field(default=0, ge=0)
    tick_interval_seconds: int = Field(default=0, ge=0)
    gm_only: bool = True
    completion_edge_unlock_id: str | None = None
    completion_node_id: str | None = None
    completion_tags: tuple[str, ...] = ()
    completion_summary: str = ""


class FactionClockAdvanceEvent(BaseModel):
    """Audit event emitted when a faction progress clock ticks or completes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    clock_id: str
    previous_value: int
    new_value: int
    segments: int
    completed_now: bool
    trigger_reason: str
    summary: str = ""


class WorldTemplate(BaseModel):
    """Immutable shareable `.rpgworld` world template across Scales 0-4 and Z-Strata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    world_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = "0.1.0"
    cosmology_topology: CosmologyTopology = "single_world"
    scales: tuple[ScaleBlock, ...] = ()
    z_strata: dict[str, ZStratumBlock] = Field(default_factory=dict)
    dimensions: dict[str, DimensionPhaseBlock] = Field(
        default_factory=lambda: {
            "prime": DimensionPhaseBlock(
                dimension_id="prime",
                label="Prime Reality",
                coupling_mode="prime",
            )
        }
    )
    environment_rules: dict[str, EnvironmentRuleBlock] = Field(default_factory=dict)
    default_ontology: SettingOntologyBlock = Field(default_factory=default_setting_ontology)
    timepiece_style: TimepieceStyle = "theme_default"
    calendar: CalendarSpec = Field(default_factory=default_calendar_spec)
    weather_profile: WeatherProfileSpec = Field(default_factory=WeatherProfileSpec)
    celestial_bodies: dict[str, CelestialBodySpec] = Field(default_factory=dict)
    cyclical_phenomena: dict[str, CyclicalPhenomenonBlock] = Field(default_factory=dict)
    nodes: dict[str, WorldNode] = Field(default_factory=dict)
    edges: dict[str, WorldEdge] = Field(default_factory=dict)
    faction_clocks: dict[str, FactionClockSpec] = Field(default_factory=dict)
    ambient_pools: dict[str, tuple[AmbientEntrySpec, ...]] = Field(default_factory=dict)

    def content_hash(self) -> str:
        """Compute canonical SHA-256 digest of the immutable world template."""
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class CampaignWorldOverlay(BaseModel):
    """Copy-on-Write campaign state delta layered atop an immutable WorldTemplate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: str = Field(min_length=1)
    base_world_id: str = Field(min_length=1)
    base_world_hash: str = ""
    node_overrides: dict[str, WorldNode] = Field(default_factory=dict)
    deleted_node_ids: tuple[str, ...] = ()
    edge_overrides: dict[str, WorldEdge] = Field(default_factory=dict)
    deleted_edge_ids: tuple[str, ...] = ()
    clock_states: dict[str, int] = Field(default_factory=dict)
    fired_clock_ids: tuple[str, ...] = ()
    weather_override: str | None = None
    custom_ambient_entries: dict[str, tuple[AmbientEntrySpec, ...]] = Field(default_factory=dict)
    overlay_version: int = Field(default=0, ge=0)
