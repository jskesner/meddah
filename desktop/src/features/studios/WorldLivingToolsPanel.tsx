import { useId, useState } from "react";
import type { WorldStudioStateView } from "../../services/types.ts";

export function WorldLivingToolsPanel({
  worldState,
  readOnly = false,
  onStudioAction,
  onLibraryRpc,
}: {
  worldState?: WorldStudioStateView | null;
  readOnly?: boolean;
  onStudioAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
}) {
  const stubNameId = useId();
  const stubHookId = useId();
  const ontoNodeId = useId();
  const ontoProfileId = useId();
  const ontoZId = useId();
  const edgeLockId = useId();
  const edgeKeyId = useId();
  const settlementId = useId();
  const districtsId = useId();
  const clockNameId = useId();
  const clockFactionId = useId();
  const encNameId = useId();
  const encCountId = useId();
  const encRatingId = useId();

  const [stubName, setStubName] = useState("Watchtower Ruins");
  const [stubHook, setStubHook] = useState("Wind-swept masonry overlooking the valley.");
  const [targetNodeId, setTargetNodeId] = useState("");
  const [eraProfile, setEraProfile] = useState("historical");
  const [zStratum, setZStratum] = useState("z0_surface");
  const [selectedEdgeId, setSelectedEdgeId] = useState("");
  const [edgeKeyItem, setEdgeKeyItem] = useState("");
  const [settlementName, setSettlementName] = useState("Crossroads Haven");
  const [districtsInput, setDistrictsInput] = useState("Market Ward, North Gate");
  const [clockLabel, setClockLabel] = useState("Faction Mobilization");
  const [clockFaction, setClockFaction] = useState("civic_guild");
  const [encName, setEncName] = useState("Perimeter Sentinel");
  const [encCount, setEncCount] = useState("2");
  const [encRating, setEncRating] = useState("1.0");
  const [threatSummary, setThreatSummary] = useState("");
  const [livingStatus, setLivingStatus] = useState("");

  async function runAction(action: string, params: Record<string, unknown>, msg: string) {
    if (!onStudioAction) {
      setLivingStatus(`${msg} (offline preview).`);
      return null;
    }
    try {
      const res = (await onStudioAction(action, params)) as Record<string, unknown>;
      setLivingStatus(msg);
      return res;
    } catch (err) {
      setLivingStatus(err instanceof Error ? err.message : String(err));
      return null;
    }
  }

  const stubs = worldState?.stub_node_ids ?? [];
  const clocks = worldState?.faction_clocks ?? [];
  const edges = worldState?.edges ?? [];
  const nodes = worldState?.nodes ?? [];

  return (
    <div
      className="drawer-section"
      aria-label="Living World, Settlements, Faction Clocks and Encounter Tools"
    >
      {livingStatus && (
        <p role="status" data-testid="world-living-status">
          {livingStatus}
        </p>
      )}

      <h3>Spoiler-Free Solo Seed Pins &amp; Lazy JIT Expansion</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={stubNameId}>Seed Pin Name</label>
          <input
            id={stubNameId}
            type="text"
            disabled={readOnly}
            value={stubName}
            onChange={(e) => setStubName(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={stubHookId}>Discovery Hook</label>
          <input
            id={stubHookId}
            type="text"
            disabled={readOnly}
            value={stubHook}
            onChange={(e) => setStubHook(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn btn-primary"
          disabled={readOnly || !stubName.trim()}
          onClick={() =>
            void runAction(
              "world_add_seed_pin",
              { name: stubName.trim(), stub_hook: stubHook.trim() },
              `Pinned unexplored stub '${stubName.trim()}'`,
            )
          }
        >
          Add Seed Pin (Stub)
        </button>
      </div>
      {stubs.length > 0 && (
        <ul className="drawer-list" aria-label="Unexpanded Stub Seed Pins">
          {stubs.map((sid) => (
            <li key={sid} className="mud-log-row">
              <span>Stub Pin: {sid}</span>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={readOnly}
                onClick={() =>
                  void runAction(
                    "world_expand_stub",
                    { node_id: sid },
                    `JIT-expanded stub '${sid}'`,
                  )
                }
              >
                Expand Stub ({sid})
              </button>
            </li>
          ))}
        </ul>
      )}

      <h3>Setting Ontology, Z-Strata &amp; Edge Lock/Key Gates</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={ontoNodeId}>Target World Node</label>
          <select
            id={ontoNodeId}
            disabled={readOnly}
            value={targetNodeId || nodes[0]?.node_id || ""}
            onChange={(e) => setTargetNodeId(e.target.value)}
          >
            {nodes.length === 0 ? (
              <option value="sandbox_origin">sandbox_origin</option>
            ) : (
              nodes.map((n) => (
                <option key={n.node_id} value={n.node_id}>
                  {n.name} (Scale {n.scale})
                </option>
              ))
            )}
          </select>
        </div>
        <div className="control-inline">
          <label htmlFor={ontoProfileId}>Ontology Era/Tech Profile</label>
          <input
            id={ontoProfileId}
            type="text"
            disabled={readOnly}
            value={eraProfile}
            onChange={(e) => setEraProfile(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={ontoZId}>World Z-Stratum</label>
          <input
            id={ontoZId}
            type="text"
            disabled={readOnly}
            value={zStratum}
            onChange={(e) => setZStratum(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={edgeLockId}>Lock/Key Edge</label>
          <select
            id={edgeLockId}
            disabled={readOnly}
            value={selectedEdgeId || edges[0]?.edge_id || ""}
            onChange={(e) => setSelectedEdgeId(e.target.value)}
          >
            <option value="">None</option>
            {edges.map((ed) => (
              <option key={ed.edge_id} value={ed.edge_id}>
                {ed.from_node_id} -&gt; {ed.to_node_id}
              </option>
            ))}
          </select>
        </div>
        <div className="control-inline">
          <label htmlFor={edgeKeyId}>Key Item ID</label>
          <input
            id={edgeKeyId}
            type="text"
            disabled={readOnly}
            value={edgeKeyItem}
            onChange={(e) => setEdgeKeyItem(e.target.value)}
            placeholder="iron_key"
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() =>
            void runAction(
              "world_update_ontology_and_edge",
              {
                node_id: targetNodeId || nodes[0]?.node_id || undefined,
                era_and_genre_profile: eraProfile,
                world_z_stratum: zStratum,
                edge_id: selectedEdgeId || edges[0]?.edge_id || undefined,
                locked: Boolean(edgeKeyItem.trim()),
                key_item_id: edgeKeyItem.trim() || undefined,
              },
              "Updated node ontology & edge traversal gate",
            )
          }
        >
          Apply Ontology &amp; Gate
        </button>
      </div>

      <h3>Settlement, District &amp; Venue Stamping</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={settlementId}>Settlement Name</label>
          <input
            id={settlementId}
            type="text"
            disabled={readOnly}
            value={settlementName}
            onChange={(e) => setSettlementName(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={districtsId}>Districts (comma-separated)</label>
          <input
            id={districtsId}
            type="text"
            disabled={readOnly}
            value={districtsInput}
            onChange={(e) => setDistrictsInput(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || !settlementName.trim()}
          onClick={() =>
            void runAction(
              "world_stamp_settlement",
              {
                settlement_name: settlementName.trim(),
                districts: districtsInput,
              },
              `Stamped settlement '${settlementName.trim()}' onto world graph`,
            )
          }
        >
          Stamp Settlement
        </button>
      </div>

      <h3>Faction Disposition Matrix &amp; Progress Clocks</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={clockNameId}>Faction Clock Label</label>
          <input
            id={clockNameId}
            type="text"
            disabled={readOnly}
            value={clockLabel}
            onChange={(e) => setClockLabel(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={clockFactionId}>Faction ID</label>
          <input
            id={clockFactionId}
            type="text"
            disabled={readOnly}
            value={clockFaction}
            onChange={(e) => setClockFaction(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || !clockLabel.trim()}
          onClick={() =>
            void runAction(
              "world_upsert_faction_clock",
              {
                clock_id: clockLabel.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_"),
                faction_id: clockFaction.trim() || "faction_alpha",
                label: clockLabel.trim(),
                segments: 6,
                gm_only: false,
              },
              `Added faction clock '${clockLabel.trim()}'`,
            )
          }
        >
          Add Faction Clock
        </button>
      </div>
      {clocks.length > 0 && (
        <ul className="drawer-list" aria-label="Faction Clocks">
          {clocks.map((clk) => (
            <li key={clk.clock_id} className="mud-log-row">
              <span>
                <strong>{clk.label}</strong> ({clk.faction_id}): {clk.current_value}/{clk.segments}
              </span>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={readOnly}
                onClick={() =>
                  void runAction(
                    "world_tick_faction_clock",
                    { clock_id: clk.clock_id, delta: 1 },
                    `Ticked clock '${clk.label}'`,
                  )
                }
              >
                Tick Clock ({clk.clock_id})
              </button>
            </li>
          ))}
        </ul>
      )}

      <h3>Encounter Builder &amp; Agnostic Threat Estimator</h3>
      <div className="vtt-controls-row">
        <div className="control-inline">
          <label htmlFor={encNameId}>Adversary Label</label>
          <input
            id={encNameId}
            type="text"
            disabled={readOnly}
            value={encName}
            onChange={(e) => setEncName(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={encCountId}>Unit Count</label>
          <input
            id={encCountId}
            type="number"
            min={1}
            disabled={readOnly}
            value={encCount}
            onChange={(e) => setEncCount(e.target.value)}
          />
        </div>
        <div className="control-inline">
          <label htmlFor={encRatingId}>Threat Multiplier</label>
          <input
            id={encRatingId}
            type="number"
            step="0.25"
            min={0.5}
            disabled={readOnly}
            value={encRating}
            onChange={(e) => setEncRating(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={async () => {
            const res = await runAction(
              "world_estimate_and_deploy_encounter",
              {
                adversary_name: encName.trim(),
                count: Number.parseInt(encCount, 10) || 1,
                threat_rating: Number.parseFloat(encRating) || 1.0,
                deploy: false,
              },
              "Evaluated ruleset-agnostic encounter threat",
            );
            const t = res?.threat as { summary?: string } | undefined;
            if (t?.summary) setThreatSummary(t.summary);
          }}
        >
          Estimate Threat Tier
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={readOnly}
          onClick={async () => {
            const res = await runAction(
              "world_estimate_and_deploy_encounter",
              {
                adversary_name: encName.trim(),
                count: Number.parseInt(encCount, 10) || 1,
                threat_rating: Number.parseFloat(encRating) || 1.0,
                deploy: true,
              },
              `Deployed encounter '${encName.trim()}' into current room`,
            );
            const t = res?.threat as { summary?: string } | undefined;
            if (t?.summary) setThreatSummary(t.summary);
          }}
        >
          Deploy Encounter to Current Room
        </button>
        {onLibraryRpc && (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={readOnly}
            onClick={async () => {
              const res = await onLibraryRpc<{ archive_path?: string }>("package.export_world", {
                include_overlay: true,
              });
              setLivingStatus(`Exported .rpgworld archive: ${res.archive_path ?? "ok"}`);
            }}
          >
            Export .rpgworld Package
          </button>
        )}
      </div>
      {threatSummary && (
        <p role="status" data-testid="encounter-threat-summary">
          {threatSummary}
        </p>
      )}
    </div>
  );
}
