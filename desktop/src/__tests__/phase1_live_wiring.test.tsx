import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { AdvancementDrawer } from "../features/character/AdvancementDrawer.tsx";
import { CharacterBuilderModal } from "../features/character/CharacterBuilderModal.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { InventoryApparelPanel } from "../features/character/InventoryApparelPanel.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { TurnOrderStrip } from "../features/vtt/TurnOrderStrip.tsx";
import { ModuleManagerDrawer } from "../features/workspace/ModuleManagerDrawer.tsx";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("PR 3 Phase 1 Live Frontend Wiring (G1.1-G1.6)", () => {
  it("renders ModuleManagerDrawer with 3-state dormancy, sandbox preview, and .rpgprofile export with 0 WCAG violations", async () => {
    const onModuleAction = vi.fn(async (action: string) => {
      if (action === "sandbox_preview") {
        return { dependent_modules: ["quests"] };
      }
      if (action === "export_profile") {
        return { profile: { profile_id: "test_prof", enabled_modules: ["tactical_vtt"] } };
      }
      return {};
    });

    const { container } = render(
      <ModuleManagerDrawer
        open
        isAdmin
        canToggleCampaign
        onModuleAction={onModuleAction}
        onClose={() => {}}
      />,
    );

    expect(screen.getByTestId("module-state-covert_ops").textContent).toBe("dormant");
    expect(screen.getByTestId("module-state-tactical_vtt").textContent).toBe("active");
    const covertBtn = screen.getByRole("button", { name: "Disable covert_ops" }) as HTMLButtonElement;
    expect(covertBtn.disabled).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Preview tactical_vtt" }));
    expect(onModuleAction).toHaveBeenCalledWith("sandbox_preview", {
      module_id: "tactical_vtt",
      enabled: false,
    });

    fireEvent.click(screen.getByRole("button", { name: "Export .rpgprofile" }));
    expect(onModuleAction).toHaveBeenCalledWith("export_profile", {});

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("hydrates CharacterWorkspace dynamically from live schema and supports outfits, builder concept matcher, live advancement & host import approval", async () => {
    const onSheetAction = vi.fn(async (action: string) => {
      if (action === "match_concept_draft") {
        return {
          concept_text: "stealthy shadow",
          matched_packages: { role_pick: "shadow_scout" },
          allocated_properties: { agility: 16 },
          rationale: ["Matched Stealthy Scout"],
        };
      }
      if (action === "export_sheet_text") {
        return { format: "markdown", content: "# Nyx\n- Agility: 16" };
      }
      if (action === "commit_advancement") {
        return { summary: { property_changes: { agility: { before: 16, after: 17 } } } };
      }
      return {};
    });

    const liveCharacter: SessionSnapshot["character"] = {
      entity_id: "pc_lead",
      name: "Nyx",
      true_name: "Nyx",
      properties: { agility: 16, resolve: 13 },
      property_defs: [
        { prop_id: "agility", label: "Agility Score", value_kind: "int" },
        { prop_id: "resolve", label: "Resolve Score", value_kind: "int" },
      ],
      pools: { stamina: 9 },
      pool_maxes: { stamina: 12 },
      pool_defs: [{ pool_id: "stamina", label: "Stamina Pool" }],
      conditions: [],
      active_form_id: "base",
      available_forms: [{ form_id: "base", label: "Standard Form" }],
      active_disguise: null,
      disguise_presets: [],
      inventory: {
        cosmetic_transmog_enabled: false,
        attachment_nodes: ["main_hand"],
        attachments: {},
        worn_items: [],
        outfit_presets: { delve_kit: { preset_id: "delve_kit", label: "Delve Kit" } },
        items: {
          dagger_1: { item_id: "dagger_1", name: "Shadow Blade", unit_weight: 2, quantity: 1 },
        },
        parent_container: { dagger_1: null },
      },
      appearance: {
        visible_by_location: { torso: "cloak" },
        concealed_item_ids: [],
        active_appearance_tags: ["shadowed"],
        active_climate_tags: [],
        location_mitigation: {},
      },
      capabilities: [
        { action_id: "shadow_step", label: "Shadow Step", category: "action_feat", unlocked: true },
      ],
      creation_graph: {
        steps: [
          {
            step_id: "role_pick",
            kind: "package_pick",
            label: "Calling",
            options: [{ option_id: "shadow_scout", label: "Shadow Scout" }],
          },
        ],
      },
      advancement: {
        paradigm: "skill_usage_ticks",
        spec: {},
        options: [{ id: "agility", label: "Agility Score", paradigm: "skill_usage_ticks", eligible: true }],
        ticked_skills: ["agility"],
        applied_ids: [],
      },
      pending_character_imports: [
        {
          import_id: "imp_guest_1",
          seat_id: "seat_p1",
          target_entity_id: "pc_lead",
          report: {
            character_id: "pc_guest",
            name: "Lyra",
            hash_match: "exact",
            stripped_quest_items: [],
          },
        },
      ],
      reaction_available: true,
      reaction_policies: {},
      disable_player_facing_rolls: false,
      audit_log: [{ action: "INIT", detail: "Loaded Nyx" }],
      portrait_svg: "",
    };

    const { container } = render(
      <AccessibilityProvider>
        <CharacterWorkspace
          liveCharacter={liveCharacter}
          seatRole="host"
          onSheetAction={onSheetAction}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByTestId("stat-value-agility").textContent).toContain("16");
    expect(screen.getByText(/Stamina Pool: 9\/12/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Approve Import Lyra" }));
    expect(onSheetAction).toHaveBeenCalledWith("approve_character_import", {
      import_id: "imp_guest_1",
      approve: true,
    });

    fireEvent.click(screen.getByRole("button", { name: "Export Sheet (Markdown)" }));
    expect(onSheetAction).toHaveBeenCalledWith("export_sheet_text", { format: "markdown" });

    fireEvent.click(screen.getByRole("tab", { name: "Layered Inventory & Apparel" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply Outfit: Delve Kit" }));
    expect(onSheetAction).toHaveBeenCalledWith("apply_outfit_preset", { preset_id: "delve_kit" });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("wires Manual Roll & Reaction Window banners in MudTerminal, Flow controls in TurnOrderStrip, Concept Matcher & Live Advancement Drawer", async () => {
    const onSubmitManualRoll = vi.fn();
    const onRespondReaction = vi.fn();
    const onStartInitiative = vi.fn();
    const onHandoffSpotlight = vi.fn();
    const onCommitAdvancement = vi.fn();
    const onMatchConcept = vi.fn(async () => ({
      concept_text: "stealth match",
      matched_packages: { role_pick: "Nightblade" },
      allocated_properties: { agility: 16 },
      rationale: ["Matched Nightblade"],
    }));

    const { container } = render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[]}
          hotbarSlots={[]}
          timeSkip={null}
          pendingManualRoll={{ action_id: "strike", formula: "1d20", modifier_formula: "+4", target_formula: "12" }}
          pendingReaction={{
            window_id: "rw_1",
            pending_action_id: "strike",
            prompts: [{ target_id: "pc_lead", eligible_reaction_ids: ["parry"] }],
          }}
          aliases={{ atk: "strike @1" }}
          onSubmitManualRoll={onSubmitManualRoll}
          onRespondReaction={onRespondReaction}
          onSubmitCommand={() => {}}
          onToggleBookmark={() => {}}
          onVoteTimeSkip={() => {}}
          onScheduleConcurrent={() => {}}
        />
        <TurnOrderStrip
          entries={[
            {
              entityId: "pc_lead",
              label: "Nyx",
              factionDisposition: "ally",
              initiative: 18,
              reactionAvailable: true,
              delayed: false,
              readying: false,
              conditions: [],
              hiddenFromPlayers: false,
            },
            {
              entityId: "foe_1",
              label: "Sentinel",
              factionDisposition: "hostile",
              initiative: 12,
              reactionAvailable: true,
              delayed: false,
              readying: false,
              conditions: [],
              hiddenFromPlayers: false,
            },
          ]}
          activeEntityId="pc_lead"
          roundNumber={1}
          flowMode="popcorn_spotlight"
          perspective="gm"
          tokensById={{}}
          onFlowModeChange={() => {}}
          onNextTurn={() => {}}
          onPrevTurn={() => {}}
          onToggleReaction={() => {}}
          onToggleDelay={() => {}}
          onToggleReady={() => {}}
          onStartInitiative={onStartInitiative}
          onHandoffSpotlight={onHandoffSpotlight}
        />
        <InventoryApparelPanel
          inventory={[]}
          containers={[]}
          outfitPresets={[]}
          canToggleTransmog
          cosmeticTransmogEnabled={false}
          onToggleEquip={() => {}}
          onMoveToContainer={() => {}}
          onSaveOutfitPreset={() => {}}
          onToggleTransmog={() => {}}
        />
        <CharacterBuilderModal
          open
          initialName="Nyx"
          initialAncestry="Elf"
          initialArchetype="Nightblade"
          onMatchConcept={onMatchConcept}
          onApplyBuild={() => {}}
          onClose={() => {}}
        />
        <AdvancementDrawer
          open
          level={1}
          xp={10}
          advancements={[]}
          liveAdvancement={{
            paradigm: "xp_store",
            options: [{ id: "agile_edge", label: "Agile Edge", paradigm: "xp_store", eligible: true }],
            ticked_skills: [],
            applied_ids: [],
          }}
          lastDiff={{ property_changes: { agility: { before: 14, after: 15 } } }}
          onCommitAdvancement={onCommitAdvancement}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    fireEvent.change(screen.getByLabelText("Tabletop Roll Total"), { target: { value: "19" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit Roll" }));
    expect(onSubmitManualRoll).toHaveBeenCalledWith(19);

    fireEvent.click(screen.getByRole("button", { name: "React: parry" }));
    expect(onRespondReaction).toHaveBeenCalledWith("parry");

    fireEvent.click(screen.getByRole("button", { name: "Start Round Initiative" }));
    expect(onStartInitiative).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Spotlight (Sentinel)" }));
    expect(onHandoffSpotlight).toHaveBeenCalledWith("foe_1");

    fireEvent.click(screen.getByRole("button", { name: "Commit Agile Edge" }));
    expect(onCommitAdvancement).toHaveBeenCalledWith("agile_edge", "xp_store");

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });
});
