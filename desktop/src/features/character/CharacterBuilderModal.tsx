import { useEffect, useId, useRef, useState } from "react";

type BuilderMode = "guided_wizard" | "point_buy" | "quick_template";

const QUICK_TEMPLATES: readonly {
  id: string;
  label: string;
  name: string;
  ancestry: string;
  archetype: string;
  stats: Record<string, number>;
}[] = [
  {
    id: "tpl_warden",
    label: "Crypt Warden (Balanced)",
    name: "Rowan",
    ancestry: "Human",
    archetype: "Crypt Warden",
    stats: { str: 16, dex: 14, con: 15, int: 12 },
  },
  {
    id: "tpl_infiltrator",
    label: "Dusk Infiltrator (Stealth)",
    name: "Vesper",
    ancestry: "Elf",
    archetype: "Nightblade",
    stats: { str: 10, dex: 17, con: 13, int: 14 },
  },
  {
    id: "tpl_scholar",
    label: "Aether Scholar (Arcanist)",
    name: "Theron",
    ancestry: "Dwarf",
    archetype: "Cipher Arcanist",
    stats: { str: 10, dex: 12, con: 14, int: 17 },
  },
];

export interface BuilderApplyPayload {
  name: string;
  ancestry: string;
  archetype: string;
  statsPatch: Record<string, number>;
  mode: BuilderMode;
  selections?: Record<string, unknown>;
}

interface CreationPackageOption {
  option_id: string;
  label: string;
}

interface CreationStepEntry {
  step_id: string;
  kind: string;
  label: string;
  options?: CreationPackageOption[];
  target_properties?: string[];
  budget_points?: number;
  base_value?: number;
  min_value?: number;
  max_value?: number;
  array_values?: number[];
  dice_formula?: string;
  careers?: Array<{ career_id: string; label: string }>;
  max_terms?: number;
}

