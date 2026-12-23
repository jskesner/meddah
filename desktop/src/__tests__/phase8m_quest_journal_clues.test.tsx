import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { QuestJournalDrawer } from "../features/quests/QuestJournalDrawer.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("PR 8M QuestJournalDrawer Discovered Clues & Revelations", () => {
  it("renders player-safe discovered clues and revealed revelations with 0 WCAG violations", async () => {
    const { container } = render(
      <AccessibilityProvider>
        <QuestJournalDrawer
          open
          seatRole="player"
          quests={{
            stages: [],
            completed_stages: [],
            clocks: {},
            deeds_count: 1,
            tracked_quest_id: "quest_branch_main",
            quest_graphs: [
              {
                quest_id: "quest_branch_main",
                title: "The Clockwork Conspiracy",
                status: "active",
                current_stage: {
                  stage_id: "act_2_stealth",
                  title: "Follow the Paper Trail",
                  summary: "Confront the archivist with the ledger secret.",
                },
              },
            ],
            discovered_clues: {
              matrix_id: "cm_p8m",
              title: "Conspiracy Matrix",
              discovered_clues: [
                {
                  source_id: "clue_desk",
                  kind: "room_prop",
                  label: "Scratched Desk",
                  revelation_id: "rev_ledger",
                },
              ],
              revealed_revelations: [
                {
                  revelation_id: "rev_ledger",
                  title: "The Forged Charter",
                  secret_summary: "The harbor seal was duplicated.",
                  discovered_count: 1,
                  total_sources: 4,
                },
              ],
            },
          }}
          onClose={() => undefined}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByText("Discovered Clues & Revelations")).toBeTruthy();
    expect(screen.getByText("The Forged Charter")).toBeTruthy();
    expect(screen.getByText(/The harbor seal was duplicated\./i)).toBeTruthy();
    expect(screen.getByText("Scratched Desk")).toBeTruthy();
    expect(screen.getByText(/\[room_prop\]/i)).toBeTruthy();
    expect(await runWcagAudit(container)).toEqual([]);
  });
});
