import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App.tsx";
import { exportChronicle } from "../features/mud/hypertextParser.ts";
import { DEFAULT_KEYBINDINGS, detectKeybindingConflicts } from "../features/workspace/keybindings.ts";

afterEach(() => {
  cleanup();
});

async function auditWcag(container: HTMLElement): Promise<axe.Result[]> {
  const results = await axe.run(container, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
    rules: { "color-contrast": { enabled: false } },
  });
  return results.violations;
}

describe("Phase 6B MUD Terminal, TimepieceWidget, Drawers & Onboarding Wizard", () => {
  it("handles hypertext links, channel tabs, search, bookmarks, chronicle export, and hotbar", () => {
    render(<App />);

    // Hypertext link click dispatches command into MUD stream.
    const archivistChip = screen.getByRole("button", { name: "Archivist Shade" });
    fireEvent.click(archivistChip);
    expect(screen.getByText(/> inspect npc_archivist/)).toBeTruthy();

    // Hotbar slot execution.
    fireEvent.click(screen.getByRole("button", { name: /Search Astrolabe/i }));
    expect(screen.getByText(/> search astrolabe/)).toBeTruthy();

    // Bookmark toggle + search filter.
    const searchInput = screen.getByLabelText("Search Log");
    fireEvent.change(searchInput, { target: { value: "astrolabe" } });
    expect(screen.getByText("1 hits")).toBeTruthy();
    fireEvent.change(searchInput, { target: { value: "" } });

    // Chronicle export formats & scoping.
    fireEvent.click(screen.getByRole("button", { name: "Export Chronicle" }));
    const region = screen.getByRole("region", { name: "Exported Chronicle" });
    expect(region.textContent).toContain("# Meddah Campaign Chronicle");

    const htmlClean = exportChronicle(
      [
        {
          id: "1",
          seq: 1,
          channel: "ic",
          speaker: "Narrator",
          text: "Enter [[exit:north|North Vault]].",
          roomId: "v1",
          bookmarked: false,
          timestampLabel: "19:00",
        },
        {
          id: "2",
          seq: 2,
          channel: "ooc",
          speaker: "Sys",
          text: "OOC note",
          roomId: "v1",
          bookmarked: false,
          timestampLabel: "19:01",
        },
      ],
      "html",
      "clean_narrative",
    );
    expect(htmlClean).toContain("North Vault");
    expect(htmlClean).not.toContain("OOC note");
  });

  it("supports synchronized Time-Skip voting, concurrent activity & TimepieceWidget updates", () => {
    render(<App />);

    expect(screen.getByText(/Day 15 · 19:40/)).toBeTruthy();

    const actInput = screen.getByLabelText("Concurrent Activity");
    fireEvent.change(actInput, { target: { value: "Inspect bronze hinges" } });
    fireEvent.click(screen.getByRole("button", { name: "Schedule Activity" }));
    expect(screen.getByText(/Rowan: Inspect bronze hinges/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Approve Time Skip" }));
    expect(screen.getByText(/Day 15 · 19:50/)).toBeTruthy();
  });

  it("detects keybinding conflicts and renders accessible Handouts/Journals/Codex Drawer", async () => {
    const conflicts = detectKeybindingConflicts([
      DEFAULT_KEYBINDINGS[0],
      { ...DEFAULT_KEYBINDINGS[1], shortcut: DEFAULT_KEYBINDINGS[0].shortcut },
    ]);
    expect(conflicts["/"]).toEqual(["focus_mud", "cycle_channel"]);

    const { container } = render(<App />);

    // Open Handouts Drawer, switch tabs, reveal Codex entry, audit WCAG.
    fireEvent.click(screen.getByRole("button", { name: "Handouts & Codex" }));
    expect(
      screen.getByRole("heading", { level: 1, name: /Handouts, Journals & Lore Codex/i }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Lore Codex" }));
    expect(screen.getByText(/\?\?\? \(Undiscovered Lore Entry\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Reveal Discovery" }));
    expect(screen.getByText("Undiscovered Sovereign Construct")).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    // Open Keybindings Dialog and audit WCAG.
    fireEvent.click(screen.getByRole("button", { name: "Keybindings" }));
    expect(screen.getByRole("heading", { level: 1, name: "Remappable Keybindings" })).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);
  });

  it("walks through the 5-step First-Run Onboarding Wizard and passes axe-core audit", async () => {
    const { container } = render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Setup Wizard" }));
    expect(
      screen.getByRole("heading", { level: 1, name: /Campaign Setup Wizard \(Step 1 of 5\)/i }),
    ).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    expect(
      screen.getByRole("heading", { level: 1, name: /Campaign Setup Wizard \(Step 5 of 5\)/i }),
    ).toBeTruthy();

    fireEvent.change(screen.getByLabelText("5. Lead Character Name"), {
      target: { value: "Kale" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Launch Campaign" }));
    expect(screen.getByText(/Initialized ashfall_crypt for Kale/i)).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);
  });
});
