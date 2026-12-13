import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App.tsx";
import {
  calibrateScaleFromCaliper,
  compute3dDistance,
  computeDistanceCells,
  computeFogStates,
  evaluateAoeCellsAndTargets,
  evaluateCover,
  hasLineOfSight,
} from "../features/vtt/vttGeometry.ts";
import { createInitialVttScene } from "../features/vtt/vttTypes.ts";

afterEach(() => {
  cleanup();
});

async function auditWcag(container: HTMLElement): Promise<axe.Result[]> {
  const results = await axe.run(container, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
    rules: { "color-contrast": { enabled: false } },
  });
  return results.violations;
}

describe("Phase 6C Multi-Scale 2.5D Tactical VTT", () => {
  it("computes grid/hex/gridless metrics, 2.5D LoS, 3-state FoW, cover, and all 5 AoE shapes", () => {
    const scene = createInitialVttScene();

    // Square metrics
    expect(computeDistanceCells(scene.scale, 0, 0, 3, 2)).toBe(3); // chebyshev
    expect(
      computeDistanceCells({ ...scene.scale, diagonalMetric: "alternating_diagonal" }, 0, 0, 2, 2),
    ).toBe(3);
    expect(
      computeDistanceCells({ ...scene.scale, diagonalMetric: "manhattan" }, 0, 0, 3, 2),
    ).toBe(5);
    expect(
      computeDistanceCells({ ...scene.scale, diagonalMetric: "euclidean" }, 0, 0, 3, 4),
    ).toBeCloseTo(5, 5);
    expect(
      computeDistanceCells({ ...scene.scale, topology: "hex_pointy" }, 0, 0, 2, 1),
    ).toBe(3);
    expect(
      computeDistanceCells({ ...scene.scale, topology: "gridless_euclidean" }, 0, 0, 3, 4),
    ).toBeCloseTo(5, 5);

    // 3D high ground check
    const dist3d = compute3dDistance(scene.scale, 6, 1, 10, 1, 2, 0);
    expect(dist3d.hasHighGround).toBe(true);
    expect(dist3d.horizontalWorld).toBe(25);
    expect(dist3d.distance3dWorld).toBeCloseTo(Math.hypot(25, 10), 4);

    // Caliper scaling
    const calibrated = calibrateScaleFromCaliper(scene.scale, [1, 2], [3, 2], 20, "m");
    expect(calibrated.cellDistance).toBe(10);
    expect(calibrated.distanceUnit).toBe("m");

    // 2.5D LoS: clears zTop=7 partition up to +10ft marksman, blocked behind closed door
    expect(hasLineOfSight(scene, 1, 2, 5, 6, 1, 12.5)).toBe(true);
    expect(hasLineOfSight(scene, 1, 2, 5, 5, 5, 3)).toBe(false);

    // 3-state FoW classifies visible, explored_memory (4,0), and unexplored (7,5)
    const fog = computeFogStates(scene, ["pc_rowan", "npc_scout"]);
    expect(fog.gridStates["1,2"]).toBe("visible");
    expect(fog.gridStates["4,0"]).toBe("explored_memory");
    expect(fog.gridStates["7,5"]).toBe("unexplored");

    // 4-corner cover vs behind closed door is total; vs marksman clears parapet
    expect(evaluateCover(scene, "pc_rowan", "foe_sentinel").coverGrade).toBe("total");
    expect(evaluateCover(scene, "pc_rowan", "foe_marksman").coverGrade).toBe("none");

    // All 5 AoE shapes + wall clipping
    const shapes = ["circle", "cone", "line", "cube", "ring"] as const;
    for (const shape of shapes) {
      const clipped = evaluateAoeCellsAndTargets(scene, {
        stencilId: `s_${shape}`,
        shape,
        originX: 1,
        originY: 2,
        originZ: 0,
        radiusOrLengthCells: 5,
        innerRadiusCells: 1,
        widthCells: 1,
        directionDeg: 0,
        apertureDeg: 60,
        heightCells: 15,
        wallClipped: true,
      });
      expect(clipped.affectedCells.size).toBeGreaterThan(0);
    }

    const unclippedHits = evaluateAoeCellsAndTargets(scene, {
      stencilId: "s_unclip",
      shape: "circle",
      originX: 2,
      originY: 2,
      originZ: 0,
      radiusOrLengthCells: 4,
      innerRadiusCells: 0,
      widthCells: 1,
      directionDeg: 0,
      apertureDeg: 60,
      heightCells: 15,
      wallClipped: false,
    });
    expect(unclippedHits.hitTokenIds).toContain("foe_sentinel");
  });

  it("supports live Scale Pill, 2-Point Caliper, FoW/Door/Disguise/Awareness, AoE, Pings, Pins & Turn Strip", async () => {
    const { container } = render(<App />);

    fireEvent.click(screen.getByRole("button", { name: "2.5D Tactical VTT" }));

    // Initial scale pill + FoW + disguise isolation in player mode
    expect(screen.getByTestId("vtt-scale-pill").textContent).toContain("1 sq = 5 ft");
    expect(screen.getAllByText(/Crypt Acolyte/).length).toBeGreaterThan(0);
    expect(screen.queryByText(/^Vane$/)).toBeNull();
    expect(screen.queryByText(/Bone Sentinel/)).toBeNull();
    expect(screen.getAllByText(/Vault Marksman/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/▲ \+10ft/).length).toBeGreaterThan(0);
    expect(screen.getByText("Detected")).toBeTruthy();
    expect(screen.queryByText(/Hidden Pressure Plate DC 15/)).toBeNull();

    // Scale preset switch & back
    fireEvent.change(screen.getByLabelText("Scale Preset"), { target: { value: "battlefield" } });
    expect(screen.getByTestId("vtt-scale-pill").textContent).toContain("1 hex = 50 yd");
    fireEvent.change(screen.getByLabelText("Scale Preset"), { target: { value: "skirmish" } });

    // Interactive 2-Point Caliper rescaling
    fireEvent.click(screen.getByRole("button", { name: "2-Point Caliper" }));
    fireEvent.click(screen.getByRole("gridcell", { name: /Cell 1,2/ }));
    fireEvent.click(screen.getByRole("gridcell", { name: /Cell 3,2/ }));
    fireEvent.change(screen.getByLabelText("Known Distance"), { target: { value: "20" } });
    fireEvent.change(screen.getByLabelText("Distance Unit"), { target: { value: "m" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply Caliper Scale" }));
    expect(screen.getByTestId("vtt-scale-pill").textContent).toContain("1 sq = 10 m");

    // Open crypt door -> Bone Sentinel revealed with Suspecting badge
    fireEvent.click(screen.getByRole("button", { name: "Crypt Door Open" }));
    expect(screen.getAllByText(/Bone Sentinel/).length).toBeGreaterThan(0);
    expect(screen.getByText("Suspecting")).toBeTruthy();

    // Switch to GM Omniscient -> reveals true identity, disguise tag, hidden pin & initiative
    fireEvent.click(screen.getByRole("button", { name: "GM Omniscient" }));
    expect(screen.getByText(/Disguised: Crypt Acolyte/)).toBeTruthy();
    expect(screen.getAllByText(/Hidden Pressure Plate DC 15/).length).toBeGreaterThan(0);
    expect(screen.getByText("FoW Hidden")).toBeTruthy();

    // AoE stencil preview
    fireEvent.click(screen.getByRole("button", { name: "AoE Stencil" }));
    expect(screen.getByTestId("aoe-summary").textContent).toContain("AoE hits");

    // Map Ping + GM Camera Pull + opt-out check
    fireEvent.click(screen.getByRole("button", { name: "Ping Cursor" }));
    expect(screen.getAllByText(/Ping by GM at/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Block GM Camera Pull" }));
    fireEvent.click(screen.getByRole("button", { name: "GM Camera Pull" }));
    expect(screen.getAllByText(/ignored locally/i).length).toBeGreaterThan(0);

    // Place Sticky Pin
    fireEvent.click(screen.getByRole("button", { name: "Sticky Pin" }));
    fireEvent.change(screen.getByLabelText("Pin Label"), { target: { value: "Flank Route" } });
    fireEvent.click(screen.getByRole("button", { name: "Place Pin at Cursor" }));
    expect(screen.getAllByText(/Flank Route/).length).toBeGreaterThan(0);

    // Turn / Initiative Strip progression & flow modes
    fireEvent.click(screen.getByRole("button", { name: "Next Turn" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Reaction: Available" })[0]);
    expect(screen.getAllByRole("button", { name: "Reaction: Spent" }).length).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: /Delay \(Rowan\)/ }));
    fireEvent.change(screen.getByLabelText("Flow Mode"), { target: { value: "freeform" } });
    expect(screen.getByText(/turn tracker hidden/i)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Flow Mode"), { target: { value: "round_initiative" } });

    // Accessible Grid Cursor keyboard navigation & boundary safety
    const startCell = screen.getByRole("gridcell", { name: /Cell 3,2/ });
    startCell.focus();
    fireEvent.keyDown(startCell, { key: "ArrowRight" });
    const rightCell = screen.getByRole("gridcell", { name: /Cell 4,2/ });
    expect(rightCell.tabIndex).toBe(0);
    expect(document.activeElement).toBe(rightCell);

    // Boundary key at row 0 must not crash
    const topCell = screen.getByRole("gridcell", { name: /Cell 0,0/ });
    fireEvent.click(topCell);
    fireEvent.keyDown(topCell, { key: "ArrowUp" });

    // WCAG 2.2 AA gate on full VTT stage
    expect(await auditWcag(container)).toEqual([]);
  });

  it("clamps TimeOfDayColorLUT under High-Contrast accessibility mode", async () => {
    const { container } = render(<App initialHighContrast={true} />);
    fireEvent.click(screen.getByRole("button", { name: "2.5D Tactical VTT" }));

    const frame = container.querySelector(".vtt-board-frame");
    expect(frame?.getAttribute("data-lut-clamped")).toBe("true");
    expect(screen.getByText(/LUT: Neutral Clamped \(High Contrast\)/)).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);
  });
});
