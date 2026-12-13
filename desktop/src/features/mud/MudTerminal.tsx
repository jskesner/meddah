import { useId, useState } from "react";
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

const DEFAULT_LANGUAGES: readonly string[] = ["Common"];

export function MudTerminal({
  entries,
  hotbarSlots,
  timeSkip,
  commsChannels,
  languages,
  pendingManualRoll,
  pendingReaction,
  aliases,
  onSubmitManualRoll,
  onCancelManualRoll,
  onRespondReaction,
  onSubmitCommand,
  onToggleBookmark,
  onVoteTimeSkip,
  onScheduleConcurrent,
}: {
  entries: readonly MudLogEntry[];
  hotbarSlots: readonly HotbarSlot[];
  timeSkip: TimeSkipProposalState | null;
  commsChannels?: readonly { id: CommsChannelId; label: string }[];
  languages?: readonly string[];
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
  onSubmitManualRoll?: (total: number) => void;
  onCancelManualRoll?: () => void;
  onRespondReaction?: (choice: string) => void;
  onSubmitCommand: (command: string, channel: CommsChannelId, language: string) => void;
  onToggleBookmark: (entryId: string) => void;
  onVoteTimeSkip: (vote: TimeSkipVote) => void;
  onScheduleConcurrent: (activity: string) => void;
}) {
  const activeChannels =
    commsChannels && commsChannels.length > 0 ? commsChannels : DEFAULT_COMMS_CHANNELS;
  const activeLanguages = languages && languages.length > 0 ? languages : DEFAULT_LANGUAGES;
  const { announce } = useAccessibility();

  const [channelFilter, setChannelFilter] = useState<MudChannelFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [chronicleFormat, setChronicleFormat] = useState<ChronicleFormat>("markdown");
  const [chronicleMode, setChronicleMode] = useState<ChronicleMode>("clean_narrative");
  const [chroniclePreview, setChroniclePreview] = useState<string | null>(null);

  const [commsChannel, setCommsChannel] = useState<CommsChannelId>("say");
  const [language, setLanguage] = useState("Common");
  const [commandInput, setCommandInput] = useState("");
  const [manualRollInput, setManualRollInput] = useState("15");
  const [history, setHistory] = useState<string[]>([]);
  const [historyCursor, setHistoryCursor] = useState<number>(-1);
  const [activityInput, setActivityInput] = useState("");

  const searchId = useId();
  const formatId = useId();
  const modeId = useId();
  const commsId = useId();
  const langId = useId();
  const cmdId = useId();
  const activityId = useId();
  const manualRollId = useId();

  const filtered = filterMudEntries(entries, channelFilter, searchQuery);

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
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="speaker, room, keyword..."
          />
          <span className="status-pill" aria-label={`${filtered.length} matching entries`}>
            <span>{filtered.length} hits</span>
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
          onClick={() => {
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

      <ul className="mud-stream" aria-label="MUD Log Stream">
        {filtered.map((entry) => {
          const segments = parseHypertextSegments(entry.text);
          const channelClass =
            entry.channel === "comms"
              ? "mud-entry-dialogue"
              : entry.channel === "ooc"
                ? "mud-entry-system"
                : "mud-entry-narrator";
          return (
            <li key={entry.id} className={`mud-log-row ${channelClass}`}>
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
                    seg.linkType === "exit" ? `go ${seg.targetId}` : `inspect ${seg.targetId}`;
                  return (
                    <button
                      key={idx}
                      type="button"
                      className={`hypertext-chip hypertext-${seg.linkType}`}
                      onClick={() => {
                        onSubmitCommand(cmdPrefix, "say", language);
                        announce(`Inspected ${seg.label}`);
                      }}
                    >
                      {seg.label}
                    </button>
                  );
                })}
              </div>
              <button
                type="button"
                className="btn-bookmark"
                aria-pressed={entry.bookmarked}
                aria-label={`Bookmark entry from ${entry.speaker}`}
                onClick={() => onToggleBookmark(entry.id)}
              >
                {entry.bookmarked ? "★ Saved" : "☆ Save"}
              </button>
            </li>
          );
        })}
      </ul>

      <div className="hotbar-row" role="group" aria-label="Pinned Quick-Action Hotbar">
        {hotbarSlots.map((slot) => (
          <button
            key={slot.slotNumber}
            type="button"
            className="hotbar-btn"
            onClick={() => dispatchCommand(slot.command)}
          >
            <span className="hotbar-key">[{slot.slotNumber}]</span>
            <span>{slot.label}</span>
            {slot.costLabel && <span className="hotbar-cost">{slot.costLabel}</span>}
          </button>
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
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>
        </div>

        <div className="command-input-wrap">
          <label htmlFor={cmdId}>MUD Command</label>
          <input
            id={cmdId}
            type="text"
            value={commandInput}
            placeholder="look, go north, say Watch the gate..."
            onChange={(e) => setCommandInput(e.target.value)}
            onKeyDown={(e) => {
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
        </div>

        <button type="submit" className="btn btn-primary">
          Send
        </button>
      </form>
    </section>
  );
}
