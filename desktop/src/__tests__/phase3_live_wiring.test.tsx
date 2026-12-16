import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { WorldAndDirectorStudio } from "../features/studios/WorldAndDirectorStudio.tsx";
import { CampaignOpsDrawer } from "../features/workspace/CampaignOpsDrawer.tsx";
import { TimepieceWidget } from "../features/workspace/TimepieceWidget.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("Phase 3 Live Wiring: Chronology HUD, Server Chronicle, Campaign Ops & Living World Studio", () => {
  it("renders TimepieceWidget with live chronology, moon, weather, festivals & style with 0 WCAG violations", async () => {
    const { container } = render(
      <TimepieceWidget
        skin="pocket_watch"
        elapsedWorldSeconds={14 * 86400 + 7 * 3600}
        timeOfDay="dusk"
        highContrast={false}
        chronology={{
          year: 100,
          month_name: "Mistwatch",
          day_of_month: 15,
          season_name: "Autumn",
          weather_state: "rain",
          time_band: "dusk",
          moon_phases: { luna: "full" },
          cyclical_states: { tide: "high_tide" },
          active_festivals: ["Lantern Vigil"],
          timepiece_style: "brass_chronometer",
        }}
        onProposeQuickSkip={vi.fn()}
      />,
    );

    const readout = screen.getByTestId("timepiece-chronology-hud");
    expect(readout.textContent).toContain("Autumn");
    expect(readout.textContent).toContain("rain");
    expect(readout.textContent).toContain("luna=full");
    expect(readout.textContent).toContain("tide=high_tide");
    expect(readout.textContent).toContain("Lantern Vigil");
    expect(readout.textContent).toContain("brass_chronometer");
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires MudTerminal server-side FTS5 search, Chronicle export & persistent bookmarks", async () => {
    const user = userEvent.setup();
    const handoutCalls: Array<{ action: string; params?: Record<string, unknown> }> = [];
    const onToggleBookmark = vi.fn();

    const mockHandoutAction = vi.fn(async (action: string, params?: Record<string, unknown>) => {
      handoutCalls.push({ action, params });
      if (action === "search_chronicle") {
        return { entries: [{ log_id: "log_1", speaker_name: "Narrator", text: "Lantern glow" }] };
      }
      if (action === "export_chronicle") {
        return { format: "markdown", content: "# Server FoW Chronicle\n- Lantern glow\n" };
      }
      if (action === "add_bookmark") {
        return { bookmark: { bookmark_id: "bm_1", log_id: "log_1", tag: "highlight", seat_id: "seat_host" } };
      }
      return {};
    });

    const { container } = render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[
            {
              id: "log_1",
              seq: 1,
              channel: "ic",
              speaker: "Narrator",
              roomId: "sandbox_origin",
              text: "Lantern light flickers across the archway.",
              timestampLabel: "Day 1 08:00",
              bookmarked: false,
            },
          ]}
          hotbarSlots={[]}
          timeSkip={null}
          onHandoutAction={mockHandoutAction}
          onSubmitCommand={vi.fn()}
          onToggleBookmark={onToggleBookmark}
          onVoteTimeSkip={vi.fn()}
          onScheduleConcurrent={vi.fn()}
        />
      </AccessibilityProvider>,
    );

    await user.type(screen.getByLabelText("Search Log"), "Lantern");
    await user.click(screen.getByRole("button", { name: "Search FTS5 Chronicle" }));
    await waitFor(() =>
      expect(handoutCalls.some((c) => c.action === "search_chronicle")).toBe(true),
    );

    await user.click(screen.getByRole("button", { name: "Export Chronicle" }));
    expect(screen.getByRole("region", { name: "Exported Chronicle" }).textContent).toContain(
      "Server FoW Chronicle",
    );

    await user.click(screen.getByRole("button", { name: "Bookmark entry from Narrator" }));
    expect(onToggleBookmark).toHaveBeenCalledWith("log_1");
    expect(handoutCalls.find((c) => c.action === "add_bookmark")?.params).toMatchObject({
      log_id: "log_1",
    });

    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires CampaignOpsDrawer timeline fork/switch/recovery, wrap-up recap, budget & .rpg* packages", async () => {
    const user = userEvent.setup();
    const rpcCalls: string[] = [];

    const mockRpc = vi.fn(async (method: string) => {
      rpcCalls.push(method);
      if (method === "session.wrap_up") {
        return { recap: "# Session Recap\n- Explored sanctum\n" };
      }
      return {};
    });

    const { container } = render(
      <CampaignOpsDrawer
        open={true}
        campaignId="p3_camp"
        rulesetId="p3_rules"
        timeline={{
          active_branch_id: "main",
          branches: [
            { branch_id: "main", label: "Primary Timeline", head_event_seq: 3 },
            { branch_id: "alt", label: "Detour", head_event_seq: 2 },
          ],
          recovery_report: { verified: true, repaired: false, detail: "Replay OK" },
        }}
        lifecycle={{
          reports: [{ session_id: "sess_01", checkpoint_id: "cp_01" }],
        }}
        usage={{
          summary: {
            total_calls: 2,
            total_prompt_tokens: 150,
            total_completion_tokens: 40,
            total_cost_usd: 0.0125,
          },
          budget: { campaign_cap_usd: 5.0 },
        }}
        onCallRpc={mockRpc as never}
        onRefreshSnapshot={vi.fn(async () => {})}
        onClose={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Fork Timeline Branch" }));
    await user.click(screen.getByRole("button", { name: "Switch to alt" }));
    await user.click(screen.getByRole("button", { name: "Verify WAL Recovery" }));
    await user.click(screen.getByRole("button", { name: "Wrap Up & Compile Recap" }));
    await user.click(screen.getByRole("button", { name: "Save Usage Budget" }));
    await user.click(screen.getByRole("button", { name: "Export .rpgcampaign" }));
    await user.click(screen.getByRole("button", { name: "Export .rpgworld" }));
    await user.click(screen.getByRole("button", { name: "Export .rpgrules" }));

    expect(rpcCalls).toEqual(
      expect.arrayContaining([
        "timeline.fork",
        "timeline.switch",
        "timeline.verify_recovery",
        "session.wrap_up",
        "usage.set_budget",
        "package.export_campaign",
        "package.export_world",
        "package.export_ruleset",
      ]),
    );
    expect(screen.getByRole("region", { name: "Compiled Session Recap" }).textContent).toContain(
      "Explored sanctum",
    );
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires WorldLivingToolsPanel inside WorldAndDirectorStudio with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const studioActions: string[] = [];

    const worldState: NonNullable<SessionSnapshot["studios"]>["world_state"] = {
      world_id: "world_1",
      world_name: "Frontier",
      overlay_version: 1,
      nodes: [
        {
          node_id: "sandbox_origin",
          name: "Sandbox Origin",
          scale: 4,
          world_z_stratum: "z0_surface",
          exposure_type: "outdoor",
          is_stub: false,
          provenance: "base_template",
        },
      ],
      edges: [
        {
          edge_id: "edge_1",
          from_node_id: "sandbox_origin",
          to_node_id: "east_stub",
          direction_label: "east",
          locked: false,
          key_item_id: null,
        },
      ],
      stub_node_ids: ["east_stub"],
      faction_clocks: [
        {
          clock_id: "watch_patrol",
          faction_id: "watch",
          label: "Watch Patrol",
          segments: 6,
          current_value: 1,
          completed: false,
        },
      ],
    };

    const mockStudioAction = vi.fn(async (action: string) => {
      studioActions.push(action);
      if (action === "world_estimate_and_deploy_encounter") {
        return { threat: { rating: "balanced", summary: "Threat tier 'balanced' (ratio 0.60)." } };
      }
      return {};
    });

    const { container } = render(
      <WorldAndDirectorStudio
        liveStudios={{
          ruleset_id: "universal",
          ruleset_name: "Universal",
          compendium_count: 1,
          custom_commands_count: 0,
          custom_emotes_count: 0,
          world_nodes: [],
          overlay_version: 1,
          world_state: worldState,
        }}
        onStudioAction={mockStudioAction}
        onLibraryRpc={vi.fn(async () => ({ archive_path: "/tmp/w.rpgworld" })) as never}
      />,
    );

    await user.click(screen.getByRole("tab", { name: "Living World, Clocks & Encounters" }));
    await user.click(screen.getByRole("button", { name: "Add Seed Pin (Stub)" }));
    await user.click(screen.getByRole("button", { name: "Expand Stub (east_stub)" }));
    await user.click(screen.getByRole("button", { name: "Apply Ontology & Gate" }));
    await user.click(screen.getByRole("button", { name: "Stamp Settlement" }));
    await user.click(screen.getByRole("button", { name: "Add Faction Clock" }));
    await user.click(screen.getByRole("button", { name: "Tick Clock (watch_patrol)" }));
    await user.click(screen.getByRole("button", { name: "Estimate Threat Tier" }));
    await user.click(screen.getByRole("button", { name: "Deploy Encounter to Current Room" }));
    await user.click(screen.getByRole("button", { name: "Export .rpgworld Package" }));

    expect(studioActions).toEqual(
      expect.arrayContaining([
        "world_add_seed_pin",
        "world_expand_stub",
        "world_update_ontology_and_edge",
        "world_stamp_settlement",
        "world_upsert_faction_clock",
        "world_tick_faction_clock",
        "world_estimate_and_deploy_encounter",
      ]),
    );
    expect(screen.getByTestId("encounter-threat-summary").textContent).toContain("balanced");
    expect(await runWcagAudit(container)).toEqual([]);
  });
});
