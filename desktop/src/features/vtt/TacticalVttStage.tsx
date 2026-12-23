import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import type { SeatRoleId, SessionSnapshot } from "../../services/types.ts";
import type { TimeOfDaySlot } from "../../themes/types.ts";
import { PixiCanvasOverlay, VTT_CELL_PX } from "./PixiCanvasOverlay.tsx";
import { TurnOrderStrip } from "./TurnOrderStrip.tsx";
import {
  calibrateScaleFromCaliper,
  compute3dDistance,
  computeFogStates,
  evaluateAoeCellsAndTargets,
  evaluateCover,
  filterAnnotationsForPerspective,
  formatScalePillLabel,
  resolveTokenPresentation,
} from "./vttGeometry.ts";
import {
  SCALE_PRESET_CONFIGS,
  createInitialInitiative,
  createInitialVttScene,
  type AoeShape,
  type AoeStencilSpec,
  type DiagonalMetric,
  type ExposureType,
  type FactionDisposition,
  type FlowMode,
  type FogCellState,
  type GridTopology,
  type ScalePreset,
  type TurnInitiativeEntry,
  type VttFreehandStroke,
  type VttPerspective,
  type VttSceneState,
  type VttToolMode,
} from "./vttTypes.ts";

const FACTION_GLYPH: Record<FactionDisposition, string> = {
  ally: "\u25CF",
  hostile: "\u25C6",
  neutral: "\u2B21",
};

const AWARENESS_LABEL: Record<string, string> = {
  unaware: "Unaware",
  suspecting: "Suspecting",
  detected: "Detected",
};

const FOW_LABEL: Record<FogCellState, string> = {
  unexplored: "Unexplored Shroud",
  explored_memory: "Explored Memory",
  visible: "Visible",
};

const TOOL_OPTIONS: readonly { id: VttToolMode; label: string }[] = [
  { id: "select", label: "Select" },
  { id: "caliper", label: "2-Point Caliper" },
  { id: "aoe", label: "AoE Stencil" },
  { id: "ruler", label: "Ruler" },
  { id: "ping", label: "Ping" },
  { id: "annotate", label: "Sticky Pin" },
  { id: "draw", label: "Draw" },
];

