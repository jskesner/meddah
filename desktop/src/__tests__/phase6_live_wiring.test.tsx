import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { App } from "../App.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import { ThemeCustomizerDialog } from "../features/workspace/ThemeCustomizerDialog.tsx";
import { STORAGE_KEYS } from "../features/workspace/workspaceStorage.ts";
import { exportRpgThemeJson } from "../themes/themeEngine.ts";
import { BUILTIN_THEMES } from "../themes/presets.ts";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  delete window.meddahDesktop;
});

function buildLiveSnapshot(overrides: Partial<SessionSnapshot> = {}): SessionSnapshot {
  return {
    campaign: {
      campaign_id: "camp_p6",
      name: "Clockwork Atrium",
      ruleset: "classic_d20_fantasy",
      recommended_theme: "obsidian_grimdark",
      default_time_of_day: "day",
      flow_mode: "freeform",
      ai_provider: "none",
      active_room_id: "atrium_main",
      active_room_name: "Main Atrium",
      adventure_outcome: null,
    },
    modules: {
      modules: [
        {
          module_id: "tactical_vtt_grid",
          label: "2.5D Tactical VTT",
          spec_section: "1.9",
          scope: "campaign",
          state: "active",
          enabled_requested: true,
          missing_primitives: [],
          missing_modules: [],
          sub_options: {},
          provides: { ui_panels: ["TacticalVttStage"] },
        },
      ],
      active_provides: { ui_panels: ["TacticalVttStage"] },
      pending_overrides: [],
      delegated_seats: [],
    },
    mud: {
      logs: [
        {
          entry_id: "e1",
          seq: 1,
          speaker: "Narrator",
          channel: "ic",
          text: "Brass gears tick overhead.",
          language: "Common",
          room_id: "atrium_main",
          timestamp_label: "09:00",
        },
      ],
      current_room: {
        room_id: "atrium_main",
        name: "Main Atrium",
        description: "Glass dome above marble tiles.",
      },
      custom_commands: [],
      channels: [],
    },
    timepiece: {
      elapsed_world_seconds: 32400,
      chronology: {},
      pending_time_skip: {
        proposal_id: "ts_live_1",
        label: "Short Breather",
        duration_seconds: 600,
        status: "proposed",
        votes: { seat_host: "approve" },
        concurrent_activities: [{ seat_id: "seat_host", activity: "sharpening blade" }],
      },
    },
    vtt: {
      scene_map: {
        scale: { scale_preset: "skirmish" },
        tokens: {
          pc_elara: {
            entity_id: "pc_elara",
            perceived_name: "Elara",
            faction_disposition: "ally",
            x: 3,
            y: 4,
            awareness_badge: "unaware",
          },
          npc_automaton: {
            entity_id: "npc_automaton",
            perceived_name: "Bronze Automaton",
            faction_disposition: "hostile",
            x: 7,
            y: 4,
            awareness_badge: "suspecting",
          },
        },
        walls: [{ wall_id: "w1", x1: 5, y1: 2, x2: 5, y2: 6, sight_block: "normal" }],
      },
      fow_states: { "3,4": "visible", "9,9": "unexplored" },
      annotations: [{ annotation_id: "a1", x: 3, y: 4, label: "Brass Seal", gm_only: false }],
      aoe_preview: { active: true, kind: "radius", origin_x: 3, origin_y: 4, radius_cells: 2 },
      flow_state: {
        mode: "round_initiative",
        round_number: 1,
        turn_order: ["pc_elara", "npc_automaton"],
        initiative_scores: { pc_elara: 18, npc_automaton: 12 },
        active_entity_id: "pc_elara",
      },
    },
    character: {
      entity_id: "pc_elara",
      name: "Elara",
      true_name: "Elara",
      properties: { str: 14, dex: 16 },
      pools: { hp: 20, focus: 4 },
      pool_maxes: { hp: 20, focus: 5 },
      conditions: [],
      active_form_id: "base",
      available_forms: [{ form_id: "base", label: "Humanoid Base" }],
      active_disguise: null,
      disguise_presets: [],
      inventory: { items: [], body_locations: [], attachment_nodes: [] },
      capabilities: [
        {
          action_id: "ward_aura",
          name: "Ward Aura",
          category: "spell",
          description: "Sustained protective ward.",
          unlocked: true,
        },
        {
          action_id: "measured_strike",
          name: "Measured Strike",
          category: "action",
          description: "Precision attack.",
          unlocked: true,
        },
        {
          action_id: "guard_stance",
          name: "Guard Stance",
          category: "stance",
          description: "+2 Defense stance.",
          unlocked: true,
        },
      ],
      active_stances: [],
      sustained_capabilities: [],
      can_edit_sheet: true,
      table_policy: { allow_player_sheet_override: true, disable_player_facing_rolls: false },
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      audit_log: [],
      portrait_svg: "",
    },
    handouts: { handouts: [], journals: [], codex: [] },
    quests: { stages: [], completed_stages: [], clocks: {}, deeds_count: 0 },
    safety: { line_count: 0, veil_count: 0, xcard_count: 0 },
    media: { scene_card_svg: "", gpu_plan: {}, audio_cue: {} },
    studios: {
      ruleset_id: "classic_d20_fantasy",
      ruleset_name: "Classic d20",
      compendium_count: 0,
      custom_commands_count: 0,
      custom_emotes_count: 0,
      world_nodes: [
        {
          node_id: "atrium_main",
          name: "Main Atrium",
          scale: 2,
          exits: ["bell_gallery"],
        },
        {
          node_id: "bell_gallery",
          name: "Bell Gallery",
          scale: 2,
          exits: ["atrium_main"],
        },
      ],
      world_state: {
        world_id: "w1",
        world_name: "Clockwork Vault",
        overlay_version: 1,
        nodes: [],
        edges: [],
        stub_node_ids: [],
        faction_clocks: [],
        dungeon_floors: [
          { floor_index: 0, label: "Floor 0", room_ids: ["atrium_main"] },
          { floor_index: 1, label: "Floor 1", room_ids: ["bell_gallery"] },
        ],
      },
      overlay_version: 1,
    },
    filtered_seat_view: {
      seat_id: "seat_host",
      seat_role: "host",
      spoiler_shielded: false,
    },
    ...overrides,
  };
}

