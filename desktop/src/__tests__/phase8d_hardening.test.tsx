import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ThemeCustomizerDialog } from "../features/workspace/ThemeCustomizerDialog.tsx";
import { BUILTIN_THEMES } from "../themes/presets.ts";
import { applyThemeToDocument } from "../themes/themeEngine.ts";
import type { AccessibilityProfileState } from "../themes/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

const BASE_A11Y: AccessibilityProfileState = {
  cvdMode: "none",
  dualEncoding: true,
  uiScalePercent: 100,
  mudFontSizePx: 16,
  fontFamily: "default",
  highContrast: false,
  reducedMotion: false,
};

describe("PR 8D Theme Customizer ID Fix & Live Accessibility CSS Hooks", () => {
  it("ThemeCustomizerDialog preserves activeTheme.id when applying edits and passes WCAG", async () => {
    const onApplyCustomTheme = vi.fn();
    const { container } = render(
      <ThemeCustomizerDialog
        open
        activeTheme={BUILTIN_THEMES.arcane_grimoire}
        onApplyCustomTheme={onApplyCustomTheme}
        onResetCustomTheme={() => {}}
        onClose={() => {}}
      />,
    );

    fireEvent.change(screen.getByLabelText("Surface Background Hex"), {
      target: { value: "#12101a" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply Custom Theme" }));

    expect(onApplyCustomTheme).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "arcane_grimoire",
        tokens: expect.objectContaining({ surface: "#12101a" }),
      }),
    );

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("applyThemeToDocument drives data-cvd-mode, data-reduced-motion, data-scanlines & data-paper-grain", () => {
    const root = document.createElement("div");

    applyThemeToDocument(
      {
        ...BUILTIN_THEMES.classic_phosphor_mud,
        effects: { ...BUILTIN_THEMES.classic_phosphor_mud.effects, scanlines: true, paperGrain: true },
      },
      "night",
      { ...BASE_A11Y, cvdMode: "protanopia" },
      root,
    );
    expect(root.dataset.cvdMode).toBe("protanopia");
    expect(root.dataset.reducedMotion).toBe("false");
    expect(root.dataset.scanlines).toBe("true");
    expect(root.dataset.paperGrain).toBe("true");

    // Reduced motion disables scanlines; highContrast disables both scanlines and paperGrain
    applyThemeToDocument(
      {
        ...BUILTIN_THEMES.classic_phosphor_mud,
        effects: { ...BUILTIN_THEMES.classic_phosphor_mud.effects, scanlines: true, paperGrain: true },
      },
      "night",
      { ...BASE_A11Y, reducedMotion: true, highContrast: true },
      root,
    );
    expect(root.dataset.reducedMotion).toBe("true");
    expect(root.dataset.scanlines).toBe("false");
    expect(root.dataset.paperGrain).toBe("false");
  });
});
