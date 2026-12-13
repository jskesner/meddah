import { useId } from "react";
import { resolveTokenPresentation } from "./vttGeometry.ts";
import type {
  FactionDisposition,
  FlowMode,
  TokenSpatialState,
  TurnInitiativeEntry,
  VttPerspective,
} from "./vttTypes.ts";

const FACTION_SHAPE: Record<FactionDisposition, string> = {
  ally: "\u25CF",
  hostile: "\u25C6",
  neutral: "\u2B21",
};

export function TurnOrderStrip({
  entries,
  activeEntityId,
  roundNumber,
  flowMode,
  perspective,
  tokensById,
  onFlowModeChange,
  onNextTurn,
  onPrevTurn,
  onToggleReaction,
  onToggleDelay,
  onToggleReady,
  onStartInitiative,
  onHandoffSpotlight,
  pendingReaction,
}: {
  entries: readonly TurnInitiativeEntry[];
  activeEntityId: string;
  roundNumber: number;
  flowMode: FlowMode;
  perspective: VttPerspective;
  tokensById: Record<string, TokenSpatialState>;
  onFlowModeChange: (mode: FlowMode) => void;
  onNextTurn: () => void;
  onPrevTurn: () => void;
  onToggleReaction: (entityId: string) => void;
  onToggleDelay: (entityId: string) => void;
  onToggleReady: (entityId: string) => void;
  onStartInitiative?: () => void;
  onHandoffSpotlight?: (entityId: string) => void;
  pendingReaction?: {
    window_id: string;
    pending_action_id: string;
    prompts: Array<{ target_id: string; eligible_reaction_ids: string[] }>;
  } | null;
}) {
  const flowSelectId = useId();
  const visibleEntries = entries.filter(
    (entry) => perspective === "gm" || !entry.hiddenFromPlayers,
  );

  return (
    <section className="vtt-turn-strip" aria-label="Turn and Initiative Tracker">
      <div className="vtt-controls-row">
        <h3>Turn &amp; Initiative Strip</h3>
        <div className="control-inline">
          <label htmlFor={flowSelectId}>Flow Mode</label>
          <select
            id={flowSelectId}
            value={flowMode}
            onChange={(e) => onFlowModeChange(e.target.value as FlowMode)}
          >
            <option value="round_initiative">Round Initiative</option>
            <option value="popcorn_spotlight">Popcorn Spotlight</option>
            <option value="freeform">Freeform Exploration</option>
          </select>
        </div>

        {flowMode !== "freeform" && (
          <>
            <span className="status-pill" aria-label={`Round ${roundNumber}`}>
              Round {roundNumber}
            </span>
            {onStartInitiative && (
              <button type="button" className="btn btn-secondary" onClick={onStartInitiative}>
                Start Round Initiative
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={onPrevTurn}>
              Prev Turn
            </button>
            <button type="button" className="btn btn-primary" onClick={onNextTurn}>
              Next Turn
            </button>
          </>
        )}
      </div>

      {pendingReaction && (
        <div className="vtt-inspector-card" role="status" aria-label="Active Reaction Window">
          <strong>Pending Reaction Window:</strong> {pendingReaction.pending_action_id} (
          {pendingReaction.prompts.map((p) => `${p.target_id}: ${p.eligible_reaction_ids.join("/")}`).join("; ")})
        </div>
      )}

      {flowMode === "freeform" ? (
        <p className="vtt-muted-note">
          Freeform exploration active — turn tracker hidden until initiative is triggered.
        </p>
      ) : (
        <ol className="vtt-turn-list">
          {visibleEntries.map((entry) => {
            const token = tokensById[entry.entityId];
            const displayLabel = token
              ? resolveTokenPresentation(token, perspective).displayName
              : entry.label;
            const isActive = entry.entityId === activeEntityId;

            return (
              <li
                key={entry.entityId}
                className="vtt-turn-item"
                aria-current={isActive ? "step" : undefined}
                data-active-turn={isActive ? "true" : "false"}
              >
                <div className="vtt-turn-item-head">
                  <span className="status-pill">
                    <span aria-hidden="true">{FACTION_SHAPE[entry.factionDisposition]}</span>
                    <strong>{displayLabel}</strong>
                    <span>Init {entry.initiative}</span>
                  </span>
                  {entry.hiddenFromPlayers && perspective === "gm" && (
                    <span className="vtt-badge">FoW Hidden</span>
                  )}
                  {isActive && <span className="vtt-badge vtt-badge-active">Active Turn</span>}
                </div>

                {entry.conditions.length > 0 && (
                  <div className="vtt-badge-row">
                    {entry.conditions.map((cond) => (
                      <span key={cond.name} className="vtt-badge">
                        {cond.name} ({cond.remainingRounds}r)
                      </span>
                    ))}
                  </div>
                )}

                <div className="vtt-badge-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    aria-pressed={!entry.reactionAvailable}
                    onClick={() => onToggleReaction(entry.entityId)}
                  >
                    {entry.reactionAvailable ? "Reaction: Available" : "Reaction: Spent"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    aria-pressed={entry.delayed}
                    onClick={() => onToggleDelay(entry.entityId)}
                  >
                    Delay ({displayLabel})
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    aria-pressed={entry.readying}
                    onClick={() => onToggleReady(entry.entityId)}
                  >
                    Ready ({displayLabel})
                  </button>
                  {onHandoffSpotlight && flowMode === "popcorn_spotlight" && !isActive && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => onHandoffSpotlight(entry.entityId)}
                    >
                      Spotlight ({displayLabel})
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
