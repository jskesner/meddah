import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "../App.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  delete window.meddahDesktop;
});

function buildLiveStudioSnapshot(overrides?: Partial<SessionSnapshot>): SessionSnapshot {
  return {
    campaign: {
      campaign_id: "studio_live_camp",
      name: "Studio Live Chronicle",
      ruleset: "frontier_d20",
      recommended_theme: "obsidian_grimdark",
      default_time_of_day: "night",
      flow_mode: "freeform",
      ai_provider: "none",
      active_room_id: "origin_hall",
      active_room_name: "Origin Hall",
      adventure_outcome: null,
    },
    mud: {
      logs: [
        {
          entry_id: "l1",
          seq: 1,
          speaker: "Narrator",
          channel: "ic",
          text: "Studio session active.",
          language: "Common",
          room_id: "origin_hall",
          timestamp_label: "00:01",
        },
      ],
      current_room: {
        room_id: "origin_hall",
        name: "Origin Hall",
        description: "Chamber connected to upper gallery.",
      },
      custom_commands: [{ command_id: "cmd_1", verb: "inspect", description: "Inspect object" }],
      channels: [],
    },
    timepiece: {
      elapsed_world_seconds: 120,
      chronology: {},
      pending_time_skip: null,
    },
    vtt: {
      scene_map: {},
      fow_states: { "1,1": "visible" },
      annotations: [{ annotation_id: "a1", x: 1, y: 1, label: "Lantern", gm_only: false }],
      aoe_preview: {},
      flow_state: {},
    },
    character: {
      entity_id: "pc_lead",
      name: "Rowan",
      true_name: "Rowan",
      properties: { grit: 3, reflex: 2 },
      pools: { hp: 14 },
      pool_maxes: { hp: 14 },
      conditions: [],
      active_form_id: "base",
      available_forms: [{ form_id: "base", label: "Base Form" }],
      active_disguise: null,
      disguise_presets: [],
      inventory: null,
      capabilities: [],
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      audit_log: [{ action: "INIT", detail: "Loaded Rowan" }],
      portrait_svg: "<svg></svg>",
    },
    handouts: { handouts: [], journals: [], codex: [] },
    quests: { stages: [{ stage_id: "q1", title: "Calibrate Beacon" }], completed_stages: [], clocks: {}, deeds_count: 1 },
    safety: { line_count: 0, veil_count: 0, xcard_count: 0 },
    media: {
      scene_card_svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>',
      gpu_plan: {},
      audio_cue: {},
    },
    studios: {
      ruleset_id: "frontier_d20",
      ruleset_name: "Frontier D20",
      compendium_count: 1,
      custom_commands_count: 1,
      custom_emotes_count: 1,
      gm_access: true,
      world_nodes: [
        {
          node_id: "origin_hall",
          name: "Origin Hall",
          z_stratum: "Z0",
          floor_index: 0,
          exits: ["upper_gallery"],
        },
        {
          node_id: "upper_gallery",
          name: "Upper Gallery",
          z_stratum: "Z+1",
          floor_index: 1,
          exits: ["origin_hall"],
        },
      ],
      overlay_version: 0,
      npcs: [
        {
          npc_id: "npc_archivist",
          name: "Archivist Vael",
        },
      ],
      custom_commands: [{ command_id: "cmd_1", verb: "inspect", description: "Inspect object" }],
      custom_emotes: [{ emote_id: "em_1", verb: "salute", no_target_room: "$actor salutes." }],
    },
    filtered_seat_view: {
      seat_id: "seat_host",
      seat_role: "gm",
      spoiler_shielded: false,
    },
    ...overrides,
  };
}

