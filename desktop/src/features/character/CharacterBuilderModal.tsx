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
}

export function CharacterBuilderModal({
  open,
  initialName,
  initialAncestry,
  initialArchetype,
  onApplyBuild,
  onClose,
}: {
  open: boolean;
  initialName: string;
  initialAncestry: string;
  initialArchetype: string;
  onApplyBuild: (payload: BuilderApplyPayload) => void;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<BuilderMode>("guided_wizard");
  const [name, setName] = useState(initialName);
  const [ancestry, setAncestry] = useState(initialAncestry);
  const [archetype, setArchetype] = useState(initialArchetype);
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
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                onApplyBuild({
                  name: name.trim() || "Rowan",
                  ancestry,
                  archetype,
                  statsPatch: points,
                  mode,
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
