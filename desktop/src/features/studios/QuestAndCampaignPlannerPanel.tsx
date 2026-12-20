import { useId, useState } from "react";
import type { SessionSnapshot } from "../../services/types.ts";

export function QuestAndCampaignPlannerPanel({
  liveDirector,
  liveQuests,
  readOnly = false,
  onDirectorAction,
}: {
  liveDirector?: SessionSnapshot["director"] | null;
  liveQuests?: SessionSnapshot["quests"] | null;
  readOnly?: boolean;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
}) {
  const modeId = useId();
  const frontTitleId = useId();
  const clueLabelId = useId();
  const epTitleId = useId();

  const [frontTitle, setFrontTitle] = useState("");
  const [clueLabel, setClueLabel] = useState("");
  const [epTitle, setEpTitle] = useState("");
  const [plannerStatus, setPlannerStatus] = useState("");

  const plan = liveDirector?.campaign_plan;
  const clueMatrix = liveDirector?.clue_matrix;
  const episodes = Object.values(plan?.episodes ?? {});
  const fronts = Object.values(plan?.front_threats ?? {});
  const revMain = clueMatrix?.revelations?.rev_main ?? Object.values(clueMatrix?.revelations ?? {})[0];
  const questGraphs = (liveQuests?.quest_graphs ?? []) as Array<{
    quest_id?: string;
    title?: string;
    status?: string;
  }>;

  async function runAction(action: string, params: Record<string, unknown>, message: string) {
    if (!onDirectorAction) {
      setPlannerStatus(message);
      return;
    }
    try {
      await onDirectorAction(action, params);
      setPlannerStatus(message);
    } catch (err) {
      setPlannerStatus(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <div className="drawer-section" aria-label="Quest and Campaign Arc Planner">
      {plannerStatus && (
        <p role="status" data-testid="campaign-planner-status">
          {plannerStatus}
        </p>
      )}

      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={modeId}>Campaign Structure Mode</label>
          <select
            id={modeId}
            disabled={readOnly}
            value={
              plan?.structure_mode === "tv_episodic"
                ? "episodic_series"
                : plan?.structure_mode === "west_marches_sandbox"
                  ? "open_sandbox_west_marches"
                  : (plan?.structure_mode ?? "serialized_acts")
            }
            onChange={(e) =>
              void runAction(
                "episode_upsert",
                {
                  episode_id: episodes[0]?.episode_id ?? "ep_01",
                  title: episodes[0]?.title ?? "Episode 1",
                  structure_mode: e.target.value,
                },
                `Updated campaign structure to ${e.target.value}`,
              )
            }
          >
            <option value="serialized_acts">Serialized Acts</option>
            <option value="episodic_series">Episodic Series (5-Beat)</option>
            <option value="open_sandbox_west_marches">Open Sandbox / West Marches</option>
          </select>
        </div>
      </div>

      <h3>Episode Blueprints ({episodes.length})</h3>
      <ul className="drawer-list" aria-label="Episode Blueprints">
        {episodes.map((ep) => (
          <li key={ep.episode_id} className="mud-log-row">
            <span>
              <strong>{ep.title}</strong> · Beat: {ep.current_beat} ({ep.turns_elapsed}/
              {ep.target_turns} turns)
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runAction(
                  "episode_advance_beat",
                  { episode_id: ep.episode_id, force_next_beat: true },
                  `Advanced beat for ${ep.title}`,
                )
              }
            >
              Advance Beat
            </button>
          </li>
        ))}
      </ul>
      <div className="vtt-tool-subpanel">
        <div className="control-inline">
          <label htmlFor={epTitleId}>New Episode Title</label>
          <input
            id={epTitleId}
            type="text"
            disabled={readOnly}
            value={epTitle}
            onChange={(e) => setEpTitle(e.target.value)}
            placeholder="Episode 2: The Vault Key"
          />
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={readOnly}
          onClick={() => {
            const t = epTitle.trim() || "New Episode";
            const id = `ep_${episodes.length + 1}`;
            void runAction("episode_upsert", { episode_id: id, title: t }, `Added episode: ${t}`);
            setEpTitle("");
          }}
        >
          Add Episode Blueprint
        </button>
      </div>

      <h3>Fronts &amp; Doomsday Clocks ({fronts.length})</h3>
      <ul className="drawer-list" aria-label="Front Threats">
        {fronts.map((f) => (
          <li key={f.front_id} className="mud-log-row">
            <span>
              <strong>{f.title}</strong> ({f.current_value}/{f.segments}) — {f.impending_doom}
            </span>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={readOnly}
              onClick={() =>
                void runAction(
                  "front_advance",
                  { front_id: f.front_id, steps: 1 },
                  `Advanced threat front ${f.title}`,
                )
              }
            >
              Advance Front (+1)
            </button>
          </li>
        ))}
      </ul>
      <div className="vtt-tool-subpanel">
        <div className="control-inline">
          <label htmlFor={frontTitleId}>New Threat Front</label>
          <input
            id={frontTitleId}
            type="text"
            disabled={readOnly}
            value={frontTitle}
            onChange={(e) => setFrontTitle(e.target.value)}
            placeholder="Rising Tide Patrol"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => {
            const t = frontTitle.trim() || "Escalating Front";
            void runAction("front_upsert", { title: t, segments: 6 }, `Created threat front ${t}`);
            setFrontTitle("");
          }}
        >
          Add Front Threat
        </button>
      </div>

      <h3>Three-Clue Matrix ({revMain?.clue_sources.length ?? 0} sources)</h3>
      {revMain && (
        <ul className="drawer-list" aria-label="Mystery Clue Sources">
          {revMain.clue_sources.map((src) => (
            <li key={src.source_id} className="mud-log-row">
              <span>
                [{src.kind}] {src.label} — {src.discovered ? "Discovered" : "Hidden"}
              </span>
              {!src.discovered && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly}
                  onClick={() =>
                    void runAction(
                      "clue_discover",
                      { revelation_id: revMain.revelation_id, source_id: src.source_id },
                      `Marked clue '${src.label}' discovered`,
                    )
                  }
                >
                  Mark Discovered
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="vtt-tool-subpanel">
        <div className="control-inline">
          <label htmlFor={clueLabelId}>Add Mystery Clue Source</label>
          <input
            id={clueLabelId}
            type="text"
            disabled={readOnly}
            value={clueLabel}
            onChange={(e) => setClueLabel(e.target.value)}
            placeholder="Ledger Cipher in Archives"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => {
            const lbl = clueLabel.trim() || "Archival Clue";
            const srcId = `clue_${Date.now().toString(36).slice(-4)}`;
            void runAction(
              "clue_add_source",
              { source_id: srcId, kind: "rumor", label: lbl },
              `Added clue source '${lbl}' to 3-Clue Matrix`,
            );
            setClueLabel("");
          }}
        >
          Add Clue Source
        </button>
      </div>

      {questGraphs.length > 0 && (
        <p className="vtt-muted-note">
          Active Quest Graphs: {questGraphs.map((q) => `${q.title} (${q.status})`).join(" | ")}
        </p>
      )}
    </div>
  );
}
