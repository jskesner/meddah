import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import sidecarManager from "../../electron/sidecarManager.cjs";
import { App } from "../App.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  delete window.meddahDesktop;
});

function buildMockSnapshot(campaignId: string, rulesetId: string): SessionSnapshot {
  return {
    campaign: {
      campaign_id: campaignId,
      name: "Custom Story Chronicle",
      ruleset: rulesetId,
      recommended_theme: "obsidian_grimdark",
      default_time_of_day: "night",
      flow_mode: "freeform",
      ai_provider: "none",
      active_room_id: "harbor_pier",
      active_room_name: "Harbor Pier",
      adventure_outcome: null,
    },
    mud: {
      logs: [
        {
          entry_id: "live_1",
          seq: 1,
          speaker: "Narrator",
          channel: "ic",
          text: "Fog curls along Harbor Pier.",
          language: "Common",
          room_id: "harbor_pier",
          timestamp_label: "00:01",
        },
      ],
      current_room: {
        room_id: "harbor_pier",
        name: "Harbor Pier",
        description: "Salt-crusted timbers over dark water.",
      },
      custom_commands: [],
      channels: [],
    },
    timepiece: {
      elapsed_world_seconds: 86400 + 3600,
      chronology: {},
      pending_time_skip: null,
    },
    vtt: {
      scene_map: {},
      fow_states: { "1,2": "visible" },
      annotations: [{ annotation_id: "a1", x: 1, y: 2, label: "Pier Lantern", gm_only: false }],
      aoe_preview: {},
      flow_state: {},
    },
    character: {
      entity_id: "pc_lead",
      name: "Vesper",
      true_name: "Vesper",
      properties: { str: 14 },
      pools: { hp: 18 },
      pool_maxes: { hp: 18 },
      conditions: [],
      active_form_id: "base",
      available_forms: [{ form_id: "base", label: "Humanoid Base" }],
      active_disguise: null,
      disguise_presets: [],
      inventory: null,
      capabilities: [],
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      audit_log: [{ action: "INIT", detail: "Loaded Vesper" }],
      portrait_svg: "<svg></svg>",
    },
    handouts: {
      handouts: [{ handout_id: "h1", title: "Dock Pass", body: "Signed by harbor master." }],
      journals: [{ entry_id: "j1", visibility: "party", title: "Arrival Note", body: "Inspect crates." }],
      codex: [{ entry_id: "c1", title: "Harbor Master", category: "NPC", discovered: false, summary: "Secret ledger keeper." }],
    },
    quests: {
      stages: [{ stage_id: "q1", title: "Search Pier" }],
      completed_stages: [],
      clocks: {},
      deeds_count: 1,
    },
    safety: { line_count: 0, veil_count: 0, xcard_count: 0 },
    media: {
      scene_card_svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>',
      gpu_plan: {},
      audio_cue: {},
    },
    studios: {
      ruleset_id: rulesetId,
      ruleset_name: "Custom Story Rules",
      compendium_count: 3,
      custom_commands_count: 0,
      custom_emotes_count: 0,
      world_nodes: [{ node_id: "harbor_pier", name: "Harbor Pier", z_stratum: "Z0" }],
      overlay_version: 0,
    },
    filtered_seat_view: {
      seat_id: "seat_host",
      seat_role: "gm",
      spoiler_shielded: false,
    },
  };
}

