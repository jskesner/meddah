export type GridTopology = "square" | "hex_pointy" | "hex_flat" | "gridless_euclidean";
export type DiagonalMetric = "chebyshev" | "alternating_diagonal" | "manhattan" | "euclidean";
export type ScalePreset = "skirmish" | "battlefield" | "fleet" | "abstract_zones";
export type FogCellState = "unexplored" | "explored_memory" | "visible";
export type CoverGrade = "none" | "half" | "three_quarters" | "total";
export type AoeShape = "circle" | "cone" | "line" | "cube" | "ring";
export type FactionDisposition = "ally" | "hostile" | "neutral";
export type AwarenessState = "unaware" | "suspecting" | "detected";
export type VttPerspective = "player" | "gm";
export type VttToolMode = "select" | "caliper" | "aoe" | "ruler" | "ping" | "annotate" | "draw";
export type ExposureType = "outdoor" | "indoor_windowed" | "deep_indoor";

export interface VttFreehandStroke {
  strokeId: string;
  kind: "freehand" | "arrow";
  color: string;
  points: Array<{ x: number; y: number }>;
  floorId?: string;
}
export type FlowMode = "round_initiative" | "popcorn_spotlight" | "freeform";

export interface SpatialScaleConfig {
  topology: GridTopology;
  diagonalMetric: DiagonalMetric;
  cellDistance: number;
  distanceUnit: string;
  scalePreset: ScalePreset;
  widthCells: number;
  heightCells: number;
}

export interface OccluderWall {
  wallId: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  sightBlock: "none" | "normal";
  lightBlock: boolean;
  zBottom: number;
  zTop: number;
  doorState: "none" | "open" | "closed" | "locked";
  coverGrade: CoverGrade;
}

export interface LightSourceSpec {
  lightId: string;
  x: number;
  y: number;
  z: number;
  brightRadiusCells: number;
  dimRadiusCells: number;
  colorTint: string;
  enabled: boolean;
}

export interface TokenConditionBadge {
  name: string;
  remainingRounds: number;
}

export interface TokenSpatialState {
  entityId: string;
  trueName: string;
  perceivedName: string;
  x: number;
  y: number;
  zElevation: number;
  height: number;
  floorId: string;
  factionDisposition: FactionDisposition;
  visionRangeCells: number;
  darkvisionRangeCells: number;
  reachCells: number;
  moveSpeedCells: number;
  awarenessState: AwarenessState | null;
  disguiseAlias: string | null;
  disguiseSeenThrough: boolean;
  conditions: readonly TokenConditionBadge[];
}

export interface AoeStencilSpec {
  stencilId: string;
  shape: AoeShape;
  originX: number;
  originY: number;
  originZ: number;
  radiusOrLengthCells: number;
  innerRadiusCells: number;
  widthCells: number;
  directionDeg: number;
  apertureDeg: number;
  heightCells: number;
  wallClipped: boolean;
}

export interface MapPingEvent {
  pingId: string;
  seatId: string;
  displayName: string;
  x: number;
  y: number;
  floorId: string;
  color: string;
  cameraPull: boolean;
}

export interface MapAnnotation {
  annotationId: string;
  authorSeatId: string;
  kind: "sticky_pin" | "arrow";
  x: number;
  y: number;
  x2?: number;
  y2?: number;
  label: string;
  gmOnly: boolean;
}

export interface TurnInitiativeEntry {
  entityId: string;
  label: string;
  initiative: number;
  factionDisposition: FactionDisposition;
  reactionAvailable: boolean;
  delayed: boolean;
  readying: boolean;
  hiddenFromPlayers: boolean;
  conditions: readonly TokenConditionBadge[];
}

export interface ElevationFloorSlice {
  floorId: string;
  label: string;
  baseElevation: number;
}

export interface VttSceneState {
  sceneId: string;
  roomId: string;
  activeFloorId: string;
  floors: readonly ElevationFloorSlice[];
  scale: SpatialScaleConfig;
  cellElevations: Record<string, number>;
  difficultCells: readonly string[];
  walls: readonly OccluderWall[];
  lights: readonly LightSourceSpec[];
  tokens: Record<string, TokenSpatialState>;
  pings: readonly MapPingEvent[];
  annotations: readonly MapAnnotation[];
  exploredCells: readonly string[];
  exposureType?: ExposureType;
}

export const SCALE_PRESET_CONFIGS: Record<ScalePreset, Partial<SpatialScaleConfig>> = {
  skirmish: {
    topology: "square",
    cellDistance: 5,
    distanceUnit: "ft",
    scalePreset: "skirmish",
  },
  battlefield: {
    topology: "hex_pointy",
    cellDistance: 50,
    distanceUnit: "yd",
    scalePreset: "battlefield",
  },
  fleet: {
    topology: "hex_flat",
    cellDistance: 1000,
    distanceUnit: "km",
    scalePreset: "fleet",
  },
  abstract_zones: {
    topology: "gridless_euclidean",
    cellDistance: 1,
    distanceUnit: "zone",
    scalePreset: "abstract_zones",
  },
};

