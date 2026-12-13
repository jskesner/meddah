export type ThemeId =
  | "obsidian_grimdark"
  | "arcane_grimoire"
  | "classic_phosphor_mud"
  | "cyberpunk_neon_hud"
  | "astral_sci_fi_glass"
  | "clean_daylight_tabletop";

export type TimepieceSkin =
  | "pocket_watch"
  | "sundial"
  | "phosphor_ascii"
  | "nixie_chronometer"
  | "celestial_orrery"
  | "minimalist_ring";

export type TimeOfDaySlot = "dawn" | "day" | "dusk" | "night" | "deep_indoor";

export interface TimeOfDayLut {
  dawn: string;
  day: string;
  dusk: string;
  night: string;
  deep_indoor: string;
}

export interface ThemeColorTokens {
  surface: string;
  elevated: string;
  border: string;
  textPrimary: string;
  textMuted: string;
  accent: string;
  accentText: string;
  danger: string;
  success: string;
  mudNarrator: string;
  mudDialogue: string;
  mudSystem: string;
  vttGrid: string;
  vttFog: string;
}

export interface ThemeFontTokens {
  ui: string;
  narrative: string;
  mono: string;
}

export interface ThemeEffectTokens {
  panelBlurPx: number;
  borderRadiusPx: number;
  scanlines: boolean;
  paperGrain: boolean;
}

export interface MeddahThemeDefinition {
  schemaVersion: "1.0";
  id: ThemeId;
  name: string;
  colorScheme: "dark" | "light";
  timepieceSkin: TimepieceSkin;
  timeOfDayLut: TimeOfDayLut;
  tokens: ThemeColorTokens;
  fonts: ThemeFontTokens;
  effects: ThemeEffectTokens;
}

export type CvdMode = "none" | "protanopia" | "deuteranopia" | "tritanopia" | "monochromacy";
export type AccessibilityFont = "default" | "atkinson_hyperlegible" | "opendyslexic";

export interface AccessibilityProfileState {
  cvdMode: CvdMode;
  dualEncoding: boolean;
  uiScalePercent: number;
  mudFontSizePx: number;
  fontFamily: AccessibilityFont;
  highContrast: boolean;
  reducedMotion: boolean;
}
