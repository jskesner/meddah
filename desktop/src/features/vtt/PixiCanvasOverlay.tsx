import { useEffect, useRef } from "react";
import type {
  AoeStencilSpec,
  FogCellState,
  VttFreehandStroke,
  VttSceneState,
} from "./vttTypes.ts";

function hasCanvasRenderingSupport(): boolean {
  if (typeof window === "undefined" || typeof document === "undefined") {
    return false;
  }
  if (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) {
    return false;
  }
  try {
    const probe = document.createElement("canvas");
    if (typeof probe.getContext !== "function") {
      return false;
    }
    return Boolean(
      probe.getContext("webgl2") || probe.getContext("webgl") || probe.getContext("2d"),
    );
  } catch {
    return false;
  }
}

function parseCssColor(
  input: string,
  fallbackColor: number,
  fallbackAlpha = 0.08,
): { color: number; alpha: number } {
  const trimmed = input.trim();
  const hex = trimmed.replace(/^#/, "");
  if (/^[0-9a-fA-F]{6}$/.test(hex)) {
    return { color: Number.parseInt(hex, 16), alpha: fallbackAlpha };
  }
  const rgbaMatch =
    /^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*([0-9]*\.?[0-9]+))?\s*\)$/i.exec(
      trimmed,
    );
  if (rgbaMatch) {
    const r = Math.min(255, Math.max(0, Number.parseInt(rgbaMatch[1], 10)));
    const g = Math.min(255, Math.max(0, Number.parseInt(rgbaMatch[2], 10)));
    const b = Math.min(255, Math.max(0, Number.parseInt(rgbaMatch[3], 10)));
    const a = rgbaMatch[4] !== undefined ? Math.min(1, Math.max(0, Number(rgbaMatch[4]))) : fallbackAlpha;
    return { color: (r << 16) | (g << 8) | b, alpha: a };
  }
  return { color: fallbackColor, alpha: fallbackAlpha };
}

function parseHexColor(input: string, fallback: number): number {
  return parseCssColor(input, fallback).color;
}

export const VTT_CELL_PX = 56;
const CELL_PX = VTT_CELL_PX;

interface PixiRuntimeHandle {
  pixi: typeof import("pixi.js");
  app: InstanceType<typeof import("pixi.js").Application>;
  world: InstanceType<typeof import("pixi.js").Container>;
}