describe("Live Backend Bridge, Sidecar Manager & Generic Library Hub", () => {
  it("builds CLI-parity serve args for Solo vs Host Multiplayer in sidecarManager.cjs", () => {
    const solo = sidecarManager.buildServeArgs({
      launchMode: "solo",
      dataDir: "/tmp/meddah-data",
      port: 8877,
      aiProvider: "none",
    });
    expect(solo.host).toBe("127.0.0.1");
    expect(solo.args).toContain("127.0.0.1");
    expect(solo.args).toContain("8877");
    expect(solo.args).toContain("--serve-web-client");

    const host = sidecarManager.buildServeArgs({
      launchMode: "host_multiplayer",
      serverMode: "guild-server",
      dataDir: "/tmp/meddah-data",
      aiProvider: "ollama",
    });
    expect(host.host).toBe("0.0.0.0");
    expect(host.serverMode).toBe("guild-server");
    expect(host.args).toContain("0.0.0.0");
    expect(host.args).toContain("guild-server");
    expect(host.args).toContain("ollama");

    const py = sidecarManager.resolvePythonBinary("/nonexistent/repo", {
      MEDDAH_PYTHON_BIN: "/custom/venv/python",
    });
    expect(py).toBe("/custom/venv/python");
  });

  it("wires Solo Launch, dynamic campaign/ruleset loading, live snapshot hydration, RPCs & WCAG 2.2 AA", async () => {
    let activeCid: string | null = null;
    const rpcCalls: Array<{ method: string; params: Record<string, unknown> }> = [];
    const rulesets = [
      {
        package_id: "homebrew_2d6",
        name: "Homebrew 2d6 Rules",
        version: "1.0.0",
        ruleset_hash: "abc123def456",
        path: "/tmp/homebrew.json",
      },
    ];
    const campaigns = [
      {
        campaign_id: "existing_table",
        name: "Existing Table",
        ruleset: "homebrew_2d6",
        ruleset_hash: "abc123def456",
        description: "",
      },
    ];
    let snapshot = buildMockSnapshot("existing_table", "homebrew_2d6");

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(
          JSON.stringify({ status: "ok", version: "0.6.0", mode: "table", ai_provider: "none" }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/rpc")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          method: string;
          params: Record<string, unknown>;
        };
        rpcCalls.push(body);
        let result: unknown = {};
        if (body.method === "mud.attach_info") {
          result = {
            active_campaign_id: activeCid,
            active_ruleset: activeCid ? "homebrew_2d6" : null,
            ruleset_hash: activeCid ? "abc123def456" : null,
            server_mode: "table",
            ai_provider: "none",
            checkpoint_count: 1,
            event_seq: 1,
          };
        } else if (body.method === "campaign.list") {
          result = campaigns;
        } else if (body.method === "ruleset.list") {
          result = rulesets;
        } else if (body.method === "lobby.status") {
          result = {
            connection: {
              tier: "local_lan",
              bind_host: "0.0.0.0",
              port: 8765,
              tls_enabled: false,
              tunnel_provider: "none",
              public_url: null,
              require_waiting_room: true,
              spectator_cap: 0,
              spectator_delay_seconds: 0,
            },
            policy: {
              disable_player_facing_rolls: false,
              allow_player_sheet_override: false,
              pvp_covert_policy: "disabled",
              spectator_can_view_sheets: false,
            },
            invites: [],
            seats: [{ seat_id: "seat_host", display_name: "Host", role: "host" }],
            waiting_room: [
              {
                request_id: "req_1",
                display_name: "Guest Lyra",
                invite_code: "RPG-1111-2222",
                seat_role: "player",
                status: "pending",
              },
            ],
          };
        } else if (body.method === "system.gpu_check") {
          result = {
            gpu_report: { recommended_tier: "tier_a" },
            allocation_plan: {
              hardware_tier: "tier_a",
              default_image_backend: "deterministic_svg",
              default_tts_backend: "retro_blip",
            },
          };
        } else if (body.method === "campaign.create") {
          const cid = String(body.params.campaign_id);
          const created = {
            campaign_id: cid,
            name: String(body.params.name),
            ruleset: String(body.params.ruleset),
            ruleset_hash: "abc123def456",
            description: "",
          };
          campaigns.push(created);
          result = created;
        } else if (body.method === "session.start") {
          activeCid = String(body.params.campaign_id);
          snapshot = buildMockSnapshot(activeCid, "homebrew_2d6");
          result = { active_campaign_id: activeCid };
        } else if (body.method === "session.snapshot") {
          result = snapshot;
        } else if (body.method === "mud.command") {
          snapshot = {
            ...snapshot,
            mud: {
              ...snapshot.mud,
              logs: [
                ...snapshot.mud.logs,
                {
                  entry_id: "live_2",
                  seq: 2,
                  speaker: "Narrator",
                  channel: "ic",
                  text: `Executed ${String(body.params.command)} at Harbor Pier.`,
                  language: "Common",
                  room_id: "harbor_pier",
                  timestamp_label: "00:02",
                },
              ],
            },
          };
          result = {
            command: String(body.params.command),
            accepted: true,
            output_lines: [`Executed ${String(body.params.command)}`],
            current_room_id: "harbor_pier",
          };
        } else if (body.method === "lobby.create_invite") {
          result = {
            invite: {
              invite_code: "RPG-9999-8888",
              seat_role: "player",
              single_use: false,
              max_uses: 1,
              uses: 0,
              revoked: false,
            },
            connection_descriptor: {
              join_url: "https://table.example.test/?code=RPG-9999-8888",
            },
          };
        } else if (body.method === "lobby.approve_request") {
          result = { seat_token: "mdh_seat_approved_123" };
        } else if (body.method === "admin.rotate_token") {
          result = { admin_token: "mdh_adm_rotated_xyz" };
        }
        return new Response(JSON.stringify({ ok: true, result }), { status: 200 });
      }
      return new Response("Not Found", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    window.meddahDesktop = {
      shellKind: "electron",
      platform: "linux",
      sidecar: {
        start: vi.fn(async (opts) => ({
          running: true,
          url: "http://127.0.0.1:8765",
          bindHost: opts.host || "127.0.0.1",
          port: 8765,
          adminToken: "mdh_adm_test_123",
          pid: 4242,
          launchMode: opts.launchMode,
          serverMode: opts.serverMode || "table",
          aiProvider: opts.aiProvider || "none",
          dataDir: "/tmp/meddah",
          logs: ["Started Meddah server on http://127.0.0.1:8765"],
        })),
        stop: vi.fn(async () => ({ running: false, logs: [] })),
        status: vi.fn(async () => ({
          running: true,
          url: "http://127.0.0.1:8765",
          bindHost: "127.0.0.1",
          port: 8765,
          adminToken: "mdh_adm_test_123",
          pid: 4242,
          launchMode: "solo",
          serverMode: "table",
          aiProvider: "none",
          dataDir: "/tmp/meddah",
          logs: [],
        })),
      },
    };

    const { container } = render(<App />);

    // Open Library & Server Hub
    fireEvent.click(screen.getByRole("button", { name: "Library & Server" }));

    // Ensure zero hardcoded demo-switcher buttons exist in Library & Server Hub
    expect(screen.queryByRole("button", { name: /Ashfall Demo/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Devil.*Reef Demo/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Clockwork Train Demo/i })).toBeNull();

    // WCAG check on Tab 1: Launch & Connect
    expect(await runWcagAudit(container)).toEqual([]);

    // Launch Solo Mode sidecar -> connects and fetches campaign/ruleset libraries dynamically
    fireEvent.click(screen.getByRole("button", { name: "Launch Solo Mode" }));
    await waitFor(() => {
      expect(screen.getByText("Connection: connected")).toBeTruthy();
    });

    // Switch to Campaigns & Sessions -> create and start a campaign dynamically
    fireEvent.click(screen.getByRole("tab", { name: "Campaigns & Sessions" }));
    expect(await runWcagAudit(container)).toEqual([]);

    fireEvent.change(screen.getByLabelText("Campaign ID"), { target: { value: "live_saga" } });
    fireEvent.change(screen.getByLabelText("Campaign Title"), { target: { value: "Live Saga" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Campaign" }));
    await waitFor(() => {
      expect(screen.getByText("Live Saga")).toBeTruthy();
    });

    const startButtons = screen.getAllByRole("button", { name: "Start Session" });
    fireEvent.click(startButtons[startButtons.length - 1]);
    await waitFor(() => {
      expect(screen.getByText("Active Campaign: live_saga")).toBeTruthy();
    });

    // Live Play Table MUD command dispatch
    fireEvent.click(screen.getByRole("button", { name: "Play Table & MUD" }));
    expect(screen.getByText(/Fog curls along Harbor Pier/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("MUD Command"), { target: { value: "search crate" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => {
      expect(screen.getByText(/Executed search crate at Harbor Pier/)).toBeTruthy();
    });

    // Fire VTT, Sheet, Safety & Studio actions via RPC
    fireEvent.click(screen.getByRole("button", { name: "Trigger X-Card Pause" }));
    fireEvent.click(screen.getByRole("button", { name: "2.5D Tactical VTT" }));
    fireEvent.click(screen.getByRole("button", { name: "Crypt Door Open" }));
    fireEvent.click(screen.getByRole("button", { name: "Character Sheet" }));
    fireEvent.click(screen.getByRole("button", { name: "Bypass Player Rolls" }));
    fireEvent.click(screen.getByRole("button", { name: "Ruleset & World Studios" }));
    fireEvent.click(screen.getByRole("tab", { name: "World, Dungeon, NPC, Oracle & Linter Studio" }));
    fireEvent.click(screen.getByRole("button", { name: "Bake to Base Template" }));

    // Switch back to Hub -> Rulesets Library + Multiplayer Lobby & Admin WCAG checks
    fireEvent.click(screen.getByRole("button", { name: "Library & Server" }));
    fireEvent.click(screen.getByRole("tab", { name: "Rulesets Library" }));
    expect(await runWcagAudit(container)).toEqual([]);

    fireEvent.click(screen.getByRole("tab", { name: "Multiplayer Lobby & Admin" }));
    expect(await runWcagAudit(container)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Create Invite Code" }));
    await waitFor(() => {
      expect(screen.getByText(/Code: RPG-9999-8888/)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(screen.getByText("mdh_seat_approved_123")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Rotate Admin Token" }));
    await waitFor(() => {
      expect(rpcCalls.some((c) => c.method === "admin.rotate_token")).toBe(true);
    });

    const calledMethods = new Set(rpcCalls.map((c) => c.method));
    expect(calledMethods.has("campaign.create")).toBe(true);
    expect(calledMethods.has("session.start")).toBe(true);
    expect(calledMethods.has("mud.command")).toBe(true);
    expect(calledMethods.has("vtt.action")).toBe(true);
    expect(calledMethods.has("sheet.action")).toBe(true);
    expect(calledMethods.has("studio.action")).toBe(true);
    expect(calledMethods.has("safety.action")).toBe(true);
    expect(calledMethods.has("lobby.create_invite")).toBe(true);
    expect(calledMethods.has("lobby.approve_request")).toBe(true);
  });

  it("handles remote Guest invite handshake and waiting-room admission flow", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(
          JSON.stringify({ status: "ok", version: "0.6.0", mode: "table", ai_provider: "none" }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/rpc")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { method: string };
        if (body.method === "lobby.handshake") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                handshake: { status: "waiting_room", waiting_request_id: "wait_77" },
              },
            }),
            { status: 200 },
          );
        }
      }
      return new Response("Not Found", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Library & Server" }));
    fireEvent.change(screen.getByLabelText("Invite Code (RPG-XXXX-YYYY)"), {
      target: { value: "RPG-4242-7777" },
    });
    fireEvent.change(screen.getByLabelText("Player Display Name"), {
      target: { value: "Guest Rowan" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Join via Invite Code" }));

    await waitFor(() => {
      expect(screen.getByText("Connection: waiting_room")).toBeTruthy();
      expect(screen.getByText("wait_77")).toBeTruthy();
    });
  });
});
