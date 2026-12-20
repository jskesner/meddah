import { useState } from "react";
import type { SeatRoleId, SessionSnapshot } from "../../services/types.ts";

export function XCardPauseModal({
  safety,
  seatRole,
  onSafetyAction,
  onRefreshSnapshot,
}: {
  safety?: SessionSnapshot["safety"] | null;
  seatRole: SeatRoleId;
  onSafetyAction?: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  onRefreshSnapshot?: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const pause = safety?.active_xcard_pause;
  if (!pause?.paused) return null;

  const isGm =
    seatRole === "host" || seatRole === "gm" || seatRole === "co_gm" || seatRole === "host_player";

  async function resolvePause(rewind: boolean) {
    if (!onSafetyAction) return;
    setBusy(true);
    try {
      await onSafetyAction("resolve_xcard", { rewind, rewind_beats: 1 });
      await onRefreshSnapshot?.();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="alertdialog"
      aria-modal="true"
      aria-label="X-Card Safety Pause"
    >
      <section className="modal-panel">
        <h2>X-Card Safety Pause Active</h2>
        <p>
          An anonymous participant paused the scene (mode: <strong>{pause.mode}</strong>). Active
          AI text, TTS, and image streams have been halted and table audio cut to silence.
        </p>
        {pause.fade_text && <p>{pause.fade_text}</p>}
        {pause.rewound_to_seq !== undefined && pause.rewound_to_seq !== null && (
          <p>
            Event log rewound to sequence <strong>#{pause.rewound_to_seq}</strong>.
          </p>
        )}

        {isGm ? (
          <div className="vtt-badge-row">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={() => void resolvePause(true)}
            >
              Rewind Beat &amp; Resume
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={() => void resolvePause(false)}
            >
              Resume Scene
            </button>
          </div>
        ) : (
          <p className="status-pill">Waiting for Host / GM to adjust the scene and resume.</p>
        )}
      </section>
    </div>
  );
}
