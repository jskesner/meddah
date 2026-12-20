import { useEffect, useId, useRef, useState } from "react";
import type { SeatRoleId, SessionSnapshot } from "../../services/types.ts";

const COGM_DOMAINS = [
  { id: "scene_description", label: "Scene Description" },
  { id: "npc_dialogue", label: "NPC Dialogue" },
  { id: "combat_tactics", label: "Combat Tactics" },
  { id: "rules_oracle", label: "Rules Oracle" },
  { id: "world_generation", label: "World Expansion" },
] as const;

const GM_PRESETS = [
  { id: "rules_as_written", label: "Rules as Written (RAW)" },
  { id: "balanced_tabletop", label: "Balanced Tabletop" },
  { id: "story_first_merciful", label: "Story-First Merciful" },
  { id: "tactical_challenge", label: "Tactical Challenge" },
] as const;

export function DirectorControlDrawer({
  open,
  director,
  seatRole = "host",
  onDirectorAction,
  onClose,
}: {
  open: boolean;
  director?: SessionSnapshot["director"] | null;
  seatRole?: SeatRoleId;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const providerSelectId = useId();
  const modelInputId = useId();
  const endpointInputId = useId();
  const presetSelectId = useId();
  const promptSelectId = useId();
  const promptBodyId = useId();

  const isGm = seatRole === "host" || seatRole === "gm" || seatRole === "co_gm";
  const [provider, setProvider] = useState(director?.provider_config?.provider ?? "none");
  const [modelName, setModelName] = useState(
    director?.provider_config?.model ?? director?.ollama_model ?? "deterministic-zero-ai",
  );
  const [endpointUrl, setEndpointUrl] = useState(
    director?.provider_config?.base_url ?? director?.ollama_base_url ?? "http://127.0.0.1:11434",
  );
  const [presetId, setPresetId] = useState(director?.gm_preset_id ?? "rules_as_written");
  const [statusMessage, setStatusMessage] = useState("");
  const [deeds, setDeeds] = useState<Array<{ deed_id: string; summary: string; pinned?: boolean }>>(
    [],
  );
  const [selectedPromptId, setSelectedPromptId] = useState("");
  const [promptBody, setPromptBody] = useState("");
  const [promptDiffText, setPromptDiffText] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open]);

  useEffect(() => {
    if (director?.provider_config?.provider) setProvider(director.provider_config.provider);
    if (director?.provider_config?.model) setModelName(director.provider_config.model);
    if (director?.provider_config?.base_url) setEndpointUrl(director.provider_config.base_url);
    if (director?.gm_preset_id) setPresetId(director.gm_preset_id);
  }, [director]);

  async function callDirector(action: string, params: Record<string, unknown>, msg: string) {
    if (!onDirectorAction) {
      setStatusMessage(msg);
      return null;
    }
    try {
      const res = await onDirectorAction(action, params);
      setStatusMessage(msg);
      return res;
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : String(err));
      return null;
    }
  }

  const diffCfg = director?.difficulty_config;
  const cogmDomains = director?.cogm_domains ?? {};
  const whispers = director?.pending_whispers ?? [];
  const pendingJobs = director?.pending_llm_jobs ?? [];
  const promptTemplates = director?.prompt_templates ?? [];

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog drawer-dialog"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>GM Director, Co-GM Matrix &amp; Mercy Controls</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        {statusMessage && (
          <p role="status" data-testid="director-drawer-status">
            {statusMessage}
          </p>
        )}

        <div className="drawer-section">
          <h2>AI Engine Tier &amp; Hot-Swap ({director?.ai_status?.circuit_state ?? "closed"})</h2>
          {director?.ai_status?.status_badge && (
            <p className="status-pill" role="status">
              {director.ai_status.status_badge}
            </p>
          )}
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={providerSelectId}>AI Provider</label>
              <select
                id={providerSelectId}
                disabled={!isGm}
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
              >
                <option value="none">Tier A (Zero-AI Deterministic)</option>
                <option value="ollama">Tier B (Local Ollama)</option>
                <option value="openai">Tier C (OpenAI)</option>
                <option value="anthropic">Tier C (Anthropic)</option>
                <option value="gemini">Tier C (Gemini)</option>
              </select>
            </div>
            <div className="control-inline">
              <label htmlFor={modelInputId}>Model</label>
              <input
                id={modelInputId}
                type="text"
                disabled={!isGm}
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={endpointInputId}>Endpoint URL</label>
              <input
                id={endpointInputId}
                type="text"
                disabled={!isGm}
                value={endpointUrl}
                onChange={(e) => setEndpointUrl(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={!isGm}
              onClick={() =>
                void callDirector(
                  "set_ai_provider",
                  { provider, model: modelName, endpoint_url: endpointUrl },
                  `Switched AI provider to ${provider} (${modelName})`,
                )
              }
            >
              Apply AI Provider
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              onClick={() =>
                void callDirector("reset_ai_circuit", {}, "Reset AI fallback circuit breaker")
              }
            >
              Reset Circuit
            </button>
          </div>
          {pendingJobs.length > 0 && (
            <div className="timeskip-banner" role="region" aria-label="Pending Local LLM Queue">
              <span>{pendingJobs.length} queued AI job(s) waiting.</span>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() =>
                  void callDirector(
                    "resolve_llm_now",
                    { job_id: pendingJobs[0].job_id },
                    "Resolved pending LLM job deterministically.",
                  )
                }
              >
                Resolve Deterministically Now
              </button>
            </div>
          )}
        </div>

        <div className="drawer-section">
          <h2>5-Domain Co-GM Automation Matrix</h2>
          <ul className="drawer-list" aria-label="Co-GM Domains">
            {COGM_DOMAINS.map((dom) => {
              const curMode = cogmDomains[dom.id] ?? "auto_execute";
              const selectId = `cogm-${dom.id}`;
              return (
                <li key={dom.id} className="mud-log-row">
                  <div className="control-inline">
                    <label htmlFor={selectId}>{dom.label}</label>
                    <select
                      id={selectId}
                      disabled={!isGm}
                      value={curMode}
                      onChange={(e) =>
                        void callDirector(
                          "cogm_set_mode",
                          { domain: dom.id, mode: e.target.value },
                          `Set ${dom.label} to ${e.target.value}`,
                        )
                      }
                    >
                      <option value="off">Off</option>
                      <option value="suggest_whisper">Suggest Whisper</option>
                      <option value="auto_execute">Auto Execute</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={!isGm}
                    onClick={() =>
                      void callDirector(
                        "cogm_run_domain",
                        { domain: dom.id },
                        `Ran Co-GM domain: ${dom.label}`,
                      )
                    }
                  >
                    Run {dom.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        {whispers.length > 0 && isGm && (
          <div className="drawer-section">
            <h2>Human GM Whisper Approval Queue</h2>
            <ul className="drawer-list" aria-label="Pending Co-GM Whispers">
              {whispers.map((w) => (
                <li key={w.whisper_id} className="panel">
                  <p>
                    <strong>[{w.domain}]</strong> {w.summary}: {w.narration_preview}
                  </p>
                  <div className="timeskip-actions">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() =>
                        void callDirector(
                          "cogm_resolve_whisper",
                          { whisper_id: w.whisper_id, decision: "approve" },
                          `Approved whisper ${w.whisper_id}`,
                        )
                      }
                    >
                      Approve &amp; Broadcast
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void callDirector(
                          "cogm_resolve_whisper",
                          { whisper_id: w.whisper_id, decision: "dismiss" },
                          `Dismissed whisper ${w.whisper_id}`,
                        )
                      }
                    >
                      Dismiss
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="drawer-section">
          <h2>GM Difficulty Preset &amp; Mercy Levers</h2>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={presetSelectId}>Style Preset</label>
              <select
                id={presetSelectId}
                disabled={!isGm}
                value={presetId}
                onChange={(e) => {
                  const val = e.target.value;
                  setPresetId(val);
                  void callDirector("set_gm_preset", { preset_id: val }, `Applied preset ${val}`);
                }}
              >
                {GM_PRESETS.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              aria-pressed={Boolean(diffCfg?.fudge_rolls)}
              onClick={() =>
                void callDirector(
                  "set_gm_preset",
                  { preset_id: presetId, fudge_rolls: !diffCfg?.fudge_rolls },
                  `Toggled behind-screen fudge_rolls=${!diffCfg?.fudge_rolls}`,
                )
              }
            >
              Behind-Screen Fudge: {diffCfg?.fudge_rolls ? "ON" : "RAW OFF"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              aria-pressed={Boolean(diffCfg?.anti_tpk_override)}
              onClick={() =>
                void callDirector(
                  "set_gm_preset",
                  { preset_id: presetId, anti_tpk_override: !diffCfg?.anti_tpk_override },
                  `Toggled anti_tpk_override=${!diffCfg?.anti_tpk_override}`,
                )
              }
            >
              Anti-TPK Override: {diffCfg?.anti_tpk_override ? "ON" : "RAW OFF"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              aria-pressed={director?.blunder_warning_enabled ?? false}
              onClick={() =>
                void callDirector(
                  "set_gm_preset",
                  {
                    preset_id: presetId,
                    blunder_warning_enabled: !(director?.blunder_warning_enabled ?? false),
                  },
                  "Toggled Are-You-Sure blunder warnings",
                )
              }
            >
              Blunder Warnings: {director?.blunder_warning_enabled ? "ON" : "RAW OFF"}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              onClick={() =>
                void callDirector(
                  "evaluate_mercy",
                  { evaluator: "encounter_scaling" },
                  "Evaluated encounter scaling mercy lever",
                )
              }
            >
              Evaluate Mercy
            </button>
          </div>
        </div>

        <div className="drawer-section">
          <h2>Deed Ledger &amp; Prompt Overrides</h2>
          <div className="timeskip-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={async () => {
                const res = (await callDirector("query_deeds", {}, "Loaded canonical deeds")) as {
                  deeds?: Array<{ deed_id: string; summary: string; pinned?: boolean }>;
                } | null;
                if (res?.deeds) setDeeds(res.deeds);
              }}
            >
              Refresh Deeds
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!isGm}
              onClick={() => void callDirector("deed_rollup", {}, "Rolled up scene deeds")}
            >
              Roll Up Memory Summaries
            </button>
          </div>
          {deeds.length > 0 && (
            <ul className="drawer-list" aria-label="Canonical Deeds">
              {deeds.slice(0, 6).map((d) => (
                <li key={d.deed_id} className="mud-log-row">
                  <span>{d.summary}</span>
                  {isGm && (
                    <div className="timeskip-actions">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void callDirector(
                            "deed_pin",
                            { deed_id: d.deed_id, pinned: !d.pinned },
                            `Toggled pin on ${d.deed_id}`,
                          )
                        }
                      >
                        {d.pinned ? "Unpin" : "Pin"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => {
                          setDeeds((prev) => prev.filter((item) => item.deed_id !== d.deed_id));
                          void callDirector(
                            "deed_delete",
                            { deed_id: d.deed_id },
                            `Soft-deleted ${d.deed_id}`,
                          );
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}

          {isGm && promptTemplates.length > 0 && (
            <div className="vtt-tool-subpanel">
              <div className="control-inline">
                <label htmlFor={promptSelectId}>Prompt Template</label>
                <select
                  id={promptSelectId}
                  value={selectedPromptId}
                  onChange={async (e) => {
                    const pid = e.target.value;
                    setSelectedPromptId(pid);
                    if (!pid) return;
                    const res = (await callDirector(
                      "prompt_get",
                      { prompt_id: pid },
                      `Loaded template ${pid}`,
                    )) as { raw_markdown?: string; template_body?: string } | null;
                    if (res?.raw_markdown ?? res?.template_body) {
                      setPromptBody(res?.raw_markdown ?? res?.template_body ?? "");
                    }
                    const diffRes = (await callDirector(
                      "prompt_diff_override",
                      { prompt_id: pid },
                      `Checked override diff for ${pid}`,
                    )) as { diff?: string; diff_text?: string } | null;
                    setPromptDiffText(diffRes?.diff ?? diffRes?.diff_text ?? "");
                  }}
                >
                  <option value="">Select prompt...</option>
                  {promptTemplates.map((pt) => (
                    <option key={pt.prompt_id} value={pt.prompt_id}>
                      {pt.prompt_id} (v{pt.version}){pt.has_override ? " [Overridden]" : ""}
                    </option>
                  ))}
                </select>
              </div>
              {selectedPromptId && (
                <>
                  <div className="control-inline">
                    <label htmlFor={promptBodyId}>Override Markdown</label>
                    <textarea
                      id={promptBodyId}
                      rows={3}
                      value={promptBody}
                      onChange={(e) => setPromptBody(e.target.value)}
                    />
                  </div>
                  <div className="timeskip-actions">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() =>
                        void callDirector(
                          "prompt_save_override",
                          { prompt_id: selectedPromptId, template_text: promptBody },
                          `Saved override for ${selectedPromptId}`,
                        )
                      }
                    >
                      Save Prompt Override
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void callDirector(
                          "prompt_reset_override",
                          { prompt_id: selectedPromptId },
                          `Reset override for ${selectedPromptId}`,
                        )
                      }
                    >
                      Reset Override
                    </button>
                  </div>
                  {promptDiffText && (
                    <pre className="vtt-muted-note" aria-label="Prompt Override Diff">
                      {promptDiffText}
                    </pre>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </dialog>
  );
}
