import { useEffect, useId, useRef, useState } from "react";
import type { SessionSnapshot } from "../../services/types.ts";

export function CampaignOpsDrawer({
  open,
  campaignId,
  rulesetId,
  timeline,
  lifecycle,
  usage,
  readOnly = false,
  onCallRpc,
  onRefreshSnapshot,
  onClose,
}: {
  open: boolean;
  campaignId?: string;
  rulesetId?: string;
  timeline?: SessionSnapshot["timeline"];
  lifecycle?: SessionSnapshot["lifecycle"];
  usage?: SessionSnapshot["usage"];
  readOnly?: boolean;
  onCallRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onRefreshSnapshot?: () => Promise<void>;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const forkIdInput = useId();
  const forkLabelInput = useId();
  const rewindInputId = useId();
  const campCapId = useId();
  const policySelectId = useId();
  const archivePathId = useId();
  const priceProviderId = useId();
  const priceModelId = useId();
  const priceInputId = useId();
  const priceOutputId = useId();

  const [forkBranchId, setForkBranchId] = useState("what_if_alt");
  const [forkLabel, setForkLabel] = useState("Alternative Timeline");
  const [rewindSeq, setRewindSeq] = useState("0");
  const [campCapUsd, setCampCapUsd] = useState("5.00");
  const [overrunPolicy, setOverrunPolicy] = useState<
    "ask_each_time" | "pause_and_fallback" | "warn_and_continue"
  >("warn_and_continue");
  const [priceProvider, setPriceProvider] = useState("custom");
  const [priceModel, setPriceModel] = useState("default");
  const [priceInputUsd, setPriceInputUsd] = useState("0.50");
  const [priceOutputUsd, setPriceOutputUsd] = useState("1.50");
  const [backups, setBackups] = useState<Array<{ path: string; name?: string; size_bytes?: number }>>([]);
  const [diagnosticsJson, setDiagnosticsJson] = useState("");
  const [archivePath, setArchivePath] = useState("");
  const [opsStatus, setOpsStatus] = useState("");
  const [wrapUpRecap, setWrapUpRecap] = useState("");
  const [compilingRecap, setCompilingRecap] = useState(false);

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

  async function runRpc(method: string, params: Record<string, unknown>, statusMsg: string) {
    if (!onCallRpc) {
      setOpsStatus(`${statusMsg} (offline preview).`);
      return null;
    }
    try {
      const res = await onCallRpc<Record<string, unknown>>(method, params);
      setOpsStatus(statusMsg);
      if (onRefreshSnapshot) await onRefreshSnapshot();
      return res;
    } catch (err) {
      setOpsStatus(err instanceof Error ? err.message : String(err));
      return null;
    }
  }

  const branches = timeline?.branches ?? [];
  const interrupted = lifecycle?.interrupted_sessions ?? [];
  const reports = lifecycle?.reports ?? [];
  const summary = usage?.summary;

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
          <h1 id={titleId}>Campaign Ops: Timeline Branches, Session Reports, Budget &amp; Packages</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        {opsStatus && (
          <p role="status" data-testid="campaign-ops-status">
            {opsStatus}
          </p>
        )}

        <div className="drawer-section">
          <h2>What-If Timeline Branches &amp; Crash Recovery</h2>
          <p className="vtt-muted-note">
            Active Branch: <strong>{timeline?.active_branch_id ?? "main"}</strong>
            {timeline?.recovery_report?.detail ? ` · WAL: ${timeline.recovery_report.detail}` : ""}
          </p>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={forkIdInput}>New Branch ID</label>
              <input
                id={forkIdInput}
                type="text"
                disabled={readOnly}
                value={forkBranchId}
                onChange={(e) => setForkBranchId(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={forkLabelInput}>Branch Label</label>
              <input
                id={forkLabelInput}
                type="text"
                disabled={readOnly}
                value={forkLabel}
                onChange={(e) => setForkLabel(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly || !forkBranchId.trim()}
              onClick={() =>
                void runRpc(
                  "timeline.fork",
                  { branch_id: forkBranchId.trim(), label: forkLabel.trim() || forkBranchId.trim() },
                  `Forked timeline branch '${forkBranchId.trim()}'`,
                )
              }
            >
              Fork Timeline Branch
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc("timeline.verify_recovery", {}, "Verified SQLite WAL replay integrity")
              }
            >
              Verify WAL Recovery
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={async () => {
                const res = await runRpc(
                  "session.list_backups",
                  {},
                  "Loaded rolling session backups",
                );
                if (res && Array.isArray(res.backups)) {
                  setBackups(
                    res.backups.map((b) => {
                      if (typeof b === "string") {
                        return { path: b, name: b.split("/").pop() || b };
                      }
                      const obj = b as Record<string, unknown>;
                      const p = String(obj.backup_path ?? obj.path ?? "");
                      return {
                        path: p,
                        name:
                          typeof obj.filename === "string"
                            ? obj.filename
                            : typeof obj.name === "string"
                              ? obj.name
                              : p.split("/").pop() || p,
                        size_bytes: typeof obj.size_bytes === "number" ? obj.size_bytes : undefined,
                      };
                    }),
                  );
                }
              }}
            >
              Refresh Backups
            </button>
          </div>
          {interrupted.length > 0 && (
            <ul className="drawer-list" aria-label="Interrupted Sessions">
              {interrupted.map((rec) => (
                <li key={rec.session_id} className="mud-log-row">
                  <span>
                    Interrupted: <strong>{rec.session_id}</strong> ({rec.phase})
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly}
                    onClick={() =>
                      void runRpc(
                        "session.resume_interrupted",
                        { session_id: rec.session_id },
                        `Resumed interrupted session '${rec.session_id}'`,
                      )
                    }
                  >
                    Resume Interrupted Session
                  </button>
                </li>
              ))}
            </ul>
          )}
          {backups.length > 0 && (
            <ul className="drawer-list" aria-label="Rolling Backups">
              {backups.map((bk) => (
                <li key={bk.path} className="mud-log-row">
                  <span>
                    <strong>{bk.name ?? bk.path}</strong>
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly}
                    onClick={() =>
                      void runRpc(
                        "session.restore_backup",
                        { backup_path: bk.path },
                        `Restored backup '${bk.name ?? bk.path}'`,
                      )
                    }
                  >
                    Restore Backup
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={rewindInputId}>Rewind to Event Seq</label>
              <input
                id={rewindInputId}
                type="number"
                min={0}
                disabled={readOnly}
                value={rewindSeq}
                onChange={(e) => setRewindSeq(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc(
                  "session.rewind",
                  { event_seq: Number.parseInt(rewindSeq, 10) || 0 },
                  `Rewound session & WAL to event seq ${rewindSeq}`,
                )
              }
            >
              Rewind Session
            </button>
          </div>
          {branches.length > 0 && (
            <ul className="drawer-list" aria-label="Timeline Branches">
              {branches.map((br) => (
                <li key={br.branch_id} className="mud-log-row">
                  <span>
                    <strong>{br.branch_id}</strong> ({br.label}) · seq {br.head_event_seq}
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || br.branch_id === timeline?.active_branch_id}
                    onClick={() =>
                      void runRpc(
                        "timeline.switch",
                        { branch_id: br.branch_id },
                        `Switched to timeline branch '${br.branch_id}'`,
                      )
                    }
                  >
                    Switch to {br.branch_id}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="drawer-section">
          <h2>Session Lifecycle, Wrap-Up Recap &amp; Reports</h2>
          <div className="vtt-controls-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly || compilingRecap}
              onClick={async () => {
                setCompilingRecap(true);
                try {
                  const res = await runRpc(
                    "session.wrap_up",
                    {},
                    "Compiled session wrap-up checkpoint & recap",
                  );
                  if (res && typeof res.recap === "string") {
                    setWrapUpRecap(res.recap);
                  }
                } finally {
                  setCompilingRecap(false);
                }
              }}
            >
              Wrap Up &amp; Compile Recap
            </button>
            {compilingRecap && (
              <progress aria-label="Compiling session report" />
            )}
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc("session.list_reports", {}, "Refreshed End-of-Session report bundles")
              }
            >
              Refresh Session Reports
            </button>
          </div>
          {wrapUpRecap && (
            <pre
              className="theme-export-preview"
              role="region"
              aria-label="Compiled Session Recap"
              tabIndex={0}
            >
              <code>{wrapUpRecap}</code>
            </pre>
          )}
          {reports.length > 0 && (
            <ul className="drawer-list" aria-label="Session Report Bundles">
              {reports.map((rep) => (
                <li key={rep.session_id} className="mud-log-row">
                  <details>
                    <summary>
                      <strong>{rep.session_id}</strong> · cp {rep.checkpoint_id}
                    </summary>
                    <pre className="theme-export-preview">
                      <code>{JSON.stringify(rep, null, 2)}</code>
                    </pre>
                  </details>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="drawer-section">
          <h2>AI &amp; Media Usage Ledger &amp; Budget</h2>
          <p className="vtt-muted-note" data-testid="usage-summary-line">
            Calls: {summary?.total_calls ?? 0} · Prompt: {summary?.total_prompt_tokens ?? 0} tok ·
            Spend: ${(summary?.total_cost_usd ?? 0).toFixed(4)} USD
          </p>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={campCapId}>Campaign Cap (USD)</label>
              <input
                id={campCapId}
                type="number"
                step="0.25"
                min={0}
                disabled={readOnly}
                value={campCapUsd}
                onChange={(e) => setCampCapUsd(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={policySelectId}>Budget Overrun Policy</label>
              <select
                id={policySelectId}
                disabled={readOnly}
                value={overrunPolicy}
                onChange={(e) =>
                  setOverrunPolicy(
                    e.target.value as
                      | "ask_each_time"
                      | "pause_and_fallback"
                      | "warn_and_continue",
                  )
                }
              >
                <option value="warn_and_continue">Warn &amp; Continue</option>
                <option value="pause_and_fallback">Pause &amp; Deterministic Fallback</option>
                <option value="ask_each_time">Ask Each Time</option>
              </select>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc(
                  "usage.set_budget",
                  {
                    campaign_cap_usd: Number.parseFloat(campCapUsd) || null,
                    overrun_policy: overrunPolicy,
                  },
                  `Updated usage budget ($${campCapUsd}, ${overrunPolicy})`,
                )
              }
            >
              Save Usage Budget
            </button>
          </div>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={priceProviderId}>Provider</label>
              <input
                id={priceProviderId}
                type="text"
                disabled={readOnly}
                value={priceProvider}
                onChange={(e) => setPriceProvider(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={priceModelId}>Model</label>
              <input
                id={priceModelId}
                type="text"
                disabled={readOnly}
                value={priceModel}
                onChange={(e) => setPriceModel(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={priceInputId}>Input USD / 1M</label>
              <input
                id={priceInputId}
                type="number"
                step="0.01"
                min={0}
                disabled={readOnly}
                value={priceInputUsd}
                onChange={(e) => setPriceInputUsd(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={priceOutputId}>Output USD / 1M</label>
              <input
                id={priceOutputId}
                type="number"
                step="0.01"
                min={0}
                disabled={readOnly}
                value={priceOutputUsd}
                onChange={(e) => setPriceOutputUsd(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc(
                  "usage.set_price",
                  {
                    provider: priceProvider.trim() || "custom",
                    model: priceModel.trim() || "default",
                    category: "llm",
                    input_usd_per_1m_tokens: Number.parseFloat(priceInputUsd) || 0,
                    output_usd_per_1m_tokens: Number.parseFloat(priceOutputUsd) || 0,
                  },
                  `Saved model price (${priceProvider}/${priceModel})`,
                )
              }
            >
              Save Model Price
            </button>
          </div>
        </div>

        <div className="drawer-section">
          <h2>Diagnostics Bundle</h2>
          <div className="vtt-controls-row">
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={async () => {
                const res = await runRpc(
                  "system.diagnostics",
                  {},
                  "Exported sanitized diagnostics bundle",
                );
                if (res) {
                  setDiagnosticsJson(JSON.stringify(res, null, 2));
                }
              }}
            >
              Export Sanitized Diagnostics
            </button>
          </div>
          {diagnosticsJson && (
            <pre
              className="theme-export-preview"
              data-testid="diagnostics-bundle-preview"
              role="region"
              aria-label="Sanitized Diagnostics Bundle"
              tabIndex={0}
            >
              <code>{diagnosticsJson}</code>
            </pre>
          )}
        </div>

        <div className="drawer-section">
          <h2>Portable Packages (.rpgcampaign / .rpgworld / .rpgrules)</h2>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={archivePathId}>Archive File Path (Optional Override)</label>
              <input
                id={archivePathId}
                type="text"
                disabled={readOnly}
                value={archivePath}
                onChange={(e) => setArchivePath(e.target.value)}
                placeholder="/path/to/archive.rpgcampaign"
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc(
                  "package.export_campaign",
                  {
                    campaign_id: campaignId || undefined,
                    output_path: archivePath.trim() || undefined,
                  },
                  "Exported .rpgcampaign package",
                )
              }
            >
              Export .rpgcampaign
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runRpc(
                  "package.export_world",
                  { output_path: archivePath.trim() || undefined, include_overlay: true },
                  "Exported .rpgworld package",
                )
              }
            >
              Export .rpgworld
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly || !rulesetId}
              onClick={() =>
                void runRpc(
                  "package.export_ruleset",
                  {
                    ruleset_id: rulesetId,
                    output_path: archivePath.trim() || undefined,
                  },
                  `Exported .rpgrules (${rulesetId ?? ""})`,
                )
              }
            >
              Export .rpgrules
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly || !archivePath.trim()}
              onClick={() =>
                void runRpc(
                  "package.stage_import_ruleset",
                  {
                    archive_path: archivePath.trim(),
                    target_ruleset_id: rulesetId || undefined,
                  },
                  "Staged .rpgrules archive into Diff Workbench",
                )
              }
            >
              Stage .rpgrules into Diff Workbench
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly || !archivePath.trim()}
              onClick={() =>
                void runRpc(
                  "package.import_world",
                  { archive_path: archivePath.trim() },
                  "Imported .rpgworld package",
                )
              }
            >
              Import .rpgworld
            </button>
          </div>
        </div>
      </div>
    </dialog>
  );
}