export function CharacterBuilderModal({
  open,
  initialName,
  initialAncestry,
  initialArchetype,
  creationGraph,
  onMatchConcept,
  onRollPool,
  onApplyBuild,
  onClose,
}: {
  open: boolean;
  initialName: string;
  initialAncestry: string;
  initialArchetype: string;
  creationGraph?: Record<string, unknown> | null;
  onMatchConcept?: (concept: string) => Promise<Record<string, unknown>>;
  onRollPool?: (
    stepId: string,
    diceFormula: string,
    count: number,
    inOrder: boolean,
  ) => Promise<{ rolled_values?: number[]; in_order?: boolean }>;
  onApplyBuild: (payload: BuilderApplyPayload) => void;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<BuilderMode>("guided_wizard");
  const [name, setName] = useState(initialName);
  const [ancestry, setAncestry] = useState(initialAncestry);
  const [archetype, setArchetype] = useState(initialArchetype);
  const [conceptPrompt, setConceptPrompt] = useState("");
  const [conceptSummary, setConceptSummary] = useState("");
  const [stepSelections, setStepSelections] = useState<Record<string, unknown>>({});
  const [points, setPoints] = useState<Record<string, number>>({
    str: 15,
    dex: 14,
    con: 14,
    int: 12,
  });

  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const headingId = useId();
  const nameId = useId();
  const ancestryId = useId();
  const archetypeId = useId();
  const conceptInputId = useId();

  const liveSteps: readonly CreationStepEntry[] = Array.isArray(creationGraph?.steps)
    ? (creationGraph.steps as CreationStepEntry[])
    : [];

  const livePreviewStats: Record<string, number> = (() => {
    const out: Record<string, number> = {};
    if (liveSteps.length === 0) return { ...points };
    for (const st of liveSteps) {
      const sel = stepSelections[st.step_id];
      if (
        (st.kind === "point_buy_pool" ||
          st.kind === "array_assign" ||
          st.kind === "random_roll_assign") &&
        st.target_properties
      ) {
        const selMap =
          sel && typeof sel === "object" && !Array.isArray(sel)
            ? (sel as Record<string, number>)
            : {};
        for (let i = 0; i < st.target_properties.length; i += 1) {
          const pid = st.target_properties[i];
          const fallbackVal =
            st.kind === "array_assign" && st.array_values
              ? (st.array_values[i] ?? st.base_value ?? 10)
              : (st.base_value ?? 10);
          out[pid] = typeof selMap[pid] === "number" ? selMap[pid] : fallbackVal;
        }
      }
    }
    return Object.keys(out).length > 0 ? out : { ...points };
  })();

  async function handleRunConceptMatch() {
    const clean = conceptPrompt.trim();
    if (!clean) return;
    if (onMatchConcept) {
      const draft = await onMatchConcept(clean);
      const nextSel: Record<string, unknown> = { ...stepSelections };
      const nextPoints = { ...points };
      const notes: string[] = [];

      const matchedPackages = draft.matched_packages as Record<string, string> | undefined;
      if (matchedPackages && typeof matchedPackages === "object") {
        for (const [stepId, optionId] of Object.entries(matchedPackages)) {
          nextSel[stepId] = { option_id: optionId };
          setArchetype(optionId);
        }
      }

      const allocProps = draft.allocated_properties as Record<string, unknown> | undefined;
      if (allocProps && typeof allocProps === "object") {
        const numericAlloc: Record<string, number> = {};
        for (const [k, v] of Object.entries(allocProps)) {
          if (typeof v === "number") {
            nextPoints[k] = v;
            numericAlloc[k] = v;
          }
        }
        for (const st of liveSteps) {
          if (st.kind === "point_buy_pool" || st.kind === "array_assign") {
            const targetProps = st.target_properties ?? [];
            const patch: Record<string, number> = {};
            for (const pid of targetProps) {
              if (numericAlloc[pid] !== undefined) patch[pid] = numericAlloc[pid];
            }
            if (Object.keys(patch).length > 0) {
              nextSel[st.step_id] = patch;
            }
          }
        }
      }

      const stepSelList = Array.isArray(draft.step_selections)
        ? (draft.step_selections as Array<{ step_id: string; kind: string; chosen_id: string }>)
        : [];
      for (const s of stepSelList) {
        if (s.kind === "package_pick" && !nextSel[s.step_id]) {
          nextSel[s.step_id] = { option_id: s.chosen_id };
          setArchetype(s.chosen_id);
        }
      }

      if (Array.isArray(draft.rationale)) {
        for (const line of draft.rationale) {
          if (typeof line === "string" && line.trim()) notes.push(line);
        }
      }

      setStepSelections(nextSel);
      setPoints(nextPoints);
      setConceptSummary(
        notes.length > 0
          ? notes.join(" · ")
          : String(draft.summary ?? `Matched concept '${clean}'.`),
      );
      return;
    }
    const low = clean.toLowerCase();
    const pickedArchetype =
      low.includes("stealth") || low.includes("shadow") || low.includes("scout")
        ? "Nightblade"
        : low.includes("arcane") || low.includes("scholar") || low.includes("ward")
          ? "Cipher Arcanist"
          : "Crypt Warden";
    setArchetype(pickedArchetype);
    setConceptSummary(`Deterministic concept draft: matched '${pickedArchetype}'.`);
  }

  useEffect(() => {
    if (open) {
      setName(initialName);
      setAncestry(initialAncestry);
      setArchetype(initialArchetype);
    }
  }, [open, initialName, initialAncestry, initialArchetype]);

  function buildSelectionsForStats(
    statsMap: Record<string, number>,
    baseSelections: Record<string, unknown> = {},
  ): Record<string, unknown> {
    const merged: Record<string, unknown> = { ...baseSelections };
    for (const st of liveSteps) {
      if (st.kind === "point_buy_pool" || st.kind === "array_assign") {
        const targetProps = st.target_properties ?? [];
        const patch: Record<string, number> = {};
        for (const pid of targetProps) {
          if (statsMap[pid] !== undefined) patch[pid] = statsMap[pid];
        }
        if (Object.keys(patch).length > 0 && merged[st.step_id] === undefined) {
          merged[st.step_id] = patch;
        }
      }
    }
    return merged;
  }

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open) {
      if (!el.open) {
        if (typeof el.showModal === "function") {
          el.showModal();
        } else {
          el.setAttribute("open", "");
        }
      }
    } else if (el.open) {
      if (typeof el.close === "function") {
        el.close();
      } else {
        el.removeAttribute("open");
      }
    }
  }, [open]);

  if (!open) return null;

  const spentPoints = Object.values(points).reduce((sum, score) => sum + Math.max(0, score - 8), 0);
  const budgetRemaining = 24 - spentPoints;

  return (
    <dialog
      ref={dialogRef}
      className="a11y-dialog"
      aria-labelledby={headingId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <div className="a11y-dialog-header">
          <h1 id={headingId}>3-Mode Character Builder</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="vtt-controls-row" role="group" aria-label="Session-Zero Concept Matcher">
          <div className="control-inline">
            <label htmlFor={conceptInputId}>Concept Pitch</label>
            <input
              id={conceptInputId}
              type="text"
              value={conceptPrompt}
              onChange={(e) => setConceptPrompt(e.target.value)}
              placeholder="e.g. stealthy shadow scout with sharp wits"
            />
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void handleRunConceptMatch()}
          >
            Match Concept Draft
          </button>
        </div>

        {conceptSummary && (
          <p role="status" className="vtt-status-line">
            {conceptSummary}
          </p>
        )}

        <div className="mud-toolbar-row" role="group" aria-label="Builder Mode">
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={mode === "guided_wizard"}
            onClick={() => setMode("guided_wizard")}
          >
            Guided Wizard
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={mode === "point_buy"}
            onClick={() => setMode("point_buy")}
          >
            Point-Buy Editor
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={mode === "quick_template"}
            onClick={() => setMode("quick_template")}
          >
            Quick Template
          </button>
        </div>

        {mode === "guided_wizard" && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={nameId}>Character Name</label>
              <input
                id={nameId}
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            {liveSteps.length === 0 && (
              <>
                <div className="field-group">
                  <label htmlFor={ancestryId}>Ancestry</label>
                  <select
                    id={ancestryId}
                    value={ancestry}
                    onChange={(e) => setAncestry(e.target.value)}
                  >
                    <option value="Human">Human</option>
                    <option value="Elf">Elf</option>
                    <option value="Dwarf">Dwarf</option>
                    <option value="Construct">Construct</option>
                  </select>
                </div>
                <div className="field-group">
                  <label htmlFor={archetypeId}>Archetype</label>
                  <select
                    id={archetypeId}
                    value={archetype}
                    onChange={(e) => setArchetype(e.target.value)}
                  >
                    <option value="Crypt Warden">Crypt Warden</option>
                    <option value="Nightblade">Nightblade</option>
                    <option value="Cipher Arcanist">Cipher Arcanist</option>
                  </select>
                </div>
              </>
            )}
            {liveSteps.map((st) => {
              if (st.kind === "package_pick" && (st.options?.length ?? 0) > 0) {
                const selectedOpt =
                  (stepSelections[st.step_id] as { option_id?: string } | undefined)?.option_id ??
                  st.options?.[0]?.option_id ??
                  "";
                return (
                  <div key={st.step_id} className="field-group">
                    <label htmlFor={`step-${st.step_id}`}>{st.label}</label>
                    <select
                      id={`step-${st.step_id}`}
                      value={selectedOpt}
                      onChange={(e) =>
                        setStepSelections((prev) => ({
                          ...prev,
                          [st.step_id]: { option_id: e.target.value },
                        }))
                      }
                    >
                      {st.options?.map((opt) => (
                        <option key={opt.option_id} value={opt.option_id}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                );
              }
              if (st.kind === "point_buy_pool" && (st.target_properties?.length ?? 0) > 0) {
                const baseVal = st.base_value ?? 8;
                const minVal = st.min_value ?? baseVal;
                const maxVal = st.max_value ?? 18;
                const budget = st.budget_points ?? 27;
                const curMap =
                  (stepSelections[st.step_id] as Record<string, number> | undefined) ?? {};
                const spent = st.target_properties!.reduce(
                  (acc, pid) => acc + Math.max(0, (curMap[pid] ?? baseVal) - baseVal),
                  0,
                );
                return (
                  <div key={st.step_id} className="vtt-tool-subpanel" role="group" aria-label={st.label}>
                    <strong>
                      {st.label} (Remaining: {budget - spent})
                    </strong>
                    {st.target_properties!.map((pid) => {
                      const val = curMap[pid] ?? baseVal;
                      return (
                        <div key={pid} className="mud-log-row">
                          <span>
                            {pid.toUpperCase()}: {val}
                          </span>
                          <div className="vtt-badge-row">
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() =>
                                setStepSelections((prev) => ({
                                  ...prev,
                                  [st.step_id]: {
                                    ...curMap,
                                    [pid]: Math.max(minVal, val - 1),
                                  },
                                }))
                              }
                            >
                              - {pid}
                            </button>
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() =>
                                setStepSelections((prev) => ({
                                  ...prev,
                                  [st.step_id]: {
                                    ...curMap,
                                    [pid]: Math.min(maxVal, val + 1),
                                  },
                                }))
                              }
                            >
                              + {pid}
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                );
              }
              if (st.kind === "array_assign" && (st.target_properties?.length ?? 0) > 0) {
                const arrVals = st.array_values ?? [15, 14, 13, 12, 10, 8];
                const curMap =
                  (stepSelections[st.step_id] as Record<string, number> | undefined) ?? {};
                return (
                  <div key={st.step_id} className="vtt-tool-subpanel" role="group" aria-label={st.label}>
                    <strong>{st.label}</strong>
                    {st.target_properties!.map((pid, idx) => (
                      <div key={pid} className="field-group">
                        <label htmlFor={`arr-${st.step_id}-${pid}`}>{pid.toUpperCase()}</label>
                        <select
                          id={`arr-${st.step_id}-${pid}`}
                          value={String(curMap[pid] ?? arrVals[idx] ?? arrVals[0] ?? 10)}
                          onChange={(e) =>
                            setStepSelections((prev) => ({
                              ...prev,
                              [st.step_id]: {
                                ...curMap,
                                [pid]: Number(e.target.value),
                              },
                            }))
                          }
                        >
                          {arrVals.map((v, vi) => (
                            <option key={`${pid}-${vi}-${v}`} value={String(v)}>
                              {v}
                            </option>
                          ))}
                        </select>
                      </div>
                    ))}
                  </div>
                );
              }
              if (st.kind === "random_roll_assign" && (st.target_properties?.length ?? 0) > 0) {
                const curMap =
                  (stepSelections[st.step_id] as Record<string, number> | undefined) ?? {};
                const inOrder = Boolean((st as { in_order?: boolean }).in_order);
                return (
                  <div key={st.step_id} className="vtt-tool-subpanel" role="group" aria-label={st.label}>
                    <div className="vtt-controls-row">
                      <strong>
                        {st.label} ({st.dice_formula ?? "3d6"})
                        {inOrder ? " — In Order" : ""}
                      </strong>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => {
                          const targetProps = st.target_properties!;
                          const diceFormula = st.dice_formula ?? "3d6";
                          if (onRollPool) {
                            void onRollPool(st.step_id, diceFormula, targetProps.length, inOrder).then(
                              (res) => {
                                const vals = Array.isArray(res.rolled_values)
                                  ? res.rolled_values
                                  : [];
                                const generated: Record<string, number> = {};
                                targetProps.forEach((pid, i) => {
                                  generated[pid] =
                                    vals[i] ?? 10 + ((i * 3 + name.length) % 7);
                                });
                                setStepSelections((prev) => ({
                                  ...prev,
                                  [st.step_id]: generated,
                                }));
                              },
                            );
                          } else {
                            const generated: Record<string, number> = {};
                            targetProps.forEach((pid, i) => {
                              generated[pid] = 10 + ((i * 3 + name.length) % 7);
                            });
                            setStepSelections((prev) => ({
                              ...prev,
                              [st.step_id]: generated,
                            }));
                          }
                        }}
                      >
                        Roll Values ({st.step_id})
                      </button>
                    </div>
                    {st.target_properties!.map((pid) => (
                      <div key={pid} className="field-group">
                        <label htmlFor={`roll-${st.step_id}-${pid}`}>{pid.toUpperCase()}</label>
                        <input
                          id={`roll-${st.step_id}-${pid}`}
                          type="number"
                          readOnly={inOrder}
                          value={curMap[pid] ?? st.base_value ?? 10}
                          onChange={(e) =>
                            setStepSelections((prev) => ({
                              ...prev,
                              [st.step_id]: {
                                ...curMap,
                                [pid]: Number(e.target.value),
                              },
                            }))
                          }
                        />
                      </div>
                    ))}
                  </div>
                );
              }
              if (st.kind === "lifepath_chain" && (st.careers?.length ?? 0) > 0) {
                const curLife =
                  (stepSelections[st.step_id] as
                    | { career_id?: string; terms?: number }
                    | undefined) ?? {};
                const careerId = curLife.career_id ?? st.careers![0].career_id;
                const terms = curLife.terms ?? 1;
                return (
                  <div key={st.step_id} className="vtt-tool-subpanel" role="group" aria-label={st.label}>
                    <strong>{st.label}</strong>
                    <div className="field-group">
                      <label htmlFor={`lp-career-${st.step_id}`}>Career</label>
                      <select
                        id={`lp-career-${st.step_id}`}
                        value={careerId}
                        onChange={(e) =>
                          setStepSelections((prev) => ({
                            ...prev,
                            [st.step_id]: { career_id: e.target.value, terms },
                          }))
                        }
                      >
                        {st.careers!.map((c) => (
                          <option key={c.career_id} value={c.career_id}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="field-group">
                      <label htmlFor={`lp-terms-${st.step_id}`}>Terms</label>
                      <input
                        id={`lp-terms-${st.step_id}`}
                        type="number"
                        min={1}
                        max={st.max_terms ?? 6}
                        value={terms}
                        onChange={(e) =>
                          setStepSelections((prev) => ({
                            ...prev,
                            [st.step_id]: {
                              career_id: careerId,
                              terms: Math.max(1, Number(e.target.value) || 1),
                            },
                          }))
                        }
                      />
                    </div>
                  </div>
                );
              }
              return null;
            })}
            <div
              className="vtt-inspector-card"
              role="region"
              aria-label="Live Stat Preview"
              data-testid="builder-live-stat-preview"
            >
              <strong>Live Stat Preview</strong>
              <p>
                {Object.entries(livePreviewStats)
                  .map(([k, v]) => `${k.toUpperCase()}: ${v}`)
                  .join(" · ")}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                onApplyBuild({
                  name: name.trim() || "Rowan",
                  ancestry,
                  archetype,
                  statsPatch: livePreviewStats,
                  mode,
                  selections: stepSelections,
                });
                onClose();
              }}
            >
              Apply Guided Build
            </button>
          </div>
        )}

        {mode === "point_buy" && (
          <div className="a11y-field-grid">
            <span className="status-pill">Point Budget Remaining: {budgetRemaining}</span>
            {Object.entries(points).map(([statId, val]) => (
              <div key={statId} className="mud-log-row">
                <strong>
                  {statId.toUpperCase()}: {val}
                </strong>
                <div className="vtt-badge-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      setPoints((prev) => ({
                        ...prev,
                        [statId]: Math.max(8, prev[statId] - 1),
                      }))
                    }
                  >
                    Decrease {statId.toUpperCase()}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      setPoints((prev) => ({
                        ...prev,
                        [statId]: Math.min(18, prev[statId] + 1),
                      }))
                    }
                  >
                    Increase {statId.toUpperCase()}
                  </button>
                </div>
              </div>
            ))}
            <button
              type="button"
              className="btn btn-primary"
              disabled={budgetRemaining < 0}
              onClick={() => {
                onApplyBuild({
                  name: name.trim() || "Rowan",
                  ancestry,
                  archetype,
                  statsPatch: points,
                  mode,
                  selections: buildSelectionsForStats(points, stepSelections),
                });
                onClose();
              }}
            >
              Apply Point-Buy Allocation
            </button>
          </div>
        )}

        {mode === "quick_template" && (
          <ul className="drawer-list">
            {QUICK_TEMPLATES.map((tpl) => (
              <li key={tpl.id} className="mud-log-row">
                <div>
                  <strong>{tpl.label}</strong>
                  <div>
                    {tpl.name} · {tpl.ancestry} {tpl.archetype}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => {
                    onApplyBuild({
                      name: tpl.name,
                      ancestry: tpl.ancestry,
                      archetype: tpl.archetype,
                      statsPatch: tpl.stats,
                      mode,
                      selections: buildSelectionsForStats(tpl.stats),
                    });
                    onClose();
                  }}
                >
                  Apply {tpl.label}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </dialog>
  );
}
