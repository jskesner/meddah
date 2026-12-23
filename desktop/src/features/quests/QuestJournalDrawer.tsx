import { useEffect, useId, useRef, useState } from "react";
import type { SeatRoleId, SessionSnapshot } from "../../services/types.ts";

interface QuestGraphItem {
  quest_id: string;
  title: string;
  tier?: string;
  status?: string;
  current_stage?: {
    stage_id?: string;
    title?: string;
    summary?: string;
    objectives?: Array<{ objective_id: string; description: string; completed?: boolean }>;
  } | null;
  stages?: Record<string, { stage_id: string; title: string; player_summary?: string }>;
  current_stage_id?: string;
  linked_poi_node_ids?: string[];
}

interface AbandonmentItem {
  proposal_id: string;
  quest_id: string;
  status: string;
  votes?: Record<string, string>;
  companion_stake_tier?: string;
}

export function QuestJournalDrawer({
  open,
  quests,
  seatRole = "host",
  onDirectorAction,
  onClose,
}: {
  open: boolean;
  quests?: SessionSnapshot["quests"] | null;
  seatRole?: SeatRoleId;
  onDirectorAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const hookInputId = useId();
  const [hookText, setHookText] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const isGm = seatRole === "host" || seatRole === "gm" || seatRole === "co_gm";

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

  const questGraphs = (quests?.quest_graphs ?? []) as unknown as QuestGraphItem[];
  const abandonments = (quests?.pending_abandonments ?? []) as unknown as AbandonmentItem[];
  const proposals = quests?.pending_quest_proposals ?? [];
  const trackedId = quests?.tracked_quest_id ?? null;
  const discoveredClues = quests?.discovered_clues?.discovered_clues ?? [];
  const revealedRevelations = quests?.discovered_clues?.revealed_revelations ?? [];

  async function runAction(action: string, params: Record<string, unknown>, note: string) {
    if (!onDirectorAction) {
      setStatusMessage(note);
      return;
    }
    try {
      await onDirectorAction(action, params);
      setStatusMessage(note);
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog drawer-dialog"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>Quest Journal &amp; Emergent Leads</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </header>

        {statusMessage && (
          <p role="status" data-testid="quest-journal-status">
            {statusMessage}
          </p>
        )}

        <div className="vtt-tool-subpanel">
          <div className="control-inline">
            <label htmlFor={hookInputId}>Rumor or Lead to Crystallize</label>
            <input
              id={hookInputId}
              type="text"
              value={hookText}
              onChange={(e) => setHookText(e.target.value)}
              placeholder="Investigate the sunken bell beneath the canal..."
            />
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              const txt = hookText.trim() || "Investigate the newly uncovered lead.";
              void runAction(
                "crystallize_quest",
                { hook_text: txt, title: txt.slice(0, 40) },
                `Proposed emergent quest: ${txt}`,
              );
              setHookText("");
            }}
          >
            + Crystallize Quest
          </button>
        </div>

        <div className="drawer-section">
          <h2>Active &amp; Tracked Quests</h2>
          {questGraphs.length > 0 ? (
            <ul className="drawer-list" aria-label="Quest Journal List">
              {questGraphs.map((q) => {
                const activeStage =
                  q.current_stage ??
                  (q.current_stage_id && q.stages ? q.stages[q.current_stage_id] : null);
                const summary =
                  (activeStage && "summary" in activeStage ? activeStage.summary : undefined) ??
                  (activeStage && "player_summary" in activeStage
                    ? activeStage.player_summary
                    : undefined);
                const abd = abandonments.find((a) => a.quest_id === q.quest_id);
                return (
                  <li key={q.quest_id} className="panel">
                    <div className="mud-log-row">
                      <span>
                        <strong>{q.title}</strong> [{q.status ?? "active"}]
                        {trackedId === q.quest_id && (
                          <span className="status-pill">Tracked</span>
                        )}
                      </span>
                      <div className="timeskip-actions">
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() =>
                            void runAction(
                              "track_quest",
                              { quest_id: q.quest_id },
                              `Tracking quest: ${q.title}`,
                            )
                          }
                        >
                          Track on Map
                        </button>
                        {isGm && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() =>
                              void runAction(
                                "spawn_quest_poi",
                                { quest_id: q.quest_id, label: q.title },
                                `Spawned map POI for ${q.title}`,
                              )
                            }
                          >
                            + Spawn Quest POI on Map
                          </button>
                        )}
                        {q.status === "active" && !abd && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() =>
                              void runAction(
                                "quest_abandon_propose",
                                { quest_id: q.quest_id },
                                `Proposed abandonment for ${q.title}`,
                              )
                            }
                          >
                            Propose Abandonment
                          </button>
                        )}
                      </div>
                    </div>
                    {activeStage && (
                      <p>
                        <strong>Stage:</strong> {activeStage.title}
                        {summary ? ` — ${summary}` : ""}
                      </p>
                    )}
                    {abd && abd.status !== "abandoned" && abd.status !== "kept_vetoed" && (
                      <div className="timeskip-banner" role="region" aria-label={`Abandonment for ${q.title}`}>
                        <span>
                          Abandonment Status: <strong>{abd.status}</strong>
                        </span>
                        <div className="timeskip-actions">
                          {abd.status === "voting" && (
                            <>
                              <button
                                type="button"
                                className="btn btn-primary"
                                onClick={() =>
                                  void runAction(
                                    "quest_abandon_vote",
                                    { quest_id: q.quest_id, choice: "abandon" },
                                    `Voted to abandon ${q.title}`,
                                  )
                                }
                              >
                                Vote Abandon
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                onClick={() =>
                                  void runAction(
                                    "quest_abandon_vote",
                                    { quest_id: q.quest_id, choice: "keep" },
                                    `Voted to keep ${q.title}`,
                                  )
                                }
                              >
                                Vote Keep
                              </button>
                            </>
                          )}
                          {isGm && abd.status === "pending_confrontation" && (
                            <>
                              <button
                                type="button"
                                className="btn btn-primary"
                                onClick={() =>
                                  void runAction(
                                    "quest_abandon_confrontation",
                                    { quest_id: q.quest_id, winner: "player" },
                                    `Parted ways & abandoned ${q.title}`,
                                  )
                                }
                              >
                                Insist &amp; Part Ways
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                onClick={() =>
                                  void runAction(
                                    "quest_abandon_confrontation",
                                    { quest_id: q.quest_id, winner: "companion" },
                                    `Companion persuaded party to keep ${q.title}`,
                                  )
                                }
                              >
                                Yield to Companion
                              </button>
                            </>
                          )}
                          {isGm && (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              onClick={() =>
                                void runAction(
                                  "quest_abandon_gm_override",
                                  { quest_id: q.quest_id, approve: false },
                                  `GM vetoed abandonment of ${q.title}`,
                                )
                              }
                            >
                              GM Keep Veto
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          ) : (
            <ul className="drawer-list" aria-label="Adventure Quest Stages">
              {(quests?.stages ?? []).map((st, idx) => (
                <li key={st.stage_id ?? idx} className="mud-log-row">
                  <span>
                    <strong>{st.title ?? st.stage_id}</strong>{" "}
                    {st.objective ?? st.description ?? ""}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        {(discoveredClues.length > 0 || revealedRevelations.length > 0) && (
          <div className="drawer-section" aria-label="Discovered Clues and Revelations">
            <h2>Discovered Clues &amp; Revelations</h2>
            {revealedRevelations.length > 0 && (
              <ul className="drawer-list" aria-label="Revealed Revelations">
                {revealedRevelations.map((rev) => (
                  <li key={rev.revelation_id} className="panel">
                    <strong>{rev.title}</strong> ({rev.discovered_count}/{rev.total_sources} clues)
                    {rev.secret_summary ? <p>{rev.secret_summary}</p> : null}
                  </li>
                ))}
              </ul>
            )}
            {discoveredClues.length > 0 && (
              <ul className="drawer-list" aria-label="Discovered Clues">
                {discoveredClues.map((clue) => (
                  <li key={clue.source_id} className="mud-log-row">
                    <span>
                      <strong>{clue.label}</strong> [{clue.kind}]
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        {proposals.length > 0 && isGm && (
          <div className="drawer-section">
            <h2>Pending Emergent Quest Proposals</h2>
            <ul className="drawer-list">
              {proposals.map((p, idx) => {
                const q = (p.quest ?? {}) as { quest_id?: string; title?: string };
                const qid = q.quest_id ?? String(idx);
                return (
                  <li key={qid} className="mud-log-row">
                    <span>{q.title ?? qid}</span>
                    <div className="timeskip-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() =>
                          void runAction(
                            "accept_quest_proposal",
                            { quest_id: qid },
                            `Accepted quest proposal ${q.title ?? qid}`,
                          )
                        }
                      >
                        Approve Quest
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          void runAction(
                            "dismiss_quest_proposal",
                            { quest_id: qid },
                            `Dismissed quest proposal ${q.title ?? qid}`,
                          )
                        }
                      >
                        Dismiss
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </div>
    </dialog>
  );
}
