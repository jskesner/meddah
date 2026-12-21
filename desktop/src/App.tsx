import { useEffect, useId, useRef, useState } from "react";
import { AccessibilityProvider, useAccessibility } from "./accessibility/AccessibilityContext.tsx";
import { AccessibilityDialog } from "./accessibility/AccessibilityDialog.tsx";
import { CharacterWorkspace } from "./features/character/CharacterWorkspace.tsx";
import type { CapabilityEntry } from "./features/character/characterTypes.ts";
import { DirectorControlDrawer } from "./features/director/DirectorControlDrawer.tsx";
import { HandoutsDrawer } from "./features/handouts/HandoutsDrawer.tsx";
import { LibraryAndServerHub } from "./features/hub/LibraryAndServerHub.tsx";
import { MudTerminal } from "./features/mud/MudTerminal.tsx";
import { QuestJournalDrawer } from "./features/quests/QuestJournalDrawer.tsx";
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
import { CampaignOpsDrawer } from "./features/workspace/CampaignOpsDrawer.tsx";
import { KeybindingsDialog } from "./features/workspace/KeybindingsDialog.tsx";
import { MediaAudioBar } from "./features/workspace/MediaAudioBar.tsx";
import { ModuleManagerDrawer } from "./features/workspace/ModuleManagerDrawer.tsx";
import { SafetyContractDrawer } from "./features/workspace/SafetyContractDrawer.tsx";
import { ThemeCustomizerDialog } from "./features/workspace/ThemeCustomizerDialog.tsx";
import { TimepieceWidget } from "./features/workspace/TimepieceWidget.tsx";
import { XCardPauseModal } from "./features/workspace/XCardPauseModal.tsx";
import {
  DEFAULT_KEYBINDINGS,
  WORKSPACE_PRESETS,
  type KeybindingEntry,
  type WorkspacePresetId,
} from "./features/workspace/keybindings.ts";
import {
  STORAGE_KEYS,
  formatKeyboardEventShortcut,
  loadStoredJson,
  saveStoredJson,
} from "./features/workspace/workspaceStorage.ts";
import { MeddahSessionProvider, useMeddahSession } from "./services/MeddahSessionContext.tsx";
import { BUILTIN_THEMES, THEME_LIST } from "./themes/presets.ts";
import { applyThemeToDocument, exportRpgThemeJson } from "./themes/themeEngine.ts";
import type { MeddahThemeDefinition, ThemeId, TimeOfDaySlot } from "./themes/types.ts";

export type WorkspaceTab =
  | "play_table"
  | "vtt_stage"
  | "character_sheet"
  | "studios"
  | "library_server";

