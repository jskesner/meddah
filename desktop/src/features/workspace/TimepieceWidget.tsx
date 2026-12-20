import { useId, useState } from "react";
import type { TimeOfDaySlot, TimepieceSkin } from "../../themes/types.ts";

const SKIN_GLYPH: Record<TimepieceSkin, string> = {
  pocket_watch: "[Chronometer]",
  sundial: "[Solar Dial]",
  phosphor_ascii: "[CRT-CLK]",
  nixie_chronometer: "[NIXIE]",
  celestial_orrery: "[Orrery]",
  minimalist_ring: "[Time]",
};

export function formatWorldClock(elapsedSeconds: number): string {
  const totalMinutes = Math.floor(elapsedSeconds / 60);
  const day = Math.floor(totalMinutes / (24 * 60)) + 1;
  const minsOfDay = totalMinutes % (24 * 60);
  const hour = String(Math.floor(minsOfDay / 60)).padStart(2, "0");
  const minute = String(minsOfDay % 60).padStart(2, "0");
  return `Day ${day} · ${hour}:${minute}`;
}

export function TimepieceWidget({
  skin,
  elapsedWorldSeconds,
  timeOfDay,
  highContrast,
  chronology,
  onProposeQuickSkip,
}: {
  skin: TimepieceSkin;
  elapsedWorldSeconds: number;
  timeOfDay: TimeOfDaySlot;
  highContrast: boolean;
  chronology?: Record<string, unknown> | null;
  onProposeQuickSkip: () => void;
}) {
  const [calendarOpen, setCalendarOpen] = useState(false);
  const calTitleId = useId();
  const deepIndoor = timeOfDay === "deep_indoor";
  const timepieceMasked = Boolean(chronology?.timepiece_masked);
  const chronHour = typeof chronology?.hour === "number" ? chronology.hour : null;
  const chronMinute = typeof chronology?.minute === "number" ? chronology.minute : null;
  const dayOfMonth = typeof chronology?.day_of_month === "number" ? chronology.day_of_month : null;
  const formatted =
    chronHour !== null && chronMinute !== null
      ? `Day ${dayOfMonth ?? Math.floor(elapsedWorldSeconds / 86400) + 1} · ${String(chronHour).padStart(2, "0")}:${String(chronMinute).padStart(2, "0")}`
      : formatWorldClock(elapsedWorldSeconds);

  const monthName = typeof chronology?.month_name === "string" ? chronology.month_name : null;
  const year = typeof chronology?.year === "number" ? chronology.year : null;
  const seasonName = typeof chronology?.season_name === "string" ? chronology.season_name : null;
  const weatherState =
    typeof chronology?.weather_state === "string" ? chronology.weather_state : null;
  const timeBand = typeof chronology?.time_band === "string" ? chronology.time_band : null;
  const timepieceStyle =
    typeof chronology?.timepiece_style === "string" ? chronology.timepiece_style : null;
  const moonPhases =
    chronology?.moon_phases && typeof chronology.moon_phases === "object"
      ? Object.entries(chronology.moon_phases as Record<string, string>)
      : [];
  const activeFestivals = Array.isArray(chronology?.active_festivals)
    ? (chronology.active_festivals as string[])
    : [];
  const cyclicalEntries =
    chronology?.cyclical_states && typeof chronology.cyclical_states === "object"
      ? Object.entries(chronology.cyclical_states as Record<string, string>)
      : [];

  return (
    <section
      className="timepiece-card"
      data-timepiece-skin={skin}
      aria-label="Diegetic Timepiece Widget"
    >
      <div className="timepiece-top">
        <span className="status-pill">
          <span aria-hidden="true">&#9201;</span>
          <span>{SKIN_GLYPH[skin]}</span>
        </span>
        {timepieceMasked ? (
          <span className="status-pill" data-testid="timepiece-masked-badge">
            Timepiece Masked (Deep Underground / Isolated)
          </span>
        ) : (
          <span className="timepiece-readout">
            {monthName && dayOfMonth !== null && year !== null
              ? `${monthName} ${dayOfMonth}, Year ${year} · ${formatted}`
              : formatted}
          </span>
        )}
      </div>
      <p className="timepiece-sub">
        Elapsed: <code>{elapsedWorldSeconds}s</code> · Lighting:{" "}
        <strong>{deepIndoor || timepieceMasked ? "Deep Indoor (Neutral Masked)" : timeBand ?? timeOfDay}</strong>
        {highContrast ? " (WCAG High-Contrast Clamped)" : ""}
      </p>
      {!timepieceMasked &&
        (seasonName || weatherState || moonPhases.length > 0 || activeFestivals.length > 0) && (
          <p className="timepiece-sub" data-testid="timepiece-chronology-hud">
            {seasonName ? `Season: ${seasonName}` : ""}
            {weatherState ? ` · Weather: ${weatherState}` : ""}
            {moonPhases.length > 0
              ? ` · Moons: ${moonPhases.map(([m, p]) => `${m}=${p}`).join(", ")}`
              : ""}
            {cyclicalEntries.length > 0
              ? ` · Cycles: ${cyclicalEntries.map(([k, v]) => `${k}=${v}`).join(", ")}`
              : ""}
            {activeFestivals.length > 0 ? ` · Festivals: ${activeFestivals.join(", ")}` : ""}
            {timepieceStyle && timepieceStyle !== "theme_default" ? ` · Style: ${timepieceStyle}` : ""}
          </p>
        )}
      <div className="vtt-controls-row">
        <button type="button" className="btn btn-secondary" onClick={onProposeQuickSkip}>
          Propose +10m Time Skip
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => setCalendarOpen(true)}
        >
          Calendar
        </button>
      </div>

      {calendarOpen && (
        <dialog
          open
          aria-labelledby={calTitleId}
          aria-label="World Calendar and Cycles"
          className="a11y-dialog"
        >
          <div className="a11y-dialog-body">
            <header className="a11y-dialog-header">
              <h2 id={calTitleId}>World Calendar and Cycles</h2>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setCalendarOpen(false)}
              >
                Close Calendar
              </button>
            </header>
            <dl className="a11y-field-grid">
              <div>
                <dt>Date</dt>
                <dd>
                  {timepieceMasked
                    ? "Masked (underground / isolated)"
                    : monthName && dayOfMonth !== null && year !== null
                      ? `${monthName} ${dayOfMonth}, Year ${year}`
                      : formatted}
                </dd>
              </div>
              <div>
                <dt>Season</dt>
                <dd>{seasonName ?? "Unspecified"}</dd>
              </div>
              <div>
                <dt>Weather</dt>
                <dd>{weatherState ?? "Clear"}</dd>
              </div>
              <div>
                <dt>Moons</dt>
                <dd>
                  {moonPhases.length > 0
                    ? moonPhases.map(([m, p]) => `${m}: ${p}`).join(", ")
                    : "None tracked"}
                </dd>
              </div>
              <div>
                <dt>Cyclical States</dt>
                <dd>
                  {cyclicalEntries.length > 0
                    ? cyclicalEntries.map(([k, v]) => `${k}: ${v}`).join(", ")
                    : "None tracked"}
                </dd>
              </div>
              <div>
                <dt>Active Festivals</dt>
                <dd>{activeFestivals.length > 0 ? activeFestivals.join(", ") : "None today"}</dd>
              </div>
              <div>
                <dt>Timepiece Style</dt>
                <dd>{timepieceStyle ?? skin}</dd>
              </div>
            </dl>
          </div>
        </dialog>
      )}
    </section>
  );
}
