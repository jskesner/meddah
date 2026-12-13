import { useEffect, useId, useState } from "react";
import { AccessibilityProvider, useAccessibility } from "./accessibility/AccessibilityContext.tsx";
import { AccessibilityDialog } from "./accessibility/AccessibilityDialog.tsx";
import { CharacterWorkspace } from "./features/character/CharacterWorkspace.tsx";
import type { CapabilityEntry } from "./features/character/characterTypes.ts";
import { HandoutsDrawer } from "./features/handouts/HandoutsDrawer.tsx";
import { MudTerminal } from "./features/mud/MudTerminal.tsx";
import { StudiosWorkspace } from "./features/studios/StudiosWorkspace.tsx";
import { TacticalVttStage } from "./features/vtt/TacticalVttStage.tsx";
import type {
  CommsChannelId,
  HotbarSlot,
  MudLogEntry,
  TimeSkipProposalState,
  TimeSkipVote,
} from "./features/mud/mudTypes.ts";
import {
  CampaignSetupWizard,
  type OnboardingConfig,
} from "./features/onboarding/CampaignSetupWizard.tsx";
import { KeybindingsDialog } from "./features/workspace/KeybindingsDialog.tsx";
import { TimepieceWidget } from "./features/workspace/TimepieceWidget.tsx";
import {
  DEFAULT_KEYBINDINGS,
  WORKSPACE_PRESETS,
  type KeybindingEntry,
  type WorkspacePresetId,
} from "./features/workspace/keybindings.ts";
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

const INITIAL_MUD_ENTRIES: readonly MudLogEntry[] = [
  {
    id: "m1",
    seq: 1,
    channel: "ic",
    speaker: "Narrator",
    text: "Lantern smoke curls beneath the vaulted ribs of [[exit:sunken_vault|Sunken Vault]]. The [[entity:npc_archivist|Archivist Shade]] waits beside an engraved [[item:ward_sigil|Ward Sigil]].",
    language: "Common",
    roomId: "sunken_vestibule",
    bookmarked: false,
    timestampLabel: "19:35",
  },
  {
    id: "m2",
    seq: 2,
    channel: "comms",
    speaker: "Aria",
    text: "Stay clear of the north seal until we check the ward inscription.",
    language: "Elvish",
    roomId: "sunken_vestibule",
    bookmarked: true,
    bookmarkTag: "Ward Clue",
    timestampLabel: "19:36",
  },
  {
    id: "m3",
    seq: 3,
    channel: "ooc",
    speaker: "System",
    text: "Deterministic Tier A ruleset active (0 LLM calls).",
    language: "Common",
    roomId: "sunken_vestibule",
    bookmarked: false,
    timestampLabel: "19:37",
  },
];

const INITIAL_HOTBAR: readonly HotbarSlot[] = [
  { slotNumber: 1, label: "Look", command: "look" },
  { slotNumber: 2, label: "Search Astrolabe", command: "search astrolabe", costLabel: "1 Act" },
  { slotNumber: 3, label: "Ward Shield", command: "use ward_shield", costLabel: "1 Act" },
  { slotNumber: 4, label: "Strike", command: "attack sentinel", costLabel: "1 Act" },
  { slotNumber: 5, label: "Rest", command: "rest", costLabel: "10m" },
];

const INITIAL_TIMESKIP: TimeSkipProposalState = {
  proposalId: "ts_1",
  label: "Recite Ward Litany & Bandage",
  durationSeconds: 600,
  proposer: "Rowan",
  status: "pending",
  votes: {},
  concurrentActivities: [],
};

