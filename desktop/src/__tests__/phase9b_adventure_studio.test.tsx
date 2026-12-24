import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { LibraryAndServerHub } from "../features/hub/LibraryAndServerHub.tsx";
import { AdventureModuleStudio } from "../features/studios/AdventureModuleStudio.tsx";
import { QuestAndCampaignPlannerPanel } from "../features/studios/QuestAndCampaignPlannerPanel.tsx";
import { MeddahSessionProvider } from "../services/MeddahSessionContext.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("PR 9B GUI Adventure Module Authoring Studio", () => {
  it("supports full pre-game authoring, VTT stage, compendium cloning, threat estimate, quests, clues, linting, saving & WCAG", async () => {
    const rpcCalls: Array<{ method: string; params: Record<string, unknown> }> = [];
    const onLibraryRpc = vi.fn(
      async (method: string, params: Record<string, unknown> = {}): Promise<unknown> => {
        rpcCalls.push({ method, params });
        if (method === "adventure.list") {
          return [
            {
              module_id: "existing_mod",
              title: "Existing Watchtower",
              subtitle: "Sample",
              ruleset_id: "synth_rs",
              source: "user",
              room_count: 2,
              npc_count: 1,
              item_count: 1,
              quest_count: 1,
            },
          ];
        }
        if (method === "adventure.ruleset_context") {
          return {
            ruleset_id: "synth_rs",
            ruleset_name: "Synthetic Ruleset",
            actions: [
              {
                action_id: "inspect",
                label: "Inspect",
                category: "exploration",
                resolution_id: "r1",
                tiers: ["fail", "partial", "full"],
              },
            ],
            resource_pools: [{ pool_id: "vitality", label: "Vitality" }],
            conditions: [],
            archetypes: [{ step_id: "s1", option_id: "scout", label: "Trail Scout" }],
            compendium_entries: [
              {
                entry_id: "c_sentinel",
                name: "Stone Sentinel",
                category: "creature",
                summary: "Basalt guardian.",
                structured_data: {},
              },
              {
                entry_id: "i_flare",
                name: "Signal Flare",
                category: "item",
                summary: "Bright flare.",
                structured_data: {},
              },
            ],
          };
        }
        if (method === "adventure.estimate_threat") {
          return {
            rating: "balanced",
            ratio: 0.72,
            summary: "Threat tier 'balanced' (ratio 0.72).",
          };
        }
        if (method === "adventure.lint") {
          return {
            valid: true,
            diagnostics: [],
            summary: { rooms: 2, reachable_rooms: 2, npcs: 1, items: 1, revelations: 1 },
          };
        }
        if (method === "adventure.save") {
          return {
            module_id: String((params.adventure as { module_id?: string })?.module_id ?? "saved"),
            path: "/tmp/saved.adventure.json",
            lint: {
              valid: true,
              diagnostics: [],
              summary: { rooms: 2, reachable_rooms: 2, npcs: 1, items: 1, revelations: 1 },
            },
            applied_to_active_session: false,
          };
        }
        return {};
      },
    );

    const typedRpc = async <T = Record<string, unknown>>(
      method: string,
      params?: Record<string, unknown>,
    ): Promise<T> => (await onLibraryRpc(method, params)) as T;

    const { container } = render(
      <AdventureModuleStudio
        availableRulesets={[
          {
            package_id: "synth_rs",
            name: "Synthetic Ruleset",
            version: "0.1.0",
            ruleset_hash: "hash_synth",
            path: "/tmp/synth_rs.json",
          },
        ]}
        activeSessionMode={false}
        onLibraryRpc={typedRpc}
      />,
    );

    await waitFor(() => {
      expect(rpcCalls.some((c) => c.method === "adventure.ruleset_context")).toBe(true);
    });

    // Overview & Default PC
    fireEvent.change(screen.getByLabelText("Adventure Title"), {
      target: { value: "Ridge Outpost" },
    });
    fireEvent.change(screen.getByLabelText("Default PC Name"), {
      target: { value: "Kira Vance" },
    });

    // Rooms, Props, Gates & 2.5D VTT Stage
    fireEvent.click(screen.getByRole("tab", { name: "Rooms, Props, Gates & 2.5D VTT Stage" }));
    fireEvent.change(screen.getByLabelText("New Room Name"), {
      target: { value: "Beacon Vault" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Room" }));
    fireEvent.change(screen.getByLabelText("New Prop Name"), {
      target: { value: "Guard Desk" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Prop" }));
    fireEvent.click(screen.getByRole("button", { name: "Enable 2.5D VTT Map" }));
    fireEvent.click(screen.getByRole("button", { name: "Add Wall Segment" }));
    fireEvent.click(screen.getByRole("button", { name: "Add Light Source" }));
    expect(screen.getByTestId("vtt-stage-badge").textContent).toContain("1 walls · 1 lights");

    // Cast, Items & Compendium Encounters
    fireEvent.click(screen.getByRole("tab", { name: "Cast, Items & Compendium Encounters" }));
    fireEvent.click(screen.getByRole("button", { name: "Clone Stone Sentinel" }));
    fireEvent.click(screen.getByRole("button", { name: "Clone Signal Flare" }));
    fireEvent.click(screen.getByRole("button", { name: "Estimate Encounter Threat" }));
    await waitFor(() => {
      expect(screen.getByTestId("adv-threat-summary").textContent).toContain("balanced");
    });

    // Quests, 3-Clue Matrix, Fronts & Handouts
    fireEvent.click(
      screen.getByRole("tab", { name: "Quests, 3-Clue Matrix, Fronts & Handouts" }),
    );
    fireEvent.change(screen.getByLabelText("New Quest Title"), {
      target: { value: "Relight Beacon" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Quest Graph" }));
    fireEvent.change(screen.getByLabelText("New Stage Title"), {
      target: { value: "Confront Sentinel" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Quest Stage" }));
    fireEvent.change(screen.getByLabelText("New Revelation Title"), {
      target: { value: "Who Sabotaged the Mirror" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Revelation" }));
    fireEvent.change(screen.getByLabelText("Clue Label"), {
      target: { value: "Cracked lens log" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Clue Source" }));

    // Run linter & save
    fireEvent.click(screen.getByRole("button", { name: "Run Consistency Linter" }));
    await waitFor(() => {
      expect(screen.getByTestId("adventure-lint-report").textContent).toContain("VALID");
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Adventure Module" }));
    await waitFor(() => {
      expect(rpcCalls.some((c) => c.method === "adventure.save")).toBe(true);
    });
    const saveCall = rpcCalls.find((c) => c.method === "adventure.save");
    const savedDoc = saveCall?.params.adventure as {
      title: string;
      pc_name: string;
      rooms: unknown[];
      npcs: unknown[];
      items: unknown[];
      quest_graphs: unknown[];
    };
    expect(savedDoc.title).toBe("Ridge Outpost");
    expect(savedDoc.pc_name).toBe("Kira Vance");
    expect(savedDoc.rooms.length).toBe(2);
    expect(savedDoc.npcs.length).toBe(1);
    expect(savedDoc.items.length).toBe(1);
    expect(savedDoc.quest_graphs.length).toBe(1);

    await runWcagAudit(container);
  });

  it("renders multiple revelations in QuestAndCampaignPlannerPanel and dispatches upsert actions", async () => {
    const onDirectorAction = vi.fn(async () => ({}));
    const liveDirector = {
      campaign_plan: { structure_mode: "serialized_acts", episodes: {}, front_threats: {} },
      clue_matrix: {
        matrix_id: "m1",
        title: "Case Matrix",
        revelations: {
          rev_one: {
            revelation_id: "rev_one",
            title: "First Revelation",
            clue_sources: [
              { source_id: "s1", kind: "rumor", label: "Clue A", discovered: false },
            ],
          },
          rev_two: {
            revelation_id: "rev_two",
            title: "Second Revelation",
            clue_sources: [
              { source_id: "s2", kind: "item", label: "Clue B", discovered: false },
            ],
          },
        },
      },
    } as unknown as SessionSnapshot["director"];

    render(
      <QuestAndCampaignPlannerPanel
        liveDirector={liveDirector}
        liveQuests={null}
        onDirectorAction={onDirectorAction}
      />,
    );

    expect(screen.getAllByText(/First Revelation/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Second Revelation/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Warning: <3 clue sources/).length).toBe(2);

    fireEvent.change(screen.getByLabelText("New Revelation Title"), {
      target: { value: "Third Revelation" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Revelation" }));
    expect(onDirectorAction).toHaveBeenCalledWith("clue_upsert_revelation", {
      revelation_id: "rev_third_revelation",
      title: "Third Revelation",
    });

    fireEvent.change(screen.getByLabelText("New Branching Quest Title"), {
      target: { value: "Find the Cipher" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Branching Quest" }));
    expect(onDirectorAction).toHaveBeenCalledWith(
      "quest_graph_upsert",
      expect.objectContaining({
        quest_graph: expect.objectContaining({
          quest_id: "quest_find_the_cipher",
          title: "Find the Cipher",
        }),
      }),
    );
  });

  it("exposes Adventure Module Studio tab and Adventure Module selector in LibraryAndServerHub", () => {
    render(
      <AccessibilityProvider>
        <MeddahSessionProvider>
          <LibraryAndServerHub />
        </MeddahSessionProvider>
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("tab", { name: "Campaigns & Sessions" }));
    expect(screen.getByLabelText("Adventure Module")).toBeTruthy();
    const tab = screen.getByRole("tab", { name: "Adventure Module Studio" });
    fireEvent.click(tab);
    expect(screen.getByRole("heading", { name: "Adventure Module Authoring Studio" })).toBeTruthy();
  });
});
