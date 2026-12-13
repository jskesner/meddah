import { useEffect, useId, useRef } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import {
  DEFAULT_KEYBINDINGS,
  detectKeybindingConflicts,
  type KeybindingEntry,
} from "./keybindings.ts";

export function KeybindingsDialog({
  open,
  bindings,
  onChangeBindings,
  onClose,
}: {
  open: boolean;
  bindings: readonly KeybindingEntry[];
  onChangeBindings: (next: KeybindingEntry[]) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const { announce } = useAccessibility();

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

  const conflicts = detectKeybindingConflicts(bindings);
  const conflictCount = Object.keys(conflicts).length;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>Remappable Keybindings</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        {conflictCount > 0 && (
          <p role="alert" className="conflict-banner">
            Keybinding conflict detected on:{" "}
            {Object.entries(conflicts)
              .map(([k, ids]) => `${k} (${ids.join(", ")})`)
              .join("; ")}
          </p>
        )}

        <div className="a11y-field-grid">
          {bindings.map((entry) => {
            const inputId = `kb-${entry.actionId}`;
            return (
              <div key={entry.actionId} className="field-group">
                <label htmlFor={inputId}>{entry.label}</label>
                <input
                  id={inputId}
                  type="text"
                  value={entry.shortcut}
                  onChange={(e) => {
                    const next = bindings.map((item) =>
                      item.actionId === entry.actionId
                        ? { ...item, shortcut: e.target.value }
                        : item,
                    );
                    onChangeBindings(next);
                  }}
                />
              </div>
            );
          })}
        </div>

        <div className="dialog-footer-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              onChangeBindings([...DEFAULT_KEYBINDINGS]);
              announce("Reset keybindings to defaults");
            }}
          >
            Reset Defaults
          </button>
        </div>
      </div>
    </dialog>
  );
}