function MeddahWorkspaceShell({ initialThemeId = "obsidian_grimdark" }: { initialThemeId?: ThemeId }) {
  const [themeId, setThemeId] = useState<ThemeId>(initialThemeId);
  const [timeOfDay, setTimeOfDay] = useState<TimeOfDaySlot>("dusk");
  const [workspacePreset, setWorkspacePreset] = useState<WorkspacePresetId>("balanced_split");
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("play_table");
  const [a11yOpen, setA11yOpen] = useState(false);
  const [handoutsOpen, setHandoutsOpen] = useState(false);
  const [keybindingsOpen, setKeybindingsOpen] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [exportedThemeJson, setExportedThemeJson] = useState<string | null>(null);

  const [entries, setEntries] = useState<MudLogEntry[]>([...INITIAL_MUD_ENTRIES]);
  const [hotbarSlots, setHotbarSlots] = useState<HotbarSlot[]>([...INITIAL_HOTBAR]);
  const [elapsedSeconds, setElapsedSeconds] = useState(14 * 86400 + 19 * 3600 + 40 * 60);
  const [timeSkip, setTimeSkip] = useState<TimeSkipProposalState | null>(INITIAL_TIMESKIP);
  const [keybindings, setKeybindings] = useState<KeybindingEntry[]>([...DEFAULT_KEYBINDINGS]);
  const [campaignLabel, setCampaignLabel] = useState("Sunken Crypt of Ashfall (classic_d20_fantasy)");

  const themeSelectId = useId();
  const todSelectId = useId();
  const presetSelectId = useId();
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

  function handleSubmitCommand(command: string, channel: CommsChannelId, language: string) {
    const isComms = channel !== "say" || command.startsWith("say ");
    const entryChannel = channel === "ooc" ? "ooc" : isComms ? "comms" : "ic";
    setEntries((prev) => [
      ...prev,
      {
        id: `m_${prev.length + 1}`,
        seq: prev.length + 1,
        channel: entryChannel,
        speaker: channel === "party_tac" ? "PartyTac" : "Rowan",
        text: `> ${command}`,
        language,
        roomId: "sunken_vestibule",
        bookmarked: false,
        timestampLabel: "19:41",
      },
    ]);
  }

  function handleToggleBookmark(entryId: string) {
    setEntries((prev) =>
      prev.map((e) => (e.id === entryId ? { ...e, bookmarked: !e.bookmarked } : e)),
    );
  }

  function handleVoteTimeSkip(vote: TimeSkipVote) {
    if (!timeSkip) return;
    if (vote === "approve") {
      setElapsedSeconds((sec) => sec + timeSkip.durationSeconds);
      setTimeSkip({ ...timeSkip, status: "committed", votes: { ...timeSkip.votes, seat_1: vote } });
      return;
    }
    setTimeSkip({
      ...timeSkip,
      status: vote === "hold_act_first" ? "held" : "exploring",
      votes: { ...timeSkip.votes, seat_1: vote },
    });
  }

  function handleScheduleConcurrent(activity: string) {
    if (!timeSkip) return;
    setTimeSkip({
      ...timeSkip,
      concurrentActivities: [...timeSkip.concurrentActivities, { actor: "Rowan", activity }],
    });
  }

  function handleOnboardingComplete(cfg: OnboardingConfig) {
    setCampaignLabel(`${cfg.worldStarter} (${cfg.rulesetId} · ${cfg.hardwareTier})`);
    setEntries((prev) => [
      ...prev,
      {
        id: `m_${prev.length + 1}`,
        seq: prev.length + 1,
        channel: "ooc",
        speaker: "Onboarding",
        text: `Initialized ${cfg.worldStarter} for ${cfg.characterName || "Rowan"} [${cfg.contentRating}].`,
        language: "Common",
        roomId: "entry",
        bookmarked: false,
        timestampLabel: "19:42",
      },
    ]);
  }

  function handlePinCapabilityToHotbar(cap: CapabilityEntry) {
    setHotbarSlots((prev) => {
      if (prev.some((slot) => slot.label === cap.name)) return prev;
      return [
        ...prev,
        {
          slotNumber: prev.length + 1,
          label: cap.name,
          command: `use ${cap.id.replace(/^cap_/, "")}`,
          costLabel: cap.actionCost,
        },
      ];
    });
    announce(`Pinned ${cap.name} to quick-action hotbar`);
  }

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
          <span className="status-pill" aria-label="Active campaign summary">
            <span aria-hidden="true">&#9673;</span>
            <span>{campaignLabel}</span>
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

          <div className="control-inline">
            <label htmlFor={presetSelectId}>Layout</label>
            <select
              id={presetSelectId}
              value={workspacePreset}
              onChange={(e) => setWorkspacePreset(e.target.value as WorkspacePresetId)}
            >
              {WORKSPACE_PRESETS.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>

          <button type="button" className="btn btn-secondary" onClick={() => setHandoutsOpen(true)}>
            Handouts &amp; Codex
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setKeybindingsOpen(true)}
          >
            Keybindings
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setWizardOpen(true)}>
            Setup Wizard
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setA11yOpen(true)}>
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

      <div className="workspace-grid" data-workspace-preset={workspacePreset}>
        <main id="main-content" tabIndex={-1} className="panel">
          <h2>{WORKSPACE_TABS.find((t) => t.id === activeTab)?.label}</h2>
          <p>
            Active theme: <strong>{activeTheme.name}</strong> ({activeTheme.timepieceSkin}) · LUT:{" "}
            <strong>{profile.highContrast ? "Neutral Clamped (High Contrast)" : timeOfDay}</strong>
          </p>

          {activeTab === "play_table" && (
            <MudTerminal
              entries={entries}
              hotbarSlots={hotbarSlots}
              timeSkip={timeSkip}
              onSubmitCommand={handleSubmitCommand}
              onToggleBookmark={handleToggleBookmark}
              onVoteTimeSkip={handleVoteTimeSkip}
              onScheduleConcurrent={handleScheduleConcurrent}
            />
          )}

          {activeTab === "vtt_stage" && (
            <TacticalVttStage
              timeOfDay={timeOfDay}
              highContrast={profile.highContrast}
              dualEncoding={profile.dualEncoding}
              lutTintColor={activeTheme.timeOfDayLut[timeOfDay]}
            />
          )}

          {activeTab === "character_sheet" && (
            <CharacterWorkspace onPinCapabilityToHotbar={handlePinCapabilityToHotbar} />
          )}

          {activeTab === "studios" && <StudiosWorkspace />}

          <div className="theme-export-row">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setExportedThemeJson(exportRpgThemeJson(activeTheme));
                announce(`Exported ${activeTheme.name} theme schema JSON`);
              }}
            >
              Export .rpgtheme JSON
            </button>
          </div>

          {exportedThemeJson && (
            <pre
              className="theme-export-preview"
              role="region"
              aria-label="Exported .rpgtheme JSON"
              tabIndex={0}
            >
              <code>{exportedThemeJson}</code>
            </pre>
          )}
        </main>

        <aside className="panel" aria-label="Session Status">
          <h2>Timepiece &amp; Safety</h2>
          <TimepieceWidget
            skin={activeTheme.timepieceSkin}
            elapsedWorldSeconds={elapsedSeconds}
            timeOfDay={timeOfDay}
            highContrast={profile.highContrast}
            onProposeQuickSkip={() =>
              setTimeSkip({
                proposalId: `ts_${elapsedSeconds}`,
                label: "Short Rest / Scout Beat",
                durationSeconds: 600,
                proposer: "Rowan",
                status: "pending",
                votes: {},
                concurrentActivities: [],
              })
            }
          />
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
        Meddah Universal Story Engine · Phase 6 Unified Desktop &amp; Web Shell (v0.6.0) · Zero-AI First-Class Mode
      </footer>

      <AccessibilityDialog open={a11yOpen} onClose={() => setA11yOpen(false)} />
      <HandoutsDrawer open={handoutsOpen} seatRole="gm" onClose={() => setHandoutsOpen(false)} />
      <KeybindingsDialog
        open={keybindingsOpen}
        bindings={keybindings}
        onChangeBindings={setKeybindings}
        onClose={() => setKeybindingsOpen(false)}
      />
      <CampaignSetupWizard
        open={wizardOpen}
        onComplete={handleOnboardingComplete}
        onClose={() => setWizardOpen(false)}
      />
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
