import { useEffect, useId, useState } from "react";
import type { SessionSnapshot } from "../../services/types.ts";

const RATING_PRESET_DEFAULTS: Record<
  "everyone" | "teen" | "mature",
  { combat_gore: number; horror_dread: number; language_profanity: number; romance_intimacy: number; bleak_themes: number }
> = {
  everyone: { combat_gore: 0, horror_dread: 0, language_profanity: 0, romance_intimacy: 0, bleak_themes: 0 },
  teen: { combat_gore: 1, horror_dread: 1, language_profanity: 1, romance_intimacy: 1, bleak_themes: 1 },
  mature: { combat_gore: 3, horror_dread: 3, language_profanity: 3, romance_intimacy: 2, bleak_themes: 3 },
};

export function SafetyContractDrawer({
  open,
  safety,
  onSafetyAction,
  onRefreshSnapshot,
  onClose,
}: {
  open: boolean;
  safety?: SessionSnapshot["safety"] | null;
  onSafetyAction?: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  onRefreshSnapshot?: () => Promise<void>;
  onClose: () => void;
}) {
  const initialRating = (safety?.rating ?? {}) as Record<string, unknown>;
  const [preset, setPreset] = useState<string>(String(initialRating.preset ?? "teen"));
  const [axes, setAxes] = useState({
    combat_gore: Number(initialRating.combat_gore ?? 1),
    horror_dread: Number(initialRating.horror_dread ?? 1),
    language_profanity: Number(initialRating.language_profanity ?? 1),
    romance_intimacy: Number(initialRating.romance_intimacy ?? 1),
    bleak_themes: Number(initialRating.bleak_themes ?? 1),
  });
  const [linesInput, setLinesInput] = useState<string>((safety?.seat_lines ?? []).join(", "));
  const [veilsInput, setVeilsInput] = useState<string>((safety?.seat_veils ?? []).join(", "));
  const [xcardMode, setXcardMode] = useState<string>("pause_and_rewrite");
  const [xcardTopic, setXcardTopic] = useState<string>("");
  const [statusMessage, setStatusMessage] = useState<string>("");

  const presetId = useId();
  const goreId = useId();
  const horrorId = useId();
  const langId = useId();
  const romanceId = useId();
  const bleakId = useId();
  const linesId = useId();
  const veilsId = useId();
  const xcardModeId = useId();
  const xcardTopicId = useId();

  useEffect(() => {
    if (!safety) return;
    const r = (safety.rating ?? {}) as Record<string, unknown>;
    if (r.preset) setPreset(String(r.preset));
    setAxes({
      combat_gore: Number(r.combat_gore ?? 1),
      horror_dread: Number(r.horror_dread ?? 1),
      language_profanity: Number(r.language_profanity ?? 1),
      romance_intimacy: Number(r.romance_intimacy ?? 1),
      bleak_themes: Number(r.bleak_themes ?? 1),
    });
    if (Array.isArray(safety.seat_lines)) setLinesInput(safety.seat_lines.join(", "));
    if (Array.isArray(safety.seat_veils)) setVeilsInput(safety.seat_veils.join(", "));
  }, [safety]);

  if (!open) return null;

  async function handleSaveContract() {
    if (!onSafetyAction) return;
    const parseTerms = (raw: string) =>
      raw
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    try {
      const res = await onSafetyAction("update_contract", {
        rating_preset: preset,
        rating_axes: axes,
        lines: parseTerms(linesInput),
        veils: parseTerms(veilsInput),
      });
      await onRefreshSnapshot?.();
      setStatusMessage(
        `Merged anonymous contract (${String(res.merged_seat_count ?? 1)} seat(s)): ${String(res.line_count ?? 0)} Lines, ${String(res.veil_count ?? 0)} Veils.`,
      );
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleTriggerXcard() {
    if (!onSafetyAction) return;
    try {
      await onSafetyAction("trigger_xcard", {
        mode: xcardMode,
        anonymous: true,
        excluded_topic: xcardTopic.trim() || undefined,
      });
      await onRefreshSnapshot?.();
      setStatusMessage("Triggered anonymous X-Card safety pause.");
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Content Safety and Lines/Veils"
    >
      <section className="modal-panel">
        <div className="modal-header">
          <h2>Content Safety, Lines &amp; Veils</h2>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close Safety
          </button>
        </div>

        <p>
          Preferences are merged anonymously across all seats using strictest-wins enforcement (
          <strong>{safety?.merged_seat_count ?? 0}</strong> seat submission(s) active).
        </p>

        {statusMessage && (
          <p role="status" className="vtt-status-line">
            {statusMessage}
          </p>
        )}

        <div className="field-group">
          <label htmlFor={presetId}>Content Rating Preset</label>
          <select
            id={presetId}
            value={preset}
            onChange={(e) => {
              const next = e.target.value;
              setPreset(next);
              if (next === "everyone" || next === "teen" || next === "mature") {
                setAxes(RATING_PRESET_DEFAULTS[next]);
              }
            }}
          >
            <option value="everyone">Everyone</option>
            <option value="teen">Teen</option>
            <option value="mature">Mature</option>
            <option value="custom">Custom</option>
          </select>
        </div>

        <div className="a11y-field-grid">
          <div className="field-group">
            <label htmlFor={goreId}>Combat &amp; Gore (0–3)</label>
            <input
              id={goreId}
              type="number"
              min={0}
              max={3}
              value={axes.combat_gore}
              onChange={(e) => {
                setPreset("custom");
                setAxes((prev) => ({ ...prev, combat_gore: Number(e.target.value) }));
              }}
            />
          </div>
          <div className="field-group">
            <label htmlFor={horrorId}>Horror &amp; Dread (0–3)</label>
            <input
              id={horrorId}
              type="number"
              min={0}
              max={3}
              value={axes.horror_dread}
              onChange={(e) => {
                setPreset("custom");
                setAxes((prev) => ({ ...prev, horror_dread: Number(e.target.value) }));
              }}
            />
          </div>
          <div className="field-group">
            <label htmlFor={langId}>Language &amp; Profanity (0–3)</label>
            <input
              id={langId}
              type="number"
              min={0}
              max={3}
              value={axes.language_profanity}
              onChange={(e) => {
                setPreset("custom");
                setAxes((prev) => ({ ...prev, language_profanity: Number(e.target.value) }));
              }}
            />
          </div>
          <div className="field-group">
            <label htmlFor={romanceId}>Romance &amp; Intimacy (0–3)</label>
            <input
              id={romanceId}
              type="number"
              min={0}
              max={3}
              value={axes.romance_intimacy}
              onChange={(e) => {
                setPreset("custom");
                setAxes((prev) => ({ ...prev, romance_intimacy: Number(e.target.value) }));
              }}
            />
          </div>
          <div className="field-group">
            <label htmlFor={bleakId}>Bleak Themes (0–3)</label>
            <input
              id={bleakId}
              type="number"
              min={0}
              max={3}
              value={axes.bleak_themes}
              onChange={(e) => {
                setPreset("custom");
                setAxes((prev) => ({ ...prev, bleak_themes: Number(e.target.value) }));
              }}
            />
          </div>
        </div>

        <div className="field-group">
          <label htmlFor={linesId}>Hard Lines (Exclude Completely — comma separated)</label>
          <input
            id={linesId}
            type="text"
            value={linesInput}
            onChange={(e) => setLinesInput(e.target.value)}
            placeholder="spiders, body_horror"
          />
        </div>

        <div className="field-group">
          <label htmlFor={veilsId}>Veils (Fade to Black Off-Screen — comma separated)</label>
          <input
            id={veilsId}
            type="text"
            value={veilsInput}
            onChange={(e) => setVeilsInput(e.target.value)}
            placeholder="torture, graphic_illness"
          />
        </div>

        <div className="vtt-badge-row">
          <button type="button" className="btn btn-primary" onClick={() => void handleSaveContract()}>
            Submit Anonymous Safety Preferences
          </button>
          <span className="status-pill">Active Lines: {safety?.lines?.length ?? safety?.line_count ?? 0}</span>
          <span className="status-pill">Active Veils: {safety?.veils?.length ?? safety?.veil_count ?? 0}</span>
        </div>

        {((safety?.lines?.length ?? 0) > 0 || (safety?.veils?.length ?? 0) > 0) && (
          <div className="vtt-badge-row" aria-label="Merged Anonymous Table Boundaries">
            {(safety?.lines ?? []).map((line) => (
              <span key={`tbl_line_${line}`} className="status-pill">
                Table Line: {line}
              </span>
            ))}
            {(safety?.veils ?? []).map((veil) => (
              <span key={`tbl_veil_${veil}`} className="status-pill">
                Table Veil: {veil}
              </span>
            ))}
          </div>
        )}

        <hr />
        <h3>Instant Anonymous X-Card</h3>
        <div className="a11y-field-grid">
          <div className="field-group">
            <label htmlFor={xcardModeId}>X-Card Mode</label>
            <select
              id={xcardModeId}
              value={xcardMode}
              onChange={(e) => setXcardMode(e.target.value)}
            >
              <option value="pause_and_rewrite">Pause &amp; Rewrite</option>
              <option value="fast_forward_veil">Fast-Forward Veil</option>
              <option value="rewind_beat">Rewind Last Beat</option>
            </select>
          </div>
          <div className="field-group">
            <label htmlFor={xcardTopicId}>Optional Excluded Topic</label>
            <input
              id={xcardTopicId}
              type="text"
              value={xcardTopic}
              onChange={(e) => setXcardTopic(e.target.value)}
              placeholder="Optional topic to add to Lines"
            />
          </div>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void handleTriggerXcard()}>
          Trigger Anonymous X-Card
        </button>
      </section>
    </div>
  );
}
