import { useEffect, useId, useState } from "react";

interface DepNode {
  id: string;
  kind: string;
  label: string;
}

interface DepEdge {
  from: string;
  to: string;
  relation: string;
}

interface ReadinessItem {
  module_id: string;
  state: string;
  missing_primitives: string[];
}

interface ExampleTemplate {
  example_id: string;
  title: string;
  paradigm: string;
  formula_example: string;
  wizard_config: Record<string, unknown>;
}

const PRIMITIVE_PALETTE = [
  { kind: "property", label: "Property Block (@self.stat)", snippet: "resolve" },
  { kind: "resource_pool", label: "Resource Pool (Tracked Meter)", snippet: "vitality" },
  { kind: "resolution", label: "Resolution Mechanic", snippet: "core_check" },
  { kind: "action", label: "Action / Capability Block", snippet: "strike" },
  { kind: "condition", label: "Condition Block", snippet: "staggered" },
  { kind: "form", label: "Alternate FormBlock", snippet: "shadow_form" },
] as const;

export function RulesetIdeToolsPanel({
  rulesetId,
  availableProperties,
  readOnly = false,
  onLibraryRpc,
  onInsertPrimitive,
  onApplyExampleTemplate,
}: {
  rulesetId?: string;
  availableProperties: readonly string[];
  readOnly?: boolean;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onInsertPrimitive?: (kind: string, id: string) => void;
  onApplyExampleTemplate?: (example: ExampleTemplate) => void;
}) {
  const oldPropId = useId();
  const newPropId = useId();
  const layoutColsId = useId();

  const [renameFrom, setRenameFrom] = useState(availableProperties[0] ?? "might");
  const [renameTo, setRenameTo] = useState("");
  const [nodes, setNodes] = useState<DepNode[]>([]);
  const [edges, setEdges] = useState<DepEdge[]>([]);
  const [readiness, setReadiness] = useState<ReadinessItem[]>([]);
  const [examples, setExamples] = useState<ExampleTemplate[]>([
    {
      example_id: "roll_over",
      title: "Roll-Over Target Number (Tactical)",
      paradigm: "roll_over",
      formula_example: "@self.might + 2",
      wizard_config: { paradigm: "roll_over", name: "Example Roll-Over" },
    },
    {
      example_id: "roll_under",
      title: "Percentile Roll-Under (Investigative)",
      paradigm: "roll_under",
      formula_example: "@self.cognition * 5",
      wizard_config: { paradigm: "roll_under", name: "Example Roll-Under" },
    },
    {
      example_id: "tiered_2d6",
      title: "Tiered 2d6 + Clocks (Narrative)",
      paradigm: "tiered_2d6",
      formula_example: "@self.finesse",
      wizard_config: { paradigm: "tiered_2d6", name: "Example Tiered 2d6" },
    },
  ]);
  const [sheetColumns, setSheetColumns] = useState("2");
  const [sections, setSections] = useState<string[]>([
    "Identity & Forms",
    "Core Properties",
    "Resource Pools",
    "Capabilities Deck",
    "Apparel & Inventory",
  ]);
  const [ideStatus, setIdeStatus] = useState("");

  useEffect(() => {
    if (availableProperties.length > 0 && !availableProperties.includes(renameFrom)) {
      setRenameFrom(availableProperties[0]);
    }
  }, [availableProperties, renameFrom]);

  useEffect(() => {
    if (!onLibraryRpc) return;
    void onLibraryRpc<{ examples?: ExampleTemplate[] }>("ruleset.list_paradigm_examples", {})
      .then((res) => {
        if (Array.isArray(res.examples) && res.examples.length > 0) {
          setExamples(res.examples);
        }
      })
      .catch(() => {
        // retain built-in offline templates
      });
  }, [onLibraryRpc]);

  async function handleAnalyzeDependencies() {
    if (!onLibraryRpc) {
      setNodes([{ id: "property:resolve", kind: "property", label: "Resolve" }]);
      setIdeStatus("Analyzed ruleset graph (offline preview).");
      return;
    }
    const res = await onLibraryRpc<{
      nodes?: DepNode[];
      edges?: DepEdge[];
      module_readiness?: ReadinessItem[];
    }>("ruleset.analyze_dependencies", { ruleset_id: rulesetId || undefined });
    setNodes(res.nodes ?? []);
    setEdges(res.edges ?? []);
    setReadiness(res.module_readiness ?? []);
    setIdeStatus(
      `Dependency Graph: ${(res.nodes ?? []).length} nodes, ${(res.edges ?? []).length} edges.`,
    );
  }

  async function handleAtomicRename() {
    if (!renameTo.trim()) return;
    if (!onLibraryRpc) {
      setIdeStatus(`Renamed property '${renameFrom}' -> '${renameTo.trim()}' (preview).`);
      setRenameTo("");
      return;
    }
    const res = await onLibraryRpc<{ ruleset_hash?: string }>("ruleset.rename_property", {
      ruleset_id: rulesetId || undefined,
      old_id: renameFrom,
      new_id: renameTo.trim(),
    });
    setIdeStatus(
      `Atomically renamed '${renameFrom}' -> '${renameTo.trim()}' (hash ${(res.ruleset_hash ?? "").slice(0, 10)}).`,
    );
    setRenameTo("");
  }

  function moveSection(index: number, delta: -1 | 1) {
    const next = index + delta;
    if (next < 0 || next >= sections.length) return;
    const copy = [...sections];
    const tmp = copy[index];
    copy[index] = copy[next];
    copy[next] = tmp;
    setSections(copy);
  }

  return (
    <div className="drawer-section" aria-label="Ruleset IDE Tools, Dependency Graph and Sheet Layout">
      {ideStatus && (
        <p role="status" data-testid="ide-tools-status">
          {ideStatus}
        </p>
      )}

      <h3>Primitive Palette &amp; Quick Insert</h3>
      <div className="timeskip-actions" role="group" aria-label="Primitive Palette">
        {PRIMITIVE_PALETTE.map((prim) => (
          <button
            key={prim.kind}
            type="button"
            className="btn btn-secondary"
            disabled={readOnly}
            onClick={() => {
              if (onInsertPrimitive) onInsertPrimitive(prim.kind, prim.snippet);
              setIdeStatus(`Inserted ${prim.label} template ('${prim.snippet}').`);
            }}
          >
            + {prim.label}
          </button>
        ))}
      </div>

      <h3>Dependency Graph Explorer &amp; Atomic Rename</h3>
      <div className="vtt-controls-row">
        <button
          type="button"
          className="btn btn-primary"
          disabled={readOnly}
          onClick={() => void handleAnalyzeDependencies()}
        >
          Analyze Dependency Graph &amp; Readiness
        </button>
        <div className="control-inline">
          <label htmlFor={oldPropId}>Rename From</label>
          <input
            id={oldPropId}
            type="text"
            disabled={readOnly}
            value={renameFrom}
            onChange={(e) => setRenameFrom(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={newPropId}>New Identifier</label>
          <input
            id={newPropId}
            type="text"
            disabled={readOnly}
            value={renameTo}
            onChange={(e) => setRenameTo(e.target.value)}
            placeholder="grit"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || !renameTo.trim()}
          onClick={() => void handleAtomicRename()}
        >
          Atomic AST Rename
        </button>
      </div>

      {(nodes.length > 0 || edges.length > 0) && (
        <ul className="drawer-list" aria-label="Dependency Edges">
          {edges.slice(0, 8).map((ed, idx) => (
            <li key={`${ed.from}_${ed.to}_${idx}`} className="mud-log-row">
              <span>
                {ed.from} <strong>[{ed.relation}]</strong> -&gt; {ed.to}
              </span>
            </li>
          ))}
        </ul>
      )}

      {readiness.length > 0 && (
        <ul className="drawer-list" aria-label="Module Readiness Checklist">
          {readiness.map((m) => (
            <li key={m.module_id} className="mud-log-row">
              <span>
                <strong>{m.module_id}</strong>: {m.state}
                {m.missing_primitives.length > 0
                  ? ` (missing: ${m.missing_primitives.join(", ")})`
                  : ""}
              </span>
            </li>
          ))}
        </ul>
      )}

      <h3>Contextual Docs &amp; 7-Paradigm Example Cloner</h3>
      <ul className="drawer-list" aria-label="7-Paradigm Example Templates">
        {examples.map((ex) => (
          <li key={ex.example_id} className="mud-log-row">
            <span>
              <strong>{ex.title}</strong> ({ex.paradigm}) · <code>{ex.formula_example}</code>
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() => {
                if (onApplyExampleTemplate) onApplyExampleTemplate(ex);
                setIdeStatus(`Applied example template '${ex.title}'.`);
              }}
            >
              Insert Example as Template
            </button>
          </li>
        ))}
      </ul>

      <h3>Character Sheet Layout Designer</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={layoutColsId}>Sheet Columns</label>
          <select
            id={layoutColsId}
            disabled={readOnly}
            value={sheetColumns}
            onChange={(e) => setSheetColumns(e.target.value)}
          >
            <option value="1">Single Column (Compact)</option>
            <option value="2">Two-Column Tabletop</option>
            <option value="3">Three-Column Wide</option>
          </select>
        </div>
      </div>
      <ul className="drawer-list" aria-label="Sheet Layout Sections">
        {sections.map((sec, idx) => (
          <li key={sec} className="mud-log-row">
            <span>
              {idx + 1}. {sec} ({sheetColumns}-col grid)
            </span>
            <div className="timeskip-actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={readOnly || idx === 0}
                onClick={() => moveSection(idx, -1)}
              >
                Move {sec} Up
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={readOnly || idx === sections.length - 1}
                onClick={() => moveSection(idx, 1)}
              >
                Move {sec} Down
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
