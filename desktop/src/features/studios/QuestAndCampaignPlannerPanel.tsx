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
  const clueRevSelectId = useId();
  const revTitleId = useId();
  const questTitleId = useId();
  const epTitleId = useId();

  const [frontTitle, setFrontTitle] = useState("");
  const [clueLabel, setClueLabel] = useState("");
  const [selectedRevId, setSelectedRevId] = useState("");
  const [revTitle, setRevTitle] = useState("");
  const [questTitle, setQuestTitle] = useState("");
  const [epTitle, setEpTitle] = useState("");
  const [plannerStatus, setPlannerStatus] = useState("");

  const plan = liveDirector?.campaign_plan;
  const clueMatrix = liveDirector?.clue_matrix;
  const episodes = Object.values(plan?.episodes ?? {});
  const fronts = Object.values(plan?.front_threats ?? {});
  const revelations = Object.values(clueMatrix?.revelations ?? {});
  const activeRevId =
    selectedRevId && clueMatrix?.revelations?.[selectedRevId]
      ? selectedRevId
      : (revelations[0]?.revelation_id ?? "rev_main");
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
                "set_campaign_paradigm",
                {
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

      <h3>Three-Clue Matrix ({revelations.length} revelation(s))</h3>
      {revelations.map((rev) => (
        <div key={rev.revelation_id} className="vtt-tool-subpanel">
          <strong>
            {rev.title} ({rev.clue_sources.length} source(s))
            {rev.clue_sources.length < 3 ? " — Warning: <3 clue sources" : ""}
          </strong>
          <ul className="drawer-list" aria-label={`Mystery Clue Sources (${rev.title})`}>
            {rev.clue_sources.map((src) => (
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
                        { revelation_id: rev.revelation_id, source_id: src.source_id },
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
        </div>
      ))}
      <div className="vtt-tool-subpanel">
        <div className="control-inline">
          <label htmlFor={revTitleId}>New Revelation Title</label>
          <input
            id={revTitleId}
            type="text"
            disabled={readOnly}
            value={revTitle}
            onChange={(e) => setRevTitle(e.target.value)}
            placeholder="Secret behind the vault"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || !revTitle.trim()}
          onClick={() => {
            const t = revTitle.trim();
            const rid = `rev_${t.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || Date.now().toString(36)}`;
            void runAction(
              "clue_upsert_revelation",
              { revelation_id: rid, title: t },
              `Added revelation '${t}'`,
            );
            setSelectedRevId(rid);
            setRevTitle("");
          }}
        >
          Add Revelation
        </button>
      </div>
      <div className="vtt-tool-subpanel">
        {revelations.length > 0 && (
          <div className="control-inline">
            <label htmlFor={clueRevSelectId}>Revelation</label>
            <select
              id={clueRevSelectId}
              disabled={readOnly}
              value={activeRevId}
              onChange={(e) => setSelectedRevId(e.target.value)}
            >
              {revelations.map((rv) => (
                <option key={rv.revelation_id} value={rv.revelation_id}>
                  {rv.title}
                </option>
              ))}
            </select>
          </div>
        )}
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
              { revelation_id: activeRevId, source_id: srcId, kind: "rumor", label: lbl },
              `Added clue source '${lbl}' to 3-Clue Matrix`,
            );
            setClueLabel("");
          }}
        >
          Add Clue Source
        </button>
      </div>

      <div className="vtt-tool-subpanel">
        <div className="control-inline">
          <label htmlFor={questTitleId}>New Branching Quest Title</label>
          <input
            id={questTitleId}
            type="text"
            disabled={readOnly}
            value={questTitle}
            onChange={(e) => setQuestTitle(e.target.value)}
            placeholder="Investigate the Signal"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || !questTitle.trim()}
          onClick={() => {
            const t = questTitle.trim();
            const qid = `quest_${t.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || Date.now().toString(36)}`;
            void runAction(
              "quest_graph_upsert",
              {
                quest_graph: {
                  quest_id: qid,
                  title: t,
                  current_stage_id: "stage_1",
                  stages: {
                    stage_1: {
                      stage_id: "stage_1",
                      title: "Opening Stage",
                      player_summary: t,
                      objectives: [],
                    },
                  },
                },
              },
              `Added branching quest '${t}'`,
            );
            setQuestTitle("");
          }}
        >
          Add Branching Quest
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
