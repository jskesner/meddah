import { useEffect, useId, useRef, useState } from "react";

interface PatternItem {
  pattern_id: string;
  label: string;
  description: string;
}

interface ClauseDraft {
  left: string;
  operator: "==" | "!=" | ">" | ">=" | "<" | "<=" | "+" | "-" | "*" | "/";
  right: string;
}

export function RulesetCoDesignerDrawer({
  open,
  rulesetId,
  availableActions,
  availablePools,
  readOnly = false,
  onLibraryRpc,
  onStagedJobReceived,
  onCompiledFormula,
  onClose,
}: {
  open: boolean;
  rulesetId?: string;
  availableActions: readonly string[];
  availablePools: readonly string[];
  readOnly?: boolean;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onStagedJobReceived?: (job: Record<string, unknown>) => void;
  onCompiledFormula?: (formula: string) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const patternSelectId = useId();
  const architectPromptId = useId();
  const clauseLeftId = useId();
  const clauseOpId = useId();
  const clauseRightId = useId();
  const combineId = useId();
  const attActionId = useId();
  const defActionId = useId();
  const vitPoolId = useId();
  const trialsId = useId();

  const [patterns, setPatterns] = useState<PatternItem[]>([
    {
      pattern_id: "stress_trauma_track",
      label: "Stress & Trauma Track",
      description: "Adds a segmented stress track & trauma condition.",
    },
    {
      pattern_id: "flat_mitigation_armor",
      label: "Flat Mitigation Armor",
      description: "Adds flat damage mitigation property & condition.",
    },
    {
      pattern_id: "wound_thresholds",
      label: "Wound Thresholds",
      description: "Adds major wound threshold property & bleeding condition.",
    },
  ]);
  const [selectedPattern, setSelectedPattern] = useState("stress_trauma_track");
  const [architectPrompt, setArchitectPrompt] = useState("Add a tension escalation clock action");
  const [clauses, setClauses] = useState<ClauseDraft[]>([
    { left: "@self.might", operator: ">=", right: "12" },
  ]);
  const [draftLeft, setDraftLeft] = useState("@self.might");
  const [draftOp, setDraftOp] = useState<ClauseDraft["operator"]>(">=");
  const [draftRight, setDraftRight] = useState("12");
  const [combineOp, setCombineOp] = useState<"&&" | "||" | "+">("&&");
  const [compiledResult, setCompiledResult] = useState("");
  const [attackerAction, setAttackerAction] = useState(availableActions[0] ?? "strike");
  const [defenderAction, setDefenderAction] = useState(availableActions[0] ?? "");
  const [vitalityPool, setVitalityPool] = useState(availablePools[0] ?? "vitality");
  const [trials, setTrials] = useState("100");
  const [mcSummary, setMcSummary] = useState("");
  const [drawerNote, setDrawerNote] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === "function") dialog.showModal();
        else dialog.setAttribute("open", "");
      }
      if (onLibraryRpc) {
        void onLibraryRpc<{ patterns?: PatternItem[] }>("ruleset.list_patterns", {})
          .then((res) => {
            if (Array.isArray(res.patterns) && res.patterns.length > 0) {
              setPatterns(res.patterns);
              setSelectedPattern(res.patterns[0].pattern_id);
            }
          })
          .catch(() => {
            // keep built-in pattern list
          });
      }
    } else if (dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [open, onLibraryRpc]);

  useEffect(() => {
    if (availableActions.length > 0 && !availableActions.includes(attackerAction)) {
      setAttackerAction(availableActions[0]);
    }
    if (availablePools.length > 0 && !availablePools.includes(vitalityPool)) {
      setVitalityPool(availablePools[0]);
    }
  }, [availableActions, availablePools, attackerAction, vitalityPool]);

  async function handleInjectPattern() {
    if (!onLibraryRpc) {
      setDrawerNote(`Previewed pattern injection '${selectedPattern}'.`);
      return;
    }
    const res = await onLibraryRpc<{ job?: Record<string, unknown>; impacted_keys?: string[] }>(
      "ruleset.inject_pattern",
      { ruleset_id: rulesetId || undefined, pattern_id: selectedPattern },
    );
    if (res.job && onStagedJobReceived) onStagedJobReceived(res.job);
    setDrawerNote(
      `Injected '${selectedPattern}' (${(res.impacted_keys ?? []).join(", ")}). Check Staging Workbench.`,
    );
  }

  async function handleRunArchitect() {
    if (!onLibraryRpc) {
      setDrawerNote(`Co-Designer preview for '${architectPrompt}'.`);
      return;
    }
    const res = await onLibraryRpc<{ job?: Record<string, unknown>; impacted_keys?: string[] }>(
      "ruleset.ai_architect",
      { ruleset_id: rulesetId || undefined, prompt: architectPrompt },
    );
    if (res.job && onStagedJobReceived) onStagedJobReceived(res.job);
    setDrawerNote(
      `Staged scoped Co-Designer patch (${(res.impacted_keys ?? []).join(", ")}).`,
    );
  }

  async function handleCompileClauses() {
    const activeClauses = clauses.length > 0 ? clauses : [{ left: draftLeft, operator: draftOp, right: draftRight }];
    if (!onLibraryRpc) {
      const expr = activeClauses.map((c) => `${c.left} ${c.operator} ${c.right}`).join(` ${combineOp} `);
      setCompiledResult(expr);
      if (onCompiledFormula) onCompiledFormula(expr);
      return;
    }
    const res = await onLibraryRpc<{ formula?: string }>("ruleset.build_formula", {
      ruleset_id: rulesetId || undefined,
      clauses: activeClauses,
      combine_op: combineOp,
    });
    if (res.formula) {
      setCompiledResult(res.formula);
      if (onCompiledFormula) onCompiledFormula(res.formula);
    }
  }

  async function handleMonteCarlo() {
    if (!onLibraryRpc) {
      setMcSummary(`Simulated ${trials} rounds (offline preview).`);
      return;
    }
    const rep = await onLibraryRpc<{
      trials_run?: number;
      attacker_win_rate?: number;
      stalemate_rate?: number;
      avg_ttk_rounds?: number | null;
      deadlock_warnings?: string[];
    }>("ruleset.run_monte_carlo", {
      ruleset_id: rulesetId || undefined,
      attacker_action_id: attackerAction,
      defender_action_id: defenderAction || undefined,
      vitality_pool_id: vitalityPool,
      trials: Number.parseInt(trials, 10) || 100,
    });
    const avgTtk = rep.avg_ttk_rounds != null ? `${rep.avg_ttk_rounds} rounds` : "N/A";
    const warn = (rep.deadlock_warnings ?? []).join(" | ");
    setMcSummary(
      `Trials: ${rep.trials_run ?? trials} · Win Rate: ${Math.round((rep.attacker_win_rate ?? 0) * 100)}% · ` +
        `Stalemate: ${Math.round((rep.stalemate_rate ?? 0) * 100)}% · Avg TTK: ${avgTtk}${warn ? ` · Warnings: ${warn}` : ""}`,
    );
  }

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
          <h1 id={titleId}>AI Ruleset Co-Designer, Patterns, Clause Builder &amp; TTK Simulator</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        {drawerNote && (
          <p role="status" data-testid="codesigner-status">
            {drawerNote}
          </p>
        )}

        <div className="drawer-section">
          <h2>Subsystem Pattern Macros</h2>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={patternSelectId}>Subsystem Pattern</label>
              <select
                id={patternSelectId}
                disabled={readOnly}
                value={selectedPattern}
                onChange={(e) => setSelectedPattern(e.target.value)}
              >
                {patterns.map((p) => (
                  <option key={p.pattern_id} value={p.pattern_id}>
                    {p.label}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly}
              onClick={() => void handleInjectPattern()}
            >
              Inject Pattern
            </button>
          </div>
        </div>

        <div className="drawer-section">
          <h2>Scoped AI Ruleset Co-Designer</h2>
          <div className="vtt-tool-subpanel">
            <div className="control-inline">
              <label htmlFor={architectPromptId}>Design Prompt</label>
              <input
                id={architectPromptId}
                type="text"
                disabled={readOnly}
                value={architectPrompt}
                onChange={(e) => setArchitectPrompt(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly}
              onClick={() => void handleRunArchitect()}
            >
              Run Scoped Co-Designer
            </button>
          </div>
        </div>

        <div className="drawer-section">
          <h2>Visual Formula Clause Builder</h2>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={clauseLeftId}>Left Expression</label>
              <input
                id={clauseLeftId}
                type="text"
                value={draftLeft}
                onChange={(e) => setDraftLeft(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={clauseOpId}>Operator</label>
              <select
                id={clauseOpId}
                value={draftOp}
                onChange={(e) => setDraftOp(e.target.value as ClauseDraft["operator"])}
              >
                <option value=">=">&gt;=</option>
                <option value="<=">&lt;=</option>
                <option value="==">==</option>
                <option value=">">&gt;</option>
                <option value="<">&lt;</option>
                <option value="+">+</option>
                <option value="-">-</option>
              </select>
            </div>
            <div className="control-inline">
              <label htmlFor={clauseRightId}>Right Value</label>
              <input
                id={clauseRightId}
                type="text"
                value={draftRight}
                onChange={(e) => setDraftRight(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={combineId}>Combine Operator</label>
              <select
                id={combineId}
                value={combineOp}
                onChange={(e) => setCombineOp(e.target.value as "&&" | "||" | "+")}
              >
                <option value="&&">AND (&amp;&amp;)</option>
                <option value="||">OR (||)</option>
                <option value="+">SUM (+)</option>
              </select>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() =>
                setClauses((prev) => [...prev, { left: draftLeft, operator: draftOp, right: draftRight }])
              }
            >
              Add Clause
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void handleCompileClauses()}
            >
              Compile Formula
            </button>
          </div>
          {compiledResult && (
            <p role="status" data-testid="compiled-clause-formula">
              Compiled Formula: <code>{compiledResult}</code>
            </p>
          )}
        </div>

        <div className="drawer-section">
          <h2>Monte Carlo TTK &amp; Deadlock Simulator</h2>
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={attActionId}>Attacker Action</label>
              <input
                id={attActionId}
                type="text"
                value={attackerAction}
                onChange={(e) => setAttackerAction(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={defActionId}>Defender Counter-Action</label>
              <input
                id={defActionId}
                type="text"
                value={defenderAction}
                onChange={(e) => setDefenderAction(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={vitPoolId}>Vitality Pool</label>
              <input
                id={vitPoolId}
                type="text"
                value={vitalityPool}
                onChange={(e) => setVitalityPool(e.target.value)}
              />
            </div>
            <div className="control-inline">
              <label htmlFor={trialsId}>Trials</label>
              <input
                id={trialsId}
                type="number"
                min={10}
                max={1000}
                value={trials}
                onChange={(e) => setTrials(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn-primary"
              disabled={readOnly}
              onClick={() => void handleMonteCarlo()}
            >
              Run Monte Carlo Simulation
            </button>
          </div>
          {mcSummary && (
            <p role="status" data-testid="monte-carlo-summary">
              {mcSummary}
            </p>
          )}
        </div>
      </div>
    </dialog>
  );
}
