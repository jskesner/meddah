import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { DirectorControlDrawer } from "../features/director/DirectorControlDrawer.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { QuestJournalDrawer } from "../features/quests/QuestJournalDrawer.tsx";
import { QuestAndCampaignPlannerPanel } from "../features/studios/QuestAndCampaignPlannerPanel.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("Phase 4 Director, Co-GM, Mercy, Dialogue & Quest UI Wiring", () => {
  it("renders QuestJournalDrawer with FoW quests, abandonment voting and passes WCAG audit", async () => {
    const onDirectorAction = vi.fn().mockResolvedValue({});
    const { container } = render(
      <QuestJournalDrawer
        open={true}
        seatRole="host"
        onClose={() => {}}
        onDirectorAction={onDirectorAction}
        quests={{
          stages: [{ stage_id: "s1", title: "Stage 1" }],
          completed_stages: [],
          clocks: {},
          deeds_count: 1,
          tracked_quest_id: "q_main",
          quest_graphs: [
            {
              quest_id: "q_main",
              title: "Sunken Cloister",
              status: "active",
              current_stage: { title: "Question Caretaker", summary: "Ask Orin." },
            },
          ],
          pending_abandonments: [
            { proposal_id: "abd_q_main", quest_id: "q_main", status: "voting" },
          ],
        }}
      />,
    );

    expect(screen.getByText("Sunken Cloister")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Track on Map" }));
    expect(onDirectorAction).toHaveBeenCalledWith("track_quest", { quest_id: "q_main" });

    fireEvent.click(screen.getByRole("button", { name: "Vote Abandon" }));
    expect(onDirectorAction).toHaveBeenCalledWith("quest_abandon_vote", {
      quest_id: "q_main",
      choice: "abandon",
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("renders DirectorControlDrawer AI hot-swap, Co-GM matrix, whispers, RAW mercy levers and passes WCAG audit", async () => {
    const onDirectorAction = vi.fn().mockResolvedValue({});
    const { container } = render(
      <DirectorControlDrawer
        open={true}
        seatRole="host"
        onClose={() => {}}
        onDirectorAction={onDirectorAction}
        director={{
          ai_status: {
            circuit_state: "open",
            status_badge: "[AI Unavailable -> Using Deterministic Engine]",
          },
          provider_config: { tier: "tier_b_local", provider: "ollama", model: "llama3.1:8b" },
          pending_llm_jobs: [{ job_id: "llmjob_000001", label: "gm_turn" }],
          cogm_domains: {
            scene_description: "auto_execute",
            npc_dialogue: "suggest_whisper",
            combat_tactics: "auto_execute",
            rules_oracle: "auto_execute",
            world_generation: "auto_execute",
          },
          pending_whispers: [
            {
              whisper_id: "whsp_0001",
              domain: "npc_dialogue",
              seat_id: "seat_host",
              summary: "NPC reply draft",
              narration_preview: "Orin lowers his voice.",
              status: "pending",
            },
          ],
          gm_preset_id: "rules_as_written",
          difficulty_config: {
            preset_id: "rules_as_written",
            encounter_scaling: "static_raw",
            roll_fudging_policy: "open_raw",
            fudge_rolls: false,
            hint_policy: "raw_checks_only",
            enemy_ruthlessness: "archetype_authentic_raw",
            anti_tpk_policy: "raw_no_intervention",
            anti_tpk_override: false,
          },
          prompt_templates: [{ prompt_id: "tool_proposal", version: "1.0.0" }],
        }}
      />,
    );

    expect(screen.getByText("[AI Unavailable -> Using Deterministic Engine]")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Resolve Deterministically Now" }));
    expect(onDirectorAction).toHaveBeenCalledWith("resolve_llm_now", {
      job_id: "llmjob_000001",
    });

    fireEvent.click(screen.getByRole("button", { name: "Approve & Broadcast" }));
    expect(onDirectorAction).toHaveBeenCalledWith("cogm_resolve_whisper", {
      whisper_id: "whsp_0001",
      decision: "approve",
    });

    fireEvent.click(screen.getByRole("button", { name: /Behind-Screen Fudge: RAW OFF/i }));
    expect(onDirectorAction).toHaveBeenCalledWith("set_gm_preset", {
      preset_id: "rules_as_written",
      fudge_rolls: true,
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("renders QuestAndCampaignPlannerPanel episodes, fronts, 3-clue matrix and passes WCAG audit", async () => {
    const onDirectorAction = vi.fn().mockResolvedValue({});
    const { container } = render(
      <QuestAndCampaignPlannerPanel
        onDirectorAction={onDirectorAction}
        liveDirector={{
          ai_status: {},
          clue_matrix: {
            matrix_id: "clues_1",
            title: "Vault Mystery",
            revelations: {
              rev_main: {
                revelation_id: "rev_main",
                title: "Main Secret",
                clue_sources: [
                  { source_id: "c1", kind: "rumor", label: "Sluice Note", discovered: false },
                ],
              },
            },
          },
          campaign_plan: {
            plan_id: "plan_1",
            title: "Arc 1",
            structure_mode: "tv_episodic",
            front_threats: {
              f1: {
                front_id: "f1",
                title: "Rising Waters",
                impending_doom: "Hall floods",
                clock_id: "flood_clk",
                segments: 6,
                current_value: 2,
                resolved: false,
              },
            },
            episodes: {
              ep_01: {
                episode_id: "ep_01",
                title: "Episode 1",
                current_beat: "inciting_hook",
                turns_elapsed: 4,
                target_turns: 40,
              },
            },
          },
        }}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Advance Beat" }));
    expect(onDirectorAction).toHaveBeenCalledWith("episode_advance_beat", {
      episode_id: "ep_01",
      force_next_beat: true,
    });

    fireEvent.click(screen.getByRole("button", { name: "Advance Front (+1)" }));
    expect(onDirectorAction).toHaveBeenCalledWith("front_advance", {
      front_id: "f1",
      steps: 1,
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("renders MudTerminal NPC topic chips, social contests, stunt cards, blunder banner and passes WCAG audit", async () => {
    const onDirectorAction = vi.fn().mockResolvedValue({ hint_stage: 1, hint_text: "Check dial." });
    const { container } = render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[
            {
              id: "1",
              seq: 1,
              channel: "ic",
              speaker: "Narrator",
              text: "You stand at the gate.",
              roomId: "gate",
              bookmarked: false,
              timestampLabel: "10:00",
            },
          ]}
          hotbarSlots={[]}
          timeSkip={null}
          onSubmitCommand={() => {}}
          onToggleBookmark={() => {}}
          onVoteTimeSkip={() => {}}
          onScheduleConcurrent={() => {}}
          onDirectorAction={onDirectorAction}
          pendingBlunderWarning={{
            warning_id: "b1",
            command_raw: "attack sentinel",
            warning_message: "This blow may prove fatal.",
          }}
          pendingRollPrompts={[
            {
              prompt_id: "prompt_00001",
              action_summary: "vault onto the lintel",
              difficulty_target: 12,
              stakes_summary: "Gain high ground.",
              is_improvised_stunt: true,
            },
          ]}
          dialogueNpcs={[
            {
              npc_id: "npc_orin",
              name: "Orin",
              disposition_tier: "neutral",
              chips: [
                {
                  entry_id: "orin_gate",
                  label: "North Gate",
                  is_rumor: false,
                  unlocked: true,
                  lock_reason: "",
                },
              ],
            },
          ]}
        />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Proceed Anyway" }));
    expect(onDirectorAction).toHaveBeenCalledWith("confirm_blunder", { proceed: true });

    fireEvent.click(screen.getByRole("button", { name: "Create Advantage" }));
    expect(onDirectorAction).toHaveBeenCalledWith("stunt_resolve", {
      prompt_id: "prompt_00001",
      outcome_kind: "create_advantage",
    });

    fireEvent.click(screen.getByRole("button", { name: "Persuade Orin" }));
    expect(onDirectorAction).toHaveBeenCalledWith("dialogue_social_contest", {
      npc_id: "npc_orin",
      social_action: "persuade",
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });
});
