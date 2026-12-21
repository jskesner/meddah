import { useEffect, useId, useRef } from "react";
import type { AdvancementOption } from "./characterTypes.ts";

export function AdvancementDrawer({
  open,
  level,
  xp,
  advancements,
  liveAdvancement,
  lastDiff,
  onCommitAdvancement,
  onClose,
}: {
  open: boolean;
  level: number;
  xp: number;
  advancements: readonly AdvancementOption[];
  liveAdvancement?: {
    paradigm: string;
    options: Array<Record<string, unknown>>;
    ticked_skills: string[];
    applied_ids: string[];
  } | null;
  lastDiff?: Record<string, unknown> | null;
  onCommitAdvancement: (advancementId: string, paradigm?: string) => void;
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

  const liveOptions = liveAdvancement?.options ?? [];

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
          {liveAdvancement && (
            <>
              {" "}
              · Active Paradigm: <strong>{liveAdvancement.paradigm}</strong>
            </>
          )}
        </p>

        {lastDiff && (
          <div className="vtt-inspector-card" role="status" aria-label="Before and After Diff">
            <strong>Last Applied Diff:</strong>{" "}
            <code>{JSON.stringify(lastDiff)}</code>
          </div>
        )}

        {liveAdvancement ? (
          liveOptions.length > 0 ? (
            <ul className="drawer-list" aria-label="Ruleset Progression Options">
              {liveOptions.map((opt) => {
                const optId = String(opt.id ?? "advance");
                const optLabel = String(opt.label ?? optId);
                const optParadigm = String(opt.paradigm ?? liveAdvancement.paradigm);
                const eligible = opt.eligible !== false;
                const isApplied = liveAdvancement.applied_ids.includes(optId);
                return (
                  <li key={optId} className="mud-log-row">
                    <div>
                      <strong>{optLabel}</strong> ({optParadigm})
                      {opt.detail ? <div className="vtt-muted-note">{String(opt.detail)}</div> : null}
                    </div>
                    {isApplied ? (
                      <span className="status-pill">Applied</span>
                    ) : (
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={!eligible}
                        onClick={() => onCommitAdvancement(optId, optParadigm)}
                      >
                        Commit {optLabel}
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="vtt-muted-note" role="status">
              No eligible advancements available yet.
            </p>
          )
        ) : (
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
        )}
      </div>
    </dialog>
  );
}
