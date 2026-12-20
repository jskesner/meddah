import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { CharacterBuilderModal } from "../features/character/CharacterBuilderModal.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { InventoryApparelPanel } from "../features/character/InventoryApparelPanel.tsx";
import { DirectorControlDrawer } from "../features/director/DirectorControlDrawer.tsx";
import { HandoutsDrawer } from "../features/handouts/HandoutsDrawer.tsx";
import { QuestAndCampaignPlannerPanel } from "../features/studios/QuestAndCampaignPlannerPanel.tsx";
import { RulesetAndCompendiumStudio } from "../features/studios/RulesetAndCompendiumStudio.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import { ModuleManagerDrawer } from "../features/workspace/ModuleManagerDrawer.tsx";
import type { ModuleStatusItem, SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("PR 8A Frontend Contract, Dormancy & Agnosticism Hardening", () => {
  it("C1: HandoutsDrawer renders canonical markdown_body/language_id/tier/discovered_all_party and submits canonical add_journal", async () => {
    const onHandoutAction = vi.fn(async () => ({}));
    const { container } = render(
      <AccessibilityProvider>
        <HandoutsDrawer
          open
          seatRole="gm"
          liveHandouts={{
            handouts: [
              {
                handout_id: "ho_1",
                title: "Sealed Writ",
                language_id: "Common",
                markdown_body: "Canonical handout body.",
              },
            ],
            journals: [
              {
                entry_id: "j_1",
                tier: "shared_party",
                title: "Shared Clue",
                markdown_body: "Canonical journal body.",
              },
            ],
            codex: [
              {
                entry_id: "c_1",
                title: "Obsidian Stag",
                category: "bestiary",
                discovered_all_party: true,
                summary: "Rare guardian.",
              },
            ],
          }}
          onHandoutAction={onHandoutAction}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByText(/Canonical handout body/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Journals (3-Tier)" }));
    expect(screen.getByText(/Canonical journal body/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Note Title"), { target: { value: "New Note" } });
    fireEvent.change(screen.getByLabelText("Journal Text (@backlinks supported)"), {
      target: { value: "Check @gate" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save Note" }));

    expect(onHandoutAction).toHaveBeenCalledWith("add_journal", {
      title: "New Note",
      markdown_body: "Check @gate",
      tier: "shared_party",
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("C5: Director presets, Prompt raw_markdown, Campaign Planner canonical modes, Apparel 6 layers & transmog, VTT GM Camera Pull", async () => {
    const onDirectorAction = vi.fn(async (action: string) => {
      if (action === "prompt_get") return { raw_markdown: "---\nversion: 1\n---\nHello GM" };
      if (action === "prompt_diff_override") return { diff_text: "+ custom line" };
      return {};
    });
    const onSetTransmog = vi.fn();
    const onVttAction = vi.fn(async () => ({}));

    const { container } = render(
      <AccessibilityProvider>
        <DirectorControlDrawer
          open
          seatRole="host"
          director={{
            ai_status: { circuit_state: "closed" },
            gm_preset_id: "balanced_tabletop",
            prompt_templates: [{ prompt_id: "narration_scene", version: "1.0.0", has_override: true }],
          }}
          onDirectorAction={onDirectorAction}
          onClose={() => {}}
        />
        <QuestAndCampaignPlannerPanel
          liveDirector={{
            ai_status: { circuit_state: "closed" },
            campaign_plan: {
              plan_id: "p1",
              title: "Arc",
              structure_mode: "open_sandbox_west_marches",
              front_threats: {},
              episodes: {},
            },
          }}
          onDirectorAction={onDirectorAction}
        />
        <InventoryApparelPanel
          inventory={[
            {
              itemId: "coat_1",
              name: "Waxed Coat",
              weight: 3,
              quantity: 1,
              equippedLayer: "outer_armor_coat",
              containerId: null,
              provenance: "starter",
              tags: [],
            },
          ]}
          containers={[]}
          cosmeticTransmogEnabled
          onToggleEquip={() => {}}
          onMoveToContainer={() => {}}
          onSetTransmogOverride={onSetTransmog}
        />
        <TacticalVttStage
          timeOfDay="dusk"
          highContrast={false}
          dualEncoding={false}
          lutTintColor="#000000"
          seatRole="host"
          onVttAction={onVttAction}
        />
      </AccessibilityProvider>,
    );

    // Canonical GM presets exist
    expect(screen.getByRole("option", { name: "Balanced Tabletop" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Story-First Merciful" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Tactical Challenge" })).toBeTruthy();

    // Prompt loads raw_markdown
    fireEvent.change(screen.getByLabelText("Prompt Template"), {
      target: { value: "narration_scene" },
    });
    await waitFor(() =>
      expect((screen.getByLabelText("Override Markdown") as HTMLTextAreaElement).value).toContain(
        "Hello GM",
      ),
    );

    // Canonical campaign structure mode option
    expect(screen.getByRole("option", { name: "Open Sandbox / West Marches" })).toBeTruthy();

    // 6 canonical apparel layers rendered
    expect(screen.getByText("Skin / Tattoo")).toBeTruthy();
    expect(screen.getByText("Underlayer")).toBeTruthy();
    expect(screen.getByText("Base Clothing")).toBeTruthy();
    expect(screen.getByText("Mid-Layer / Vest")).toBeTruthy();
    expect(screen.getByText("Outer Armor / Coat")).toBeTruthy();
    expect(screen.getByText("Cloak & Accessories")).toBeTruthy();

    // Transmog override wired
    fireEvent.change(screen.getByLabelText("Visual Appearance Item"), {
      target: { value: "coat_1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply Transmog Override" }));
    expect(onSetTransmog).toHaveBeenCalledWith("torso", "coat_1");

    // VTT GM Camera Pull sends ping RPC with camera_pull: true
    fireEvent.click(screen.getByRole("button", { name: "GM Camera Pull" }));
    expect(onVttAction).toHaveBeenCalledWith("ping", expect.objectContaining({ camera_pull: true }));

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("C5: RulesetAndCompendiumStudio reads confidence_score, shows source_citation & pre-fills Edit Block with proposed_payload", async () => {
    const mockRpc = vi.fn(async (method: string) => {
      if (method === "ruleset.ingest_document") {
        return {
          job: {
            job_id: "job_8a",
            source_name: "guide.md",
            status: "staged",
            probe_results: [],
            proposals: [
              {
                proposal_id: "prop_8a",
                block_category: "property",
                block_key: "grit",
                diff_status: "NEW",
                decision: "pending",
                confidence_score: 0.88,
                proposed_payload: { label: "Grit Stat", default_value: 10 },
                source_citation: { source_name: "guide.md", page_number: 4 },
              },
            ],
          },
        };
      }
      return {};
    });

    render(
      <AccessibilityProvider>
        <RulesetAndCompendiumStudio
          onLibraryRpc={mockRpc as never}
          availableRulesets={[]}
        />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("tab", { name: "Document & URL Ingestion" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Ingestion & 14 Probes" }));
    await waitFor(() => expect(screen.getByText(/conf 88%/)).toBeTruthy());
    expect(screen.getByText(/guide.md p.4/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Edit Block (grit)" }));
    const editor = screen.getByLabelText("Edited Block JSON (prop_8a)") as HTMLTextAreaElement;
    expect(editor.value).toContain("Grit Stat");
  });

  it("M1 & M2: ModuleManagerDrawer defaults to safe boundary + Full Simulation; CharacterWorkspace hides dormant modules & omits d20 modifiers on live stats; CharacterBuilderModal renders dynamic steps", async () => {
    const onModuleAction = vi.fn(async () => ({}));
    const modules: ModuleStatusItem[] = [
      {
        module_id: "loot",
        label: "Loot",
        spec_section: "1.4",
        scope: "campaign",
        state: "dormant",
        enabled_requested: true,
        missing_primitives: ["character_stats"],
        missing_modules: [],
        sub_options: {},
        provides: {},
      },
      {
        module_id: "advancement_studio",
        label: "Advancement",
        spec_section: "1.1.7",
        scope: "campaign",
        state: "dormant",
        enabled_requested: true,
        missing_primitives: ["character_stats"],
        missing_modules: [],
        sub_options: {},
        provides: {},
      },
      {
        module_id: "character_builder",
        label: "Builder",
        spec_section: "1.1.7",
        scope: "campaign",
        state: "active",
        enabled_requested: true,
        missing_primitives: [],
        missing_modules: [],
        sub_options: {},
        provides: {},
      },
    ];

    const liveChar: SessionSnapshot["character"] = {
      entity_id: "pc_1",
      name: "Kael",
      true_name: "Kael",
      properties: { grit: 16 },
      property_defs: [{ prop_id: "grit", label: "Grit", value_kind: "int" }],
      pools: {},
      pool_maxes: {},
      conditions: [],
      active_form_id: null,
      available_forms: [],
      active_disguise: null,
      disguise_presets: [],
      inventory: null,
      capabilities: [],
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      audit_log: [],
      portrait_svg: "",
    };

    const { container } = render(
      <AccessibilityProvider>
        <ModuleManagerDrawer
          open
          isAdmin
          canToggleCampaign
          modules={modules}
          onModuleAction={onModuleAction}
          onClose={() => {}}
        />
        <CharacterWorkspace
          liveCharacter={liveChar}
          moduleStates={modules}
          seatRole="host"
        />
        <CharacterBuilderModal
          open
          initialName="Kael"
          initialAncestry=""
          initialArchetype=""
          creationGraph={{
            steps: [
              {
                step_id: "pb_1",
                kind: "point_buy_pool",
                label: "Point Allocation",
                target_properties: ["grit", "wit"],
                base_value: 8,
                budget_points: 10,
              },
              {
                step_id: "arr_1",
                kind: "array_assign",
                label: "Array Assign",
                target_properties: ["grace"],
                array_values: [14, 12, 10],
              },
              {
                step_id: "lp_1",
                kind: "lifepath_chain",
                label: "Prior Career",
                careers: [{ career_id: "courier", label: "Star Courier" }],
                max_terms: 4,
              },
            ],
          }}
          onApplyBuild={() => {}}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    expect(
      (screen.getByLabelText("Safe Toggle Boundary") as HTMLSelectElement).value,
    ).toBe("next_scene_rest_or_session");
    fireEvent.click(screen.getByRole("button", { name: "Preset: Full Simulation" }));
    expect(onModuleAction).toHaveBeenCalledWith("apply_profile", {
      profile_id: "full_simulation",
    });

    // Live agnostic CharacterWorkspace checks
    expect(screen.getByTestId("stat-value-grit").textContent).toBe("16");
    expect(screen.getByTestId("char-display-name").textContent).toBe("Kael");
    expect(screen.queryByTestId("char-defense")).toBeNull();
    expect(screen.queryByRole("tab", { name: "Layered Inventory & Apparel" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Advancement Drawer/ })).toBeNull();

    // Dynamic builder steps + Live Stat Preview
    expect(screen.getByText(/Point Allocation/)).toBeTruthy();
    expect(screen.getByText("Array Assign")).toBeTruthy();
    expect(screen.getByText("Prior Career")).toBeTruthy();
    expect(screen.getByTestId("builder-live-stat-preview").textContent).toContain("GRIT: 8");

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });
});
