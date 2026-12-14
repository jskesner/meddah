import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RulesetAndCompendiumStudio } from "../features/studios/RulesetAndCompendiumStudio.tsx";
import { RulesetCoDesignerDrawer } from "../features/studios/RulesetCoDesignerDrawer.tsx";
import { RulesetIdeToolsPanel } from "../features/studios/RulesetIdeToolsPanel.tsx";
import { UrlSubpageAndCaptchaModal } from "../features/studios/UrlSubpageAndCaptchaModal.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

const SAMPLE_COMPENDIUM_ENTRIES = [
  {
    entry_id: "comp_bolt",
    title: "Kinetic Bolt",
    category: "action",
    body: "Ranged energy bolt dealing 1d10 damage.",
    source_name: "Core SRD",
    tags: ["ranged"],
    structured_fields: { action_cost: "1 Action", aoe_shape: "Line 30ft" },
  },
];

function buildLiveStudioView(): NonNullable<SessionSnapshot["studios"]> {
  return {
    gm_access: true,
    ruleset_id: "universal_d20",
    ruleset_name: "Universal D20",
    compendium_count: 1,
    custom_commands_count: 0,
    custom_emotes_count: 0,
    world_nodes: [],
    overlay_version: 0,
    npcs: [],
  };
}

describe("Phase 2 Live Wiring: Ingestion, JIT Compendium, Co-Designer & IDE Tools", () => {
  it("supports UrlSubpageAndCaptchaModal discovery checklist and 3 CAPTCHA recovery paths with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const onToggle = vi.fn();
    const onIngestSelected = vi.fn();
    const onResume = vi.fn();
    const onManual = vi.fn();
    const onSkip = vi.fn();

    const { container } = render(
      <UrlSubpageAndCaptchaModal
        candidates={[
          {
            url: "https://srd.example.org/rules/actions",
            title: "Combat Actions",
            chapter_group: "rules",
            depth: 1,
            selected: true,
          },
          {
            url: "https://srd.example.org/rules/annex",
            title: "Protected Annex",
            chapter_group: "rules",
            depth: 1,
            selected: false,
          },
        ]}
        pausedJob={{
          job_id: "url_job_1",
          source_name: "https://srd.example.org/rules",
          status: "paused_captcha",
          captcha_pause: {
            paused_url: "https://srd.example.org/rules/annex",
            challenge_vendor: "anti_bot_gate",
            reason: "HTTP 403 challenge",
          },
        }}
        onToggleCandidate={onToggle}
        onIngestSelected={onIngestSelected}
        onResumeBrowserCapture={onResume}
        onSubmitManualContent={onManual}
        onSkipSubpage={onSkip}
        onClose={vi.fn()}
      />,
    );

    const checkbox = screen.getByLabelText("[rules] Protected Annex");
    await user.click(checkbox);
    expect(onToggle).toHaveBeenCalledWith("https://srd.example.org/rules/annex");

    await user.click(screen.getByRole("button", { name: "Ingest Selected Sub-Pages" }));
    expect(onIngestSelected).toHaveBeenCalledTimes(1);

    await user.type(
      screen.getByLabelText("Option A: Verified Browser HTML Capture"),
      "<h1>Annex</h1>",
    );
    await user.click(screen.getByRole("button", { name: "Resume Browser Capture" }));
    expect(onResume).toHaveBeenCalledWith("https://srd.example.org/rules/annex", "<h1>Annex</h1>");

    await user.type(screen.getByLabelText("Option B: Paste Manual Content"), "# Manual Rule");
    await user.click(screen.getByRole("button", { name: "Submit Manual Content" }));
    expect(onManual).toHaveBeenCalledWith(
      "https://srd.example.org/rules/annex",
      "# Manual Rule",
      "markdown",
    );

    await user.click(
      screen.getByRole("button", { name: "Option C: Skip Blocked Page & Continue" }),
    );
    expect(onSkip).toHaveBeenCalledWith("https://srd.example.org/rules/annex");

    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires RulesetCoDesignerDrawer pattern macros, Co-Designer, clause builder & Monte Carlo simulator", async () => {
    const user = userEvent.setup();
    const rpcCalls: string[] = [];
    const onCompiledFormula = vi.fn();
    const onStagedJobReceived = vi.fn();

    const mockRpc = vi.fn(async (method: string) => {
      rpcCalls.push(method);
      if (method === "ruleset.list_patterns") {
        return {
          patterns: [
            {
              pattern_id: "stress_trauma_track",
              label: "Stress & Trauma Track",
              description: "Adds stress track.",
            },
          ],
        };
      }
      if (method === "ruleset.inject_pattern") {
        return { job: { job_id: "job_pat", proposals: [] }, impacted_keys: ["stress"] };
      }
      if (method === "ruleset.ai_architect") {
        return { job: { job_id: "job_ai", proposals: [] }, impacted_keys: ["tension_clock"] };
      }
      if (method === "ruleset.build_formula") {
        return { formula: "(@self.might >= 12)" };
      }
      if (method === "ruleset.run_monte_carlo") {
        return {
          trials_run: 100,
          attacker_win_rate: 0.72,
          stalemate_rate: 0.04,
          avg_ttk_rounds: 3.4,
          deadlock_warnings: [],
        };
      }
      return {};
    });

    const { container } = render(
      <RulesetCoDesignerDrawer
        open={true}
        rulesetId="universal_d20"
        availableActions={["strike"]}
        availablePools={["vitality"]}
        onLibraryRpc={mockRpc as never}
        onStagedJobReceived={onStagedJobReceived}
        onCompiledFormula={onCompiledFormula}
        onClose={vi.fn()}
      />,
    );

    await waitFor(() => expect(rpcCalls).toContain("ruleset.list_patterns"));

    await user.click(screen.getByRole("button", { name: "Inject Pattern" }));
    await user.click(screen.getByRole("button", { name: "Run Scoped Co-Designer" }));
    await user.click(screen.getByRole("button", { name: "Compile Formula" }));
    await user.click(screen.getByRole("button", { name: "Run Monte Carlo Simulation" }));

    expect(rpcCalls).toEqual(
      expect.arrayContaining([
        "ruleset.list_patterns",
        "ruleset.inject_pattern",
        "ruleset.ai_architect",
        "ruleset.build_formula",
        "ruleset.run_monte_carlo",
      ]),
    );
    expect(onCompiledFormula).toHaveBeenCalledWith("(@self.might >= 12)");
    expect(onStagedJobReceived).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("compiled-clause-formula").textContent).toContain("@self.might >= 12");
    expect(screen.getByTestId("monte-carlo-summary").textContent).toContain("Win Rate: 72%");
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires RulesetIdeToolsPanel primitives, dependency graph, atomic rename, 7 paradigms & sheet layout", async () => {
    const user = userEvent.setup();
    const rpcCalls: Array<{ method: string; params?: Record<string, unknown> }> = [];
    const onInsertPrimitive = vi.fn();
    const onApplyExample = vi.fn();

    const examples7 = [
      "roll_over",
      "roll_under",
      "tiered_2d6",
      "dice_pool",
      "aspect_economy",
      "card_deck",
      "diceless",
    ].map((p) => ({
      example_id: p,
      title: `Template ${p}`,
      paradigm: p,
      formula_example: "@self.might + 1",
      wizard_config: { paradigm: p },
    }));

    const mockRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      rpcCalls.push({ method, params });
      if (method === "ruleset.list_paradigm_examples") {
        return { examples: examples7 };
      }
      if (method === "ruleset.analyze_dependencies") {
        return {
          nodes: [{ id: "property:might", kind: "property", label: "Might" }],
          edges: [{ from: "action:strike", to: "property:might", relation: "reads" }],
          module_readiness: [
            { module_id: "combat_core", state: "available", missing_primitives: [] },
          ],
        };
      }
      if (method === "ruleset.rename_property") {
        return { ruleset_hash: "abcdef1234567890" };
      }
      return {};
    });

    const { container } = render(
      <RulesetIdeToolsPanel
        rulesetId="universal_d20"
        availableProperties={["might"]}
        onLibraryRpc={mockRpc as never}
        onInsertPrimitive={onInsertPrimitive}
        onApplyExampleTemplate={onApplyExample}
      />,
    );

    await waitFor(() =>
      expect(screen.getByRole("list", { name: "7-Paradigm Example Templates" }).children.length).toBe(
        7,
      ),
    );

    await user.click(screen.getByRole("button", { name: "+ Property Block (@self.stat)" }));
    expect(onInsertPrimitive).toHaveBeenCalledWith("property", "resolve");

    await user.click(screen.getByRole("button", { name: "Analyze Dependency Graph & Readiness" }));
    expect(screen.getByRole("list", { name: "Dependency Edges" }).textContent).toContain(
      "action:strike",
    );
    expect(screen.getByRole("list", { name: "Module Readiness Checklist" }).textContent).toContain(
      "combat_core",
    );

    await user.type(screen.getByLabelText("New Identifier"), "valor");
    await user.click(screen.getByRole("button", { name: "Atomic AST Rename" }));
    expect(rpcCalls.find((c) => c.method === "ruleset.rename_property")?.params).toMatchObject({
      old_id: "might",
      new_id: "valor",
    });

    await user.click(screen.getAllByRole("button", { name: "Insert Example as Template" })[0]);
    expect(onApplyExample).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Move Identity & Forms Down" }));
    expect(screen.getByRole("list", { name: "Sheet Layout Sections" }).textContent).toContain(
      "1. Core Properties",
    );

    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("wires PDF upload, Diff Workbench Merge/Edit/Tier-B/Absence, Hot-Reload & Compendium Grid/CSV/JIT in Studio", async () => {
    const user = userEvent.setup();
    const rpcCalls: string[] = [];
    const studioActions: string[] = [];
    const liveView = buildLiveStudioView();

    const mockRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      rpcCalls.push(method);
      if (method === "ruleset.hot_reload_campaign") {
        return { ruleset_hash: "hotreload9988" };
      }
      if (method === "ruleset.discover_url") {
        return {
          candidates: [
            {
              url: "https://srd.example.org/chap1",
              title: "Chapter 1",
              chapter_group: "srd",
              depth: 1,
              selected: true,
            },
          ],
        };
      }
      if (method === "ruleset.ingest_document" || method === "ruleset.ingest_url") {
        return {
          job: {
            job_id: "job_g2",
            source_name: String(params?.filename ?? params?.url ?? "rules"),
            status: "staged",
            probe_results: [
              { domain_id: "dice_core", label: "Core Randomizer", status: "found", summary: "1d20" },
              { domain_id: "vehicles", label: "Vehicles", status: "unverified", summary: "None" },
            ],
            proposals: [
              {
                proposal_id: "prop_1",
                block_category: "property",
                block_key: "agility",
                diff_status: "added",
                decision: "pending",
                confidence: 0.91,
              },
            ],
          },
        };
      }
      if (method === "ruleset.workbench_run_tier_b_probes") {
        return {
          job: {
            job_id: "job_g2",
            source_name: "primer.pdf",
            status: "staged",
            probe_results: [
              { domain_id: "dice_core", label: "Core Randomizer", status: "found", summary: "1d20" },
              { domain_id: "vehicles", label: "Vehicles", status: "absent", summary: "Tier-B absent" },
            ],
            proposals: [
              {
                proposal_id: "prop_1",
                block_category: "property",
                block_key: "agility",
                diff_status: "added",
                decision: "pending",
                confidence: 0.91,
              },
            ],
          },
        };
      }
      if (method === "ruleset.workbench_confirm_absence" || method === "ruleset.workbench_review") {
        return {
          job: {
            job_id: "job_g2",
            source_name: "primer.pdf",
            status: "staged",
            probe_results: [
              { domain_id: "dice_core", label: "Core Randomizer", status: "absent", summary: "Confirmed absent" },
            ],
            proposals: [
              {
                proposal_id: "prop_1",
                block_category: "property",
                block_key: "agility",
                diff_status: "added",
                decision: String(params?.decision ?? "merged"),
                confidence: 0.91,
              },
            ],
          },
        };
      }
      if (method === "ruleset.list_patterns") {
        return { patterns: [] };
      }
      return {};
    });

    const mockStudioAction = vi.fn(async (action: string) => {
      studioActions.push(action);
      if (action === "compendium_search") {
        return { entries: SAMPLE_COMPENDIUM_ENTRIES, total_count: 1 };
      }
      if (action === "compendium_export") {
        return {
          format: "csv",
          count: 1,
          content: "entry_id,category,title,tags,body\ncomp_bolt,action,Kinetic Bolt,ranged,1d10 damage\n",
        };
      }
      if (action === "compendium_import") {
        return { imported_count: 1, total_count: 2 };
      }
      if (action === "compendium_jit_compile") {
        return { compiled: { entry_id: "comp_bolt", block_category: "action" } };
      }
      if (action === "compendium_batch_compile") {
        return { compiled_count: 1 };
      }
      return {};
    });

    const { container } = render(
      <RulesetAndCompendiumStudio
        liveStudios={liveView}
        availableRulesets={[
          {
            package_id: "universal_d20",
            name: "Universal D20",
            version: "1.0.0",
            ruleset_hash: "h1",
            path: "/tmp/u.json",
          },
        ]}
        onLibraryRpc={mockRpc as never}
        onStudioAction={mockStudioAction}
      />,
    );

    // Hot-Reload button & Co-Designer Drawer trigger
    await user.click(screen.getByRole("button", { name: "Hot-Reload to Active Campaign" }));
    expect(rpcCalls).toContain("ruleset.hot_reload_campaign");

    await user.click(screen.getByRole("button", { name: "Open Co-Designer & TTK Simulator" }));
    await waitFor(() => expect(rpcCalls).toContain("ruleset.list_patterns"));
    await user.click(screen.getByRole("button", { name: "Close" }));

    // Ingestion tab: PDF upload + Diff Workbench actions
    await user.click(screen.getByRole("tab", { name: "Document & URL Ingestion" }));
    const fileInput = screen.getByLabelText("Upload Ruleset File (.md, .txt, .html, .csv, .pdf)");
    const pdfFile = new File(["%PDF-1.4\n%%EOF"], "primer.pdf", { type: "application/pdf" });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });
    await waitFor(() =>
      expect(screen.getByRole("status").textContent).toContain("Loaded PDF 'primer.pdf'"),
    );

    await user.click(screen.getByRole("button", { name: "Run Ingestion & 14 Probes" }));
    await waitFor(() => expect(rpcCalls).toContain("ruleset.ingest_document"));

    await user.click(screen.getByRole("button", { name: "Run Tier-B Micro-Probes" }));
    await user.click(screen.getByRole("button", { name: "Confirm Absence (dice_core)" }));
    await user.click(screen.getByRole("button", { name: "Merge agility" }));
    await user.click(screen.getByRole("button", { name: "Edit Block (agility)" }));
    await user.click(screen.getByRole("button", { name: "Save Edited Block" }));

    expect(rpcCalls).toEqual(
      expect.arrayContaining([
        "ruleset.workbench_run_tier_b_probes",
        "ruleset.workbench_confirm_absence",
        "ruleset.workbench_review",
      ]),
    );

    // Compendium tab: Spreadsheet Grid + CSV Export/Import + Batch/Single JIT
    await user.click(screen.getByRole("tab", { name: "Compendium Catalog Studio" }));
    await waitFor(() => expect(studioActions).toContain("compendium_search"));

    await user.click(screen.getByRole("button", { name: "Spreadsheet Grid" }));
    expect(screen.getByRole("table", { name: "Compendium Spreadsheet Grid" })).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() =>
      expect((screen.getByLabelText("CSV / Markdown Batch Import") as HTMLTextAreaElement).value).toContain(
        "Kinetic Bolt",
      ),
    );

    await user.click(screen.getByRole("button", { name: "Import CSV/Markdown Batch" }));
    await user.click(screen.getByRole("button", { name: "Batch JIT Compile" }));
    await user.click(screen.getByRole("button", { name: "List View" }));
    await user.click(screen.getByRole("button", { name: "JIT Compile Kinetic Bolt" }));

    expect(studioActions).toEqual(
      expect.arrayContaining([
        "compendium_export",
        "compendium_import",
        "compendium_batch_compile",
        "compendium_jit_compile",
      ]),
    );

    expect(await runWcagAudit(container)).toEqual([]);
  });
});