const WORKSPACE_TABS: readonly { id: WorkspaceTab; label: string }[] = [
  { id: "play_table", label: "Play Table & MUD" },
  { id: "vtt_stage", label: "2.5D Tactical VTT" },
  { id: "character_sheet", label: "Character Sheet" },
  { id: "studios", label: "Ruleset & World Studios" },
  { id: "library_server", label: "Library & Server" },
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
  const [themeId, setThemeId] = useState<ThemeId>(() =>
    initialThemeId !== "obsidian_grimdark"
      ? initialThemeId
      : loadStoredJson<ThemeId>(STORAGE_KEYS.themeId, initialThemeId),
  );
  const [customTheme, setCustomTheme] = useState<MeddahThemeDefinition | null>(() =>
    loadStoredJson<MeddahThemeDefinition | null>(STORAGE_KEYS.customTheme, null),
  );
  const [timeOfDay, setTimeOfDay] = useState<TimeOfDaySlot>("dusk");
  const [workspacePreset, setWorkspacePreset] = useState<WorkspacePresetId>(() =>
    loadStoredJson<WorkspacePresetId>(STORAGE_KEYS.workspacePreset, "balanced_split"),
  );
  const [activeTab, setActiveTab] = useState<WorkspaceTab>("play_table");
  const [a11yOpen, setA11yOpen] = useState(false);
  const [handoutsOpen, setHandoutsOpen] = useState(false);
  const [questsOpen, setQuestsOpen] = useState(false);
  const [directorOpen, setDirectorOpen] = useState(false);
  const [modulesOpen, setModulesOpen] = useState(false);
  const [opsOpen, setOpsOpen] = useState(false);
  const [safetyOpen, setSafetyOpen] = useState(false);
  const [themeCustomizerOpen, setThemeCustomizerOpen] = useState(false);
  const [keybindingsOpen, setKeybindingsOpen] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const [exportedThemeJson, setExportedThemeJson] = useState<string | null>(null);

  const [entries, setEntries] = useState<MudLogEntry[]>([...INITIAL_MUD_ENTRIES]);
  const [hotbarSlots, setHotbarSlots] = useState<HotbarSlot[]>(() =>
    loadStoredJson<HotbarSlot[]>(STORAGE_KEYS.hotbarSlots, [...INITIAL_HOTBAR]),
  );
  const [elapsedSeconds, setElapsedSeconds] = useState(14 * 86400 + 19 * 3600 + 40 * 60);
  const [timeSkip, setTimeSkip] = useState<TimeSkipProposalState | null>(INITIAL_TIMESKIP);
  const [keybindings, setKeybindings] = useState<KeybindingEntry[]>(() =>
    loadStoredJson<KeybindingEntry[]>(STORAGE_KEYS.keybindings, [...DEFAULT_KEYBINDINGS]),
  );
  const [campaignLabel, setCampaignLabel] = useState("Sunken Crypt of Ashfall (classic_d20_fantasy)");

  const themeSelectId = useId();
  const todSelectId = useId();
  const presetSelectId = useId();
  const { profile, announce } = useAccessibility();
  const session = useMeddahSession();
  const appliedThemeCampaignRef = useRef<string | null>(null);
  const hadLiveSnapshotRef = useRef(false);
  const userModifiedHotbarRef = useRef(false);

  const isGmRole =
    session.seatRole === "host" || session.seatRole === "gm" || session.seatRole === "co_gm";
  const isConnectedNonGm = session.connectionState === "connected" && !isGmRole;
  const canUseCampaignOps =
    session.connectionState !== "connected" || isGmRole || session.seatRole === "host_player";
  const isSpoilerShielded = session.snapshot?.filtered_seat_view?.spoiler_shielded ?? true;
  const activeTheme = customTheme ?? BUILTIN_THEMES[themeId];

  useEffect(() => {
    applyThemeToDocument(activeTheme, timeOfDay, profile);
  }, [activeTheme, timeOfDay, profile]);

  useEffect(() => {
    saveStoredJson(STORAGE_KEYS.keybindings, keybindings);
  }, [keybindings]);

  useEffect(() => {
    saveStoredJson(STORAGE_KEYS.workspacePreset, workspacePreset);
  }, [workspacePreset]);

  useEffect(() => {
    if (userModifiedHotbarRef.current) {
      saveStoredJson(STORAGE_KEYS.hotbarSlots, hotbarSlots);
    }
  }, [hotbarSlots]);

  useEffect(() => {
    if (isConnectedNonGm && workspacePreset === "gm_dual_pane") {
      setWorkspacePreset("balanced_split");
    }
  }, [isConnectedNonGm, workspacePreset]);

  useEffect(() => {
    const snap = session.snapshot;
    if (!snap) {
      if (hadLiveSnapshotRef.current) {
        hadLiveSnapshotRef.current = false;
        appliedThemeCampaignRef.current = null;
        setCampaignLabel("Meddah Sandbox (Offline)");
        setEntries([]);
        setTimeSkip(null);
        setElapsedSeconds(0);
      }
      return;
    }
    hadLiveSnapshotRef.current = true;

    setCampaignLabel(`${snap.campaign.name} (${snap.campaign.ruleset})`);
    setElapsedSeconds(snap.timepiece.elapsed_world_seconds);
    setEntries(
      snap.mud.logs.map((entry, idx) => {
        const ch = entry.channel;
        const mappedChannel: MudLogEntry["channel"] =
          ch === "combat_rolls" || ch === "combat"
            ? "combat"
            : ch === "comms_whispers" || ch === "comms"
              ? "comms"
              : ch === "ooc_system" || ch === "ooc"
                ? "ooc"
                : "ic";
        const rawTs = entry.created_at_iso ?? entry.timestamp_label;
        const tsLabel = rawTs
          ? rawTs.includes("T")
            ? rawTs.slice(11, 16)
            : rawTs
          : "Live";
        return {
          id: entry.log_id || entry.entry_id || `live_${idx}`,
          seq: entry.event_seq ?? entry.seq ?? idx + 1,
          channel: mappedChannel,
          speaker: entry.speaker_name || entry.speaker || "Narrator",
          text: entry.text,
          language: entry.language || "Common",
          roomId: entry.room_id || snap.campaign.active_room_id,
          bookmarked: false,
          timestampLabel: tsLabel,
        };
      }),
    );

    if (snap.timepiece.pending_time_skip) {
      const ts = snap.timepiece.pending_time_skip;
      const mappedStatus: TimeSkipProposalState["status"] =
        ts.status === "held" || ts.status === "committed"
          ? ts.status
          : ts.status === "interrupted" || ts.status === "cancelled"
            ? "exploring"
            : "pending";
      const mappedVotes: Record<string, TimeSkipVote> = {};
      for (const [k, v] of Object.entries(ts.votes ?? {})) {
        if (v === "approve" || v === "hold_act_first" || v === "keep_exploring") {
          mappedVotes[k] = v;
        } else if (v === "cancel_explore") {
          mappedVotes[k] = "keep_exploring";
        }
      }
      const rawConcurrent = ts.concurrent_activities;
      const concurrentList = Array.isArray(rawConcurrent)
        ? rawConcurrent
        : rawConcurrent && typeof rawConcurrent === "object"
          ? Object.values(rawConcurrent)
          : [];
      setTimeSkip({
        proposalId: ts.proposal_id,
        label: ts.label,
        durationSeconds: ts.duration_seconds,
        proposer: ts.proposer_seat_id || "Host",
        status: mappedStatus,
        votes: mappedVotes,
        concurrentActivities: concurrentList.map((act) => ({
          actor: act.actor || act.entity_id || act.seat_id || "Party",
          activity: act.activity_label || act.activity || "",
        })),
      });
    } else {
      setTimeSkip(null);
    }

    if (appliedThemeCampaignRef.current !== snap.campaign.campaign_id) {
      appliedThemeCampaignRef.current = snap.campaign.campaign_id;
      const recTheme = snap.campaign.recommended_theme;
      if (recTheme && recTheme in BUILTIN_THEMES) {
        setThemeId(recTheme as ThemeId);
      }
      const recTod = snap.campaign.default_time_of_day;
      if (recTod && TIME_OF_DAY_OPTIONS.some((o) => o.id === recTod)) {
        setTimeOfDay(recTod as TimeOfDaySlot);
      }
    }
  }, [session.snapshot]);

  const shellKind =
    typeof window !== "undefined" &&
    (window as { meddahDesktop?: { shellKind?: string } }).meddahDesktop?.shellKind === "electron"
      ? "Electron Desktop"
      : "Unified Web Client";

  const liveCommsChannels = session.snapshot?.comms?.channels?.length
    ? [
        { id: "say", label: "Say (Room)" },
        { id: "whisper", label: "Whisper" },
        ...session.snapshot.comms.channels.map((c) => ({
          id: c.id,
          label: c.frequency_or_address ? `${c.label} (${c.frequency_or_address})` : c.label,
        })),
        { id: "ooc", label: "OOC (//)" },
      ]
    : undefined;
  const liveLanguages = session.snapshot?.comms?.languages?.length
    ? session.snapshot.comms.languages.map((l) => ({ id: l.id, label: l.label }))
    : undefined;

  const moduleList = session.snapshot?.modules?.modules ?? [];
  const isModVisible = (modId: string) => {
    const found = moduleList.find((m) => m.module_id === modId);
    return !found || found.state === "active";
  };
  const vttVisible = isModVisible("tactical_vtt");

  useEffect(() => {
    if (activeTab === "vtt_stage" && !vttVisible) {
      setActiveTab("play_table");
    }
  }, [activeTab, vttVisible]);

  function handleSubmitCommand(command: string, channel: CommsChannelId, language: string) {
    if (session.connectionState === "connected" && session.sessionStatus?.active_campaign_id) {
      let wireCmd = command;
      const trimmed = command.trim();
      const lower = trimmed.toLowerCase();
      if (!trimmed.startsWith("/")) {
        if (channel === "ooc" && !lower.startsWith("ooc ") && !trimmed.startsWith("//")) {
          wireCmd = `ooc ${trimmed}`;
        } else if (
          channel === "whisper" &&
          !lower.startsWith("whisper ") &&
          !lower.startsWith("tell ")
        ) {
          wireCmd = `whisper ${trimmed}`;
        }
      }
      const chParam =
        channel !== "say" && channel !== "ooc" && channel !== "whisper" ? channel : undefined;
      const langParam = language && language.toLowerCase() !== "common" ? language : undefined;
      void session.sendMudCommand(wireCmd, { channel: chParam, language: langParam });
      return;
    }
    const isComms = channel !== "say" || command.startsWith("say ");
    const entryChannel = channel === "ooc" ? "ooc" : isComms ? "comms" : "ic";
    setEntries((prev) => [
      ...prev,
      {
        id: `m_${prev.length + 1}`,
        seq: prev.length + 1,
        channel: entryChannel,
        speaker: session.snapshot?.character?.name ?? "Rowan",
        text: `> ${command}`,
        language,
        roomId:
          session.snapshot?.mud?.current_room?.room_id ??
          session.snapshot?.campaign?.active_room_id ??
          "sandbox_origin",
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
    if (session.connectionState === "connected" && session.sessionStatus?.active_campaign_id) {
      void session.callDirectorAction("timeskip_vote", { choice: vote });
      return;
    }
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
    if (session.connectionState === "connected" && session.sessionStatus?.active_campaign_id) {
      void session.callDirectorAction("timeskip_schedule", { activity_label: activity });
      return;
    }
    if (!timeSkip) return;
    setTimeSkip({
      ...timeSkip,
      concurrentActivities: [...timeSkip.concurrentActivities, { actor: "Rowan", activity }],
    });
  }

  async function applyPostConnectOnboarding(cfg: OnboardingConfig) {
    const slug = `${cfg.worldStarter}_${Date.now().toString(36).slice(-4)}`;
    await session.createCampaign({
      campaign_id: slug,
      name: `${cfg.characterName || "Traveler"} — ${cfg.worldStarter}`,
      ruleset: cfg.rulesetId,
    });
    await session.startSession(slug);
    if (cfg.moduleProfile && cfg.moduleProfile !== "custom") {
      await session.callModuleAction("apply_profile", { profile_id: cfg.moduleProfile });
    }
    if (cfg.paradigm) {
      await session.callDirectorAction("set_campaign_paradigm", {
        paradigm: cfg.paradigm,
        title: `${cfg.characterName || "Traveler"} Campaign`,
      });
    }
    await session.callSafetyAction("update_contract", {
      rating_preset: cfg.contentRating,
      lines: cfg.lines,
    });
    if (cfg.characterName.trim()) {
      await session.callSheetAction("rename_character", { name: cfg.characterName.trim() });
    }
    await session.refreshSnapshot();
  }

  function handleOnboardingComplete(cfg: OnboardingConfig) {
    const canProvisionLive =
      session.isAdmin || session.seatRole === "gm" || session.seatRole === "host_player";
    if (session.connectionState === "connected" && canProvisionLive) {
      void applyPostConnectOnboarding(cfg).catch((err) => {
        announce(err instanceof Error ? err.message : String(err));
      });
      return;
    }
    if (session.connectionState !== "connected" && session.hasSidecarBridge) {
      const provider =
        cfg.hardwareTier === "tier_a" ? "none" : cfg.hardwareTier === "tier_b" ? "ollama" : "openai";
      void (async () => {
        try {
          await session.startLocalSidecar({
            launchMode: cfg.playMode === "hosted_multiplayer" ? "host_multiplayer" : "solo",
            aiProvider: provider,
          });
          await applyPostConnectOnboarding(cfg);
        } catch (err) {
          announce(err instanceof Error ? err.message : String(err));
        }
      })();
      return;
    }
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

  const submitCommandRef = useRef(handleSubmitCommand);
  submitCommandRef.current = handleSubmitCommand;

  useEffect(() => {
    function handleGlobalKeyDown(e: KeyboardEvent) {
      const target = e.target as HTMLElement | null;
      const inEditable = Boolean(
        target &&
          (target.tagName === "INPUT" ||
            target.tagName === "TEXTAREA" ||
            target.tagName === "SELECT" ||
            target.isContentEditable),
      );
      const combo = formatKeyboardEventShortcut(e);
      if (!combo) return;

      const matched = keybindings.find(
        (kb) => kb.shortcut.trim().toLowerCase() === combo.toLowerCase(),
      );
      if (inEditable && !e.altKey && !e.ctrlKey && !e.metaKey && !/^F\d{1,2}$/.test(e.key)) {
        return;
      }

      if (matched) {
        if (matched.actionId === "trigger_xcard") {
          e.preventDefault();
          if (session.connectionState === "connected") {
            void session.callSafetyAction("trigger_xcard", { anonymous: true });
          } else {
            setSafetyOpen(true);
          }
          return;
        }
        if (matched.actionId === "open_handouts") {
          e.preventDefault();
          setHandoutsOpen(true);
          return;
        }
        if (matched.actionId === "open_onboarding") {
          if (!isConnectedNonGm) {
            e.preventDefault();
            setWizardOpen(true);
          }
          return;
        }
        if (matched.actionId === "open_search") {
          e.preventDefault();
          setActiveTab("play_table");
          const immediateSearch = document.querySelector<HTMLInputElement>('[data-mud-search="true"]');
          if (immediateSearch) {
            immediateSearch.focus();
          } else {
            setTimeout(() => {
              document.querySelector<HTMLInputElement>('[data-mud-search="true"]')?.focus();
            }, 0);
          }
          return;
        }
        if (matched.actionId === "cycle_channel") {
          e.preventDefault();
          setActiveTab("play_table");
          window.dispatchEvent(new CustomEvent("meddah:cycle-mud-channel"));
          setTimeout(() => {
            document.querySelector<HTMLSelectElement>('[data-mud-channel-select="true"]')?.focus();
          }, 0);
          return;
        }
        if (matched.actionId === "focus_mud") {
          e.preventDefault();
          setActiveTab("play_table");
          const cmdInput = document.querySelector<HTMLInputElement>(
            'form.mud-command-bar input[type="text"]',
          );
          if (cmdInput) {
            cmdInput.focus();
          } else {
            setTimeout(() => {
              document
                .querySelector<HTMLInputElement>('form.mud-command-bar input[type="text"]')
                ?.focus();
            }, 0);
          }
          return;
        }
        if (matched.actionId === "hotbar_1" && hotbarSlots[0]) {
          e.preventDefault();
          submitCommandRef.current(hotbarSlots[0].command, "say", "Common");
          return;
        }
      }

      const numMatch = /^[1-9]$/.exec(e.key);
      if (numMatch && !inEditable && !e.altKey && !e.ctrlKey && !e.metaKey) {
        const slot = hotbarSlots.find((s) => s.slotNumber === Number(numMatch[0]));
        if (slot) {
          e.preventDefault();
          submitCommandRef.current(slot.command, "say", "Common");
        }
        return;
      }

      const fnMatch = /^F([1-9]|1[0-2])$/.exec(e.key);
      if (fnMatch && !e.altKey && !e.ctrlKey && !e.metaKey) {
        const slot = hotbarSlots.find((s) => s.slotNumber === Number(fnMatch[1]));
        if (slot) {
          e.preventDefault();
          submitCommandRef.current(slot.command, "say", "Common");
        }
      }
    }

    window.addEventListener("keydown", handleGlobalKeyDown);
    return () => window.removeEventListener("keydown", handleGlobalKeyDown);
  }, [hotbarSlots, isConnectedNonGm, keybindings, session.callSafetyAction, session.connectionState]);

  function handlePinCapabilityToHotbar(cap: CapabilityEntry) {
    userModifiedHotbarRef.current = true;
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
          <button
            type="button"
            className="status-pill"
            onClick={() => setActiveTab("library_server")}
            aria-label="Open Library and Server Hub"
          >
            <span aria-hidden="true">&#9679;</span>
            <span>
              {session.connectionState === "connected"
                ? `Connected · ${session.launchMode}`
                : "Offline Preview"}
            </span>
          </button>
          {session.snapshot?.director?.ai_status?.circuit_state === "open" && (
            <span className="status-pill" role="status" data-testid="ai-fallback-badge">
              {session.snapshot.director.ai_status.status_badge ||
                "[AI Unavailable -> Using Deterministic Engine]"}
            </span>
          )}
          {(session.snapshot?.director?.pending_llm_jobs?.length ?? 0) > 0 && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() =>
                void session.callDirectorAction("resolve_llm_now", {
                  job_id: session.snapshot?.director?.pending_llm_jobs?.[0]?.job_id,
                })
              }
            >
              Resolve Deterministically Now
            </button>
          )}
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
                setCustomTheme(null);
                saveStoredJson(STORAGE_KEYS.themeId, next);
                saveStoredJson(STORAGE_KEYS.customTheme, null);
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
              {WORKSPACE_PRESETS.filter(
                (preset) => !isConnectedNonGm || preset.id !== "gm_dual_pane",
              ).map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>

          <button type="button" className="btn btn-secondary" onClick={() => setHandoutsOpen(true)}>
            Handouts &amp; Codex
          </button>
          {isModVisible("quests") && (
            <button type="button" className="btn btn-secondary" onClick={() => setQuestsOpen(true)}>
              Quests
            </button>
          )}
          {!isConnectedNonGm && isModVisible("gm_director") && (
            <button type="button" className="btn btn-secondary" onClick={() => setDirectorOpen(true)}>
              GM Director
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={() => setModulesOpen(true)}>
            Modules
          </button>
          {canUseCampaignOps && (
            <button type="button" className="btn btn-secondary" onClick={() => setOpsOpen(true)}>
              Campaign Ops
            </button>
          )}
          {session.connectionState === "connected" && session.seatRole === "host_player" && (
            <button
              type="button"
              className="btn btn-secondary"
              aria-pressed={!isSpoilerShielded}
              onClick={() => {
                const nextPeek = isSpoilerShielded;
                const sid = session.snapshot?.filtered_seat_view?.seat_id ?? "seat_host";
                void session
                  .callRpc("lobby.update_seat", {
                    seat_id: sid,
                    spoiler_peek_enabled: nextPeek,
                  })
                  .then(() => session.refreshSnapshot());
              }}
            >
              {isSpoilerShielded ? "Spoiler Peek: Shielded" : "Spoiler Peek: Peeking"}
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={() => setSafetyOpen(true)}>
            Safety &amp; Lines/Veils
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setThemeCustomizerOpen(true)}
          >
            Customize Theme
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setKeybindingsOpen(true)}
          >
            Keybindings
          </button>
          {!isConnectedNonGm && (
            <button type="button" className="btn btn-secondary" onClick={() => setWizardOpen(true)}>
              Setup Wizard
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={() => setA11yOpen(true)}>
            Accessibility Settings
          </button>
        </div>
      </header>

      <nav className="workspace-nav" aria-label="Workspace Views">
        {WORKSPACE_TABS.filter((tab) => tab.id !== "vtt_stage" || isModVisible("tactical_vtt")).map(
          (tab) => (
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
          ),
        )}
      </nav>

      <div className="workspace-grid" data-workspace-preset={workspacePreset}>
        <main id="main-content" tabIndex={-1} className="panel">
          <h2>{WORKSPACE_TABS.find((t) => t.id === activeTab)?.label}</h2>
          <p>
            Active theme: <strong>{activeTheme.name}</strong> ({activeTheme.timepieceSkin}) · LUT:{" "}
            <strong>{profile.highContrast ? "Neutral Clamped (High Contrast)" : timeOfDay}</strong>
          </p>

          {activeTab === "play_table" && (
            <>
              {(session.snapshot?.campaign?.adventure_outcome === "victory" ||
                session.snapshot?.campaign?.adventure_outcome === "defeat") && (() => {
                const outcome = session.snapshot.campaign.adventure_outcome;
                const ending = session.snapshot.campaign.matched_ending;
                const endingTitle =
                  typeof ending?.title === "string" && ending.title.trim()
                    ? ending.title
                    : outcome === "victory"
                      ? "Adventure Complete — Victory"
                      : "Adventure Complete — Defeat";
                const endingEpilogue =
                  typeof ending?.epilogue === "string" && ending.epilogue.trim()
                    ? ending.epilogue
                    : outcome === "victory"
                      ? "The party has achieved the adventure objective."
                      : "The adventure has reached a tragic conclusion.";
                return (
                  <section
                    className="hub-card"
                    role="region"
                    aria-label="Adventure Epilogue"
                    data-outcome={outcome}
                  >
                    <h3>{endingTitle}</h3>
                    <p>{endingEpilogue}</p>
                  </section>
                );
              })()}
              <MudTerminal
              entries={entries}
              hotbarSlots={hotbarSlots}
              timeSkip={timeSkip}
              commsChannels={liveCommsChannels}
              languages={liveLanguages}
              pendingManualRoll={session.snapshot?.mud?.pending_manual_roll}
              pendingReaction={session.snapshot?.mud?.pending_reaction}
              aliases={session.snapshot?.mud?.aliases}
              serverBookmarks={session.snapshot?.mud?.bookmarks}
              dialogueNpcs={session.snapshot?.dialogue?.npcs}
              pendingRollPrompts={session.snapshot?.director?.pending_roll_prompts}
              pendingBlunderWarning={session.snapshot?.director?.pending_blunder_warning}
              pendingAbandonments={
                session.snapshot?.quests?.pending_abandonments as
                  | Array<{ proposal_id: string; quest_id: string; status: string }>
                  | undefined
              }
              hintStage={session.snapshot?.director?.hint_stage}
              capabilities={session.snapshot?.character?.capabilities}
              customCommands={session.snapshot?.mud?.custom_commands}
              onReorderHotbar={(next) => {
                userModifiedHotbarRef.current = true;
                setHotbarSlots(next);
              }}
              onDirectorAction={
                session.connectionState === "connected" ? session.callDirectorAction : undefined
              }
              onHandoutAction={
                session.connectionState === "connected" ? session.callHandoutAction : undefined
              }
              onSubmitManualRoll={(total) =>
                void session.callSheetAction("submit_manual_roll", { total })
              }
              onCancelManualRoll={() => void session.callSheetAction("cancel_manual_roll", {})}
              onRespondReaction={(choice) =>
                void session.callSheetAction("respond_reaction", { choice })
              }
              onSubmitCommand={handleSubmitCommand}
              onToggleBookmark={handleToggleBookmark}
              onVoteTimeSkip={handleVoteTimeSkip}
              onScheduleConcurrent={handleScheduleConcurrent}
            />
            </>
          )}

          {activeTab === "vtt_stage" && (() => {
            const vttMod = session.snapshot?.modules?.modules?.find(
              (m) => m.module_id === "tactical_vtt",
            );
            if (vttMod && vttMod.state !== "active") {
              return (
                <div className="vtt-inspector-card" role="status">
                  <strong>2.5D Tactical VTT Module ({vttMod.state})</strong>
                  <p>Enable the Tactical VTT module in Modules (§1.0) to activate spatial tools.</p>
                </div>
              );
            }
            return (
              <TacticalVttStage
                timeOfDay={timeOfDay}
                highContrast={profile.highContrast}
                dualEncoding={profile.dualEncoding}
                lutTintColor={activeTheme.timeOfDayLut[timeOfDay]}
                liveVtt={session.snapshot?.vtt}
                pendingReaction={session.snapshot?.mud?.pending_reaction}
                seatRole={session.seatRole}
                worldNodes={session.snapshot?.studios?.world_nodes}
                dungeonFloors={session.snapshot?.studios?.world_state?.dungeon_floors}
                activeRoomId={session.snapshot?.campaign?.active_room_id}
                onNavigateRoom={(roomId) => {
                  if (session.connectionState === "connected") {
                    void session.sendMudCommand(`go ${roomId}`);
                  }
                }}
                onVttAction={
                  session.connectionState === "connected" ? session.callVttAction : undefined
                }
                onToggleReaction={
                  session.connectionState === "connected"
                    ? (entityId, available) => {
                        void session.callSheetAction("toggle_reaction", {
                          entity_id: entityId,
                          available,
                        });
                      }
                    : undefined
                }
              />
            );
          })()}

          {activeTab === "character_sheet" && (
            <CharacterWorkspace
              liveCharacter={session.snapshot?.character}
              moduleStates={session.snapshot?.modules?.modules}
              seatRole={session.seatRole}
              onSheetAction={
                session.connectionState === "connected" ? session.callSheetAction : undefined
              }
              onSendCommand={(cmd) => handleSubmitCommand(cmd, "say", "Common")}
              onPinCapabilityToHotbar={handlePinCapabilityToHotbar}
            />
          )}

          {activeTab === "studios" && (
            <StudiosWorkspace
              liveStudios={session.snapshot?.studios}
              liveDirector={session.snapshot?.director}
              liveQuests={session.snapshot?.quests}
              availableRulesets={session.rulesets}
              seatRole={session.seatRole}
              isAdmin={
                session.isAdmin ||
                session.seatRole === "gm" ||
                session.seatRole === "co_gm" ||
                session.seatRole === "host_player"
              }
              isConnected={session.connectionState === "connected"}
              onStudioAction={
                session.connectionState === "connected" &&
                (session.isAdmin ||
                  session.seatRole === "gm" ||
                  session.seatRole === "co_gm" ||
                  session.seatRole === "host_player")
                  ? session.callStudioAction
                  : undefined
              }
              onLibraryRpc={
                session.connectionState === "connected" &&
                (session.isAdmin ||
                  session.seatRole === "gm" ||
                  session.seatRole === "co_gm" ||
                  session.seatRole === "host_player")
                  ? session.callRpc
                  : undefined
              }
              onDirectorAction={
                session.connectionState === "connected" ? session.callDirectorAction : undefined
              }
              onRefreshLibrary={session.refreshAll}
            />
          )}

          {activeTab === "library_server" && <LibraryAndServerHub />}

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
            chronology={session.snapshot?.timepiece?.chronology}
            onProposeQuickSkip={() => {
              if (
                session.connectionState === "connected" &&
                session.sessionStatus?.active_campaign_id
              ) {
                void session.callDirectorAction("timeskip_propose", {
                  label: "Short Rest / Scout Beat",
                  duration_seconds: 600,
                });
                return;
              }
              setTimeSkip({
                proposalId: `ts_${elapsedSeconds}`,
                label: "Short Rest / Scout Beat",
                durationSeconds: 600,
                proposer: "Rowan",
                status: "pending",
                votes: {},
                concurrentActivities: [],
              });
            }}
          />
          {session.snapshot && (
            <div className="hub-sidebar-live" aria-label="Live Session Telemetry">
              <p>
                <strong>Room:</strong> {session.snapshot.campaign.active_room_name}
              </p>
              <p>
                <strong>Quests Completed:</strong>{" "}
                {session.snapshot.quests.completed_stages.length} /{" "}
                {session.snapshot.quests.stages.length}
              </p>
              {session.snapshot.media.scene_card_svg && (
                <img
                  className="scene-card-preview"
                  alt={`Scene card for ${session.snapshot.campaign.active_room_name}`}
                  src={`data:image/svg+xml;utf8,${encodeURIComponent(session.snapshot.media.scene_card_svg)}`}
                />
              )}
              {session.snapshot.multiplayer?.spectator_buffering && (
                <p className="status-pill" role="status">
                  Spectator Delay Buffering ({session.snapshot.multiplayer.spectator_delay_seconds ?? 0}s)
                </p>
              )}
              <MediaAudioBar
                media={session.snapshot.media}
                seatRole={session.seatRole}
                onCallRpc={session.connectionState === "connected" ? session.callRpc : undefined}
                onRefreshSnapshot={session.refreshSnapshot}
              />
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() =>
                  void session.callSafetyAction("trigger_xcard", { anonymous: true })
                }
              >
                Trigger X-Card Pause
              </button>
            </div>
          )}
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
      <HandoutsDrawer
        open={handoutsOpen}
        seatRole={
          isGmRole || (session.seatRole === "host_player" && !isSpoilerShielded) ? "gm" : "player"
        }
        liveHandouts={session.snapshot?.handouts}
        onHandoutAction={
          session.connectionState === "connected" ? session.callHandoutAction : undefined
        }
        onClose={() => setHandoutsOpen(false)}
      />
      <QuestJournalDrawer
        open={questsOpen}
        quests={session.snapshot?.quests}
        seatRole={session.seatRole}
        onDirectorAction={
          session.connectionState === "connected" ? session.callDirectorAction : undefined
        }
        onClose={() => setQuestsOpen(false)}
      />
      <DirectorControlDrawer
        open={directorOpen}
        director={session.snapshot?.director}
        seatRole={session.seatRole}
        onDirectorAction={
          session.connectionState === "connected" ? session.callDirectorAction : undefined
        }
        onClose={() => setDirectorOpen(false)}
      />
      <ModuleManagerDrawer
        open={modulesOpen}
        modules={session.snapshot?.modules?.modules}
        pendingOverrides={session.snapshot?.modules?.pending_overrides}
        canToggleCampaign={session.snapshot?.modules?.can_toggle_campaign_modules ?? true}
        isAdmin={
          session.isAdmin ||
          session.seatRole === "gm" ||
          session.seatRole === "co_gm" ||
          session.seatRole === "host_player"
        }
        onModuleAction={
          session.connectionState === "connected" ? session.callModuleAction : undefined
        }
        onClose={() => setModulesOpen(false)}
      />
      <CampaignOpsDrawer
        open={opsOpen}
        campaignId={session.snapshot?.campaign?.campaign_id}
        rulesetId={session.snapshot?.studios?.ruleset_id}
        timeline={session.snapshot?.timeline}
        lifecycle={session.snapshot?.lifecycle}
        usage={session.snapshot?.usage}
        readOnly={
          session.connectionState === "connected" &&
          !(session.isAdmin || isGmRole || session.seatRole === "host_player")
        }
        onCallRpc={
          session.connectionState === "connected" &&
          (session.isAdmin || isGmRole || session.seatRole === "host_player")
            ? session.callRpc
            : undefined
        }
        onRefreshSnapshot={session.refreshSnapshot}
        onClose={() => setOpsOpen(false)}
      />
      {session.activePopupHandout && (
        <dialog open aria-label="Handout Reveal" className="a11y-dialog">
          <div className="a11y-dialog-body">
            <header className="a11y-dialog-header">
              <h1>{session.activePopupHandout.title}</h1>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => session.dismissPopupHandout()}
              >
                Dismiss
              </button>
            </header>
            <p>{session.activePopupHandout.markdown_body ?? session.activePopupHandout.body ?? ""}</p>
            {session.activePopupHandout.media_sha256 && (
              <p className="vtt-muted-note">
                Includes attached media ({session.activePopupHandout.media_mime || "binary"}).
              </p>
            )}
          </div>
        </dialog>
      )}
      <KeybindingsDialog
        open={keybindingsOpen}
        bindings={keybindings}
        onChangeBindings={setKeybindings}
        onClose={() => setKeybindingsOpen(false)}
      />
      <CampaignSetupWizard
        open={wizardOpen}
        availableRulesets={session.rulesets}
        worldStarters={[
          { id: "blank_sandbox", label: "Blank Sandbox" },
          ...session.rulesets
            .filter((r) => r.package_id !== "blank_sandbox")
            .map((r) => ({ id: r.package_id, label: `${r.name} Sandbox` })),
        ]}
        gpuInfo={session.gpuInfo}
        onRunGpuCheck={session.connectionState === "connected" ? session.runGpuCheck : undefined}
        onTestProvider={async (tier) => {
          if (session.connectionState !== "connected") {
            return `Offline preview: ${tier} will be verified once connected to a Meddah server.`;
          }
          const check = (await session.callRpc<{
            allocation_plan?: { hardware_tier?: string };
          }>("system.gpu_check")) as { allocation_plan?: { hardware_tier?: string } };
          const activeProvider = session.health?.ai_provider ?? "none";
          return `Server ready (${activeProvider}) · detected ${check.allocation_plan?.hardware_tier ?? tier}.`;
        }}
        onOpenCharacterBuilder={() => {
          setWizardOpen(false);
          setActiveTab("character_sheet");
        }}
        hasSidecarBridge={session.hasSidecarBridge}
        isConnected={session.connectionState === "connected"}
        onComplete={handleOnboardingComplete}
        onClose={() => setWizardOpen(false)}
      />
      <ThemeCustomizerDialog
        open={themeCustomizerOpen}
        activeTheme={activeTheme}
        onApplyCustomTheme={(nextTheme) => {
          setCustomTheme(nextTheme);
          saveStoredJson(STORAGE_KEYS.customTheme, nextTheme);
          announce(`Applied custom theme ${nextTheme.name}`);
        }}
        onResetCustomTheme={() => {
          setCustomTheme(null);
          saveStoredJson(STORAGE_KEYS.customTheme, null);
        }}
        onClose={() => setThemeCustomizerOpen(false)}
      />
      <SafetyContractDrawer
        open={safetyOpen}
        safety={session.snapshot?.safety}
        onSafetyAction={
          session.connectionState === "connected" ? session.callSafetyAction : undefined
        }
        onRefreshSnapshot={session.refreshSnapshot}
        onClose={() => setSafetyOpen(false)}
      />
      <XCardPauseModal
        safety={session.snapshot?.safety}
        seatRole={session.seatRole}
        onSafetyAction={
          session.connectionState === "connected" ? session.callSafetyAction : undefined
        }
        onRefreshSnapshot={session.refreshSnapshot}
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
      <MeddahSessionProvider>
        <MeddahWorkspaceShell initialThemeId={initialThemeId} />
      </MeddahSessionProvider>
    </AccessibilityProvider>
  );
}
