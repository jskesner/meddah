import { useEffect, useId, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import { exportChronicle, filterMudEntries, parseHypertextSegments } from "./hypertextParser.ts";
import type {
  ChronicleFormat,
  ChronicleMode,
  CommsChannelId,
  HotbarSlot,
  MudChannelFilter,
  MudLogEntry,
  TimeSkipProposalState,
  TimeSkipVote,
} from "./mudTypes.ts";

const CHANNEL_TABS: readonly { id: MudChannelFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "ic", label: "IC / Narrative" },
  { id: "combat", label: "Combat & Rolls" },
  { id: "comms", label: "Comms / Whispers" },
  { id: "ooc", label: "OOC / System" },
  { id: "bookmarks", label: "Bookmarks" },
];

const DEFAULT_COMMS_CHANNELS: readonly { id: CommsChannelId; label: string }[] = [
  { id: "say", label: "Say (Room)" },
  { id: "whisper", label: "Whisper" },
  { id: "ooc", label: "OOC (//)" },
];

const DEFAULT_LANGUAGES: readonly { id: string; label: string }[] = [
  { id: "Common", label: "Common" },
];

export function MudTerminal({
  entries,
  hotbarSlots,
  timeSkip,
  commsChannels,
  languages,
  pendingManualRoll,
  pendingReaction,
  aliases,
  serverBookmarks,
  dialogueNpcs,
  pendingRollPrompts,
  pendingBlunderWarning,
  pendingAbandonments,
  hintStage,
  capabilities,
  customCommands,
  onReorderHotbar,
  onSubmitManualRoll,
  onCancelManualRoll,
  onRespondReaction,
  onDirectorAction,
  onHandoutAction,
  onSubmitCommand,
  onToggleBookmark,
  onVoteTimeSkip,
  onScheduleConcurrent,
}: {
  entries: readonly MudLogEntry[];
  hotbarSlots: readonly HotbarSlot[];
  timeSkip: TimeSkipProposalState | null;
  commsChannels?: readonly { id: CommsChannelId; label: string }[];
  languages?: readonly (string | { id: string; label: string })[];
  capabilities?: readonly { action_id: string; label?: string }[];
  customCommands?: readonly { verb: string }[];
  onReorderHotbar?: (slots: HotbarSlot[]) => void;
  pendingManualRoll?: {
    action_id: string;
    formula?: string;
    modifier_formula?: string;
    target_formula?: string;
  } | null;
  pendingReaction?: {
    window_id: string;
    pending_action_id: string;
    prompts: Array<{ target_id: string; eligible_reaction_ids: string[] }>;
  } | null;
  aliases?: Record<string, string>;
  serverBookmarks?: Array<{ bookmark_id: string; log_id: string; tag: string; seat_id: string }>;
  dialogueNpcs?: Array<{
    npc_id: string;
    name: string;
    disposition_tier: string;
    chips: Array<{
      entry_id: string;
      label: string;
      is_rumor: boolean;
      unlocked: boolean;
      lock_reason: string;
      social_action?: string | null;
    }>;
  }>;
  pendingRollPrompts?: Array<{
    prompt_id: string;
    action_summary: string;
    difficulty_target: number;
    stakes_summary: string;
    is_improvised_stunt: boolean;
  }>;
  pendingBlunderWarning?: {
    warning_id: string;
    command_raw: string;
    warning_message: string;
    suggested_safer_action?: string;
  } | null;
  pendingAbandonments?: Array<{
    proposal_id: string;
    quest_id: string;
    status: string;
  }>;
  hintStage?: number;
  onSubmitManualRoll?: (total: number) => void;
  onCancelManualRoll?: () => void;
  onRespondReaction?: (choice: string) => void;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onHandoutAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onSubmitCommand: (command: string, channel: CommsChannelId, language: string) => void;
  onToggleBookmark: (entryId: string) => void;
  onVoteTimeSkip: (vote: TimeSkipVote) => void;
  onScheduleConcurrent: (activity: string) => void;
}) {
  const activeChannels =
    commsChannels && commsChannels.length > 0 ? commsChannels : DEFAULT_COMMS_CHANNELS;
  const activeLanguages: readonly { id: string; label: string }[] =
    languages && languages.length > 0
      ? languages.map((lang) => (typeof lang === "string" ? { id: lang, label: lang } : lang))
      : DEFAULT_LANGUAGES;
  const { announce } = useAccessibility();

  const [channelFilter, setChannelFilter] = useState<MudChannelFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [chronicleFormat, setChronicleFormat] = useState<ChronicleFormat>("markdown");
  const [chronicleMode, setChronicleMode] = useState<ChronicleMode>("clean_narrative");
  const [chroniclePreview, setChroniclePreview] = useState<string | null>(null);

  const [commsChannel, setCommsChannel] = useState<CommsChannelId>("say");
  const [language, setLanguage] = useState(activeLanguages[0]?.id ?? "Common");
  const [commandInput, setCommandInput] = useState("");
  const [manualRollInput, setManualRollInput] = useState("15");
  const [oracleQueryInput, setOracleQueryInput] = useState("");
  const [npcQuestions, setNpcQuestions] = useState<Record<string, string>>({});
  const [directorFeedback, setDirectorFeedback] = useState("");
  const [serverHitsCount, setServerHitsCount] = useState<number | null>(null);
  const [serverHits, setServerHits] = useState<Array<{
    log_id?: string;
    speaker?: string;
    speaker_name?: string;
    text?: string;
    channel?: string;
    timestamp?: string;
    created_at_iso?: string;
  }> | null>(null);
  const [localSavedIds, setLocalSavedIds] = useState<Record<string, boolean>>({});
  const [history, setHistory] = useState<string[]>([]);
  const [historyCursor, setHistoryCursor] = useState<number>(-1);
  const [activityInput, setActivityInput] = useState("");
  const [draggedHotbarIdx, setDraggedHotbarIdx] = useState<number | null>(null);

  const searchId = useId();
  const formatId = useId();
  const modeId = useId();
  const commsId = useId();
  const langId = useId();
  const cmdId = useId();
  const cmdListId = useId();
  const activityId = useId();
  const manualRollId = useId();
  const rulesOracleId = useId();

  const autocompleteVerbs = Array.from(
    new Set([
      "look",
      "go",
      "inspect",
      "take",
      "use",
      "talk",
      "say",
      "whisper",
      "shout",
      "help",
      "rest",
      ...Object.keys(aliases ?? {}),
      ...(customCommands ?? []).map((c) => c.verb),
      ...(capabilities ?? []).map((c) => `use ${c.action_id}`),
    ]),
  ).sort();

  function reorderHotbar(fromIdx: number, toIdx: number) {
    if (!onReorderHotbar || fromIdx === toIdx) return;
    if (fromIdx < 0 || toIdx < 0 || fromIdx >= hotbarSlots.length || toIdx >= hotbarSlots.length) {
      return;
    }
    const next = [...hotbarSlots];
    const [moved] = next.splice(fromIdx, 1);
    next.splice(toIdx, 0, moved);
    onReorderHotbar(next.map((slot, i) => ({ ...slot, slotNumber: i + 1 })));
  }

  async function runDirectorCall(action: string, params: Record<string, unknown>, fallbackMsg: string) {
    if (!onDirectorAction) {
      setDirectorFeedback(fallbackMsg);
      announce(fallbackMsg);
      return null;
    }
    try {
      const res = (await onDirectorAction(action, params)) as Record<string, unknown> | null;
      let feedback = fallbackMsg;
      if (action === "stunt_resolve" && res) {
        const outcomeObj =
          res.outcome && typeof res.outcome === "object"
            ? (res.outcome as Record<string, unknown>)
            : res;
        const rollInfo =
          typeof outcomeObj.roll_breakdown === "string" ? outcomeObj.roll_breakdown : "";
        const summaryInfo =
          typeof outcomeObj.applied_summary === "string"
            ? outcomeObj.applied_summary
            : typeof outcomeObj.summary === "string"
              ? outcomeObj.summary
              : "";
        const statusTag =
          typeof outcomeObj.success === "boolean"
            ? outcomeObj.success
              ? "Success"
              : "Failed"
            : "";
        const details = [statusTag, rollInfo, summaryInfo].filter(Boolean).join(" · ");
        if (details) {
          feedback = `${fallbackMsg}: ${details}`;
        }
      }
      setDirectorFeedback(feedback);
      announce(feedback);
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setDirectorFeedback(msg);
      return null;
    }
  }

  useEffect(() => {
    function handleCycleChannel() {
      if (activeChannels.length <= 1) return;
      const idx = activeChannels.findIndex((ch) => ch.id === commsChannel);
      const next = activeChannels[(idx + 1) % activeChannels.length];
      setCommsChannel(next.id);
      announce(`Switched channel to ${next.label}`);
    }
    window.addEventListener("meddah:cycle-mud-channel", handleCycleChannel);
    return () => window.removeEventListener("meddah:cycle-mud-channel", handleCycleChannel);
  }, [activeChannels, announce, commsChannel]);

  const effectiveEntries = entries.map((entry) => ({
    ...entry,
    bookmarked:
      entry.bookmarked ||
      Boolean(localSavedIds[entry.id]) ||
      Boolean(serverBookmarks?.some((b) => b.log_id === entry.id)),
  }));
  const filtered = filterMudEntries(effectiveEntries, channelFilter, searchQuery);

  function dispatchCommand(raw: string) {
    const trimmed = raw.trim();
    if (!trimmed) return;
    onSubmitCommand(trimmed, commsChannel, language);
    setHistory((prev) => [trimmed, ...prev.slice(0, 29)]);
    setHistoryCursor(-1);
    setCommandInput("");
  }

  return (
    <section className="mud-workspace" aria-label="Hypertext MUD Terminal">
      <div className="mud-toolbar-row">
        <div className="mud-tabs" role="group" aria-label="MUD Stream Channel Tabs">
          {CHANNEL_TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              className="nav-tab"
              aria-pressed={channelFilter === tab.id}
              onClick={() => setChannelFilter(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div role="search" className="mud-search-form">
          <label htmlFor={searchId}>Search Log</label>
          <input
            id={searchId}
            data-mud-search="true"
            type="search"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setServerHitsCount(null);
              setServerHits(null);
            }}
            placeholder="speaker, room, keyword..."
          />
          {onHandoutAction && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={async () => {
                try {
                  const res = (await onHandoutAction("search_chronicle", {
                    query: searchQuery.trim(),
                  })) as {
                    entries?: Array<{
                      log_id?: string;
                      speaker?: string;
                      speaker_name?: string;
                      text?: string;
                      channel?: string;
                      timestamp?: string;
                      created_at_iso?: string;
                    }>;
                  };
                  const hitList = res.entries ?? [];
                  setServerHitsCount(hitList.length);
                  setServerHits(hitList);
                } catch {
                  setServerHitsCount(null);
                  setServerHits(null);
                }
              }}
            >
              Search FTS5 Chronicle
            </button>
          )}
          <span
            className="status-pill"
            aria-label={`${serverHitsCount ?? filtered.length} matching entries`}
          >
            <span>{serverHitsCount ?? filtered.length} hits</span>
          </span>
        </div>
      </div>

      <div className="chronicle-bar">
        <div className="control-inline">
          <label htmlFor={formatId}>Format</label>
          <select
            id={formatId}
            value={chronicleFormat}
            onChange={(e) => setChronicleFormat(e.target.value as ChronicleFormat)}
          >
            <option value="markdown">Markdown</option>
            <option value="html">HTML</option>
            <option value="jsonl">JSONL Archive</option>
            <option value="pdf">Printable PDF</option>
          </select>
        </div>

        <div className="control-inline">
          <label htmlFor={modeId}>Scope</label>
          <select
            id={modeId}
            value={chronicleMode}
            onChange={(e) => setChronicleMode(e.target.value as ChronicleMode)}
          >
            <option value="clean_narrative">Clean Narrative</option>
            <option value="full_transcript">Full Transcript</option>
          </select>
        </div>

        <button
          type="button"
          className="btn btn-secondary"
          onClick={async () => {
            if (chronicleFormat === "pdf") {
              let previewContent: string | null = null;
              let downloadedPdf = false;
              if (onHandoutAction) {
                try {
                  const res = (await onHandoutAction("export_chronicle", {
                    format: "pdf",
                    style: chronicleMode === "full_transcript" ? "transcript" : "narrative",
                  })) as { content?: string; encoding?: string; mime_type?: string };
                  if (typeof res.content === "string" && res.content.length > 0) {
                    const isBase64Pdf =
                      res.encoding === "base64" ||
                      res.mime_type === "application/pdf" ||
                      res.content.startsWith("JVBERi0");
                    if (isBase64Pdf && typeof atob === "function") {
                      const bin = atob(res.content);
                      const bytes = new Uint8Array(bin.length);
                      for (let i = 0; i < bin.length; i += 1) {
                        bytes[i] = bin.charCodeAt(i);
                      }
                      const blob = new Blob([bytes], { type: "application/pdf" });
                      if (typeof URL.createObjectURL === "function") {
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = "meddah-chronicle.pdf";
                        a.click();
                        URL.revokeObjectURL(url);
                      }
                      downloadedPdf = true;
                      previewContent = "Downloaded PDF chronicle (meddah-chronicle.pdf).";
                    } else {
                      previewContent = res.content;
                    }
                  }
                } catch {
                  // fallback cleanly to local chronicle formatter
                }
              }
              setChroniclePreview(previewContent ?? exportChronicle(entries, "pdf", chronicleMode));
              if (!downloadedPdf) {
                if (window.meddahDesktop?.printToPDF) {
                  void window.meddahDesktop.printToPDF({ defaultFilename: "meddah-chronicle.pdf" });
                } else if (typeof window.print === "function") {
                  window.print();
                }
              }
              announce(
                downloadedPdf
                  ? "Downloaded PDF chronicle export"
                  : "Prepared printable PDF chronicle export",
              );
              return;
            }
            if (onHandoutAction) {
              try {
                const res = (await onHandoutAction("export_chronicle", {
                  format: chronicleFormat,
                  style: chronicleMode === "full_transcript" ? "transcript" : "narrative",
                })) as { content?: string };
                if (typeof res.content === "string" && res.content.length > 0) {
                  setChroniclePreview(res.content);
                  announce(`Exported server chronicle in ${chronicleFormat} format`);
                  return;
                }
              } catch {
                // fallback cleanly to local chronicle formatter
              }
            }
            setChroniclePreview(exportChronicle(entries, chronicleFormat, chronicleMode));
            announce(`Exported chronicle in ${chronicleFormat} format`);
          }}
        >
          Export Chronicle
        </button>

        {chroniclePreview && (
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setChroniclePreview(null)}
          >
            Hide Export
          </button>
        )}
      </div>

      {chroniclePreview && (
        <pre
          className="theme-export-preview"
          role="region"
          aria-label="Exported Chronicle"
          tabIndex={0}
        >
          <code>{chroniclePreview}</code>
        </pre>
      )}

      {timeSkip && timeSkip.status !== "committed" && (
        <div className="timeskip-banner" role="region" aria-label="Time-Skip Proposal Bar">
          <div className="timeskip-header">
            <strong>Time-Skip Proposal:</strong> {timeSkip.label} ({Math.round(timeSkip.durationSeconds / 60)}m · by{" "}
            {timeSkip.proposer})
            <span className="status-pill">{timeSkip.status}</span>
          </div>
          <div className="timeskip-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                onVoteTimeSkip("approve");
                announce(`Approved time skip: ${timeSkip.label}`);
              }}
            >
              Approve Time Skip
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onVoteTimeSkip("hold_act_first")}
            >
              Hold (Act First)
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onVoteTimeSkip("keep_exploring")}
            >
              Keep Exploring
            </button>
          </div>

          <div className="timeskip-concurrent">
            <label htmlFor={activityId}>Concurrent Activity</label>
            <input
              id={activityId}
              type="text"
              value={activityInput}
              onChange={(e) => setActivityInput(e.target.value)}
              placeholder="e.g. Scout east corridor"
            />
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                const trimmed = activityInput.trim();
                if (!trimmed) return;
                onScheduleConcurrent(trimmed);
                setActivityInput("");
              }}
            >
              Schedule Activity
            </button>
          </div>

          {timeSkip.concurrentActivities.length > 0 && (
            <ul className="concurrent-list" aria-label="Scheduled Concurrent Activities">
              {timeSkip.concurrentActivities.map((item, idx) => (
                <li key={`${item.actor}-${idx}`}>
                  {item.actor}: {item.activity}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {pendingManualRoll && (
        <div className="timeskip-banner" role="region" aria-label="Manual Roll Prompt">
          <div className="timeskip-header">
            <strong>Manual Roll Required:</strong> {pendingManualRoll.action_id} (
            {pendingManualRoll.formula ?? "dice"} mod {pendingManualRoll.modifier_formula ?? "0"} vs{" "}
            {pendingManualRoll.target_formula ?? "none"})
          </div>
          <div className="timeskip-actions">
            <label htmlFor={manualRollId}>Tabletop Roll Total</label>
            <input
              id={manualRollId}
              type="number"
              value={manualRollInput}
              onChange={(e) => setManualRollInput(e.target.value)}
            />
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                const parsed = Number(manualRollInput);
                const val = Number.isFinite(parsed) ? parsed : 10;
                onSubmitManualRoll?.(val);
                announce(`Submitted manual roll total ${val}`);
              }}
            >
              Submit Roll
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onCancelManualRoll?.()}
            >
              Cancel Roll
            </button>
          </div>
        </div>
      )}

      {pendingReaction && (
        <div className="timeskip-banner" role="region" aria-label="Reaction Window Prompt">
          <div className="timeskip-header">
            <strong>Reaction Opportunity Before {pendingReaction.pending_action_id}:</strong>{" "}
            {pendingReaction.prompts.map((p) => p.target_id).join(", ")}
          </div>
          <div className="timeskip-actions">
            {Array.from(
              new Set(pendingReaction.prompts.flatMap((p) => p.eligible_reaction_ids)),
            ).map((rid) => (
              <button
                key={rid}
                type="button"
                className="btn btn-primary"
                onClick={() => onRespondReaction?.(rid)}
              >
                React: {rid}
              </button>
            ))}
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onRespondReaction?.("decline")}
            >
              Decline Reaction
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onRespondReaction?.("timeout")}
            >
              Timeout
            </button>
          </div>
        </div>
      )}

      {aliases && Object.keys(aliases).length > 0 && (
        <p className="vtt-muted-note">
          Aliases:{" "}
          {Object.entries(aliases)
            .map(([k, v]) => `${k} -> ${v}`)
            .join(" | ")}
        </p>
      )}

      <div className="chronicle-bar" role="group" aria-label="Director Assistance Controls">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={async () => {
            const res = (await runDirectorCall(
              "request_hint",
              {},
              `Requested hint stage ${Math.min(3, (hintStage ?? 0) + 1)}`,
            )) as { hint_stage?: number; hint_text?: string } | null;
            if (res?.hint_text) {
              setDirectorFeedback(`[Hint ${res.hint_stage ?? ""}/3] ${res.hint_text}`);
            }
          }}
        >
          Ask GM for a Hint{hintStage ? ` (${hintStage}/3)` : ""}
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() =>
            void runDirectorCall(
              "crystallize_quest",
              {
                hook_text: commandInput.trim() || "Follow up on current investigation lead.",
                accept: false,
              },
              "Crystallized lead into emergent quest.",
            )
          }
        >
          + Crystallize Quest
        </button>
        <div className="control-inline">
          <label htmlFor={rulesOracleId}>Rules Oracle</label>
          <input
            id={rulesOracleId}
            type="text"
            value={oracleQueryInput}
            onChange={(e) => setOracleQueryInput(e.target.value)}
            placeholder="Lookup rule or action..."
          />
          <button
            type="button"
            className="btn btn-secondary"
            onClick={async () => {
              const q = oracleQueryInput.trim() || "action";
              const res = (await runDirectorCall(
                "rules_oracle_query",
                { question: q },
                `Rules Oracle citation for '${q}'`,
              )) as { narrative_text?: string } | null;
              if (res?.narrative_text) {
                setDirectorFeedback(`[Rules Oracle] ${res.narrative_text}`);
              }
            }}
          >
            Lookup Rule
          </button>
        </div>
      </div>

      {directorFeedback && (
        <p className="status-pill" role="status" data-testid="mud-director-feedback">
          {directorFeedback}
        </p>
      )}

      {pendingBlunderWarning && (
        <div className="timeskip-banner" role="region" aria-label="Are You Sure Blunder Warning">
          <div className="timeskip-header">
            <strong>Are You Sure?</strong> {pendingBlunderWarning.warning_message}
            {pendingBlunderWarning.suggested_safer_action && (
              <span> ({pendingBlunderWarning.suggested_safer_action})</span>
            )}
          </div>
          <div className="timeskip-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() =>
                void runDirectorCall(
                  "confirm_blunder",
                  { proceed: true },
                  "Confirmed risky action.",
                )
              }
            >
              Proceed Anyway
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() =>
                void runDirectorCall(
                  "confirm_blunder",
                  { proceed: false },
                  "Cancelled risky action.",
                )
              }
            >
              Cancel Action
            </button>
          </div>
        </div>
      )}

      {pendingRollPrompts && pendingRollPrompts.length > 0 && (
        <div className="timeskip-banner" role="region" aria-label="Improvised Stunt Cards">
          {pendingRollPrompts.map((prompt) => (
            <div key={prompt.prompt_id} className="drawer-section">
              <div className="timeskip-header">
                <strong>Improvised Stunt ({prompt.prompt_id}):</strong> {prompt.action_summary} ·{" "}
                DC {prompt.difficulty_target} — {prompt.stakes_summary}
              </div>
              <div className="timeskip-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() =>
                    void runDirectorCall(
                      "stunt_resolve",
                      { prompt_id: prompt.prompt_id, outcome_kind: "create_advantage" },
                      `Resolved stunt ${prompt.prompt_id} (Create Advantage)`,
                    )
                  }
                >
                  Create Advantage
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    void runDirectorCall(
                      "stunt_resolve",
                      { prompt_id: prompt.prompt_id, outcome_kind: "inflict_condition" },
                      `Resolved stunt ${prompt.prompt_id} (Inflict Condition)`,
                    )
                  }
                >
                  Inflict Condition
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    void runDirectorCall(
                      "stunt_resolve",
                      { prompt_id: prompt.prompt_id, outcome_kind: "improvised_damage_push" },
                      `Resolved stunt ${prompt.prompt_id} (Damage & Push)`,
                    )
                  }
                >
                  Damage &amp; Push
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    void runDirectorCall(
                      "stunt_resolve",
                      { prompt_id: prompt.prompt_id, outcome_kind: "traverse_obstacle" },
                      `Resolved stunt ${prompt.prompt_id} (Traverse Obstacle)`,
                    )
                  }
                >
                  Traverse Obstacle
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    void runDirectorCall(
                      "stunt_dismiss",
                      { prompt_id: prompt.prompt_id },
                      `Dismissed stunt ${prompt.prompt_id}`,
                    )
                  }
                >
                  Dismiss
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {dialogueNpcs && dialogueNpcs.length > 0 && (
        <div className="drawer-section" role="region" aria-label="Room NPCs and Topic Chips">
          {dialogueNpcs.map((npc) => (
            <div key={npc.npc_id} className="vtt-tool-subpanel">
              <span>
                <strong>{npc.name}</strong> ({npc.disposition_tier})
              </span>
              <div className="timeskip-actions">
                {npc.chips.map((chip) => (
                  <button
                    key={chip.entry_id}
                    type="button"
                    className="btn btn-secondary"
                    title={chip.unlocked ? chip.label : chip.lock_reason}
                    onClick={async () => {
                      const res = (await runDirectorCall(
                        "dialogue_talk_chip",
                        { npc_id: npc.npc_id, entry_id: chip.entry_id },
                        `Asked ${npc.name} about ${chip.label}`,
                      )) as { reply_text?: string } | null;
                      if (res?.reply_text) {
                        setDirectorFeedback(`${npc.name}: "${res.reply_text}"`);
                      }
                    }}
                  >
                    {chip.label}
                    {!chip.unlocked ? " (Locked)" : ""}
                  </button>
                ))}
                {(["persuade", "intimidate", "deceive", "bribe"] as const).map((social) => (
                  <button
                    key={social}
                    type="button"
                    className="btn btn-secondary"
                    onClick={async () => {
                      const res = (await runDirectorCall(
                        "dialogue_social_contest",
                        { npc_id: npc.npc_id, social_action: social },
                        `Attempted ${social} against ${npc.name}`,
                      )) as { reply_text?: string } | null;
                      if (res?.reply_text) {
                        setDirectorFeedback(res.reply_text);
                      }
                    }}
                  >
                    {social[0].toUpperCase() + social.slice(1)} {npc.name}
                  </button>
                ))}
                <form
                  className="control-inline"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const question = (npcQuestions[npc.npc_id] ?? "").trim();
                    if (!question) return;
                    const res = (await runDirectorCall(
                      "dialogue_ask_freeform",
                      { npc_id: npc.npc_id, question },
                      `Asked ${npc.name}: ${question}`,
                    )) as { reply_text?: string } | null;
                    if (res?.reply_text) {
                      setDirectorFeedback(`${npc.name}: "${res.reply_text}"`);
                    }
                    setNpcQuestions((prev) => ({ ...prev, [npc.npc_id]: "" }));
                  }}
                >
                  <input
                    type="text"
                    aria-label={`Ask ${npc.name}`}
                    placeholder={`Ask ${npc.name}...`}
                    value={npcQuestions[npc.npc_id] ?? ""}
                    onChange={(e) =>
                      setNpcQuestions((prev) => ({ ...prev, [npc.npc_id]: e.target.value }))
                    }
                  />
                  <button type="submit" className="btn btn-secondary">
                    Ask {npc.name}
                  </button>
                </form>
              </div>
            </div>
          ))}
        </div>
      )}

      {pendingAbandonments &&
        pendingAbandonments.filter((a) => a.status === "voting").length > 0 && (
          <div className="timeskip-banner" role="region" aria-label="Quest Abandonment Vote">
            {pendingAbandonments
              .filter((a) => a.status === "voting")
              .map((abd) => (
                <div key={abd.proposal_id} className="timeskip-actions">
                  <span>
                    <strong>Abandon Quest Vote:</strong> {abd.quest_id}
                  </span>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() =>
                      void runDirectorCall(
                        "quest_abandon_vote",
                        { quest_id: abd.quest_id, choice: "abandon" },
                        `Voted to abandon ${abd.quest_id}`,
                      )
                    }
                  >
                    Vote Abandon
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      void runDirectorCall(
                        "quest_abandon_vote",
                        { quest_id: abd.quest_id, choice: "keep" },
                        `Voted to keep ${abd.quest_id}`,
                      )
                    }
                  >
                    Vote Keep
                  </button>
                </div>
              ))}
          </div>
        )}

      {serverHits && serverHits.length > 0 && (
        <div className="drawer-section" role="region" aria-label="Server Chronicle Hits">
          <div className="timeskip-header">
            <strong>Server FTS5 Results ({serverHits.length})</strong>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                setServerHits(null);
                setServerHitsCount(null);
              }}
            >
              Clear Results
            </button>
          </div>
          <ul className="mud-stream" aria-label="Server Chronicle Search Results">
            {serverHits.map((hit, idx) => (
              <li key={hit.log_id ?? `fts-${idx}`} className="mud-log-row mud-entry-system">
                <div className="mud-log-content">
                  <span className="mud-meta">
                    {hit.created_at_iso || hit.timestamp
                      ? `[${hit.created_at_iso ?? hit.timestamp}] `
                      : ""}
                    {hit.speaker_name ?? hit.speaker ?? "Chronicle"}
                    {hit.channel ? ` (${hit.channel})` : ""}:
                  </span>{" "}
                  <span>{hit.text ?? ""}</span>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <ul className="mud-stream" aria-label="MUD Log Stream">
        {filtered.map((entry) => {
          const segments = parseHypertextSegments(entry.text);
          const channelClass =
            entry.channel === "comms"
              ? "mud-entry-dialogue"
              : entry.channel === "ooc"
                ? "mud-entry-system"
                : "mud-entry-narrator";
          const derivedProsody: "whisper" | "shout" | "normal" =
            entry.prosody ??
            (/\bwhispers?\b|\[whisper\]/i.test(entry.text)
              ? "whisper"
              : /\bshouts?\b|\[shout\]/i.test(entry.text)
                ? "shout"
                : "normal");
          const hasRollCard =
            Boolean(entry.rollBreakdown) ||
            (entry.channel === "combat" && /\broll[:\s]|\[1d|\d+d\d+/i.test(entry.text));
          return (
            <li
              key={entry.id}
              className={`mud-log-row ${channelClass}`}
              data-prosody={derivedProsody}
            >
              <div className="mud-log-content">
                <span className="mud-meta">
                  [{entry.timestampLabel}] {entry.speaker}
                  {entry.language && entry.language !== "Common" ? ` (${entry.language})` : ""}:
                </span>{" "}
                {segments.map((seg, idx) => {
                  if (seg.kind === "text") {
                    return <span key={idx}>{seg.value}</span>;
                  }
                  const cmdPrefix =
                    seg.linkType === "exit"
                      ? `go ${seg.targetId}`
                      : seg.linkType === "capability"
                        ? `use ${seg.targetId}`
                        : `inspect ${seg.targetId}`;
                  const tipText =
                    seg.linkType === "capability"
                      ? `Invoke capability '${seg.targetId}'`
                      : seg.linkType === "exit"
                        ? `Travel via exit '${seg.targetId}'`
                        : `Inspect ${seg.linkType} '${seg.targetId}'`;
                  return (
                    <button
                      key={idx}
                      type="button"
                      className={`hypertext-chip hypertext-${seg.linkType}`}
                      title={tipText}
                      onClick={() => {
                        onSubmitCommand(cmdPrefix, "say", language);
                        announce(`${seg.linkType === "capability" ? "Used" : "Inspected"} ${seg.label}`);
                      }}
                    >
                      {seg.label}
                    </button>
                  );
                })}
                {hasRollCard && (
                  <details className="roll-card">
                    <summary>Roll Breakdown</summary>
                    <p>{entry.rollBreakdown ?? entry.text}</p>
                  </details>
                )}
              </div>
              <button
                type="button"
                className="btn-bookmark"
                aria-pressed={
                  entry.bookmarked ||
                  Boolean(localSavedIds[entry.id]) ||
                  Boolean(serverBookmarks?.some((b) => b.log_id === entry.id))
                }
                aria-label={`Bookmark entry from ${entry.speaker}`}
                onClick={() => {
                  const currentlySaved =
                    entry.bookmarked ||
                    Boolean(localSavedIds[entry.id]) ||
                    Boolean(serverBookmarks?.some((b) => b.log_id === entry.id));
                  onToggleBookmark(entry.id);
                  setLocalSavedIds((prev) => ({ ...prev, [entry.id]: !currentlySaved }));
                  if (onHandoutAction) {
                    void onHandoutAction(currentlySaved ? "remove_bookmark" : "add_bookmark", {
                      log_id: entry.id,
                      ...(currentlySaved ? {} : { tag: "highlight" }),
                    });
                  }
                }}
              >
                {entry.bookmarked ||
                localSavedIds[entry.id] ||
                serverBookmarks?.some((b) => b.log_id === entry.id)
                  ? "★ Saved"
                  : "☆ Save"}
              </button>
            </li>
          );
        })}
      </ul>

      <div className="hotbar-row" role="group" aria-label="Pinned Quick-Action Hotbar">
        {hotbarSlots.map((slot, idx) => (
          <div
            key={slot.slotNumber}
            className="hotbar-slot-wrap"
            draggable={Boolean(onReorderHotbar)}
            onDragStart={() => setDraggedHotbarIdx(idx)}
            onDragOver={(e) => {
              if (onReorderHotbar) e.preventDefault();
            }}
            onDrop={() => {
              if (draggedHotbarIdx !== null) {
                reorderHotbar(draggedHotbarIdx, idx);
                setDraggedHotbarIdx(null);
              }
            }}
          >
            <button
              type="button"
              className="hotbar-btn"
              onClick={() => onSubmitCommand(slot.command, "say", language)}
            >
              <span className="hotbar-key">[{slot.slotNumber}]</span>
              <span>{slot.label}</span>
              {slot.costLabel && <span className="hotbar-cost">{slot.costLabel}</span>}
            </button>
            {onReorderHotbar && (
              <>
                <button
                  type="button"
                  className="btn-bookmark"
                  aria-label={`Shift slot ${slot.slotNumber} left`}
                  disabled={idx === 0}
                  onClick={() => reorderHotbar(idx, idx - 1)}
                >
                  ◀
                </button>
                <button
                  type="button"
                  className="btn-bookmark"
                  aria-label={`Shift slot ${slot.slotNumber} right`}
                  disabled={idx === hotbarSlots.length - 1}
                  onClick={() => reorderHotbar(idx, idx + 1)}
                >
                  ▶
                </button>
              </>
            )}
          </div>
        ))}
      </div>

      <form
        className="mud-command-bar"
        onSubmit={(e) => {
          e.preventDefault();
          dispatchCommand(commandInput);
        }}
      >
        <div className="control-inline">
          <label htmlFor={commsId}>Channel</label>
          <select
            id={commsId}
            data-mud-channel-select="true"
            value={commsChannel}
            onChange={(e) => setCommsChannel(e.target.value as CommsChannelId)}
          >
            {activeChannels.map((ch) => (
              <option key={ch.id} value={ch.id}>
                {ch.label}
              </option>
            ))}
          </select>
        </div>

        <div className="control-inline">
          <label htmlFor={langId}>Language</label>
          <select id={langId} value={language} onChange={(e) => setLanguage(e.target.value)}>
            {activeLanguages.map((lang) => (
              <option key={lang.id} value={lang.id}>
                {lang.label}
              </option>
            ))}
          </select>
        </div>

        <div className="command-input-wrap">
          <label htmlFor={cmdId}>MUD Command</label>
          <input
            id={cmdId}
            type="text"
            list={cmdListId}
            value={commandInput}
            placeholder="look, go north, say Watch the gate..."
            onChange={(e) => setCommandInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Tab" && commandInput.trim()) {
                const match = autocompleteVerbs.find((v) =>
                  v.toLowerCase().startsWith(commandInput.trim().toLowerCase()),
                );
                if (match) {
                  e.preventDefault();
                  setCommandInput(match);
                }
                return;
              }
              if (e.key === "ArrowUp" && history.length > 0) {
                e.preventDefault();
                const nextIdx = Math.min(history.length - 1, historyCursor + 1);
                setHistoryCursor(nextIdx);
                setCommandInput(history[nextIdx]);
              } else if (e.key === "ArrowDown") {
                e.preventDefault();
                const nextIdx = historyCursor - 1;
                if (nextIdx < 0) {
                  setHistoryCursor(-1);
                  setCommandInput("");
                } else {
                  setHistoryCursor(nextIdx);
                  setCommandInput(history[nextIdx]);
                }
              }
            }}
          />
          <datalist id={cmdListId}>
            {autocompleteVerbs.map((verb) => (
              <option key={verb} value={verb} />
            ))}
          </datalist>
        </div>

        <button type="submit" className="btn btn-primary">
          Send
        </button>
      </form>
    </section>
  );
}