export function TacticalVttStage({
  timeOfDay,
  highContrast,
  dualEncoding,
  lutTintColor,
  liveVtt,
  pendingReaction,
  seatRole,
  worldNodes,
  dungeonFloors,
  activeRoomId,
  onNavigateRoom,
  onVttAction,
  onToggleReaction,
}: {
  timeOfDay: TimeOfDaySlot;
  highContrast: boolean;
  dualEncoding: boolean;
  lutTintColor: string;
  liveVtt?: SessionSnapshot["vtt"] | null;
  pendingReaction?: SessionSnapshot["mud"]["pending_reaction"] | null;
  seatRole?: SeatRoleId;
  worldNodes?: SessionSnapshot["studios"]["world_nodes"];
  dungeonFloors?: Array<{ floor_index: number; label: string; room_ids: string[] }>;
  activeRoomId?: string;
  onNavigateRoom?: (roomId: string) => void;
  onVttAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onToggleReaction?: (entityId: string, available: boolean) => void;
}) {
  const canUseGmPerspective =
    !seatRole || seatRole === "host" || seatRole === "gm" || seatRole === "co_gm";
  const isSpectator = seatRole === "spectator";

  const [scene, setScene] = useState<VttSceneState>(() => createInitialVttScene());
  const [viewMode, setViewMode] = useState<"tactical_grid" | "macro_graph">("tactical_grid");
  const [initiative, setInitiative] = useState<TurnInitiativeEntry[]>(() =>
    createInitialInitiative(),
  );
  const [activeTurnIdx, setActiveTurnIdx] = useState(0);
  const [roundNumber, setRoundNumber] = useState(1);
  const [flowMode, setFlowMode] = useState<FlowMode>("round_initiative");
  const [perspective, setPerspective] = useState<VttPerspective>("player");
  const [toolMode, setToolMode] = useState<VttToolMode>("select");
  const [cursor, setCursor] = useState<{ x: number; y: number }>({ x: 1, y: 2 });
  const [optOutCameraPull, setOptOutCameraPull] = useState(false);
  const [cameraFocusLabel, setCameraFocusLabel] = useState<string>("Rowan (1, 2)");
  const [statusMessage, setStatusMessage] = useState<string>("");

  // Caliper state
  const [caliperP1, setCaliperP1] = useState<[number, number] | null>([1, 2]);
  const [caliperP2, setCaliperP2] = useState<[number, number] | null>([3, 2]);
  const [caliperDistance, setCaliperDistance] = useState("10");
  const [caliperUnit, setCaliperUnit] = useState("ft");
  const [caliperError, setCaliperError] = useState<string | null>(null);

  // AoE stencil state
  const [aoeShape, setAoeShape] = useState<AoeShape>("circle");
  const [aoeRadius, setAoeRadius] = useState(2);
  const [aoeDirectionDeg, setAoeDirectionDeg] = useState(0);
  const [aoeWallClipped, setAoeWallClipped] = useState(true);
  const [aoeOrigin, setAoeOrigin] = useState<{ x: number; y: number }>({ x: 2, y: 2 });

  // Sticky pin creator state
  const [pinLabel, setPinLabel] = useState("Watch Choke");
  const [pinGmOnly, setPinGmOnly] = useState(false);

  // Camera zoom/pan, freehand draw & live tactical RPC badge states
  const [zoom, setZoom] = useState(1);
  const [panX, setPanX] = useState(0);
  const [panY, setPanY] = useState(0);
  const [drawKind, setDrawKind] = useState<"freehand" | "arrow">("freehand");
  const [strokes, setStrokes] = useState<VttFreehandStroke[]>([]);
  const [activeStrokePoints, setActiveStrokePoints] = useState<Array<{ x: number; y: number }>>([]);
  const [rulerStart, setRulerStart] = useState<{ x: number; y: number } | null>(null);
  const [pathCells, setPathCells] = useState<Array<{ x: number; y: number }>>([]);
  const [pathBadge, setPathBadge] = useState("");
  const [aoeServerBadge, setAoeServerBadge] = useState("");
  const [coverBadge, setCoverBadge] = useState("");
  const [exposureType, setExposureType] = useState<ExposureType>(
    timeOfDay === "deep_indoor" ? "deep_indoor" : "outdoor",
  );

  const { announce } = useAccessibility();
  const gridId = useId();
  const presetSelectId = useId();
  const topoSelectId = useId();
  const metricSelectId = useId();
  const exposureSelectId = useId();
  const drawKindSelectId = useId();
  const caliperDistId = useId();
  const caliperUnitId = useId();
  const aoeShapeId = useId();
  const aoeRadiusId = useId();
  const aoeDirId = useId();
  const aoeClipId = useId();
  const pinLabelId = useId();
  const pinGmOnlyId = useId();
  const awarenessSelectId = useId();

  const toolbarRef = useRef<HTMLDivElement | null>(null);
  const cellRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const lastRoomIdRef = useRef<string | null>(null);
  const reactionOverridesRef = useRef<Record<string, boolean>>({});

  useEffect(() => {
    if (!canUseGmPerspective && perspective !== "player") {
      setPerspective("player");
    }
  }, [canUseGmPerspective, perspective]);

  useEffect(() => {
    if (!liveVtt) return;
    const rawMap = liveVtt.scene_map as Record<string, unknown> | undefined;
    if (rawMap && (rawMap.tokens || rawMap.scale)) {
      const nextRoomId = rawMap.room_id ? String(rawMap.room_id) : null;
      const roomChanged =
        nextRoomId !== null && lastRoomIdRef.current !== null && nextRoomId !== lastRoomIdRef.current;
      if (nextRoomId !== null) {
        lastRoomIdRef.current = nextRoomId;
      }
      if (roomChanged) {
        setStrokes([]);
        setActiveStrokePoints([]);
        setPathCells([]);
        setRulerStart(null);
        setPathBadge("");
        setAoeServerBadge("");
        setCoverBadge("");
      }
      setScene((prev) => {
        const sRaw = (rawMap.scale ?? {}) as Record<string, unknown>;
        const nextScale: VttSceneState["scale"] = {
          topology: (sRaw.topology as GridTopology) || prev.scale.topology,
          diagonalMetric: (sRaw.diagonal_metric as DiagonalMetric) || prev.scale.diagonalMetric,
          cellDistance: Number(sRaw.cell_distance ?? prev.scale.cellDistance),
          distanceUnit: String(sRaw.distance_unit ?? prev.scale.distanceUnit),
          scalePreset: (sRaw.scale_preset as ScalePreset) || prev.scale.scalePreset,
          widthCells: Math.max(1, Number(sRaw.width_cells ?? prev.scale.widthCells)),
          heightCells: Math.max(1, Number(sRaw.height_cells ?? prev.scale.heightCells)),
        };

        const rawWalls = Array.isArray(rawMap.walls) ? (rawMap.walls as Record<string, unknown>[]) : [];
        const mappedWalls: VttSceneState["walls"] = rawWalls.map((w, idx) => ({
          wallId: String(w.wall_id ?? `wall_${idx}`),
          x1: Number(w.x1 ?? 0),
          y1: Number(w.y1 ?? 0),
          x2: Number(w.x2 ?? 0),
          y2: Number(w.y2 ?? 0),
          sightBlock: (w.sight_block as "none" | "normal") || "normal",
          lightBlock: Boolean(w.light_block ?? true),
          zBottom: Number(w.z_bottom ?? 0),
          zTop: Number(w.z_top ?? 10),
          doorState: (w.door_state as "none" | "open" | "closed" | "locked") || "none",
          coverGrade: (w.cover_grade as VttSceneState["walls"][number]["coverGrade"]) || "none",
        }));

        const rawLights = Array.isArray(rawMap.lights)
          ? (rawMap.lights as Record<string, unknown>[])
          : [];
        const mappedLights: VttSceneState["lights"] = rawLights.map((lt, idx) => ({
          lightId: String(lt.light_id ?? `light_${idx}`),
          x: Number(lt.x ?? 1),
          y: Number(lt.y ?? 2),
          z: Number(lt.z ?? 3),
          brightRadiusCells: Number(lt.bright_radius_cells ?? 4),
          dimRadiusCells: Number(lt.dim_radius_cells ?? 7),
          colorTint: String(lt.color_tint ?? "#fbbf24"),
          enabled: Boolean(lt.enabled ?? true),
        }));

        const rawTokens = (rawMap.tokens ?? {}) as Record<string, Record<string, unknown>>;
        const mappedTokens: Record<string, VttSceneState["tokens"][string]> = {};
        for (const [eid, tk] of Object.entries(rawTokens)) {
          const id = String(tk.entity_id ?? eid);
          const dispRaw = String(tk.faction_disposition ?? "neutral");
          const disp: FactionDisposition =
            dispRaw === "ally" || dispRaw === "hostile" ? dispRaw : "neutral";
          const awRaw = tk.awareness_badge ? String(tk.awareness_badge) : null;
          const awState =
            awRaw === "unaware" || awRaw === "suspecting" || awRaw === "detected" ? awRaw : null;
          const pName = String(tk.perceived_name ?? id);
          mappedTokens[id] = {
            entityId: id,
            trueName: pName,
            perceivedName: pName,
            x: Number(tk.x ?? 1),
            y: Number(tk.y ?? 2),
            zElevation: Number(tk.z_elevation ?? 0),
            height: 6,
            floorId: String(rawMap.floor_id ?? "floor_0"),
            factionDisposition: disp,
            visionRangeCells: 12,
            darkvisionRangeCells: 6,
            reachCells: 1,
            moveSpeedCells: 6,
            awarenessState: awState,
            disguiseAlias: tk.disguise_badge ? pName : null,
            disguiseSeenThrough: false,
            conditions: [],
          };
        }

        const liveAnns = (liveVtt.annotations ?? []).map((ann, idx) => ({
          annotationId: ann.annotation_id || `live_ann_${idx}`,
          authorSeatId: ann.gm_only ? "gm" : "seat_1",
          kind: "sticky_pin" as const,
          x: ann.x,
          y: ann.y,
          label: ann.label,
          gmOnly: Boolean(ann.gm_only),
        }));

        const mappedFloors: VttSceneState["floors"] =
          dungeonFloors && dungeonFloors.length > 0
            ? dungeonFloors.map((fl) => ({
                floorId: `floor_${fl.floor_index}`,
                label: fl.label,
                baseElevation: fl.floor_index * 10,
              }))
            : prev.floors;

        const rawExp =
          rawMap.exposure_type === "windowed_indoor" ? "indoor_windowed" : rawMap.exposure_type;
        const nextExposure: ExposureType =
          rawExp === "deep_indoor" || rawExp === "indoor_windowed" || rawExp === "outdoor"
            ? rawExp
            : prev.exposureType ?? "outdoor";
        if (rawExp === "deep_indoor" || rawExp === "indoor_windowed" || rawExp === "outdoor") {
          setExposureType(rawExp);
        }

        const rawPings = Array.isArray(rawMap.pings)
          ? (rawMap.pings as Record<string, unknown>[])
          : [];
        const mappedPings: VttSceneState["pings"] = rawPings.map((p, idx) => ({
          pingId: String(p.ping_id ?? `live_ping_${idx}`),
          seatId: String(p.author_seat_id ?? p.seat_id ?? "seat_1"),
          displayName: String(p.display_name ?? p.author_seat_id ?? "Player"),
          x: Number(p.x ?? 0),
          y: Number(p.y ?? 0),
          floorId: String(p.floor_id ?? rawMap.floor_id ?? "floor_0"),
          color: Boolean(p.camera_pull) ? "#f43f5e" : "#38bdf8",
          cameraPull: Boolean(p.camera_pull),
        }));

        return {
          ...prev,
          sceneId: String(rawMap.scene_id ?? prev.sceneId),
          roomId: String(rawMap.room_id ?? prev.roomId),
          activeFloorId: String(rawMap.floor_id ?? prev.activeFloorId),
          floors: mappedFloors,
          scale: nextScale,
          walls: mappedWalls,
          lights: mappedLights,
          tokens: mappedTokens,
          annotations: liveAnns,
          pings: mappedPings.length > 0 ? mappedPings : roomChanged ? [] : prev.pings,
          exploredCells: roomChanged ? [] : prev.exploredCells,
          exposureType: nextExposure,
          cellElevations: (rawMap.cell_elevations as Record<string, number>) ?? {},
          difficultCells: Array.isArray(rawMap.difficult_cells)
            ? (rawMap.difficult_cells as string[])
            : [],
        };
      });
      const rawTkDict = (rawMap.tokens ?? {}) as Record<string, Record<string, unknown>>;
      const tokenSummaries = Object.entries(rawTkDict).map(([eid, tk]) => ({
        entityId: String(tk.entity_id ?? eid),
        perceivedName: String(tk.perceived_name ?? tk.entity_id ?? eid),
        factionDisposition: (
          tk.faction_disposition === "ally" || tk.faction_disposition === "hostile"
            ? tk.faction_disposition
            : "neutral"
        ) as FactionDisposition,
        x: Number(tk.x ?? 1),
        y: Number(tk.y ?? 2),
      }));
      const leadToken =
        tokenSummaries.find((t) => t.factionDisposition === "ally") ?? tokenSummaries[0];
      if (leadToken) {
        setCursor({ x: leadToken.x, y: leadToken.y });
        setCameraFocusLabel(`${leadToken.perceivedName} (${leadToken.x}, ${leadToken.y})`);
      }
      const flowObj = liveVtt.flow_state as
        | {
            turn_order?: string[];
          }
        | undefined;
      if ((!flowObj?.turn_order || flowObj.turn_order.length === 0) && tokenSummaries.length > 0) {
        setInitiative(
          tokenSummaries.map((tok, idx) => {
            const rawTk = rawTkDict[tok.entityId];
            const serverRx =
              typeof rawTk?.reaction_available === "boolean"
                ? rawTk.reaction_available
                : undefined;
            const rx =
              serverRx !== undefined
                ? serverRx
                : (reactionOverridesRef.current[tok.entityId] ?? true);
            return {
              entityId: tok.entityId,
              label: tok.perceivedName,
              factionDisposition: tok.factionDisposition,
              initiative: Math.max(1, 20 - idx * 2),
              reactionAvailable: rx,
              delayed: false,
              readying: false,
              conditions: [],
              hiddenFromPlayers: false,
            };
          }),
        );
        setActiveTurnIdx(0);
      }
    } else if (liveVtt.annotations && liveVtt.annotations.length > 0) {
      setScene((prev) => ({
        ...prev,
        annotations: liveVtt.annotations.map((ann, idx) => ({
          annotationId: ann.annotation_id || `live_ann_${idx}`,
          authorSeatId: ann.gm_only ? "gm" : "seat_1",
          kind: "sticky_pin",
          x: ann.x,
          y: ann.y,
          label: ann.label,
          gmOnly: Boolean(ann.gm_only),
        })),
      }));
    }
    const flow = liveVtt.flow_state as
      | {
          mode?: FlowMode;
          round_number?: number;
          turn_order?: string[];
          initiative_scores?: Record<string, number>;
          active_entity_id?: string | null;
          delayed_entities?: string[];
        }
      | undefined;
    if (flow && Array.isArray(flow.turn_order) && flow.turn_order.length > 0) {
      if (flow.mode) {
        setFlowMode(flow.mode);
      }
      if (typeof flow.round_number === "number" && flow.round_number > 0) {
        setRoundNumber(flow.round_number);
      }
      const rawMapObj = (liveVtt.scene_map ?? {}) as Record<string, unknown>;
      const rawTkObj = (rawMapObj.tokens ?? {}) as Record<string, Record<string, unknown>>;
      const delayedSet = new Set(flow.delayed_entities ?? []);
      const mapped: TurnInitiativeEntry[] = flow.turn_order.map((eid) => {
        const tkInfo = rawTkObj[eid];
        const dispLabel = String(tkInfo?.perceived_name ?? eid);
        const disp =
          tkInfo?.faction_disposition === "ally" || tkInfo?.faction_disposition === "hostile"
            ? tkInfo.faction_disposition
            : eid.startsWith("pc")
              ? "ally"
              : "hostile";
        const serverRx =
          typeof tkInfo?.reaction_available === "boolean" ? tkInfo.reaction_available : undefined;
        const rx =
          serverRx !== undefined ? serverRx : (reactionOverridesRef.current[eid] ?? true);
        return {
          entityId: eid,
          label: dispLabel,
          factionDisposition: disp,
          initiative: Number(flow.initiative_scores?.[eid] ?? 10),
          reactionAvailable: rx,
          delayed: delayedSet.has(eid),
          readying: false,
          conditions: [],
          hiddenFromPlayers: false,
        };
      });
      setInitiative(mapped);
      if (flow.active_entity_id) {
        const idx = mapped.findIndex((m) => m.entityId === flow.active_entity_id);
        if (idx >= 0) setActiveTurnIdx(idx);
      }
    } else if (flow && flow.mode) {
      setFlowMode(flow.mode);
      if (typeof flow.round_number === "number" && flow.round_number > 0) {
        setRoundNumber(flow.round_number);
      }
    }
  }, [liveVtt, dungeonFloors]);

  // Modern Web Guidance toolbar roving-tabindex fallback when native focusgroup is unavailable
  useEffect(() => {
    const bar = toolbarRef.current;
    if (!bar) return;
    if ("focusGroup" in HTMLElement.prototype) return;

    const getItems = () => Array.from(bar.querySelectorAll<HTMLButtonElement>("button"));
    const items = getItems();
    items.forEach((btn, idx) => {
      btn.tabIndex = idx === 0 ? 0 : -1;
    });

    const onFocusIn = (e: FocusEvent) => {
      const currentItems = getItems();
      const target = e.target as HTMLButtonElement | null;
      if (!target || !currentItems.includes(target)) return;
      currentItems.forEach((btn) => {
        btn.tabIndex = btn === target ? 0 : -1;
      });
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const currentItems = getItems();
      const idx = currentItems.indexOf(document.activeElement as HTMLButtonElement);
      if (idx === -1) return;

      const isRtl =
        typeof getComputedStyle === "function" && getComputedStyle(bar).direction === "rtl";
      let nextIdx: number | null = null;
      if (e.key === "ArrowRight") {
        nextIdx = (idx + (isRtl ? -1 : 1) + currentItems.length) % currentItems.length;
      } else if (e.key === "ArrowLeft") {
        nextIdx = (idx + (isRtl ? 1 : -1) + currentItems.length) % currentItems.length;
      } else if (e.key === "Home") {
        nextIdx = 0;
      } else if (e.key === "End") {
        nextIdx = currentItems.length - 1;
      }
      if (nextIdx === null) return;
      e.preventDefault();
      currentItems.forEach((btn, i) => {
        btn.tabIndex = i === nextIdx ? 0 : -1;
      });
      currentItems[nextIdx]?.focus();
    };

    bar.addEventListener("focusin", onFocusIn);
    bar.addEventListener("keydown", onKeyDown);
    return () => {
      bar.removeEventListener("focusin", onFocusIn);
      bar.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const cryptDoorWall =
    scene.walls.find((w) => w.wallId === "wall_crypt_door") ??
    scene.walls.find((w) => w.doorState !== "none");
  const cryptDoorOpen = cryptDoorWall?.doorState === "open";
  const lutClamped = highContrast || timeOfDay === "deep_indoor" || exposureType === "deep_indoor";
  const effectiveLutLabel = highContrast
    ? "Neutral Clamped (High Contrast)"
    : exposureType === "deep_indoor" || timeOfDay === "deep_indoor"
      ? "Neutral Masked (Deep Indoor)"
      : `Active (${exposureType})`;

  const tokensList = useMemo(
    () =>
      Object.values(scene.tokens).filter(
        (t) =>
          scene.activeFloorId === "floor_0" ||
          !t.floorId ||
          t.floorId === scene.activeFloorId ||
          scene.floors.length <= 1,
      ),
    [scene.tokens, scene.activeFloorId, scene.floors.length],
  );
  const observerTokenIds = useMemo(() => {
    const allies = tokensList.filter((t) => t.factionDisposition === "ally").map((t) => t.entityId);
    if (scene.tokens.npc_scout && !allies.includes("npc_scout")) {
      allies.push("npc_scout");
    }
    if (allies.length > 0) return allies;
    return tokensList.length > 0 ? [tokensList[0].entityId] : [];
  }, [tokensList, scene.tokens]);

  const fogInfo = useMemo(
    () => computeFogStates(scene, observerTokenIds),
    [scene, observerTokenIds],
  );

  const activeStencil: AoeStencilSpec | null = useMemo(() => {
    if (toolMode !== "aoe") return null;
    return {
      stencilId: "live_stencil",
      shape: aoeShape,
      originX: aoeOrigin.x,
      originY: aoeOrigin.y,
      originZ: scene.cellElevations[`${aoeOrigin.x},${aoeOrigin.y}`] ?? 0,
      radiusOrLengthCells: Math.max(1, aoeRadius),
      innerRadiusCells: aoeShape === "ring" ? 1 : 0,
      widthCells: 1,
      directionDeg: aoeDirectionDeg,
      apertureDeg: 60,
      heightCells: 12,
      wallClipped: aoeWallClipped,
    };
  }, [toolMode, aoeShape, aoeOrigin, aoeRadius, aoeDirectionDeg, aoeWallClipped, scene.cellElevations]);

  const aoeEval = useMemo(() => {
    if (!activeStencil) {
      return { affectedCells: new Set<string>(), hitTokenIds: [] as string[] };
    }
    return evaluateAoeCellsAndTargets(scene, activeStencil);
  }, [scene, activeStencil]);

  const visibleAnnotations = useMemo(
    () => filterAnnotationsForPerspective(scene.annotations, perspective),
    [scene.annotations, perspective],
  );

  function getCellVisibility(cx: number, cy: number): FogCellState {
    const key = `${cx},${cy}`;
    if (perspective === "gm") return "visible";
    const liveFow = (liveVtt?.fow_states as Record<string, string> | undefined)?.[key];
    if (liveFow === "visible" || liveFow === "explored_memory" || liveFow === "unexplored") {
      return liveFow;
    }
    return fogInfo.gridStates[key] ?? "unexplored";
  }

  const effectiveFogStates = useMemo<Record<string, FogCellState>>(() => {
    const rawFow = liveVtt?.fow_states as Record<string, string> | undefined;
    if (!rawFow || Object.keys(rawFow).length === 0) {
      return fogInfo.gridStates;
    }
    const merged: Record<string, FogCellState> = { ...fogInfo.gridStates };
    for (const [k, v] of Object.entries(rawFow)) {
      if (v === "visible" || v === "explored_memory" || v === "unexplored") {
        merged[k] = v;
      }
    }
    return merged;
  }, [fogInfo.gridStates, liveVtt?.fow_states]);

  function emitPing(cx: number, cy: number, cameraPull: boolean) {
    const seatDisplay = perspective === "gm" ? "GM" : (primaryToken?.perceivedName ?? "Player");
    const newPing = {
      pingId: `ping_${scene.pings.length + 1}`,
      seatId: perspective === "gm" ? "gm" : "seat_1",
      displayName: seatDisplay,
      x: cx,
      y: cy,
      floorId: scene.activeFloorId,
      color: cameraPull ? "#f43f5e" : "#38bdf8",
      cameraPull,
    };
    setScene((prev) => ({ ...prev, pings: [...prev.pings, newPing] }));
    if (cameraPull) {
      if (optOutCameraPull) {
        const msg = `GM Camera Pull at (${cx}, ${cy}) ignored locally (opt-out active).`;
        setStatusMessage(msg);
        announce(msg);
      } else {
        setCursor({ x: cx, y: cy });
        const msg = `GM Camera Pull snapped focus to (${cx}, ${cy}).`;
        setCameraFocusLabel(`GM Pull (${cx}, ${cy})`);
        setStatusMessage(msg);
        announce(msg);
      }
      if (onVttAction) {
        void onVttAction("ping", { x: cx, y: cy, camera_pull: cameraPull });
      }
      return;
    }
    const msg = `${seatDisplay} pinged cell (${cx}, ${cy}).`;
    setStatusMessage(msg);
    announce(msg);
    if (onVttAction) {
      void onVttAction("ping", { x: cx, y: cy, camera_pull: cameraPull });
    }
  }

  function placeStickyPin(cx: number, cy: number) {
    const label = pinLabel.trim() || `Note (${cx}, ${cy})`;
    const gmOnly = perspective === "gm" ? pinGmOnly : false;
    setScene((prev) => ({
      ...prev,
      annotations: [
        ...prev.annotations,
        {
          annotationId: `ann_${prev.annotations.length + 1}`,
          authorSeatId: perspective === "gm" ? "gm" : "seat_1",
          kind: "sticky_pin",
          x: cx,
          y: cy,
          label,
          gmOnly,
        },
      ],
    }));
    const msg = `Placed ${gmOnly ? "GM-only " : ""}pin "${label}" at (${cx}, ${cy}).`;
    setStatusMessage(msg);
    announce(msg);
    if (onVttAction) {
      void onVttAction("add_annotation", { x: cx, y: cy, label, gm_only: gmOnly });
    }
  }

  function handleActivateCell(cx: number, cy: number) {
    setCursor({ x: cx, y: cy });
    if (toolMode === "caliper") {
      setCaliperError(null);
      if (!caliperP1 || (caliperP1 && caliperP2)) {
        setCaliperP1([cx, cy]);
        setCaliperP2(null);
        setStatusMessage(`Caliper anchor A set to (${cx}, ${cy}). Select second point.`);
      } else {
        setCaliperP2([cx, cy]);
        setStatusMessage(`Caliper anchor B set to (${cx}, ${cy}). Apply scale when ready.`);
      }
      return;
    }
    if (toolMode === "aoe") {
      setAoeOrigin({ x: cx, y: cy });
      setStatusMessage(`Moved ${aoeShape} AoE origin to (${cx}, ${cy}).`);
      if (onVttAction && !isSpectator) {
        void onVttAction("evaluate_aoe", {
          shape: aoeShape,
          origin_x: cx,
          origin_y: cy,
          origin_z: scene.cellElevations[`${cx},${cy}`] ?? 0,
          radius: aoeRadius,
          direction_deg: aoeDirectionDeg,
          wall_clipped: aoeWallClipped,
        }).then((res) => {
          const hits = (res as { hit_token_ids?: string[] } | null)?.hit_token_ids;
          if (Array.isArray(hits)) {
            setAoeServerBadge(`Server AoE: ${hits.length} hit (${hits.join(", ") || "none"})`);
          }
        });
      }
      return;
    }
    if (toolMode === "ruler") {
      if (!rulerStart) {
        setRulerStart({ x: cx, y: cy });
        setPathCells([{ x: cx, y: cy }]);
        setStatusMessage(`Ruler start set at (${cx}, ${cy}). Select destination cell.`);
      } else {
        const start = rulerStart;
        setPathCells([start, { x: cx, y: cy }]);
        setRulerStart(null);
        const actor = primaryToken;
        if (actor && onVttAction && !isSpectator) {
          void onVttAction("trace_path", {
            token_id: actor.entityId,
            waypoints: [
              [start.x, start.y],
              [cx, cy],
            ],
          }).then((res) => {
            const r = res as {
              total_world_distance?: number;
              total_distance?: number;
              blocked?: boolean;
              distance_unit?: string;
              final_band?: string;
              threatened_by?: string[];
              segments?: Array<{ blocked?: boolean }>;
            } | null;
            if (r) {
              const dist = r.total_world_distance ?? r.total_distance ?? 0;
              const isBlocked =
                r.blocked ??
                (Array.isArray(r.segments) && r.segments.some((seg) => Boolean(seg?.blocked)));
              const bandTag = r.final_band ? ` · Band: ${r.final_band}` : "";
              const threats =
                Array.isArray(r.threatened_by) && r.threatened_by.length > 0
                  ? ` · OA: ${r.threatened_by.join(", ")}`
                  : "";
              setPathBadge(
                `Path: ${dist} ${r.distance_unit ?? scene.scale.distanceUnit}${
                  isBlocked ? " (Blocked)" : " (Clear)"
                }${bandTag}${threats}`,
              );
            }
          });
        } else {
          const d = compute3dDistance(scene.scale, start.x, start.y, 0, cx, cy, 0);
          setPathBadge(`Path: ${d.distance3dWorld} ${d.distanceUnit}`);
        }
      }
      return;
    }
    if (toolMode === "draw") {
      if (drawKind === "arrow") {
        if (activeStrokePoints.length === 0) {
          setActiveStrokePoints([{ x: cx, y: cy }]);
          setStatusMessage(`Arrow start set at (${cx}, ${cy}). Click destination cell.`);
        } else {
          const stroke: VttFreehandStroke = {
            strokeId: `stk_${strokes.length + 1}`,
            kind: "arrow",
            color: "#38bdf8",
            points: [activeStrokePoints[0], { x: cx, y: cy }],
            floorId: scene.activeFloorId,
          };
          setStrokes((prev) => [...prev, stroke]);
          setActiveStrokePoints([]);
          setStatusMessage(`Added arrow from (${stroke.points[0].x},${stroke.points[0].y}) to (${cx},${cy}).`);
        }
      } else {
        setActiveStrokePoints((prev) => [...prev, { x: cx, y: cy }]);
        setStatusMessage(`Added freehand point (${cx}, ${cy}). Click Finish Stroke to save.`);
      }
      return;
    }
    if (toolMode === "ping") {
      emitPing(cx, cy, false);
      return;
    }
    if (toolMode === "annotate") {
      placeStickyPin(cx, cy);
      return;
    }
    announceCellSummary(cx, cy);
  }

  const primaryToken =
    scene.tokens.pc_rowan ??
    tokensList.find((t) => t.factionDisposition === "ally") ??
    tokensList[0] ??
    null;

  function announceCellSummary(cx: number, cy: number) {
    const key = `${cx},${cy}`;
    const cellElev = scene.cellElevations[key] ?? 0;
    const fow = getCellVisibility(cx, cy);
    const cellTokens =
      fow === "visible" ? tokensList.filter((t) => Math.round(t.x) === cx && Math.round(t.y) === cy) : [];
    const tokenNames = cellTokens.map((t) => resolveTokenPresentation(t, perspective).displayName);
    const dist = primaryToken
      ? compute3dDistance(
          scene.scale,
          primaryToken.x,
          primaryToken.y,
          primaryToken.zElevation,
          cx,
          cy,
          cellElev,
        )
      : { distance3dWorld: 0, distanceUnit: scene.scale.distanceUnit, horizontalCells: 0 };
    const summary = `Cell (${cx}, ${cy}), elevation ${cellElev} ${scene.scale.distanceUnit}, ${FOW_LABEL[fow]}, distance ${dist.distance3dWorld} ${dist.distanceUnit}${
      tokenNames.length > 0 ? `, occupied by ${tokenNames.join(", ")}` : ""
    }`;
    announce(summary);
  }

  function handleGridKeyDown(e: React.KeyboardEvent<HTMLDivElement>) {
    if (e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) {
      return;
    }

    let nextX = cursor.x;
    let nextY = cursor.y;
    if (e.key === "ArrowRight") nextX += 1;
    else if (e.key === "ArrowLeft") nextX -= 1;
    else if (e.key === "ArrowDown") nextY += 1;
    else if (e.key === "ArrowUp") nextY -= 1;
    else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      handleActivateCell(cursor.x, cursor.y);
      return;
    } else {
      return;
    }

    // Modern Web Guidance spatial-navigation rule: if no candidate exists at boundary,
    // do not call preventDefault() so native scrolling still works cleanly.
    if (
      nextX < 0 ||
      nextX >= scene.scale.widthCells ||
      nextY < 0 ||
      nextY >= scene.scale.heightCells
    ) {
      return;
    }

    e.preventDefault();
    setCursor({ x: nextX, y: nextY });
    const nextEl = cellRefs.current[`${nextX},${nextY}`];
    if (nextEl) {
      nextEl.focus();
      if (typeof nextEl.scrollIntoView === "function") {
        nextEl.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
    announceCellSummary(nextX, nextY);
  }

  function handleApplyCaliper() {
    if (!caliperP1 || !caliperP2) {
      setCaliperError("Pick two points on the map before applying caliper calibration.");
      return;
    }
    try {
      const known = Number(caliperDistance);
      const nextScale = calibrateScaleFromCaliper(
        scene.scale,
        caliperP1,
        caliperP2,
        known,
        caliperUnit,
      );
      setScene((prev) => ({ ...prev, scale: nextScale }));
      setCaliperError(null);
      const msg = `Rescaled map via 2-point caliper to ${formatScalePillLabel(nextScale)}.`;
      setStatusMessage(msg);
      announce(msg);
      if (onVttAction) {
        void onVttAction("caliper_rescale", {
          x1: caliperP1[0],
          y1: caliperP1[1],
          x2: caliperP2[0],
          y2: caliperP2[1],
          known_distance: known,
          distance_unit: caliperUnit,
        });
      }
    } catch (err) {
      setCaliperError(err instanceof Error ? err.message : "Invalid caliper calibration.");
    }
  }

  function handleToggleDoor() {
    const doorWallId = cryptDoorWall?.wallId ?? "wall_crypt_door";
    setScene((prev) => ({
      ...prev,
      walls: prev.walls.map((w) =>
        w.wallId === doorWallId
          ? { ...w, doorState: w.doorState === "open" ? "closed" : "open" }
          : w,
      ),
    }));
    const doorLabel = cryptDoorWall?.wallId === "wall_crypt_door" || !liveVtt ? "crypt door" : "door";
    const msg = cryptDoorOpen ? `Closed ${doorLabel} (LoS sealed).` : `Opened ${doorLabel} (LoS clear).`;
    setStatusMessage(msg);
    announce(msg);
    if (onVttAction && !isSpectator) {
      void onVttAction("toggle_door", { wall_id: doorWallId });
    }
  }

  const visibleInitiativeOrder = useMemo(
    () => initiative.filter((entry) => perspective === "gm" || !entry.hiddenFromPlayers),
    [initiative, perspective],
  );
  const clampedTurnIdx =
    visibleInitiativeOrder.length === 0 ? 0 : activeTurnIdx % visibleInitiativeOrder.length;
  const activeTurnEntry = visibleInitiativeOrder[clampedTurnIdx];

  function stepTurn(delta: 1 | -1) {
    if (visibleInitiativeOrder.length === 0) return;
    const raw = clampedTurnIdx + delta;
    if (raw >= visibleInitiativeOrder.length) {
      setRoundNumber((r) => r + 1);
      setActiveTurnIdx(0);
    } else if (raw < 0) {
      setRoundNumber((r) => Math.max(1, r - 1));
      setActiveTurnIdx(visibleInitiativeOrder.length - 1);
    } else {
      setActiveTurnIdx(raw);
    }
  }

  const cursorKey = `${cursor.x},${cursor.y}`;
  const cursorElevation = scene.cellElevations[cursorKey] ?? 0;
  const cursorFow = getCellVisibility(cursor.x, cursor.y);
  const cursorTokens =
    cursorFow === "visible"
      ? tokensList.filter((t) => Math.round(t.x) === cursor.x && Math.round(t.y) === cursor.y)
      : [];
  const cursorDist = primaryToken
    ? compute3dDistance(
        scene.scale,
        primaryToken.x,
        primaryToken.y,
        primaryToken.zElevation,
        cursor.x,
        cursor.y,
        cursorElevation,
      )
    : { distance3dWorld: 0, distanceUnit: scene.scale.distanceUnit, horizontalCells: 0 };
  const inspectedHostile = cursorTokens.find((t) => t.factionDisposition === "hostile") ?? null;
  const inspectedCover =
    inspectedHostile && primaryToken
      ? evaluateCover(scene, primaryToken.entityId, inspectedHostile.entityId)
      : null;

  return (
    <section className="vtt-stage" aria-label="2.5D Multi-Scale Tactical VTT">
      {/* Toolbar following Modern Web Guidance toolbar pattern */}
      <div
        ref={toolbarRef}
        role="toolbar"
        aria-label="Tactical VTT Tools"
        aria-controls={gridId}
        className="vtt-toolbar"
        {...({ focusgroup: "toolbar wrap" } as Record<string, string>)}
      >
        <div role="group" aria-label="Canvas Tool" className="vtt-toolbar-group">
          {TOOL_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              className="btn btn-secondary"
              aria-pressed={toolMode === opt.id}
              onClick={() => {
                setToolMode(opt.id);
                setStatusMessage(`Selected ${opt.label} tool.`);
              }}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <span role="separator" aria-orientation="vertical" className="vtt-toolbar-sep" />

        <div role="group" aria-label="Perspective and Line of Sight" className="vtt-toolbar-group">
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={viewMode === "tactical_grid"}
            onClick={() => setViewMode("tactical_grid")}
          >
            Tactical Grid
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={viewMode === "macro_graph"}
            onClick={() => setViewMode("macro_graph")}
          >
            Macro Room Graph
          </button>
          {canUseGmPerspective && (
            <button
              type="button"
              className="btn btn-secondary"
              aria-pressed={perspective === "gm"}
              onClick={() => {
                const next: VttPerspective = perspective === "player" ? "gm" : "player";
                setPerspective(next);
                const msg = `Switched VTT view to ${next === "gm" ? "GM Omniscient" : "Player FoW"}.`;
                setStatusMessage(msg);
                announce(msg);
              }}
            >
              GM Omniscient
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isSpectator}
            aria-pressed={cryptDoorOpen}
            onClick={handleToggleDoor}
          >
            Crypt Door Open
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={optOutCameraPull}
            onClick={() => setOptOutCameraPull((v) => !v)}
          >
            Block GM Camera Pull
          </button>
        </div>

        <span role="separator" aria-orientation="vertical" className="vtt-toolbar-sep" />

        <div role="group" aria-label="Map Coordination Actions" className="vtt-toolbar-group">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isSpectator}
            onClick={() => emitPing(cursor.x, cursor.y, false)}
          >
            Ping Cursor
          </button>
          <span className="status-pill" data-testid="vtt-camera-readout">
            Zoom: {Math.round(zoom * 100)}% ({panX},{panY})
          </span>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setZoom((z) => Math.min(2.5, Number((z + 0.25).toFixed(2))))}
          >
            Zoom +
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.25).toFixed(2))))}
          >
            Zoom -
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setPanX((p) => p + VTT_CELL_PX)}
          >
            Pan Left
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setPanX((p) => p - VTT_CELL_PX)}
          >
            Pan Right
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setPanY((p) => p + VTT_CELL_PX)}
          >
            Pan Up
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setPanY((p) => p - VTT_CELL_PX)}
          >
            Pan Down
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              setZoom(1);
              setPanX(0);
              setPanY(0);
            }}
          >
            Reset Camera
          </button>
          <div className="control-inline">
            <label htmlFor={exposureSelectId}>Exposure LUT</label>
            <select
              id={exposureSelectId}
              value={exposureType}
              onChange={(e) => {
                const next = e.target.value as ExposureType;
                setExposureType(next);
                setScene((prev) => ({ ...prev, exposureType: next }));
              }}
            >
              <option value="outdoor">Outdoor</option>
              <option value="indoor_windowed">Indoor Windowed</option>
              <option value="deep_indoor">Deep Indoor (Masked)</option>
            </select>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isSpectator || !primaryToken}
            onClick={() => {
              if (!primaryToken) return;
              const nextElev = scene.cellElevations[`${cursor.x},${cursor.y}`] ?? primaryToken.zElevation;
              setScene((prev) => ({
                ...prev,
                tokens: {
                  ...prev.tokens,
                  [primaryToken.entityId]: {
                    ...primaryToken,
                    x: cursor.x,
                    y: cursor.y,
                    zElevation: nextElev,
                  },
                },
              }));
              setStatusMessage(`Moved ${primaryToken.perceivedName} to (${cursor.x}, ${cursor.y}).`);
              if (onVttAction) {
                void onVttAction("move_token", {
                  token_id: primaryToken.entityId,
                  x: cursor.x,
                  y: cursor.y,
                  z_elevation: nextElev,
                });
              }
            }}
          >
            Move Token Here
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={isSpectator || !primaryToken}
            onClick={() => {
              if (!primaryToken) return;
              const target =
                tokensList.find((t) => t.factionDisposition === "hostile") ??
                tokensList.find((t) => t.entityId !== primaryToken.entityId);
              if (!target) {
                setCoverBadge("Cover: no target");
                return;
              }
              if (onVttAction) {
                void onVttAction("evaluate_cover", {
                  attacker_id: primaryToken.entityId,
                  target_id: target.entityId,
                }).then((res) => {
                  const grade = String((res as { cover_grade?: string } | null)?.cover_grade ?? "none");
                  setCoverBadge(`Cover (${target.perceivedName}): ${grade}`);
                });
              } else {
                const localCov = evaluateCover(scene, primaryToken.entityId, target.entityId);
                setCoverBadge(`Cover (${target.perceivedName}): ${localCov.coverGrade}`);
              }
            }}
          >
            Evaluate Cover
          </button>
          {pathBadge && (
            <span className="status-pill" data-testid="vtt-path-badge">
              {pathBadge}
            </span>
          )}
          {aoeServerBadge && (
            <span className="status-pill" data-testid="vtt-aoe-badge">
              {aoeServerBadge}
            </span>
          )}
          {coverBadge && (
            <span className="status-pill" data-testid="vtt-cover-badge">
              {coverBadge}
            </span>
          )}
          {canUseGmPerspective && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => emitPing(cursor.x, cursor.y, true)}
            >
              GM Camera Pull
            </button>
          )}
        </div>
      </div>

      {/* Scale Pill, Topology & Elevation Slice Row */}
      <div className="vtt-controls-row">
        <span className="status-pill" data-testid="vtt-scale-pill">
          Scale: {formatScalePillLabel(scene.scale)}
        </span>
        <span className="status-pill">
          Perspective: {perspective === "gm" ? "GM Omniscient" : "Player FoW"}
        </span>
        <span className="status-pill">LUT: {effectiveLutLabel}</span>

        <div className="control-inline">
          <label htmlFor={presetSelectId}>Scale Preset</label>
          <select
            id={presetSelectId}
            value={scene.scale.scalePreset}
            onChange={(e) => {
              const preset = e.target.value as ScalePreset;
              setScene((prev) => ({
                ...prev,
                scale: { ...prev.scale, ...SCALE_PRESET_CONFIGS[preset] },
              }));
              if (onVttAction && !isSpectator) {
                void onVttAction("set_scale_preset", { preset });
              }
            }}
          >
            <option value="skirmish">Skirmish (5 ft)</option>
            <option value="battlefield">Battlefield (50 yd Hex)</option>
            <option value="fleet">Fleet (1000 km Hex)</option>
            <option value="abstract_zones">Abstract Zones</option>
          </select>
        </div>

        <div className="control-inline">
          <label htmlFor={topoSelectId}>Topology</label>
          <select
            id={topoSelectId}
            value={scene.scale.topology}
            onChange={(e) =>
              setScene((prev) => ({
                ...prev,
                scale: { ...prev.scale, topology: e.target.value as GridTopology },
              }))
            }
          >
            <option value="square">Square Grid</option>
            <option value="hex_pointy">Hex Pointy</option>
            <option value="hex_flat">Hex Flat</option>
            <option value="gridless_euclidean">Gridless</option>
          </select>
        </div>

        <div className="control-inline">
          <label htmlFor={metricSelectId}>Diagonal Metric</label>
          <select
            id={metricSelectId}
            value={scene.scale.diagonalMetric}
            onChange={(e) =>
              setScene((prev) => ({
                ...prev,
                scale: { ...prev.scale, diagonalMetric: e.target.value as DiagonalMetric },
              }))
            }
          >
            <option value="chebyshev">Chebyshev (1-1-1)</option>
            <option value="alternating_diagonal">Alternating (1-2-1-2)</option>
            <option value="manhattan">Manhattan</option>
            <option value="euclidean">Euclidean</option>
          </select>
        </div>
      </div>

      {/* Elevation Layer Switcher */}
      <div className="vtt-controls-row" role="group" aria-label="Elevation Layers">
        {scene.floors.map((floor) => (
          <button
            key={floor.floorId}
            type="button"
            className="btn btn-secondary"
            aria-pressed={scene.activeFloorId === floor.floorId}
            onClick={() =>
              setScene((prev) => ({ ...prev, activeFloorId: floor.floorId }))
            }
          >
            {floor.label}
          </button>
        ))}
      </div>

      {/* Tool Subpanels */}
      {toolMode === "caliper" && (
        <div className="vtt-tool-subpanel" role="region" aria-label="2-Point Caliper Controls">
          <span>
            Anchor A: {caliperP1 ? `(${caliperP1[0]}, ${caliperP1[1]})` : "Unset"} · Anchor B:{" "}
            {caliperP2 ? `(${caliperP2[0]}, ${caliperP2[1]})` : "Click a second cell"}
          </span>
          <div className="control-inline">
            <label htmlFor={caliperDistId}>Known Distance</label>
            <input
              id={caliperDistId}
              type="number"
              min="0.1"
              step="any"
              value={caliperDistance}
              onChange={(e) => setCaliperDistance(e.target.value)}
            />
          </div>
          <div className="control-inline">
            <label htmlFor={caliperUnitId}>Distance Unit</label>
            <input
              id={caliperUnitId}
              type="text"
              value={caliperUnit}
              onChange={(e) => setCaliperUnit(e.target.value)}
            />
          </div>
          <button type="button" className="btn btn-primary" onClick={handleApplyCaliper}>
            Apply Caliper Scale
          </button>
          {caliperError && (
            <span className="conflict-banner" role="status">
              {caliperError}
            </span>
          )}
        </div>
      )}

      {toolMode === "aoe" && (
        <div className="vtt-tool-subpanel" role="region" aria-label="AoE Stencil Controls">
          <div className="control-inline">
            <label htmlFor={aoeShapeId}>AoE Shape</label>
            <select
              id={aoeShapeId}
              value={aoeShape}
              onChange={(e) => setAoeShape(e.target.value as AoeShape)}
            >
              <option value="circle">Circle / Sphere</option>
              <option value="cone">Cone / Fan</option>
              <option value="line">Line / Beam</option>
              <option value="cube">Cube / Rect</option>
              <option value="ring">Ring / Aura</option>
            </select>
          </div>
          <div className="control-inline">
            <label htmlFor={aoeRadiusId}>Radius / Length (cells)</label>
            <input
              id={aoeRadiusId}
              type="number"
              min={1}
              max={8}
              value={aoeRadius}
              onChange={(e) => setAoeRadius(Math.max(1, Number(e.target.value) || 1))}
            />
          </div>
          <div className="control-inline">
            <label htmlFor={aoeDirId}>Direction (deg)</label>
            <input
              id={aoeDirId}
              type="number"
              step={15}
              value={aoeDirectionDeg}
              onChange={(e) => setAoeDirectionDeg(Number(e.target.value) || 0)}
            />
          </div>
          <label className="field-check" htmlFor={aoeClipId}>
            <input
              id={aoeClipId}
              type="checkbox"
              checked={aoeWallClipped}
              onChange={(e) => setAoeWallClipped(e.target.checked)}
            />
            <span>Wall-Clipped LoS</span>
          </label>
          <span className="status-pill" data-testid="aoe-summary">
            AoE hits {aoeEval.affectedCells.size} cells / {aoeEval.hitTokenIds.length} targets (
            {aoeEval.hitTokenIds
              .map((id) => resolveTokenPresentation(scene.tokens[id], perspective).displayName)
              .join(", ") || "none"}
            )
          </span>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              if (onVttAction && !isSpectator) {
                void onVttAction("evaluate_aoe", {
                  shape: aoeShape,
                  origin_x: aoeOrigin.x,
                  origin_y: aoeOrigin.y,
                  origin_z: scene.cellElevations[`${aoeOrigin.x},${aoeOrigin.y}`] ?? 0,
                  radius: aoeRadius,
                  direction_deg: aoeDirectionDeg,
                  wall_clipped: aoeWallClipped,
                }).then((res) => {
                  const hits = (res as { hit_token_ids?: string[] } | null)?.hit_token_ids;
                  if (Array.isArray(hits)) {
                    setAoeServerBadge(
                      `Server AoE: ${hits.length} hit (${hits.join(", ") || "none"})`,
                    );
                  }
                });
              } else {
                setAoeServerBadge(
                  `AoE: ${aoeEval.hitTokenIds.length} hit (${aoeEval.hitTokenIds.join(", ") || "none"})`,
                );
              }
            }}
          >
            Evaluate AoE
          </button>
          {Array.isArray((liveVtt?.aoe_preview as { hit_token_ids?: string[] } | undefined)?.hit_token_ids) && (
            <span className="status-pill">
              Server AoE Hits:{" "}
              {(liveVtt?.aoe_preview as { hit_token_ids?: string[] })?.hit_token_ids?.join(", ") ||
                "none"}
            </span>
          )}
        </div>
      )}

      {toolMode === "draw" && (
        <div className="vtt-tool-subpanel" role="region" aria-label="Freehand and Arrow Draw Controls">
          <div className="control-inline">
            <label htmlFor={drawKindSelectId}>Stroke Kind</label>
            <select
              id={drawKindSelectId}
              value={drawKind}
              onChange={(e) => {
                setDrawKind(e.target.value as "freehand" | "arrow");
                setActiveStrokePoints([]);
              }}
            >
              <option value="freehand">Freehand Path</option>
              <option value="arrow">Tactical Arrow</option>
            </select>
          </div>
          {drawKind === "freehand" && activeStrokePoints.length >= 2 && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setStrokes((prev) => [
                  ...prev,
                  {
                    strokeId: `stk_${prev.length + 1}`,
                    kind: "freehand",
                    color: "#f59e0b",
                    points: activeStrokePoints,
                    floorId: scene.activeFloorId,
                  },
                ]);
                setActiveStrokePoints([]);
                setStatusMessage("Saved freehand stroke.");
              }}
            >
              Finish Stroke
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              setStrokes([]);
              setActiveStrokePoints([]);
              setStatusMessage("Cleared all drawings.");
            }}
          >
            Clear Drawings
          </button>
          <span className="status-pill" data-testid="vtt-draw-count">
            Drawings: {strokes.length}
          </span>
        </div>
      )}

      {toolMode === "annotate" && (
        <div className="vtt-tool-subpanel" role="region" aria-label="Sticky Pin Controls">
          <div className="control-inline">
            <label htmlFor={pinLabelId}>Pin Label</label>
            <input
              id={pinLabelId}
              type="text"
              value={pinLabel}
              onChange={(e) => setPinLabel(e.target.value)}
            />
          </div>
          {perspective === "gm" && (
            <label className="field-check" htmlFor={pinGmOnlyId}>
              <input
                id={pinGmOnlyId}
                type="checkbox"
                checked={pinGmOnly}
                onChange={(e) => setPinGmOnly(e.target.checked)}
              />
              <span>GM-Only Secret Pin</span>
            </label>
          )}
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => placeStickyPin(cursor.x, cursor.y)}
          >
            Place Pin at Cursor
          </button>
        </div>
      )}

      {viewMode === "macro_graph" && (
        <section className="panel" aria-label="Macro Room Graph">
          <h3>Macro Room Graph &amp; Floor Map</h3>
          <ul className="drawer-list">
            {(worldNodes ?? []).map((node) => {
              const isCurrent = (activeRoomId || scene.roomId) === node.node_id;
              return (
                <li key={node.node_id} className="mud-log-row">
                  <span>
                    <strong>{node.name}</strong> (Floor {node.floor_index ?? 0}) · Exits:{" "}
                    {(node.exits ?? []).join(", ") || "none"}
                    {isCurrent ? " [Current]" : ""}
                  </span>
                  {onNavigateRoom && !isCurrent && !isSpectator && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => onNavigateRoom(node.node_id)}
                    >
                      Focus Room ({node.name})
                    </button>
                  )}
                </li>
              );
            })}
            {(!worldNodes || worldNodes.length === 0) && (
              <li className="vtt-muted-note">No macro world nodes synced yet.</li>
            )}
          </ul>
        </section>
      )}

      {statusMessage && (
        <p role="status" className="vtt-status-line">
          {statusMessage}
        </p>
      )}

      {/* 2.5D Tactical Grid + TimeOfDayColorLUT + Pixi Canvas Backdrop */}
      <div
        className="vtt-board-frame"
        data-topology={scene.scale.topology}
        data-lut-slot={lutClamped ? "neutral_clamped" : timeOfDay}
        data-lut-clamped={lutClamped ? "true" : "false"}
      >
        <div
          className="vtt-stage-transform"
          style={{
            position: "relative",
            width: `${scene.scale.widthCells * VTT_CELL_PX}px`,
            height: `${scene.scale.heightCells * VTT_CELL_PX}px`,
            transform: `translate(${panX}px, ${panY}px) scale(${zoom})`,
            transformOrigin: "top left",
          }}
        >
          <PixiCanvasOverlay
            scene={scene}
            fogStates={effectiveFogStates}
            affectedCells={aoeEval.affectedCells}
            stencil={activeStencil}
            strokes={strokes}
            pathCells={pathCells}
            rulerLine={
              pathCells.length >= 2
                ? {
                    x1: pathCells[0].x,
                    y1: pathCells[0].y,
                    x2: pathCells[pathCells.length - 1].x,
                    y2: pathCells[pathCells.length - 1].y,
                  }
                : null
            }
            zoom={1}
            panX={0}
            panY={0}
            lutTintColor={lutClamped ? "transparent" : lutTintColor}
            highContrast={highContrast}
            activeFloorId={scene.activeFloorId}
            isGmView={perspective === "gm"}
          />

          <div
            id={gridId}
            role="grid"
            aria-label="2.5D Tactical Map Grid"
            className="vtt-grid"
            style={{
              gridTemplateRows: `repeat(${scene.scale.heightCells}, ${VTT_CELL_PX}px)`,
              gap: 0,
            }}
            onKeyDown={handleGridKeyDown}
          >
            {Array.from({ length: scene.scale.heightCells }, (_, cy) => (
              <div
                key={cy}
                role="row"
                className="vtt-row"
                style={{
                  gridTemplateColumns: `repeat(${scene.scale.widthCells}, ${VTT_CELL_PX}px)`,
                  gap: 0,
                }}
              >
              {Array.from({ length: scene.scale.widthCells }, (_, cx) => {
                const key = `${cx},${cy}`;
                const fow = getCellVisibility(cx, cy);
                const cellElev = scene.cellElevations[key] ?? 0;
                const isCursor = cursor.x === cx && cursor.y === cy;
                const isInAoe = aoeEval.affectedCells.has(key);
                const isDifficult = scene.difficultCells.includes(key);
                const activeFloorNum =
                  scene.activeFloorId === "floor_sub"
                    ? -1
                    : scene.activeFloorId.startsWith("floor_")
                      ? Number(scene.activeFloorId.slice("floor_".length))
                      : 0;
                const isOnFloorSlice =
                  activeFloorNum === 0 ||
                  Number.isNaN(activeFloorNum) ||
                  (activeFloorNum > 0 && cellElev > 0) ||
                  (activeFloorNum < 0 && cellElev < 0);

                const cellTokens =
                  fow === "visible"
                    ? tokensList.filter(
                        (t) => Math.round(t.x) === cx && Math.round(t.y) === cy,
                      )
                    : [];
                const cellPins = visibleAnnotations.filter(
                  (a) => Math.round(a.x) === cx && Math.round(a.y) === cy,
                );
                const cellPings = scene.pings.filter(
                  (p) => Math.round(p.x) === cx && Math.round(p.y) === cy,
                );

                const ariaLabelParts = [
                  `Cell ${cx},${cy}`,
                  FOW_LABEL[fow],
                  cellElev !== 0 ? `Elevation ${cellElev > 0 ? "+" : ""}${cellElev} ${scene.scale.distanceUnit}` : null,
                  isDifficult ? "Difficult terrain" : null,
                  ...cellTokens.map(
                    (t) => `Token ${resolveTokenPresentation(t, perspective).displayName}`,
                  ),
                ].filter(Boolean);

                return (
                  <div
                    key={key}
                    ref={(el) => {
                      cellRefs.current[key] = el;
                    }}
                    role="gridcell"
                    tabIndex={isCursor ? 0 : -1}
                    aria-selected={isCursor}
                    aria-label={ariaLabelParts.join(", ")}
                    data-cell-key={key}
                    data-fow={fow}
                    data-aoe={isInAoe ? "true" : "false"}
                    data-difficult={isDifficult ? "true" : "false"}
                    data-elevation={cellElev}
                    data-floor-match={isOnFloorSlice ? "true" : "false"}
                    data-cursor={isCursor ? "true" : "false"}
                    className="vtt-cell"
                    onClick={() => handleActivateCell(cx, cy)}
                  >
                    <span className="vtt-cell-coord" aria-hidden="true">
                      {cx},{cy}
                    </span>

                    {cellElev !== 0 && (
                      <span className="vtt-elev-pill">
                        {cellElev > 0 ? `\u25B2 +${cellElev}${scene.scale.distanceUnit}` : `\u25BC ${cellElev}${scene.scale.distanceUnit}`}
                      </span>
                    )}

                    {cellTokens.map((token) => {
                      const pres = resolveTokenPresentation(token, perspective);
                      return (
                        <div key={token.entityId} className="vtt-token-card">
                          <span className="vtt-token-name">
                            {dualEncoding && (
                              <span aria-hidden="true">{FACTION_GLYPH[token.factionDisposition]} </span>
                            )}
                            {pres.displayName}
                          </span>
                          {token.zElevation !== 0 && (
                            <span className="vtt-elev-pill">
                              {token.zElevation > 0
                                ? `\u25B2 +${token.zElevation}${scene.scale.distanceUnit}`
                                : `\u25BC ${token.zElevation}${scene.scale.distanceUnit}`}
                            </span>
                          )}
                          {token.awarenessState && (
                            <span className="vtt-awareness-badge">
                              {AWARENESS_LABEL[token.awarenessState]}
                            </span>
                          )}
                          {pres.disguiseBadge && (
                            <span className="vtt-disguise-badge">{pres.disguiseBadge}</span>
                          )}
                        </div>
                      );
                    })}

                    {cellPins.map((pin) => (
                      <span key={pin.annotationId} className="vtt-pin-badge">
                        {pin.label}
                      </span>
                    ))}

                    {cellPings.map((ping) => (
                      <span key={ping.pingId} className="vtt-ping-badge">
                        {ping.cameraPull ? `Pull: ${ping.displayName}` : `Ping: ${ping.displayName}`}
                      </span>
                    ))}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
        </div>
      </div>

      {/* Inspector, Pings & Annotations Panel */}
      <div className="vtt-inspector-grid">
        <section className="vtt-inspector-card" aria-label="Cursor Spatial Inspector">
          <h3>Cursor Inspector ({cursor.x}, {cursor.y})</h3>
          <p>
            FoW: <strong>{FOW_LABEL[cursorFow]}</strong> · Cell Elevation:{" "}
            <strong>
              {cursorElevation} {scene.scale.distanceUnit}
            </strong>
          </p>
          <p>
            3D Range from {primaryToken?.perceivedName ?? "Actor"}:{" "}
            <strong>
              {cursorDist.distance3dWorld} {cursorDist.distanceUnit}
            </strong>{" "}
            ({cursorDist.horizontalCells} cells) · Camera: <strong>{cameraFocusLabel}</strong>
          </p>
          {inspectedCover && inspectedHostile && (
            <p>
              Cover vs {resolveTokenPresentation(inspectedHostile, perspective).displayName}:{" "}
              <strong>
                {inspectedCover.coverGrade} (+{inspectedCover.coverBonus})
              </strong>
            </p>
          )}
          {(() => {
            if (isSpectator || cursorTokens.length === 0) return null;
            const targetTok =
              cursorTokens.find((t) => t.entityId !== primaryToken?.entityId) ??
              (perspective === "gm" ? cursorTokens[0] : null);
            if (!targetTok) return null;
            return (
              <div className="field-group">
                <label htmlFor={awarenessSelectId}>
                  Token Awareness ({resolveTokenPresentation(targetTok, perspective).displayName})
                </label>
                <select
                  id={awarenessSelectId}
                  value={targetTok.awarenessState ?? "unaware"}
                  onChange={(e) => {
                    const nextLevel = e.target.value as "unaware" | "suspecting" | "detected";
                    setScene((prev) => {
                      const existing = prev.tokens[targetTok.entityId];
                      if (!existing) return prev;
                      return {
                        ...prev,
                        tokens: {
                          ...prev.tokens,
                          [targetTok.entityId]: { ...existing, awarenessState: nextLevel },
                        },
                      };
                    });
                    const msg = `Set awareness of ${resolveTokenPresentation(targetTok, perspective).displayName} to ${nextLevel}.`;
                    setStatusMessage(msg);
                    announce(msg);
                    if (onVttAction) {
                      void onVttAction("set_awareness", {
                        observer_id: primaryToken?.entityId,
                        target_id: targetTok.entityId,
                        level: nextLevel,
                      });
                    }
                  }}
                >
                  <option value="unaware">Unaware</option>
                  <option value="suspecting">Suspecting</option>
                  <option value="detected">Detected</option>
                </select>
              </div>
            );
          })()}
        </section>

        <section className="vtt-inspector-card" aria-label="Sticky Pins and Map Pings">
          <h3>Sticky Pins &amp; Pings</h3>
          <ul className="drawer-list">
            {visibleAnnotations.map((ann) => (
              <li key={ann.annotationId}>
                <strong>{ann.label}</strong> ({ann.x}, {ann.y})
                {ann.gmOnly ? " [GM Only]" : ""}
              </li>
            ))}
            {scene.pings.map((ping) => (
              <li key={ping.pingId}>
                {ping.cameraPull ? "GM Pull" : "Ping"} by {ping.displayName} at ({ping.x}, {ping.y})
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* Turn / Initiative Strip */}
      <TurnOrderStrip
        entries={initiative}
        activeEntityId={activeTurnEntry?.entityId ?? ""}
        roundNumber={roundNumber}
        flowMode={flowMode}
        perspective={perspective}
        tokensById={scene.tokens}
        pendingReaction={pendingReaction ?? null}
        onFlowModeChange={(nextMode) => {
          setFlowMode(nextMode);
          if (onVttAction) {
            void onVttAction("set_flow_mode", { mode: nextMode });
          }
        }}
        onNextTurn={() => {
          stepTurn(1);
          if (onVttAction) {
            void onVttAction("advance_turn", {});
          }
        }}
        onPrevTurn={() => stepTurn(-1)}
        onStartInitiative={
          onVttAction
            ? () => {
                void onVttAction("start_initiative", {});
              }
            : undefined
        }
        onHandoffSpotlight={
          onVttAction
            ? (entityId) => {
                void onVttAction("handoff_spotlight", { entity_id: entityId });
              }
            : undefined
        }
        onToggleReaction={(entityId) => {
          let nextAvailable = true;
          setInitiative((prev) =>
            prev.map((item) => {
              if (item.entityId === entityId) {
                nextAvailable = !item.reactionAvailable;
                reactionOverridesRef.current[entityId] = nextAvailable;
                return { ...item, reactionAvailable: nextAvailable };
              }
              return item;
            }),
          );
          onToggleReaction?.(entityId, nextAvailable);
        }}
        onToggleDelay={(entityId) => {
          setInitiative((prev) =>
            prev.map((item) =>
              item.entityId === entityId ? { ...item, delayed: !item.delayed } : item,
            ),
          );
          if (onVttAction) {
            void onVttAction("delay_turn", { entity_id: entityId });
          }
        }}
        onToggleReady={(entityId) =>
          setInitiative((prev) =>
            prev.map((item) =>
              item.entityId === entityId ? { ...item, readying: !item.readying } : item,
            ),
          )
        }
      />
    </section>
  );
}
