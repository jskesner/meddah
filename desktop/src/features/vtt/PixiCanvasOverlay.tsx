import { useEffect, useRef } from "react";
import type { AoeStencilSpec, VttSceneState } from "./vttTypes.ts";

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
    return Boolean(probe.getContext("webgl2") || probe.getContext("webgl") || probe.getContext("2d"));
  } catch {
    return false;
  }
}

export function PixiCanvasOverlay({
  scene,
  affectedCells,
  stencil,
}: {
  scene: VttSceneState;
  affectedCells: Set<string>;
  stencil: AoeStencilSpec | null;
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host || !hasCanvasRenderingSupport()) {
      return;
    }

    let cancelled = false;
    let appInstance: { destroy: (removeView?: boolean) => void } | null = null;

    void (async () => {
      try {
        const pixi = await import("pixi.js");
        if (cancelled) return;
        const app = new pixi.Application();
        await app.init({
          width: scene.scale.widthCells * 56,
          height: scene.scale.heightCells * 56,
          backgroundAlpha: 0,
          antialias: true,
        });
        if (cancelled) {
          app.destroy(true);
          return;
        }
        appInstance = app;
        host.replaceChildren(app.canvas);

        const gfx = new pixi.Graphics();
        // Draw walls & doors
        for (const wall of scene.walls) {
          gfx.moveTo(wall.x1 * 56 + 28, wall.y1 * 56 + 28);
          gfx.lineTo(wall.x2 * 56 + 28, wall.y2 * 56 + 28);
          gfx.stroke({
            width: 3,
            color: wall.doorState === "open" ? 0x34d399 : 0xf59e0b,
            alpha: wall.doorState === "open" ? 0.5 : 0.9,
          });
        }
        // Highlight AoE stencil cells
        if (stencil && affectedCells.size > 0) {
          for (const key of affectedCells) {
            const [sx, sy] = key.split(",").map(Number);
            gfx.rect(sx * 56 + 2, sy * 56 + 2, 52, 52);
            gfx.fill({ color: 0xf43f5e, alpha: 0.16 });
          }
        }
        app.stage.addChild(gfx);
      } catch {
        // Gracefully skip WebGL/Canvas setup when browser graphics drivers are absent.
      }
    })();

    return () => {
      cancelled = true;
      if (appInstance) {
        appInstance.destroy(true);
        appInstance = null;
      }
    };
  }, [scene, affectedCells, stencil]);

  return <div ref={hostRef} className="vtt-pixi-host" aria-hidden="true" />;
}
