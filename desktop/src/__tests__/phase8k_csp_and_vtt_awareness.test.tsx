import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("PR 8K VTT Token Awareness UI Control", () => {
  it("renders accessible Token Awareness select and dispatches set_awareness", async () => {
    const onVttAction = vi.fn(async () => ({ target_id: "npc_guard", awareness: "detected" }));
    const liveVtt: SessionSnapshot["vtt"] = {
      scene_map: {
        scene_id: "sc_aw",
        room_id: "room_aw",
        floor_id: "floor_0",
        scale: { width_cells: 6, height_cells: 6, cell_distance: 5, distance_unit: "ft" },
        tokens: {
          pc_hero: {
            entity_id: "pc_hero",
            perceived_name: "Aria",
            x: 1,
            y: 1,
            faction_disposition: "ally",
          },
          npc_guard: {
            entity_id: "npc_guard",
            perceived_name: "Watchman",
            x: 2,
            y: 1,
            faction_disposition: "hostile",
            awareness_badge: "unaware",
          },
        },
        walls: [],
        lights: [],
      },
      annotations: [],
      aoe_preview: {},
      fow_states: {
        "1,1": "visible",
        "2,1": "visible",
      },
      flow_state: { mode: "freeform", round_number: 1, turn_order: [] },
    };

    const { container } = render(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={false}
          lutTintColor="transparent"
          liveVtt={liveVtt}
          seatRole="gm"
          onVttAction={onVttAction}
        />
      </AccessibilityProvider>,
    );

    // Move cursor to cell (2,1) where Watchman stands
    fireEvent.click(screen.getByRole("gridcell", { name: /Cell 2,1/i }));
    const sel = await screen.findByLabelText(/Token Awareness \(Watchman\)/i);
    expect((sel as HTMLSelectElement).value).toBe("unaware");

    fireEvent.change(sel, { target: { value: "detected" } });
    await waitFor(() => {
      expect(onVttAction).toHaveBeenCalledWith("set_awareness", {
        observer_id: "pc_hero",
        target_id: "npc_guard",
        level: "detected",
      });
    });

    expect(await runWcagAudit(container)).toEqual([]);
  });
});
