import { BUILTIN_THEMES } from "./presets.ts";
import type {
  AccessibilityProfileState,
  MeddahThemeDefinition,
  TimeOfDaySlot,
} from "./types.ts";

export interface AppliedThemeResult {
  themeId: string;
  colorScheme: "dark" | "light";
  lutOverlay: string;
  lutClampedForHighContrast: boolean;
}

const FONT_STACK_BY_A11Y: Record<AccessibilityProfileState["fontFamily"], string | null> = {
  default: null,
  atkinson_hyperlegible: "'Atkinson Hyperlegible', Inter, system-ui, sans-serif",
  opendyslexic: "'OpenDyslexic', Verdana, system-ui, sans-serif",
};

export function resolveLutOverlay(
  theme: MeddahThemeDefinition,
  timeOfDay: TimeOfDaySlot,
  highContrast: boolean,
): { overlay: string; clamped: boolean } {
  if (highContrast) {
    return { overlay: "none", clamped: true };
  }
  return { overlay: theme.timeOfDayLut[timeOfDay], clamped: false };
}

export function applyThemeToDocument(
  theme: MeddahThemeDefinition,
  timeOfDay: TimeOfDaySlot,
  accessibility: AccessibilityProfileState,
  root: HTMLElement = document.documentElement,
): AppliedThemeResult {
  const { overlay, clamped } = resolveLutOverlay(theme, timeOfDay, accessibility.highContrast);

  const tokens = accessibility.highContrast
    ? theme.colorScheme === "dark"
      ? {
          ...theme.tokens,
          surface: "#000000",
          elevated: "#0a0a0a",
          border: "#ffffff",
          textPrimary: "#ffffff",
          textMuted: "#e5e7eb",
          accent: "#facc15",
          accentText: "#000000",
        }
      : {
          ...theme.tokens,
          surface: "#ffffff",
          elevated: "#ffffff",
          border: "#000000",
          textPrimary: "#000000",
          textMuted: "#111827",
          accent: "#0000cc",
          accentText: "#ffffff",
        }
    : theme.tokens;

  root.dataset.theme = theme.id;
  root.dataset.timepieceSkin = theme.timepieceSkin;
  root.dataset.cvdMode = accessibility.cvdMode;
  root.dataset.highContrast = String(accessibility.highContrast);
  root.dataset.reducedMotion = String(accessibility.reducedMotion);
  root.dataset.scanlines = String(
    Boolean(theme.effects.scanlines && !accessibility.highContrast && !accessibility.reducedMotion),
  );
  root.dataset.paperGrain = String(Boolean(theme.effects.paperGrain && !accessibility.highContrast));
  root.style.colorScheme = theme.colorScheme;

  root.style.setProperty("--surface", tokens.surface);
  root.style.setProperty("--elevated", tokens.elevated);
  root.style.setProperty("--border", tokens.border);
  root.style.setProperty("--text-primary", tokens.textPrimary);
  root.style.setProperty("--text-muted", tokens.textMuted);
  root.style.setProperty("--accent", tokens.accent);
  root.style.setProperty("--accent-text", tokens.accentText);
  root.style.setProperty("--danger", tokens.danger);
  root.style.setProperty("--success", tokens.success);
  root.style.setProperty("--mud-narrator", tokens.mudNarrator);
  root.style.setProperty("--mud-dialogue", tokens.mudDialogue);
  root.style.setProperty("--mud-system", tokens.mudSystem);
  root.style.setProperty("--vtt-grid", tokens.vttGrid);
  root.style.setProperty("--vtt-fog", tokens.vttFog);
  root.style.setProperty("--tod-lut-overlay", overlay === "none" ? "transparent" : overlay);
  root.style.setProperty("--radius-panel", `${theme.effects.borderRadiusPx}px`);
  root.style.setProperty("--panel-blur", `${accessibility.highContrast ? 0 : theme.effects.panelBlurPx}px`);
  root.style.setProperty("--ui-scale", `${accessibility.uiScalePercent}%`);
  root.style.setProperty("--mud-font-size", `${accessibility.mudFontSizePx}px`);

  const fontOverride = FONT_STACK_BY_A11Y[accessibility.fontFamily];
  root.style.setProperty("--font-ui", fontOverride ?? theme.fonts.ui);
  root.style.setProperty("--font-narrative", fontOverride ?? theme.fonts.narrative);
  root.style.setProperty("--font-mono", theme.fonts.mono);

  return {
    themeId: theme.id,
    colorScheme: theme.colorScheme,
    lutOverlay: overlay,
    lutClampedForHighContrast: clamped,
  };
}

export function exportRpgThemeJson(theme: MeddahThemeDefinition): string {
  return `${JSON.stringify(theme, null, 2)}\n`;
}

export function parseRpgThemeJson(raw: string): MeddahThemeDefinition {
  const parsed: unknown = JSON.parse(raw);
  if (typeof parsed !== "object" || parsed === null) {
    throw new Error("Invalid .rpgtheme JSON: expected object.");
  }
  const obj = parsed as Partial<MeddahThemeDefinition>;
  if (obj.schemaVersion !== "1.0" || !obj.id || !obj.name || !obj.tokens || !obj.timeOfDayLut) {
    throw new Error("Invalid .rpgtheme JSON: missing required schema fields.");
  }
  const base = BUILTIN_THEMES[obj.id] ?? BUILTIN_THEMES.obsidian_grimdark;
  return {
    ...base,
    ...obj,
    tokens: { ...base.tokens, ...obj.tokens },
    timeOfDayLut: { ...base.timeOfDayLut, ...obj.timeOfDayLut },
    fonts: { ...base.fonts, ...obj.fonts },
    effects: { ...base.effects, ...obj.effects },
  };
}
