import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App.tsx";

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

describe("Phase 6D Dynamic Character Sheet, Capabilities Deck, Inventory & Visual Studios", () => {
  it("supports Form Switcher auto-swap, Disguise Wardrobe perceived view, SHEET_OVERRIDE & roll-bypass", async () => {
    const { container } = render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Character Sheet" }));

    // Initial state
    expect(screen.getByTestId("char-display-name").textContent).toContain("Rowan");
    expect(screen.getByTestId("stat-value-str").textContent).toContain("16 (+3)");

    // Form Switcher auto-swap -> portrait, token, topology, and stat/defense deltas
    fireEvent.click(screen.getByRole("button", { name: "Dire Wolf (Wild Shape)" }));
    expect(screen.getByTestId("char-portrait-preview").textContent).toContain("Silver-Furred Wolf");
    expect(screen.getByTestId("char-token-preview").textContent).toContain("Dire Wolf [Rowan]");
    expect(screen.getByTestId("char-topology-badge").textContent).toContain("quadruped_beast");
    expect(screen.getByTestId("stat-value-str").textContent).toContain("20 (+5)");
    expect(screen.getByTestId("char-defense").textContent).toBe("15");

    // Disguise Wardrobe + Perceived Identity View
    fireEvent.change(screen.getByLabelText("Disguise Wardrobe"), {
      target: { value: "crypt_acolyte" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Perceived Identity View" }));
    expect(screen.getByTestId("char-display-name").textContent).toContain("Brother Corvus");

    // SHEET_OVERRIDE direct edit mode
    fireEvent.click(screen.getByRole("button", { name: "SHEET_OVERRIDE Edit Mode" }));
    fireEvent.change(screen.getByLabelText("Override INT"), { target: { value: "18" } });
    fireEvent.click(screen.getByRole("button", { name: "Save SHEET_OVERRIDE Values" }));
    expect(screen.getByTestId("stat-value-int").textContent).toContain("18 (+4)");

    // Roll-bypass mode
    fireEvent.click(screen.getByRole("button", { name: "Bypass Player Rolls" }));
    expect(
      screen.getByRole("button", { name: "Apply Ward Litany Aegis (Roll Bypassed)" }),
    ).toBeTruthy();

    // Capabilities Deck tabs + Stance recalculation + Arrow-key tablist navigation
    const spellsTab = screen.getByRole("tab", { name: "Spells & Powers" });
    spellsTab.focus();
    fireEvent.keyDown(spellsTab, { key: "ArrowRight" });
    expect(
      screen.getByRole("tab", { name: "Special Actions & Feats" }).getAttribute("aria-selected"),
    ).toBe("true");

    fireEvent.click(screen.getByRole("button", { name: "Pin Sun-Steel Cleave" }));
    fireEvent.click(screen.getByRole("tab", { name: "Passives & Stances" }));
    fireEvent.click(screen.getByRole("button", { name: "Toggle Defensive Stance" }));
    expect(screen.getByTestId("char-defense").textContent).toBe("17");

    fireEvent.click(screen.getByRole("tab", { name: "Reactive Triggers" }));
    fireEvent.change(screen.getByLabelText("Policy (Opportunity Attack)"), {
      target: { value: "smart_ask" },
    });

    // Layered Inventory & Apparel + Audit Log tabs
    fireEvent.click(screen.getByRole("tab", { name: "Layered Inventory & Apparel" }));
    expect(screen.getByTestId("inventory-weight-readout").textContent).toContain("24 / 36 lb");
    fireEvent.click(screen.getByRole("button", { name: "Unequip Iron Mail Hauberk" }));
    expect(screen.getByRole("button", { name: "Equip Iron Mail Hauberk" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Move Silver Chalk to Expedition Pack" }));

    fireEvent.click(screen.getByRole("tab", { name: "Sheet Audit Log" }));
    expect(screen.getByText(/Updated direct-sheet overrides/)).toBeTruthy();

    expect(await auditWcag(container)).toEqual([]);
  });

  it("runs 3-Mode Character Builder and Advancement Drawer with zero WCAG violations", async () => {
    const { container } = render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Character Sheet" }));

    // 3-Mode Character Builder modal
    fireEvent.click(screen.getByRole("button", { name: "3-Mode Builder" }));
    expect(screen.getByRole("heading", { level: 1, name: "3-Mode Character Builder" })).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Point-Buy Editor" }));
    fireEvent.click(screen.getByRole("button", { name: "Increase INT" }));
    fireEvent.click(screen.getByRole("button", { name: "Quick Template" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply Dusk Infiltrator (Stealth)" }));
    expect(screen.getByTestId("char-display-name").textContent).toContain("Vesper");

    // Advancement Drawer modal
    fireEvent.click(screen.getByRole("button", { name: /Advancement Drawer/i }));
    expect(
      screen.getByRole("heading", { level: 1, name: "Character Advancement Drawer" }),
    ).toBeTruthy();
    expect(await auditWcag(container)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: "Commit Level 2 Warden Tier" }));
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.getByTestId("char-display-name").textContent).toContain("Level 2");
  });

  it("operates Visual Ruleset Studio, Compendium, Custom Commands & World/Oracle/Linter Studio", async () => {
    const { container } = render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Ruleset & World Studios" }));

    // Visual Ruleset Formula Sandbox & export
    fireEvent.click(screen.getByRole("button", { name: "Evaluate Formula" }));
    expect(screen.getByTestId("formula-sandbox-result").textContent).toContain("1d20(");
    fireEvent.click(screen.getByRole("button", { name: "Export .rpgrules Preview" }));
    expect(screen.getByLabelText("Exported .rpgrules JSON")).toBeTruthy();

    // Compendium Catalog Studio
    fireEvent.click(screen.getByRole("tab", { name: "Compendium Catalog Studio" }));
    fireEvent.click(screen.getByRole("button", { name: "Clone Ward Shield" }));
    expect(screen.getByText("Ward Shield (Clone)")).toBeTruthy();

    // Custom Command & Emote Studio
    fireEvent.click(screen.getByRole("tab", { name: "Custom Command & Emote Studio" }));
    fireEvent.click(screen.getByRole("button", { name: "Register Custom Command" }));
    expect(screen.getByText(/> recite_litany/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Register Social Emote" }));
    expect(screen.getByText(/:flourish/)).toBeTruthy();

    // Unified World, Dungeon, NPC, Dialogue, Oracle & Linter Studio
    fireEvent.click(
      screen.getByRole("tab", { name: "World, Dungeon, NPC, Oracle & Linter Studio" }),
    );
    fireEvent.change(screen.getByLabelText("New Room Name"), { target: { value: "Bone Pit" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Room Node" }));
    expect(screen.getByTestId("cow-overlay-badge").textContent).toContain("1");
    expect(screen.getByText(/Bone Pit/)).toBeTruthy();

    // NPC & Dialogue Broker
    fireEvent.click(screen.getByRole("tab", { name: "NPC & Dialogue Broker" }));
    fireEvent.click(screen.getByRole("button", { name: "Preview Topic (Secret Ossuary Key)" }));
    expect(screen.getByTestId("dialogue-preview-output").textContent).toContain(
      "requires friendly disposition",
    );
    fireEvent.change(screen.getByLabelText("Disposition Tier"), { target: { value: "friendly" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview Topic (Secret Ossuary Key)" }));
    expect(screen.getByTestId("dialogue-preview-output").textContent).toContain("brass passkey");

    // Solo Oracle & Meaning Table
    fireEvent.click(screen.getByRole("tab", { name: "Solo Oracle & Director" }));
    fireEvent.click(screen.getByRole("button", { name: "Roll Fate Oracle" }));
    fireEvent.click(screen.getByRole("button", { name: "Roll Meaning Table" }));
    expect(screen.getByTestId("oracle-result").textContent).toContain("d100(");
    expect(screen.getByTestId("meaning-result").textContent).toContain("Meaning Oracle:");

    // Consistency Linter
    fireEvent.click(screen.getByRole("tab", { name: "Consistency Linter" }));
    fireEvent.click(screen.getByRole("button", { name: "Run Consistency Linter" }));
    expect(screen.getByText(/LINT-RULESET-VM/)).toBeTruthy();
    expect(screen.getByText(/LINT-3CLUE-MATRIX/)).toBeTruthy();

    expect(await auditWcag(container)).toEqual([]);
  });
});
