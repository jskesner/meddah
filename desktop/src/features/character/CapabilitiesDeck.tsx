import { useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { CapabilityEntry, ReactionPolicy } from "./characterTypes.ts";

const DECK_TABS = [
  { id: "spells", label: "Spells & Powers" },
  { id: "actions", label: "Special Actions & Feats" },
  { id: "passives", label: "Passives & Stances" },
  { id: "reactions", label: "Reactive Triggers" },
] as const;

export function CapabilitiesDeck({
  capabilities,
  disablePlayerFacingRolls,
  reactionAvailable,
  preparationLimit = null,
  onUseCapability,
  onTogglePrepared,
  onToggleSustained,
  onToggleStance,
  onToggleReactionAvailable,
  onChangeReactionPolicy,
  onPinToHotbar,
}: {
  capabilities: readonly CapabilityEntry[];
  disablePlayerFacingRolls: boolean;
  reactionAvailable: boolean;
  preparationLimit?: number | null;
  onUseCapability: (id: string) => void;
  onTogglePrepared?: (id: string) => void;
  onToggleSustained: (id: string) => void;
  onToggleStance: (id: string) => void;
  onToggleReactionAvailable: () => void;
  onChangeReactionPolicy: (id: string, policy: ReactionPolicy) => void;
  onPinToHotbar: (cap: CapabilityEntry) => void;
}) {
  const [deckTab, setDeckTab] = useState<string>("spells");

  const spells = capabilities.filter((c) => c.category === "spell_power");
  const actions = capabilities.filter((c) => c.category === "action_feat");
  const passives = capabilities.filter((c) => c.category === "passive_stance");
  const reactions = capabilities.filter((c) => c.category === "reaction");
  const hasPreparable = capabilities.some((c) => c.preparable);
  const preparedCount = capabilities.filter((c) => c.preparable && c.prepared).length;

  return (
    <section className="capabilities-deck" aria-label="4-Tab Capabilities Deck">
      <AccessibleTabs
        label="Capabilities Deck"
        tabs={DECK_TABS}
        activeTabId={deckTab}
        onSelectTab={setDeckTab}
        renderPanel={(tabId) => {
          if (tabId === "spells") {
            return (
              <div className="drawer-section">
                {hasPreparable && (
                  <div className="mud-toolbar-row">
                    <span className="status-pill" data-testid="prepared-capabilities-summary">
                      Prepared: {preparedCount}
                      {preparationLimit ? ` / ${preparationLimit}` : ""}
                    </span>
                  </div>
                )}
                <ul className="drawer-list">
                  {spells.map((cap) => (
                    <li key={cap.id} className="mud-log-row">
                      <div>
                        <strong>{cap.name}</strong> ({cap.actionCost} · {cap.resourceCost})
                        <div>
                          Uses: {cap.usesRemaining ?? 0}/{cap.usesMax ?? 0} · {cap.formulaNote}
                        </div>
                      </div>
                      <div className="vtt-badge-row">
                        {cap.preparable && onTogglePrepared && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            aria-pressed={Boolean(cap.prepared)}
                            onClick={() => onTogglePrepared(cap.id)}
                          >
                            {cap.prepared ? `Prepared (${cap.name})` : `Prepare (${cap.name})`}
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-secondary"
                          aria-pressed={Boolean(cap.sustained)}
                          onClick={() => onToggleSustained(cap.id)}
                        >
                          Sustained ({cap.name})
                        </button>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => onUseCapability(cap.id)}
                        >
                          {disablePlayerFacingRolls
                            ? `Apply ${cap.name} (Roll Bypassed)`
                            : `Cast ${cap.name}`}
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => onPinToHotbar(cap)}
                        >
                          Pin {cap.name}
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            );
          }

          if (tabId === "actions") {
            return (
              <ul className="drawer-list">
                {actions.map((cap) => (
                  <li key={cap.id} className="mud-log-row">
                    <div>
                      <strong>{cap.name}</strong> ({cap.actionCost} · {cap.resourceCost})
                      <div>{cap.formulaNote}</div>
                    </div>
                    <div className="vtt-badge-row">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => onUseCapability(cap.id)}
                      >
                        {disablePlayerFacingRolls
                          ? `Apply ${cap.name} (Roll Bypassed)`
                          : `Execute ${cap.name}`}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => onPinToHotbar(cap)}
                      >
                        Pin {cap.name}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            );
          }

          if (tabId === "passives") {
            return (
              <ul className="drawer-list">
                {passives.map((cap) => (
                  <li key={cap.id} className="mud-log-row">
                    <div>
                      <strong>{cap.name}</strong> ({cap.actionCost})
                      <div>{cap.formulaNote}</div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      aria-pressed={Boolean(cap.active)}
                      onClick={() => onToggleStance(cap.id)}
                    >
                      Toggle {cap.name}
                    </button>
                  </li>
                ))}
              </ul>
            );
          }

          return (
            <div className="drawer-section">
              <div className="mud-toolbar-row">
                <span className="status-pill">
                  Reaction Economy: {reactionAvailable ? "Available" : "Spent"}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-pressed={!reactionAvailable}
                  onClick={onToggleReactionAvailable}
                >
                  {reactionAvailable ? "Spend Reaction" : "Reset Reaction"}
                </button>
              </div>
              <ul className="drawer-list">
                {reactions.map((cap) => {
                  const selectId = `react-policy-${cap.id}`;
                  return (
                    <li key={cap.id} className="mud-log-row">
                      <div>
                        <strong>{cap.name}</strong> ({cap.resourceCost})
                        <div>{cap.formulaNote}</div>
                      </div>
                      <div className="control-inline">
                        {cap.preparable && onTogglePrepared && (
                          <button
                            type="button"
                            className="btn btn-secondary"
                            aria-pressed={Boolean(cap.prepared)}
                            onClick={() => onTogglePrepared(cap.id)}
                          >
                            {cap.prepared ? `Prepared (${cap.name})` : `Prepare (${cap.name})`}
                          </button>
                        )}
                        <label htmlFor={selectId}>Policy ({cap.name})</label>
                        <select
                          id={selectId}
                          value={cap.reactionPolicy ?? "always_ask"}
                          onChange={(e) =>
                            onChangeReactionPolicy(cap.id, e.target.value as ReactionPolicy)
                          }
                        >
                          <option value="always_ask">Always Ask</option>
                          <option value="smart_ask">Smart Ask (Outcome-Changing Only)</option>
                          <option value="auto_trigger">Auto-Trigger</option>
                          <option value="disabled">Disabled / Conserve</option>
                        </select>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        }}
      />
    </section>
  );
}
