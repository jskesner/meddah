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
  onProposeQuickSkip,
}: {
  skin: TimepieceSkin;
  elapsedWorldSeconds: number;
  timeOfDay: TimeOfDaySlot;
  highContrast: boolean;
  onProposeQuickSkip: () => void;
}) {
  const deepIndoor = timeOfDay === "deep_indoor";
  const formatted = formatWorldClock(elapsedWorldSeconds);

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
        <span className="timepiece-readout">{formatted}</span>
      </div>
      <p className="timepiece-sub">
        Elapsed: <code>{elapsedWorldSeconds}s</code> · Lighting:{" "}
        <strong>{deepIndoor ? "Deep Indoor (Neutral Masked)" : timeOfDay}</strong>
        {highContrast ? " (WCAG High-Contrast Clamped)" : ""}
      </p>
      <button type="button" className="btn btn-secondary" onClick={onProposeQuickSkip}>
        Propose +10m Time Skip
      </button>
    </section>
  );
}