describe("Live Ruleset Ingestion, Authoring, Dialogue & World Studios Wiring", () => {
  it("wires Ingestion Workbench, System Wizard, Formula/Balance, FTS5 Compendium, Dialogue Broker, World Overlay, Oracle/Linter & WCAG", async () => {
    const rpcCalls: Array<{ method: string; params: Record<string, unknown> }> = [];
    const rulesetDoc = {
      manifest: {
        package_id: "frontier_d20",
        name: "Frontier D20",
        version: "1.0.0",
        schema_version: "1.0.0",
      },
      properties: {
        grit: { prop_id: "grit", label: "Grit", value_kind: "int", default_value: 3, category: "core" },
      },
      resource_pools: {
        hp: { pool_id: "hp", label: "Hit Points", default_current: 14, default_max: 14 },
      },
      resolutions: {
        strike_check: {
          mech_id: "strike_check",
          label: "Strike Check",
          randomizer: { kind: "dice_formula", formula: "1d20" },
          modifier_formula: "@self.grit",
          target_formula: "12",
          tiers: [],
        },
      },
      actions: {},
      conditions: {},
      capabilities: {},
    };

    const rulesets = [
      {
        package_id: "frontier_d20",
        name: "Frontier D20",
        version: "1.0.0",
        ruleset_hash: "hash_001",
        path: "/tmp/frontier_d20.json",
      },
    ];
    const campaigns = [
      {
        campaign_id: "studio_live_camp",
        name: "Studio Live Chronicle",
        ruleset: "frontier_d20",
        ruleset_hash: "hash_001",
        description: "",
      },
    ];
    let snapshot = buildLiveStudioSnapshot();
    const probes14 = Array.from({ length: 14 }, (_, idx) => ({
      probe_id: `probe_${idx + 1}`,
      title: `Semantic Probe ${idx + 1}`,
      passed: true,
      detail: "Verified",
    }));
    const compendiumItems = [
      {
        entry_id: "comp_1",
        title: "Longsword",
        category: "equipment",
        body: "1d8 slashing martial blade.",
        source_name: "SRD",
      },
    ];
    let stagingJob = {
      job_id: "job_live_1",
      source_name: "custom_rules.md",
      status: "staged",
      probe_results: probes14,
      proposals: [
        {
          proposal_id: "prop_grit_strike",
          block_type: "action",
          block_id: "power_strike",
          title: "Power Strike",
          confidence: 0.92,
          decision: "pending",
          conflict: false,
          rationale: "Extracted 1d20 strike action.",
          payload: {},
        },
      ],
    };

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

        const respond = (result: unknown) =>
          new Response(JSON.stringify({ ok: true, result }), { status: 200 });

        switch (body.method) {
          case "campaign.list":
            return respond(campaigns);
          case "ruleset.list":
            return respond(rulesets);
          case "session.status":
            return respond({ running: true, active_campaign_id: "studio_live_camp", server_mode: "table", ai_provider: "none" });
          case "lobby.status":
            return respond({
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
              waiting_room: [],
            });
          case "system.gpu_check":
            return respond({
              gpu_report: { recommended_tier: "tier_a" },
              allocation_plan: {
                hardware_tier: "tier_a",
                default_image_backend: "deterministic_svg",
                default_tts_backend: "retro_blip",
              },
            });
          case "lobby.list_seats":
            return respond([]);
          case "session.snapshot":
            return respond(snapshot);
          case "ruleset.get":
            return respond({
              ruleset: rulesetDoc,
              ruleset_hash: "hash_001",
              path: "/tmp/frontier_d20.json",
              graph_errors: [],
              lint_report: { diagnostics: [] },
              probes: probes14,
            });
          case "ruleset.ingest_document":
            return respond({
              job: stagingJob,
              sections_count: 3,
              tables_count: 1,
              compendium_preview_count: 2,
            });
          case "ruleset.workbench_bulk_accept":
            stagingJob = {
              ...stagingJob,
              proposals: stagingJob.proposals.map((p) => ({ ...p, decision: "accepted" })),
            };
            return respond({ job: stagingJob });
          case "ruleset.workbench_review":
            stagingJob = {
              ...stagingJob,
              proposals: stagingJob.proposals.map((p) =>
                p.proposal_id === body.params.proposal_id
                  ? { ...p, decision: String(body.params.decision) }
                  : p,
              ),
            };
            return respond({ job: stagingJob });
          case "ruleset.workbench_preview":
            return respond({
              preview: {
                valid: true,
                errors: [],
                warnings: [],
                applied_count: 1,
                skipped_count: 0,
                pending_count: 0,
              },
            });
          case "ruleset.workbench_commit":
            rulesets.push({
              package_id: "custom_srd_pack",
              name: "Custom SRD Pack",
              version: "1.0.0",
              ruleset_hash: "hash_002",
              path: "/tmp/custom_srd_pack.json",
            });
            return respond({
              package_id: "custom_srd_pack",
              ruleset_hash: "hash_002",
              path: "/tmp/custom_srd_pack.json",
              applied_proposal_ids: ["prop_grit_strike"],
              skipped_proposal_ids: [],
              ruleset: rulesetDoc,
              job: { ...stagingJob, status: "committed" },
            });
          case "ruleset.wizard":
            return respond({
              package_id: String(body.params.package_id ?? "wizard_sys"),
              name: String(body.params.name ?? "Wizard System"),
              ruleset_hash: "hash_wiz",
              path: "/tmp/wizard_sys.json",
              ruleset: rulesetDoc,
              creation_graph: { steps: [{ step_id: "s1" }] },
              lint_report: { diagnostics: [] },
            });
          case "ruleset.evaluate_formula":
            return respond({
              formula: String(body.params.formula),
              value: 5,
              explanation: {
                expression: String(body.params.formula),
                explanation: "3 (grit) + 2 = 5",
                value: 5,
                referenced_paths: ["@self.grit"],
              },
              roll_result: { total: 17, raw_dice: [12], passed: true },
            });
          case "ruleset.simulate_balance":
            return respond({
              mech_id: "strike_check",
              available_mechanisms: ["strike_check"],
              probability_curve: {
                mech_id: "strike_check",
                label: "Strike Check",
                target_value: 12,
                points: [
                  {
                    modifier_value: 0,
                    samples: 500,
                    mean_total: 10.5,
                    min_total: 1,
                    max_total: 20,
                    tier_probabilities: { success: 0.45, failure: 0.55 },
                    glitch_rate: 0.0,
                  },
                  {
                    modifier_value: 2,
                    samples: 500,
                    mean_total: 12.5,
                    min_total: 3,
                    max_total: 22,
                    tier_probabilities: { success: 0.65, failure: 0.35 },
                    glitch_rate: 0.0,
                  },
                ],
                seed: "meddah-prob",
              },
              lint_report: { diagnostics: [] },
            });
          case "studio.action": {
            const action = String(body.params.action);
            if (action === "get_ruleset") {
              return respond({
                ruleset: rulesetDoc,
                ruleset_hash: "hash_001",
                graph_errors: [],
                lint_report: { diagnostics: [] },
                probes: probes14,
              });
            }
            if (action === "evaluate_formula") {
              return respond({
                formula: String(body.params.formula),
                value: 5,
                explanation: {
                  expression: String(body.params.formula),
                  explanation: "3 (grit) + 2 = 5",
                  value: 5,
                  referenced_paths: ["@self.grit"],
                },
                roll_result: { total: 17, raw_dice: [12], passed: true },
              });
            }
            if (action === "simulate_balance") {
              return respond({
                mech_id: "strike_check",
                available_mechanisms: ["strike_check"],
                probability_curve: {
                  mech_id: "strike_check",
                  label: "Strike Check",
                  target_value: 12,
                  points: [
                    {
                      modifier_value: 0,
                      samples: 500,
                      mean_total: 10.5,
                      min_total: 1,
                      max_total: 20,
                      tier_probabilities: { success: 0.45, failure: 0.55 },
                      glitch_rate: 0.0,
                    },
                    {
                      modifier_value: 2,
                      samples: 500,
                      mean_total: 12.5,
                      min_total: 3,
                      max_total: 22,
                      tier_probabilities: { success: 0.65, failure: 0.35 },
                      glitch_rate: 0.0,
                    },
                  ],
                  seed: "meddah-prob",
                },
                lint_report: { diagnostics: [] },
              });
            }
            if (action === "compendium_search") {
              return respond({ entries: compendiumItems, total_count: compendiumItems.length });
            }
            if (action === "compendium_upsert") {
              const newItem = {
                entry_id: "comp_new_1",
                title: String(body.params.title),
                category: String(body.params.category ?? "capabilities"),
                body: String(body.params.body ?? ""),
                source_name: "Studio",
              };
              compendiumItems.push(newItem);
              return respond({ entry: newItem, total_count: compendiumItems.length });
            }
            if (action === "dialogue_list_npcs") {
              return respond({
                npcs: [
                  {
                    npc_id: "npc_archivist",
                    name: "Archivist Vael",
                    archetype: "Scholar",
                    disposition: "neutral",
                    disposition_tier: "neutral",
                    topics: [
                      {
                        entry_id: "top_beacon",
                        topic_label: "Beacon Seal",
                        min_disposition_tier: "neutral",
                        default_response: "The upper beacon responds to harmonic tuning.",
                      },
                    ],
                  },
                ],
              });
            }
            if (action === "dialogue_preview") {
              return respond({
                npc_id: "npc_archivist",
                npc_name: "Archivist Vael",
                disposition_tier: String(body.params.disposition ?? "neutral"),
                reply_text: "The upper beacon hums in response.",
              });
            }
            if (action === "dialogue_add_topic") {
              return respond({
                entry: {
                  entry_id: "top_vault",
                  topic_label: String(body.params.topic_label),
                  default_response: String(body.params.default_response),
                  min_disposition_tier: String(body.params.min_disposition_tier ?? "neutral"),
                },
                topics_count: 2,
              });
            }
            if (action === "add_world_room") {
              snapshot = buildLiveStudioSnapshot({
                studios: {
                  ...snapshot.studios,
                  overlay_version: 1,
                  world_nodes: [
                    ...(snapshot.studios.world_nodes ?? []),
                    {
                      node_id: String(body.params.node_id ?? "crypt_cellar"),
                      name: String(body.params.name ?? "Crypt Cellar"),
                      z_stratum: "Z-1",
                      floor_index: Number(body.params.floor_index ?? -1),
                      exits: ["origin_hall"],
                    },
                  ],
                },
              });
              return respond({ node_id: "crypt_cellar", floor_index: -1, overlay_version: 1 });
            }
            if (action === "bake_world_overlay") {
              return respond({ overlay_version: 0, baked: true });
            }
            return respond({});
          }
          case "director.action": {
            const action = String(body.params.action);
            if (action === "fate_oracle") {
              return respond({
                question: String(body.params.question ?? ""),
                roll_d100: 24,
                threshold_yes: 50,
                verdict: "Yes, and",
                complication_triggered: false,
                complication_focus: null,
              });
            }
            if (action === "meaning_table") {
              return respond({
                action: "Illuminate",
                theme: "Signal",
                descriptor: "Ancient",
                focus: "Beacon",
              });
            }
            if (action === "run_linter") {
              return respond({
                ruleset_diagnostics: [
                  { code: "LINT-OK", severity: "info", message: "0 broken references." },
                ],
                world_issues: [],
                floor_issues: [],
                clue_issues: [],
              });
            }
            return respond({});
          }
          default:
            return respond({});
        }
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

    // Connect via Library & Server Hub
    fireEvent.click(screen.getByRole("button", { name: "Library & Server" }));
    fireEvent.click(screen.getByRole("button", { name: "Launch Solo Mode" }));
    await waitFor(() => {
      expect(screen.getByText("Connection: connected")).toBeTruthy();
    });

    // Navigate to Ruleset & World Studios
    fireEvent.click(screen.getByRole("button", { name: "Ruleset & World Studios" }));
    expect(await runWcagAudit(container)).toEqual([]);

    // 1. Visual Ruleset & Formula Sandbox
    fireEvent.click(screen.getByRole("button", { name: "Evaluate Formula" }));
    await waitFor(() => {
      expect(screen.getByTestId("formula-sandbox-result").textContent).toContain("5");
    });
    fireEvent.click(screen.getByRole("button", { name: "Simulate Balance Probabilities" }));
    await waitFor(() => {
      expect(screen.getByTestId("balance-curve-list").textContent).toContain("success");
    });

    // 2. Document & URL Ingestion + 14 Probes + Diff Workbench
    fireEvent.click(screen.getByRole("tab", { name: "Document & URL Ingestion" }));
    fireEvent.change(screen.getByLabelText("Target Package ID"), {
      target: { value: "custom_srd_pack" },
    });
    fireEvent.change(screen.getByLabelText(/Document Source Text/), {
      target: { value: "# Frontier\n\n## Actions\n- Power Strike: 1d20 + @self.grit" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run Ingestion & 14 Probes" }));
    await waitFor(() => {
      expect(screen.getByText(/Staging Job job_live_1/)).toBeTruthy();
    });
    expect(await runWcagAudit(container)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Bulk Accept High Confidence" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview Workbench Commit" }));
    await waitFor(() => {
      expect(screen.getByTestId("workbench-preview-status").textContent).toMatch(/Valid|Ready|applied/i);
    });
    fireEvent.click(screen.getByRole("button", { name: "Commit to Ruleset Library" }));
    await waitFor(() => {
      expect(rpcCalls.some((c) => c.method === "ruleset.workbench_commit")).toBe(true);
    });

    // 3. System Wizard
    fireEvent.click(screen.getByRole("tab", { name: "System Wizard" }));
    fireEvent.change(screen.getByLabelText("Package ID"), { target: { value: "wizard_sys" } });
    fireEvent.change(screen.getByLabelText("System Name"), { target: { value: "Wizard System" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate Ruleset (System Wizard)" }));
    await waitFor(() => {
      expect(screen.getByTestId("wizard-output").textContent).toContain("wizard_sys");
    });

    // 4. Compendium Catalog Studio (Live FTS5 Search + Upsert)
    fireEvent.click(screen.getByRole("tab", { name: "Compendium Catalog Studio" }));
    fireEvent.change(screen.getByLabelText("Filter Compendium"), { target: { value: "Longsword" } });
    fireEvent.click(screen.getByRole("button", { name: "Search FTS5 Index" }));
    await waitFor(() => {
      expect(screen.getAllByText(/Longsword/).length).toBeGreaterThanOrEqual(1);
    });
    fireEvent.change(screen.getByLabelText("Capability Name"), { target: { value: "Arcane Ward" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Compendium Entry" }));
    await waitFor(() => {
      expect(
        rpcCalls.some(
          (c) => c.method === "studio.action" && c.params.action === "compendium_upsert",
        ),
      ).toBe(true);
    });

    // 5. World, Dungeon, NPC, Oracle & Linter Studio
    fireEvent.click(screen.getByRole("tab", { name: "World, Dungeon, NPC, Oracle & Linter Studio" }));
    fireEvent.change(screen.getByLabelText("New Room Name"), { target: { value: "Crypt Cellar" } });
    fireEvent.change(screen.getByLabelText("Floor Index"), { target: { value: "-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Room Node" }));
    fireEvent.click(screen.getByRole("button", { name: "Bake to Base Template" }));
    expect(await runWcagAudit(container)).toEqual([]);

    // NPC & Dialogue Broker tab
    fireEvent.click(screen.getByRole("tab", { name: "NPC & Dialogue Broker" }));
    const previewBeaconBtn = await screen.findByRole("button", {
      name: /Preview Topic \(Beacon Seal\)/i,
    });
    fireEvent.click(previewBeaconBtn);
    await waitFor(() => {
      expect(screen.getByTestId("dialogue-preview-output").textContent).toContain(
        "upper beacon hums",
      );
    });
    fireEvent.change(screen.getByLabelText("Topic Chip Label"), {
      target: { value: "Vault Key" },
    });
    fireEvent.change(screen.getByLabelText("Deterministic Reply"), {
      target: { value: "The iron key hangs in the belltower." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Dialogue Topic" }));

    // Solo Oracle & Director tab
    fireEvent.click(screen.getByRole("tab", { name: "Solo Oracle & Director" }));
    fireEvent.click(screen.getByRole("button", { name: "Roll Fate Oracle" }));
    await waitFor(() => {
      expect(screen.getByTestId("oracle-result").textContent).toContain("Yes, and");
    });
    fireEvent.click(screen.getByRole("button", { name: "Roll Meaning Table" }));
    await waitFor(() => {
      expect(screen.getByTestId("meaning-result").textContent).toContain("Illuminate");
    });

    // Consistency Linter tab
    fireEvent.click(screen.getByRole("tab", { name: "Consistency Linter" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Consistency Linter" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Consistency Linter Findings").textContent).toContain("LINT-OK");
    });
  });

  it("enforces read-only RBAC studio view when connected as non-GM player seat", async () => {
    const playerSnapshot = buildLiveStudioSnapshot({
      studios: {
        ruleset_id: "frontier_d20",
        ruleset_name: "Frontier D20",
        compendium_count: 1,
        custom_commands_count: 0,
        custom_emotes_count: 0,
        gm_access: false,
        world_nodes: [],
        overlay_version: 0,
        npcs: [],
      },
      filtered_seat_view: {
        seat_id: "seat_player_1",
        seat_role: "player",
        spoiler_shielded: true,
      },
    });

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
        const respond = (result: unknown) =>
          new Response(JSON.stringify({ ok: true, result }), { status: 200 });
        switch (body.method) {
          case "lobby.handshake":
            return respond({
              handshake: {
                status: "approved",
                seat_id: "seat_player_1",
                seat_role: "player",
              },
              seat_token: "mdh_seat_player_token",
            });
          case "session.snapshot":
            return respond(playerSnapshot);
          case "campaign.list":
            return respond([
              {
                campaign_id: "studio_live_camp",
                name: "Studio Live Chronicle",
                ruleset: "frontier_d20",
                ruleset_hash: "hash_001",
                description: "",
              },
            ]);
          case "ruleset.list":
            return respond([]);
          case "session.status":
            return respond({ running: true, active_campaign_id: "studio_live_camp", server_mode: "table", ai_provider: "none" });
          default:
            return respond({});
        }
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

    fireEvent.click(screen.getByRole("button", { name: "Library & Server" }));
    fireEvent.change(screen.getByLabelText("Invite Code (RPG-XXXX-YYYY)"), {
      target: { value: "RPG-1111-2222" },
    });
    fireEvent.change(screen.getByLabelText("Player Display Name"), {
      target: { value: "Alice Player" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Join via Invite Code" }));

    await waitFor(() => {
      expect(screen.getByText("Connection: connected")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Ruleset & World Studios" }));
    await waitFor(() => {
      expect(screen.getByText(/Read-Only View/i)).toBeTruthy();
    });
    expect(screen.queryByRole("button", { name: "Commit to Ruleset Library" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add Room Node" })).toBeNull();
    expect(await runWcagAudit(container)).toEqual([]);
  });
});
