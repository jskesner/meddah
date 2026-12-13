import { useEffect, useId, useRef } from "react";
import type { AdvancementOption } from "./characterTypes.ts";

export function AdvancementDrawer({
  open,
  level,
  xp,
  advancements,
  onCommitAdvancement,
  onClose,
}: {
  open: boolean;
  level: number;
  xp: number;
  advancements: readonly AdvancementOption[];
  onCommitAdvancement: (advancementId: string) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const headingId = useId();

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
          <h1 id={headingId}>Character Advancement Drawer</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>

        <p>
          Current Level: <strong>{level}</strong> · Available XP: <strong>{xp}</strong>
        </p>

        <ul className="drawer-list">
          {advancements.map((adv) => {
            const canAfford = xp >= adv.xpCost;
            return (
              <li key={adv.id} className="mud-log-row">
                <div>
                  <strong>{adv.name}</strong> ({adv.kind} · {adv.xpCost} XP · Req:{" "}
                  {adv.prerequisite})
                  <div>{adv.summary}</div>
                </div>
                {adv.applied ? (
                  <span className="status-pill">Applied</span>
                ) : (
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!canAfford}
                    onClick={() => onCommitAdvancement(adv.id)}
                  >
                    Commit {adv.name}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </dialog>
  );
}
