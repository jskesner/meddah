import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import type { SessionSnapshot } from "../../services/types.ts";
import type { TimeOfDaySlot } from "../../themes/types.ts";
import { PixiCanvasOverlay } from "./PixiCanvasOverlay.tsx";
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
  type FactionDisposition,
  type FlowMode,
  type FogCellState,
  type GridTopology,
  type ScalePreset,
  type TurnInitiativeEntry,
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
];

export function TacticalVttStage({
  timeOfDay,
  highContrast,
  dualEncoding,
  lutTintColor,
  liveVtt,
  pendingReaction,
  onVttAction,
}: {
  timeOfDay: TimeOfDaySlot;
  highContrast: boolean;
  dualEncoding: boolean;
  lutTintColor: string;
  liveVtt?: SessionSnapshot["vtt"] | null;
  pendingReaction?: SessionSnapshot["mud"]["pending_reaction"] | null;
  onVttAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
}) {
  const [scene, setScene] = useState<VttSceneState>(() => createInitialVttScene());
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

  const { announce } = useAccessibility();
  const gridId = useId();
  const presetSelectId = useId();
  const topoSelectId = useId();
  const metricSelectId = useId();
  const caliperDistId = useId();
  const caliperUnitId = useId();
  const aoeShapeId = useId();
  const aoeRadiusId = useId();
  const aoeDirId = useId();
  const aoeClipId = useId();
  const pinLabelId = useId();
  const pinGmOnlyId = useId();

  const toolbarRef = useRef<HTMLDivElement | null>(null);
  const cellRefs = useRef<Record<string, HTMLDivElement | null>>({});

  useEffect(() => {
    if (!liveVtt) return;
    if (liveVtt.annotations && liveVtt.annotations.length > 0) {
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
    if (flow && flow.mode) {
      setFlowMode(flow.mode);
      if (typeof flow.round_number === "number" && flow.round_number > 0) {
        setRoundNumber(flow.round_number);
      }
      if (Array.isArray(flow.turn_order) && flow.turn_order.length > 0) {
        const delayedSet = new Set(flow.delayed_entities ?? []);
        const mapped: TurnInitiativeEntry[] = flow.turn_order.map((eid) => ({
          entityId: eid,
          label: eid,
          factionDisposition: eid.startsWith("pc") ? "ally" : "hostile",
          initiative: Number(flow.initiative_scores?.[eid] ?? 10),
          reactionAvailable: true,
          delayed: delayedSet.has(eid),
          readying: false,
          conditions: [],
          hiddenFromPlayers: false,
        }));
        setInitiative(mapped);
        if (flow.active_entity_id) {
          const idx = mapped.findIndex((m) => m.entityId === flow.active_entity_id);
          if (idx >= 0) setActiveTurnIdx(idx);
        }
      }
    }
  }, [liveVtt]);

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

  const cryptDoorWall = scene.walls.find((w) => w.wallId === "wall_crypt_door");
  const cryptDoorOpen = cryptDoorWall?.doorState === "open";
  const lutClamped = highContrast || timeOfDay === "deep_indoor";
  const effectiveLutLabel = highContrast
    ? "Neutral Clamped (High Contrast)"
    : timeOfDay === "deep_indoor"
      ? "Neutral Masked (Deep Indoor)"
      : `Active (${timeOfDay})`;

  const fogInfo = useMemo(
    () => computeFogStates(scene, ["pc_rowan", "npc_scout"]),
    [scene],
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

  const tokensList = useMemo(() => Object.values(scene.tokens), [scene.tokens]);

  function getCellVisibility(cx: number, cy: number): FogCellState {
    const key = `${cx},${cy}`;
    if (perspective === "gm") return "visible";
    return fogInfo.gridStates[key] ?? "unexplored";
  }

  function emitPing(cx: number, cy: number, cameraPull: boolean) {
    const seatDisplay = perspective === "gm" ? "GM" : "Rowan";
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

  function announceCellSummary(cx: number, cy: number) {
    const key = `${cx},${cy}`;
    const cellElev = scene.cellElevations[key] ?? 0;
    const fow = getCellVisibility(cx, cy);
    const cellTokens =
      fow === "visible" ? tokensList.filter((t) => Math.round(t.x) === cx && Math.round(t.y) === cy) : [];
    const tokenNames = cellTokens.map((t) => resolveTokenPresentation(t, perspective).displayName);
    const dist = compute3dDistance(
      scene.scale,
      scene.tokens.pc_rowan.x,
      scene.tokens.pc_rowan.y,
      scene.tokens.pc_rowan.zElevation,
      cx,
      cy,
      cellElev,
    );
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
    setScene((prev) => ({
      ...prev,
      walls: prev.walls.map((w) =>
        w.wallId === "wall_crypt_door"
          ? { ...w, doorState: w.doorState === "open" ? "closed" : "open" }
          : w,
      ),
    }));
    const msg = cryptDoorOpen ? "Closed crypt door (LoS sealed)." : "Opened crypt door (LoS clear).";
    setStatusMessage(msg);
    announce(msg);
    if (onVttAction) {
      void onVttAction("toggle_door", { wall_id: "wall_crypt_door" });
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
  const rowan = scene.tokens.pc_rowan;
  const cursorDist = compute3dDistance(
    scene.scale,
    rowan.x,
    rowan.y,
    rowan.zElevation,
    cursor.x,
    cursor.y,
    cursorElevation,
  );
  const inspectedHostile = cursorTokens.find((t) => t.factionDisposition === "hostile") ?? null;
  const inspectedCover = inspectedHostile
    ? evaluateCover(scene, "pc_rowan", inspectedHostile.entityId)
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
          <button
            type="button"
            className="btn btn-secondary"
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
            onClick={() => emitPing(cursor.x, cursor.y, false)}
          >
            Ping Cursor
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => emitPing(cursor.x, cursor.y, true)}
          >
            GM Camera Pull
          </button>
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
              if (onVttAction) {
                void onVttAction("set_scale_preset", { scale_preset: preset });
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
        <PixiCanvasOverlay
          scene={scene}
          affectedCells={aoeEval.affectedCells}
          stencil={activeStencil}
        />
        <div
          className="vtt-lut-overlay"
          aria-hidden="true"
          style={{ backgroundColor: lutClamped ? "transparent" : lutTintColor }}
        />

        <div
          id={gridId}
          role="grid"
          aria-label="2.5D Tactical Map Grid"
          className="vtt-grid"
          onKeyDown={handleGridKeyDown}
        >
          {Array.from({ length: scene.scale.heightCells }, (_, cy) => (
            <div key={cy} role="row" className="vtt-row">
              {Array.from({ length: scene.scale.widthCells }, (_, cx) => {
                const key = `${cx},${cy}`;
                const fow = getCellVisibility(cx, cy);
                const cellElev = scene.cellElevations[key] ?? 0;
                const isCursor = cursor.x === cx && cursor.y === cy;
                const isInAoe = aoeEval.affectedCells.has(key);
                const isDifficult = scene.difficultCells.includes(key);
                const isOnFloorSlice =
                  scene.activeFloorId === "floor_0" ||
                  (scene.activeFloorId === "floor_1" && cellElev > 0) ||
                  (scene.activeFloorId === "floor_sub" && cellElev < 0);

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
            3D Range from Rowan: <strong>{cursorDist.distance3dWorld} {cursorDist.distanceUnit}</strong>{" "}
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
        onToggleReaction={(entityId) =>
          setInitiative((prev) =>
            prev.map((item) =>
              item.entityId === entityId
                ? { ...item, reactionAvailable: !item.reactionAvailable }
                : item,
            ),
          )
        }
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
