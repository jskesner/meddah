import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import type { SessionSnapshot } from "../services/types.ts";

function makeSnapshot(withPreparable: boolean): SessionSnapshot {
  return {
    session_id: "sess_9a",
    campaign_id: "camp_9a",
    ruleset_id: "classic_d20_fantasy",
    world_time_seconds: 0,
    adventure: {
      module_id: "mod_9a",
      title: "Test",
      subtitle: "",
      outcome: "active",
      current_room: {
        room_id: "r1",
        name: "Room 1",
        floor_index: 0,
        z_stratum: "z0_surface",
        description: "Desc",
        exits: {},
        props: [],
        npcs: [],
      },
      rooms: [],
    },
    character: {
      entity_id: "pc_wiz",
      name: "Lyra",
      properties: { str_score: 8, int_score: 16 },
      pools: { hp: 7, spell_slots_1: 2 },
      pool_maxes: { hp: 7, spell_slots_1: 2 },
      conditions: [],
      tags: ["class:wizard", "spellcaster", "prepares_capabilities"],
      active_form_id: null,
      available_forms: [],
      active_disguise: null,
      disguise_presets: [],
      inventory: null,
      appearance: null,
      capabilities: [
        {
          action_id: "magic_missile",
          label: "Magic Missile",
          category: "power",
          pool_costs: { spell_slots_1: "1" },
          preparable: withPreparable,
          prepared: withPreparable,
          unlocked: true,
        },
        {
          action_id: "detect_magic",
          label: "Detect Magic",
          category: "power",
          pool_costs: { spell_slots_1: "1" },
          preparable: withPreparable,
          prepared: false,
          unlocked: true,
        },
      ],
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      prepared_actions: withPreparable ? ["magic_missile"] : [],
      preparation_limit: withPreparable ? 4 : null,
      audit_log: [],
      portrait_svg: "",
    },
    chronicle: [],
    bookmarks: [],
    vtt: null,
    director: null,
    quests: null,
    modules: [],
    safety: null,
    media: null,
    lobby: null,
    handouts: null,
    studios: null,
    timepiece: null,
  } as unknown as SessionSnapshot;
}

describe("PR 9A CapabilitiesDeck pool_costs & declarative preparation", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows live pool_costs uses and dispatches prepare_capabilities when toggled", async () => {
    const onSheetAction = vi.fn().mockResolvedValue({ ok: true });
    const { container } = render(
      <AccessibilityProvider>
        <CharacterWorkspace
          liveCharacter={makeSnapshot(true).character}
          seatRole="player"
          onSheetAction={onSheetAction}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByTestId("prepared-capabilities-summary").textContent).toContain("1 / 4");
    expect(screen.getAllByText(/Uses:\s*2\/2/).length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getByRole("button", { name: "Prepare (Detect Magic)" }));
    expect(onSheetAction).toHaveBeenCalledWith("prepare_capabilities", {
      toggle_action_id: "detect_magic",
    });

    const results = await axe.run(container);
    expect(results.violations).toEqual([]);
  });

  it("hides preparation chrome when no capabilities are preparable", () => {
    render(
      <AccessibilityProvider>
        <CharacterWorkspace
          liveCharacter={makeSnapshot(false).character}
          seatRole="player"
          onSheetAction={vi.fn()}
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByTestId("prepared-capabilities-summary")).toBeNull();
    expect(screen.queryByRole("button", { name: /Prepare \(/ })).toBeNull();
  });
});