export function PixiCanvasOverlay({
  scene,
  fogStates,
  affectedCells,
  stencil,
  strokes = [],
  pathCells = [],
  rulerLine = null,
  zoom = 1,
  panX = 0,
  panY = 0,
  lutTintColor = "#000000",
  highContrast = false,
  activeFloorId,
  isGmView = false,
}: {
  scene: VttSceneState;
  fogStates?: Record<string, FogCellState>;
  affectedCells: Set<string>;
  stencil: AoeStencilSpec | null;
  strokes?: readonly VttFreehandStroke[];
  pathCells?: readonly { x: number; y: number }[];
  rulerLine?: { x1: number; y1: number; x2: number; y2: number } | null;
  zoom?: number;
  panX?: number;
  panY?: number;
  lutTintColor?: string;
  highContrast?: boolean;
  activeFloorId?: string;
  isGmView?: boolean;
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const runtimeRef = useRef<PixiRuntimeHandle | null>(null);

  // Draw helper reusing persistent PixiJS Application & Container.
  const drawScene = (handle: PixiRuntimeHandle) => {
    const { pixi, app, world } = handle;
    const targetW = Math.max(CELL_PX, scene.scale.widthCells * CELL_PX);
    const targetH = Math.max(CELL_PX, scene.scale.heightCells * CELL_PX);
    if (app.renderer.width !== targetW || app.renderer.height !== targetH) {
      app.renderer.resize(targetW, targetH);
    }

    const oldChildren = world.removeChildren();
    for (const child of oldChildren) {
      child.destroy({ children: true });
    }
    world.scale.set(zoom);
    world.position.set(panX, panY);

    const currentFloor = activeFloorId ?? scene.activeFloorId;
    const suppressLut = highContrast || scene.exposureType === "deep_indoor";

    // Layer 1: Grid & ambient exposure LUT tint
    const gridLayer = new pixi.Graphics();
    for (let cy = 0; cy < scene.scale.heightCells; cy += 1) {
      for (let cx = 0; cx < scene.scale.widthCells; cx += 1) {
        gridLayer.rect(cx * CELL_PX, cy * CELL_PX, CELL_PX, CELL_PX);
        gridLayer.stroke({ width: 1, color: 0x334155, alpha: 0.35 });
      }
    }
    if (!suppressLut && lutTintColor && lutTintColor !== "transparent") {
      const parsedLut = parseCssColor(lutTintColor, 0x0f172a, 0.08);
      gridLayer.rect(0, 0, targetW, targetH);
      gridLayer.fill({ color: parsedLut.color, alpha: Math.min(0.24, parsedLut.alpha) });
    }
    world.addChild(gridLayer);

    // Layer 2: Dynamic lighting & 3-state Fog of War
    const fogLayer = new pixi.Graphics();
    if (fogStates) {
      for (let cy = 0; cy < scene.scale.heightCells; cy += 1) {
        for (let cx = 0; cx < scene.scale.widthCells; cx += 1) {
          const st = fogStates[`${cx},${cy}`] ?? "visible";
          if (st === "unexplored") {
            fogLayer.rect(cx * CELL_PX, cy * CELL_PX, CELL_PX, CELL_PX);
            fogLayer.fill({ color: 0x020617, alpha: 0.72 });
          } else if (st === "explored_memory") {
            fogLayer.rect(cx * CELL_PX, cy * CELL_PX, CELL_PX, CELL_PX);
            fogLayer.fill({ color: 0x0f172a, alpha: 0.42 });
          }
        }
      }
    }
    for (const lt of scene.lights) {
      if (!lt.enabled) continue;
      const tint = parseHexColor(lt.colorTint, 0xfbbf24);
      fogLayer.circle(
        lt.x * CELL_PX + CELL_PX / 2,
        lt.y * CELL_PX + CELL_PX / 2,
        lt.brightRadiusCells * CELL_PX * 0.55,
      );
      fogLayer.fill({ color: tint, alpha: 0.09 });
    }
    for (const tok of Object.values(scene.tokens)) {
      if (tok.factionDisposition !== "ally") continue;
      fogLayer.circle(
        tok.x * CELL_PX + CELL_PX / 2,
        tok.y * CELL_PX + CELL_PX / 2,
        CELL_PX * 1.4,
      );
      fogLayer.fill({ color: 0x38bdf8, alpha: 0.06 });
    }
    world.addChild(fogLayer);

    // Layer 3: Active-floor walls & doors
    const wallLayer = new pixi.Graphics();
    const floorBand = scene.floors.find((f) => f.floorId === currentFloor)?.baseElevation ?? 0;
    for (const wall of scene.walls) {
      if (wall.zTop < floorBand - 5 || wall.zBottom > floorBand + 15) continue;
      wallLayer.moveTo(wall.x1 * CELL_PX + CELL_PX / 2, wall.y1 * CELL_PX + CELL_PX / 2);
      wallLayer.lineTo(wall.x2 * CELL_PX + CELL_PX / 2, wall.y2 * CELL_PX + CELL_PX / 2);
      wallLayer.stroke({
        width: wall.doorState !== "none" ? 4 : 3,
        color:
          wall.doorState === "open"
            ? 0x34d399
            : wall.doorState === "locked"
              ? 0xf43f5e
              : 0xf59e0b,
        alpha: wall.doorState === "open" ? 0.5 : 0.92,
      });
    }
    world.addChild(wallLayer);

    // Layer 4: AoE stencils, traced path & ruler
    const overlayLayer = new pixi.Graphics();
    if (stencil && affectedCells.size > 0) {
      for (const key of affectedCells) {
        const [sx, sy] = key.split(",").map(Number);
        overlayLayer.rect(sx * CELL_PX + 2, sy * CELL_PX + 2, CELL_PX - 4, CELL_PX - 4);
        overlayLayer.fill({ color: 0xf43f5e, alpha: 0.18 });
      }
    }
    if (pathCells.length >= 2) {
      overlayLayer.moveTo(
        pathCells[0].x * CELL_PX + CELL_PX / 2,
        pathCells[0].y * CELL_PX + CELL_PX / 2,
      );
      for (let i = 1; i < pathCells.length; i += 1) {
        overlayLayer.lineTo(
          pathCells[i].x * CELL_PX + CELL_PX / 2,
          pathCells[i].y * CELL_PX + CELL_PX / 2,
        );
      }
      overlayLayer.stroke({ width: 3, color: 0x38bdf8, alpha: 0.85 });
    }
    if (rulerLine) {
      overlayLayer.moveTo(
        rulerLine.x1 * CELL_PX + CELL_PX / 2,
        rulerLine.y1 * CELL_PX + CELL_PX / 2,
      );
      overlayLayer.lineTo(
        rulerLine.x2 * CELL_PX + CELL_PX / 2,
        rulerLine.y2 * CELL_PX + CELL_PX / 2,
      );
      overlayLayer.stroke({ width: 2, color: 0xeab308, alpha: 0.9 });
    }
    world.addChild(overlayLayer);

    // Layer 5: Freehand strokes & arrow annotations
    const drawLayer = new pixi.Graphics();
    for (const stroke of strokes) {
      if (stroke.floorId && stroke.floorId !== currentFloor) continue;
      if (stroke.points.length < 2) continue;
      const colorNum = parseHexColor(stroke.color, 0x38bdf8);
      drawLayer.moveTo(stroke.points[0].x * CELL_PX + 28, stroke.points[0].y * CELL_PX + 28);
      for (let i = 1; i < stroke.points.length; i += 1) {
        drawLayer.lineTo(stroke.points[i].x * CELL_PX + 28, stroke.points[i].y * CELL_PX + 28);
      }
      drawLayer.stroke({ width: 3, color: colorNum, alpha: 0.9 });
      if (stroke.kind === "arrow") {
        const p1 = stroke.points[stroke.points.length - 2];
        const p2 = stroke.points[stroke.points.length - 1];
        const dx = p2.x - p1.x;
        const dy = p2.y - p1.y;
        const ang = Math.atan2(dy, dx);
        const tipX = p2.x * CELL_PX + 28;
        const tipY = p2.y * CELL_PX + 28;
        drawLayer.moveTo(tipX, tipY);
        drawLayer.lineTo(tipX - 10 * Math.cos(ang - 0.5), tipY - 10 * Math.sin(ang - 0.5));
        drawLayer.moveTo(tipX, tipY);
        drawLayer.lineTo(tipX - 10 * Math.cos(ang + 0.5), tipY - 10 * Math.sin(ang + 0.5));
        drawLayer.stroke({ width: 3, color: colorNum, alpha: 0.95 });
      }
    }
    world.addChild(drawLayer);

    // Layer 6: Active-floor tokens filtered by effective FoW visibility
    const tokenLayer = new pixi.Graphics();
    for (const tok of Object.values(scene.tokens)) {
      if (tok.floorId && tok.floorId !== currentFloor) continue;
      if (!isGmView && fogStates && tok.factionDisposition !== "ally") {
        const cellVis = fogStates[`${Math.round(tok.x)},${Math.round(tok.y)}`] ?? "unexplored";
        if (cellVis !== "visible") continue;
      }
      const cx = tok.x * CELL_PX + CELL_PX / 2;
      const cy = tok.y * CELL_PX + CELL_PX / 2;
      const colorNum =
        tok.factionDisposition === "ally"
          ? 0x22c55e
          : tok.factionDisposition === "hostile"
            ? 0xef4444
            : 0x94a3b8;
      tokenLayer.circle(cx, cy, 17);
      tokenLayer.fill({ color: colorNum, alpha: 0.85 });
      if (tok.zElevation !== 0) {
        tokenLayer.circle(cx, cy, 21);
        tokenLayer.stroke({ width: 2, color: 0xfef08a, alpha: 0.9 });
      }
    }
    world.addChild(tokenLayer);
  };

  // Initialize persistent WebGL/Canvas application once on mount; destroy on unmount.
  useEffect(() => {
    const host = hostRef.current;
    if (!host || !hasCanvasRenderingSupport()) {
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        await import("pixi.js/unsafe-eval");
        const pixi = await import("pixi.js");
        if (cancelled) return;
        const app = new pixi.Application();
        await app.init({
          width: Math.max(CELL_PX, scene.scale.widthCells * CELL_PX),
          height: Math.max(CELL_PX, scene.scale.heightCells * CELL_PX),
          backgroundAlpha: 0,
          antialias: true,
        });
        if (cancelled) {
          app.destroy(true);
          return;
        }
        const world = new pixi.Container();
        app.stage.addChild(world);
        host.replaceChildren(app.canvas);
        const handle: PixiRuntimeHandle = { pixi, app, world };
        runtimeRef.current = handle;
        drawScene(handle);
      } catch (err) {
        // Gracefully skip WebGL/Canvas setup when browser graphics drivers are absent.
        const mode = (import.meta as { env?: { MODE?: string } }).env?.MODE;
        if (mode !== "test") {
          console.warn("[Meddah VTT] PixiJS initialization skipped:", err);
        }
      }
    })();

    return () => {
      cancelled = true;
      const existing = runtimeRef.current;
      runtimeRef.current = null;
      if (existing) {
        existing.app.destroy(true);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Redraw scene layers on prop updates without tearing down WebGL context.
  useEffect(() => {
    if (runtimeRef.current) {
      drawScene(runtimeRef.current);
    }
  });

  return <div ref={hostRef} className="vtt-pixi-host" aria-hidden="true" />;
}
