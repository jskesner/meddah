import { useEffect, useId, useState } from "react";
import { AccessibilityProvider, useAccessibility } from "./accessibility/AccessibilityContext.tsx";
import { AccessibilityDialog } from "./accessibility/AccessibilityDialog.tsx";
import { BUILTIN_THEMES, THEME_LIST } from "./themes/presets.ts";
import { applyThemeToDocument, exportRpgThemeJson } from "./themes/themeEngine.ts";
import type { ThemeId, TimeOfDaySlot } from "./themes/types.ts";

export type WorkspaceTab = "play_table" | "vtt_stage" | "character_sheet" | "studios";

const WORKSPACE_TABS: readonly { id: WorkspaceTab; label: string }[] = [
  { id: "play_table", label: "Play Table & MUD" },
  { id: "vtt_stage", label: "2.5D Tactical VTT" },
  { id: "character_sheet", label: "Character Sheet" },
  { id: "studios", label: "Ruleset & World Studios" },
];

const TIME_OF_DAY_OPTIONS: readonly { id: TimeOfDaySlot; label: string }[] = [
  { id: "dawn", label: "Dawn" },
  { id: "day", label: "Daylight" },
  { id: "dusk", label: "Dusk" },
  { id: "night", label: "Night" },
  { id: "deep_indoor", label: "Deep Indoor (Neutral)" },
];

function MeddahWorkspaceShell({ initialThemeId = "obsidian_grimdark" }: { initialThemeId?: ThemeId }) {
  const [themeId, setThemeId] = useState<ThemeId>(initialThemeId);
  const [timeOfDay, setTimeOfDay] = useState<TimeOfDaySlot>("dusk");
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("play_table");
  const [a11yOpen, setA11yOpen] = useState(false);
  const [exportedThemeJson, setExportedThemeJson] = useState<string | null>(null);

  const themeSelectId = useId();
  const todSelectId = useId();
  const { profile, announce } = useAccessibility();

  const activeTheme = BUILTIN_THEMES[themeId];

  useEffect(() => {
    applyThemeToDocument(activeTheme, timeOfDay, profile);
  }, [activeTheme, timeOfDay, profile]);

  const shellKind =
    typeof window !== "undefined" &&
    (window as { meddahDesktop?: { shellKind?: string } }).meddahDesktop?.shellKind === "electron"
      ? "Electron Desktop"
      : "Unified Web Client";

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main workspace
      </a>

      <header className="top-header">
        <div className="brand-row">
          <h1>Meddah Story Engine</h1>
          <span className="status-pill" aria-label={`Runtime mode ${shellKind}`}>
            <span aria-hidden="true">&#9672;</span>
            <span>{shellKind}</span>
          </span>
          <span className="status-pill" aria-label={`Hardware tier Tier A Zero AI`}>
            <span aria-hidden="true">&#9673;</span>
            <span>Tier A · Deterministic</span>
          </span>
        </div>

        <div className="header-controls">
          <div className="control-inline">
            <label htmlFor={themeSelectId}>Theme</label>
            <select
              id={themeSelectId}
              value={themeId}
              onChange={(e) => {
                const next = e.target.value as ThemeId;
                setThemeId(next);
                setExportedThemeJson(null);
                announce(`Switched theme to ${BUILTIN_THEMES[next].name}`);
              }}
            >
              {THEME_LIST.map((theme) => (
                <option key={theme.id} value={theme.id}>
                  {theme.name}
                </option>
              ))}
            </select>
          </div>

          <div className="control-inline">
            <label htmlFor={todSelectId}>Lighting LUT</label>
            <select
              id={todSelectId}
              value={timeOfDay}
              onChange={(e) => setTimeOfDay(e.target.value as TimeOfDaySlot)}
            >
              {TIME_OF_DAY_OPTIONS.map((slot) => (
                <option key={slot.id} value={slot.id}>
                  {slot.label}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setA11yOpen(true)}
          >
            Accessibility Settings
          </button>
        </div>
      </header>

      <nav className="workspace-nav" aria-label="Workspace Views">
        {WORKSPACE_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            className="nav-tab"
            aria-pressed={activeTab === tab.id}
            onClick={() => {
              setActiveTab(tab.id);
              announce(`Opened ${tab.label}`);
            }}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      <div className="workspace-grid">
        <main id="main-content" tabIndex={-1} className="panel">
          <h2>{WORKSPACE_TABS.find((t) => t.id === activeTab)?.label}</h2>
          <p>
            Active theme: <strong>{activeTheme.name}</strong> ({activeTheme.timepieceSkin}) · LUT:{" "}
            <strong>{profile.highContrast ? "Neutral Clamped (High Contrast)" : timeOfDay}</strong>
          </p>

          {activeTab === "play_table" && (
            <ul className="mud-stream" aria-label="Narrative Log Preview">
              <li className="mud-entry-narrator">
                Lantern smoke curls beneath the vaulted ribs of the sunken vestibule.
              </li>
              <li className="mud-entry-dialogue">
                Aria whispers cleanly across the flagstones, &quot;Stay clear of the north seal.&quot;
              </li>
              <li className="mud-entry-system">
                [VM] Deterministic ruleset resolved in 0 LLM calls.
              </li>
            </ul>
          )}

          {activeTab === "vtt_stage" && (
            <p>
              2.5D Tactical Grid/Hex Spatial Engine connected: LoS ray-casting, 3-state FoW,
              corner-to-corner Cover Calculator, and PixiJS viewport host ready.
            </p>
          )}

          {activeTab === "character_sheet" && (
            <p>
              Dynamic Character Sheet slot ready for inline overrides, form shifting, and
              disguise wardrobe presets.
            </p>
          )}

          {activeTab === "studios" && (
            <p>
              Visual Ruleset Studio, Compendium Manager, and World/Dungeon Studio slot ready.
            </p>
          )}

          <div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                setExportedThemeJson(exportRpgThemeJson(activeTheme));
                announce(`Exported ${activeTheme.name} theme schema JSON`);
              }}
            >
              Export .rpgtheme JSON
            </button>
          </div>

          {exportedThemeJson && (
            <pre className="theme-export-preview" aria-label="Exported .rpgtheme JSON">
              <code>{exportedThemeJson}</code>
            </pre>
          )}
        </main>

        <aside className="panel" aria-label="Session Status">
          <h2>Timepiece &amp; Safety</h2>
          <p>
            Timepiece Skin: <code>{activeTheme.timepieceSkin}</code>
          </p>
          <p>
            Dual Encoding:{" "}
            <span className="status-pill">
              <span aria-hidden="true">&#10003;</span>
              <span>{profile.dualEncoding ? "Enabled" : "Off"}</span>
            </span>
          </p>
          <p>
            High Contrast:{" "}
            <span>{profile.highContrast ? "Active (WCAG AAA)" : "Standard (WCAG AA)"}</span>
          </p>
        </aside>
      </div>

      <footer className="app-footer">
        Meddah Universal Story Engine · Phase 6A Unified Shell · Zero-AI First-Class Mode
      </footer>

      <AccessibilityDialog open={a11yOpen} onClose={() => setA11yOpen(false)} />
    </div>
  );
}

export function App({
  initialThemeId = "obsidian_grimdark",
  initialHighContrast = false,
}: {
  initialThemeId?: ThemeId;
  initialHighContrast?: boolean;
}) {
  return (
    <AccessibilityProvider initialProfile={{ highContrast: initialHighContrast }}>
      <MeddahWorkspaceShell initialThemeId={initialThemeId} />
    </AccessibilityProvider>
  );
}