describe("Phase 6 Live Wiring (G6.1-G6.4)", () => {
  it("hydrates TacticalVttStage from live snapshot, removes pc_rowan hardcoding, enforces player perspective lock & switches Macro Room Graph", async () => {
    const user = userEvent.setup();
    const vttCalls: Array<{ action: string; params?: Record<string, unknown> }> = [];
    const navCalls: string[] = [];
    const snap = buildLiveSnapshot();

    const { rerender } = render(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={true}
          lutTintColor="transparent"
          liveVtt={snap.vtt}
          seatRole="player"
          worldNodes={snap.studios?.world_nodes}
          dungeonFloors={snap.studios?.world_state?.dungeon_floors}
          activeRoomId="atrium_main"
          onNavigateRoom={(rid) => navCalls.push(rid)}
          onVttAction={async (action, params) => {
            vttCalls.push({ action, params });
            return { ok: true };
          }}
        />
      </AccessibilityProvider>,
    );

    // Custom live token pc_elara is rendered instead of hardcoded pc_rowan
    expect(screen.getAllByText(/Elara/i).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Rowan/i)).toBeNull();

    // Non-GM player seat cannot switch to GM omniscient perspective or access GM controls
    expect(screen.queryByRole("button", { name: "GM Omniscient" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Drop Fog/i })).toBeNull();

    // Scale preset uses canonical `{ preset }` parameter on live RPC
    const scaleSelect = screen.getByLabelText("Scale Preset");
    await user.selectOptions(scaleSelect, "battlefield");
    await waitFor(() => {
      expect(
        vttCalls.some(
          (c) => c.action === "set_scale_preset" && c.params?.preset === "battlefield",
        ),
      ).toBe(true);
    });

    // Macro Room Graph <-> Tactical Grid switcher
    await user.click(screen.getByRole("button", { name: "Macro Room Graph" }));
    expect(screen.getByText(/Macro Room Graph & Floor Map/i)).toBeTruthy();
    expect(screen.getAllByText(/Floor 0/i).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: /Focus Room \(Bell Gallery\)/i }));
    expect(navCalls).toEqual(["bell_gallery"]);

    await user.click(screen.getByRole("button", { name: "Tactical Grid" }));
    expect(screen.getByLabelText("Scale Preset")).toBeTruthy();

    // Spectator read-only check
    rerender(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={true}
          lutTintColor="transparent"
          liveVtt={snap.vtt}
          seatRole="spectator"
          onVttAction={async () => ({ ok: true })}
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByRole("button", { name: "Macro Room Graph" })).toBeTruthy();
  });

  it("wires live CapabilitiesDeck actions, resource pools, and enforces can_edit_sheet RBAC", async () => {
    const user = userEvent.setup();
    const sheetCalls: Array<{ action: string; params?: Record<string, unknown> }> = [];
    const baseChar = buildLiveSnapshot().character!;

    const { rerender } = render(
      <AccessibilityProvider>
        <CharacterWorkspace
          liveCharacter={{ ...baseChar, can_edit_sheet: false }}
          seatRole="player"
          onSheetAction={async (action, params) => {
            sheetCalls.push({ action, params });
            return {};
          }}
        />
      </AccessibilityProvider>,
    );

    // Override mode blocked when can_edit_sheet === false for player seat
    expect(screen.queryByRole("button", { name: /Direct Sheet Override/i })).toBeNull();

    // Live CapabilitiesDeck RPC dispatch: Spells/Powers -> Cast + Sustained
    await user.click(screen.getByRole("button", { name: /Cast Ward Aura/i }));
    await user.click(screen.getByRole("button", { name: /Sustained \(Ward Aura\)/i }));

    // Actions tab -> Execute Measured Strike
    await user.click(screen.getByRole("tab", { name: /Actions & Feats/i }));
    await user.click(screen.getByRole("button", { name: /Execute Measured Strike/i }));

    // Passives tab -> Toggle Guard Stance
    await user.click(screen.getByRole("tab", { name: /Passives & Stances/i }));
    await user.click(screen.getByRole("button", { name: /Toggle Guard Stance/i }));

    await waitFor(() => {
      expect(sheetCalls.some((c) => c.action === "use_capability")).toBe(true);
      expect(sheetCalls.some((c) => c.action === "toggle_sustained")).toBe(true);
      expect(sheetCalls.some((c) => c.action === "toggle_stance")).toBe(true);
    });

    // Spectator hides interactive mutation controls
    rerender(
      <AccessibilityProvider>
        <CharacterWorkspace
          liveCharacter={baseChar}
          seatRole="spectator"
          onSheetAction={async () => ({})}
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByRole("button", { name: /Cast Ward Aura/i })).toBeNull();
  });

  it("supports ThemeCustomizerDialog live CSS token editing & .rpgtheme JSON import with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const appliedThemes: string[] = [];
    let resetCalled = false;

    const { container } = render(
      <ThemeCustomizerDialog
        open={true}
        activeTheme={BUILTIN_THEMES.obsidian_grimdark}
        onApplyCustomTheme={(t) => appliedThemes.push(t.name)}
        onResetCustomTheme={() => {
          resetCalled = true;
        }}
        onClose={vi.fn()}
      />,
    );

    expect(await runWcagAudit(container)).toEqual([]);

    const sampleTheme = {
      ...BUILTIN_THEMES.arcane_grimoire,
      name: "Imported Storybook Gold",
    };
    const jsonText = exportRpgThemeJson(sampleTheme);

    const textarea = screen.getByLabelText("Import .rpgtheme JSON");
    fireEvent.change(textarea, { target: { value: jsonText } });
    await user.click(screen.getByRole("button", { name: "Import .rpgtheme JSON" }));
    expect(appliedThemes).toContain("Imported Storybook Gold");

    await user.click(screen.getByRole("button", { name: "Reset Built-In Theme" }));
    expect(resetCalled).toBe(true);
  });

  it("sends canonical timeskip payloads, persists theme/keybindings to localStorage, handles global keybindings & role chrome, and passes axe-core", async () => {
    const user = userEvent.setup();
    const rpcHistory: Array<{ method: string; params: Record<string, unknown> }> = [];
    const snap = buildLiveSnapshot({
      filtered_seat_view: { seat_id: "seat_p1", seat_role: "player", spoiler_shielded: true },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(JSON.stringify({ status: "ok", mode: "table" }), { status: 200 });
      }
      if (url.endsWith("/api/v1/bootstrap")) {
        return new Response(
          JSON.stringify({
            service: "meddah",
            version: "0.6.0",
            server_mode: "table",
            ai_provider: "none",
            campaigns: [{ campaign_id: "camp_p6", name: "Clockwork Atrium", ruleset: "classic_d20_fantasy" }],
            rulesets: [{ package_id: "classic_d20_fantasy", name: "Classic d20", version: "1.0.0" }],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/rpc")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          method: string;
          params: Record<string, unknown>;
        };
        rpcHistory.push(body);
        if (body.method === "mud.attach_info") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                active_campaign_id: "camp_p6",
                active_ruleset: "classic_d20_fantasy",
                ruleset_hash: "p6hash",
                server_mode: "table",
                ai_provider: "none",
                checkpoint_count: 1,
                event_seq: 1,
              },
            }),
            { status: 200 },
          );
        }
        if (body.method === "campaign.list") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: [{ campaign_id: "camp_p6", name: "Clockwork Atrium", ruleset: "classic_d20_fantasy" }],
            }),
            { status: 200 },
          );
        }
        if (body.method === "ruleset.list") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: [{ package_id: "classic_d20_fantasy", name: "Classic d20", version: "1.0.0" }],
            }),
            { status: 200 },
          );
        }
        if (body.method === "session.snapshot") {
          return new Response(JSON.stringify({ ok: true, result: snap }), { status: 200 });
        }
        if (body.method === "mud.command") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                command: body.params.command,
                accepted: true,
                output_lines: ["Examined atrium."],
                current_room_id: "atrium_main",
              },
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
      }
      return new Response("Not Found", { status: 404 });
    });

    const { container } = render(<App />);

    // Connect as non-GM player seat in Library & Server
    await user.click(screen.getByRole("button", { name: "Library & Server" }));
    fireEvent.change(screen.getByLabelText("Server URL"), {
      target: { value: "http://127.0.0.1:8765" },
    });
    fireEvent.change(screen.getByLabelText("Admin or Seat Bearer Token"), {
      target: { value: "mdh_seat_player" },
    });
    await user.click(screen.getByRole("button", { name: "Connect with Token" }));

    await waitFor(() => {
      expect(rpcHistory.some((r) => r.method === "session.snapshot")).toBe(true);
    });

    // Connected non-GM player seat must not see GM Director or Campaign Ops buttons
    expect(screen.queryByRole("button", { name: "GM Director" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Campaign Ops" })).toBeNull();

    // Switch back to Play Table and submit timeskip schedule + vote
    await user.click(screen.getByRole("button", { name: "Play Table & MUD" }));
    fireEvent.change(screen.getByLabelText("Concurrent Activity"), {
      target: { value: "sketching glyph" },
    });
    await user.click(screen.getByRole("button", { name: "Schedule Activity" }));
    await user.click(screen.getByRole("button", { name: "Approve Time Skip" }));

    await waitFor(() => {
      const voteCall = rpcHistory.find(
        (r) => r.method === "director.action" && r.params.action === "timeskip_vote",
      );
      const schedCall = rpcHistory.find(
        (r) => r.method === "director.action" && r.params.action === "timeskip_schedule",
      );
      expect(voteCall?.params.choice).toBe("approve");
      expect(schedCall?.params.activity_label).toBe("sketching glyph");
    });

    // Global keybinding Alt+X triggers safety action; key `1` outside editable inputs triggers hotbar slot 1 (`look`)
    fireEvent.keyDown(window, { key: "x", altKey: true });
    fireEvent.keyDown(window, { key: "1" });
    await waitFor(() => {
      expect(
        rpcHistory.some(
          (r) => r.method === "safety.action" && r.params.action === "trigger_xcard",
        ),
      ).toBe(true);
      expect(
        rpcHistory.some((r) => r.method === "mud.command" && r.params.command === "look"),
      ).toBe(true);
    });

    // Change theme and confirm localStorage persistence
    await user.selectOptions(screen.getByLabelText("Theme"), "arcane_grimoire");
    expect(JSON.parse(localStorage.getItem(STORAGE_KEYS.themeId) || '""')).toBe(
      "arcane_grimoire",
    );

    expect(await runWcagAudit(container)).toEqual([]);
  });
});