export function createInitialVttScene(): VttSceneState {
  return {
    sceneId: "ashfall_crypt_vtt",
    roomId: "sunken_vestibule",
    activeFloorId: "floor_0",
    floors: [
      { floorId: "floor_0", label: "Ground Vault (0 ft)", baseElevation: 0 },
      { floorId: "floor_1", label: "Upper Catwalk (+10 ft)", baseElevation: 10 },
      { floorId: "floor_sub", label: "Sub-Vault (-15 ft)", baseElevation: -15 },
    ],
    scale: {
      topology: "square",
      diagonalMetric: "chebyshev",
      cellDistance: 5,
      distanceUnit: "ft",
      scalePreset: "skirmish",
      widthCells: 8,
      heightCells: 6,
    },
    cellElevations: {
      "5,1": 10,
      "6,1": 10,
      "2,4": -15,
    },
    difficultCells: ["3,2", "3,3"],
    walls: [
      {
        wallId: "wall_partition",
        x1: 3.5,
        y1: 0,
        x2: 3.5,
        y2: 3.5,
        sightBlock: "normal",
        lightBlock: true,
        zBottom: 0,
        zTop: 7,
        doorState: "none",
        coverGrade: "total",
      },
      {
        wallId: "wall_crypt_door",
        x1: 3.5,
        y1: 3.5,
        x2: 3.5,
        y2: 6,
        sightBlock: "normal",
        lightBlock: true,
        zBottom: 0,
        zTop: 10,
        doorState: "closed",
        coverGrade: "total",
      },
    ],
    lights: [
      {
        lightId: "light_brazier",
        x: 1,
        y: 2,
        z: 3,
        brightRadiusCells: 4,
        dimRadiusCells: 7,
        colorTint: "#ffd27d",
        enabled: true,
      },
    ],
    tokens: {
      pc_rowan: {
        entityId: "pc_rowan",
        trueName: "Rowan",
        perceivedName: "Rowan",
        x: 1,
        y: 2,
        zElevation: 0,
        height: 5,
        floorId: "floor_0",
        factionDisposition: "ally",
        visionRangeCells: 7,
        darkvisionRangeCells: 3,
        reachCells: 1,
        moveSpeedCells: 6,
        awarenessState: null,
        disguiseAlias: null,
        disguiseSeenThrough: false,
        conditions: [{ name: "Warded", remainingRounds: 3 }],
      },
      npc_scout: {
        entityId: "npc_scout",
        trueName: "Vane",
        perceivedName: "Crypt Acolyte",
        x: 2,
        y: 1,
        zElevation: 0,
        height: 5,
        floorId: "floor_0",
        factionDisposition: "ally",
        visionRangeCells: 6,
        darkvisionRangeCells: 2,
        reachCells: 1,
        moveSpeedCells: 6,
        awarenessState: "unaware",
        disguiseAlias: "Crypt Acolyte",
        disguiseSeenThrough: false,
        conditions: [],
      },
      foe_sentinel: {
        entityId: "foe_sentinel",
        trueName: "Bone Sentinel",
        perceivedName: "Bone Sentinel",
        x: 5,
        y: 5,
        zElevation: 0,
        height: 6,
        floorId: "floor_0",
        factionDisposition: "hostile",
        visionRangeCells: 6,
        darkvisionRangeCells: 6,
        reachCells: 1,
        moveSpeedCells: 5,
        awarenessState: "suspecting",
        disguiseAlias: null,
        disguiseSeenThrough: false,
        conditions: [{ name: "Guarded", remainingRounds: 2 }],
      },
      foe_marksman: {
        entityId: "foe_marksman",
        trueName: "Vault Marksman",
        perceivedName: "Vault Marksman",
        x: 6,
        y: 1,
        zElevation: 10,
        height: 5,
        floorId: "floor_1",
        factionDisposition: "hostile",
        visionRangeCells: 8,
        darkvisionRangeCells: 4,
        reachCells: 1,
        moveSpeedCells: 6,
        awarenessState: "detected",
        disguiseAlias: null,
        disguiseSeenThrough: false,
        conditions: [],
      },
    },
    pings: [],
    annotations: [
      {
        annotationId: "ann_brazier",
        authorSeatId: "seat_1",
        kind: "sticky_pin",
        x: 1,
        y: 2,
        label: "Ward Brazier",
        gmOnly: false,
      },
      {
        annotationId: "ann_trap",
        authorSeatId: "gm",
        kind: "sticky_pin",
        x: 4,
        y: 4,
        label: "Hidden Pressure Plate DC 15",
        gmOnly: true,
      },
    ],
    exploredCells: ["0,0", "0,1", "0,2", "1,1", "1,2", "2,1", "2,2", "4,0"],
  };
}

export function createInitialInitiative(): TurnInitiativeEntry[] {
  return [
    {
      entityId: "pc_rowan",
      label: "Rowan",
      initiative: 18,
      factionDisposition: "ally",
      reactionAvailable: true,
      delayed: false,
      readying: false,
      hiddenFromPlayers: false,
      conditions: [{ name: "Warded", remainingRounds: 3 }],
    },
    {
      entityId: "npc_scout",
      label: "Vane",
      initiative: 14,
      factionDisposition: "ally",
      reactionAvailable: true,
      delayed: false,
      readying: false,
      hiddenFromPlayers: false,
      conditions: [],
    },
    {
      entityId: "foe_sentinel",
      label: "Bone Sentinel",
      initiative: 11,
      factionDisposition: "hostile",
      reactionAvailable: true,
      delayed: false,
      readying: false,
      hiddenFromPlayers: true,
      conditions: [{ name: "Guarded", remainingRounds: 2 }],
    },
    {
      entityId: "foe_marksman",
      label: "Vault Marksman",
      initiative: 9,
      factionDisposition: "hostile",
      reactionAvailable: true,
      delayed: false,
      readying: false,
      hiddenFromPlayers: false,
      conditions: [],
    },
  ];
}
