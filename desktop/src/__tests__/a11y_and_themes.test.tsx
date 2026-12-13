import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App.tsx";
import { BUILTIN_THEMES, THEME_LIST } from "../themes/presets.ts";
import {
  exportRpgThemeJson,
  parseRpgThemeJson,
  resolveLutOverlay,
} from "../themes/themeEngine.ts";

afterEach(() => {
  cleanup();
});

async function runWcagAudit(container: HTMLElement): Promise<axe.Result[]> {
  const results = await axe.run(container, {
    runOnly: {
      type: "tag",
      values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"],
    },
    rules: {
      // JSDOM does not compute real stylesheet contrast; color-pair contrast is verified separately.
      "color-contrast": { enabled: false },
    },
  });
  return results.violations;
}

describe("Meddah 6-Theme Engine & WCAG 2.2 AA Accessibility Gate", () => {
  it("passes axe-core WCAG 2.2 AA audit across all 6 built-in themes", async () => {
    expect(THEME_LIST).toHaveLength(6);
    for (const theme of THEME_LIST) {
      const { container, unmount } = render(<App initialThemeId={theme.id} />);
      expect(document.documentElement.dataset.theme).toBe(theme.id);
      const violations = await runWcagAudit(container);
      expect(violations, `Violations for theme ${theme.id}`).toEqual([]);
      unmount();
    }
  });

  it("passes axe-core audit with High-Contrast mode and opens Accessibility modal dialog", async () => {
    const { container } = render(
      <App initialThemeId="clean_daylight_tabletop" initialHighContrast={true} />,
    );
    expect(document.documentElement.dataset.highContrast).toBe("true");

    const openBtn = screen.getByRole("button", { name: "Accessibility Settings" });
    fireEvent.click(openBtn);
    expect(screen.getByRole("heading", { level: 1, name: /Accessibility & Visual Comfort/i })).toBeTruthy();

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("clamps time-of-day LUT overlays under High-Contrast mode and roundtrips .rpgtheme JSON", () => {
    const theme = BUILTIN_THEMES.arcane_grimoire;
    const normalLut = resolveLutOverlay(theme, "dusk", false);
    expect(normalLut.clamped).toBe(false);
    expect(normalLut.overlay).toContain("rgba");

    const clampedLut = resolveLutOverlay(theme, "dusk", true);
    expect(clampedLut.clamped).toBe(true);
    expect(clampedLut.overlay).toBe("none");

    const exported = exportRpgThemeJson(theme);
    const parsed = parseRpgThemeJson(exported);
    expect(parsed.id).toBe("arcane_grimoire");
    expect(parsed.timepieceSkin).toBe("sundial");
  });

  it("switches workspace tabs and exports .rpgtheme JSON via keyboard-friendly controls", () => {
    render(<App />);
    const vttTab = screen.getByRole("button", { name: "2.5D Tactical VTT" });
    fireEvent.click(vttTab);
    expect(vttTab.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("grid", { name: "2.5D Tactical Map Grid" })).toBeTruthy();

    const exportBtn = screen.getByRole("button", { name: "Export .rpgtheme JSON" });
    fireEvent.click(exportBtn);
    expect(screen.getByLabelText("Exported .rpgtheme JSON")).toBeTruthy();
  });
});
