import { useEffect, useId, useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { SessionSnapshot } from "../../services/types.ts";

const RULESET_SUBTABS = [
  { id: "ruleset", label: "Visual Ruleset & Formula Sandbox" },
  { id: "compendium", label: "Compendium Catalog Studio" },
  { id: "commands", label: "Custom Command & Emote Studio" },
] as const;

interface CompendiumItem {
  id: string;
  name: string;
  category: "spell_power" | "action_feat" | "passive_stance" | "reaction";
  actionCost: string;
  resourceCost: string;
  aoeShape: string;
}

interface CustomMudCommandSpec {
  verb: string;
  preconditionAst: string;
  checkNote: string;
  effectPayload: string;
  scope: string;
}

interface CustomEmoteSpec {
  verb: string;
  actorTemplate: string;
  targetTemplate: string;
  roomTemplate: string;
  valence: string;
}

export function RulesetAndCompendiumStudio({
  liveStudios,
  onStudioAction,
}: {
  liveStudios?: SessionSnapshot["studios"] | null;
  onStudioAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
} = {}) {
  const [subTab, setSubTab] = useState<string>("ruleset");

  // Visual Ruleset Studio state
  const [rulesetName, setRulesetName] = useState("Classic d20 Fantasy (Ashfall)");

  useEffect(() => {
    if (liveStudios?.ruleset_name) {
      setRulesetName(liveStudios.ruleset_name);
    }
  }, [liveStudios?.ruleset_name]);
  const [diceCore, setDiceCore] = useState("1d20");
  const [stats, setStats] = useState<string[]>(["STR", "DEX", "CON", "INT", "WIS", "CHA"]);
  const [newStatName, setNewStatName] = useState("");
  const [formulaStr, setFormulaStr] = useState("@str_mod + @prof + 2");
  const [formulaSeed, setFormulaSeed] = useState("42");
  const [sandboxOutput, setSandboxOutput] = useState<string>("");
  const [exportedJson, setExportedJson] = useState<string | null>(null);

  // Compendium Catalog Studio state
  const [compendium, setCompendium] = useState<CompendiumItem[]>([
    {
      id: "comp_ward_shield",
      name: "Ward Shield",
      category: "spell_power",
      actionCost: "1 Action",
      resourceCost: "1 Ward Charge",
      aoeShape: "Self / Aura",
    },
    {
      id: "comp_astrolabe_scan",
      name: "Astrolabe Scan",
      category: "action_feat",
      actionCost: "1 Action",
      resourceCost: "At Will",
      aoeShape: "Cone 30ft",
    },
    {
      id: "comp_lantern_flare",
      name: "Lantern Flare",
      category: "spell_power",
      actionCost: "Bonus Action",
      resourceCost: "1 Focus",
      aoeShape: "Sphere 15ft",
    },
  ]);
  const [compSearch, setCompSearch] = useState("");
  const [newCompName, setNewCompName] = useState("");
  const [newCompCategory, setNewCompCategory] = useState<CompendiumItem["category"]>("action_feat");
  const [newCompCost, setNewCompCost] = useState("1 Action");
  const [newCompAoe, setNewCompAoe] = useState("Single Target");

  // Custom MUD Command & Emote Studio state
  const [commands, setCommands] = useState<CustomMudCommandSpec[]>([
    {
      verb: "toss_coin",
      preconditionAst: "in_room_tag(#shrine) && silver_coin >= 1",
      checkNote: "Skill Check: Piety or Luck DC 12",
      effectPayload: "deduct(silver_coin, 1) -> apply_condition(#blessed, 10m)",
      scope: "room_or_poi_only",
    },
  ]);
  const [cmdVerb, setCmdVerb] = useState("recite_litany");
  const [cmdPrecond, setCmdPrecond] = useState("has_condition(#ward_clue)");
  const [cmdCheck, setCmdCheck] = useState("Religion DC 13");
  const [cmdEffect, setCmdEffect] = useState("grant_capability(ward_shield)");
  const [cmdScope, setCmdScope] = useState("campaign_overlay");

  const [emotes, setEmotes] = useState<CustomEmoteSpec[]>([
    {
      verb: "salute_warden",
      actorTemplate: "You strike your fist twice over your heart toward {target}.",
      targetTemplate: "{actor} renders the Ashfall Warden salute to you.",
      roomTemplate: "{actor} renders the Ashfall Warden salute to {target}.",
      valence: "respectful_greeting",
    },
  ]);
  const [emoteVerb, setEmoteVerb] = useState("flourish");
  const [emoteActor, setEmoteActor] = useState("You flourish your mantle dramatically.");
  const [emoteTarget, setEmoteTarget] = useState("{actor} flourishes their mantle toward you.");
  const [emoteRoom, setEmoteRoom] = useState("{actor} flourishes their mantle dramatically.");
  const [emoteValence, setEmoteValence] = useState("dramatic_entrance");

  const rulesetNameId = useId();
  const diceCoreId = useId();
  const newStatId = useId();
  const formulaId = useId();
  const seedId = useId();
  const compSearchId = useId();
  const compNameId = useId();
  const compCatId = useId();
  const compCostId = useId();
  const compAoeId = useId();
  const cmdVerbId = useId();
  const cmdPrecondId = useId();
  const cmdCheckId = useId();
  const cmdEffectId = useId();
  const cmdScopeId = useId();
  const emoteVerbId = useId();
  const emoteValenceId = useId();

  function runFormulaSandbox() {
    const seed = Math.abs(Number.parseInt(formulaSeed, 10) || 1);
    const dieRoll = ((seed * 17 + 3) % 20) + 1;
    const modBonus = formulaStr.includes("@str_mod") ? 3 : 0;
    const profBonus = formulaStr.includes("@prof") ? 2 : 0;
    const flatMatch = formulaStr.match(/\+\s*(\d+)/);
    const flat = flatMatch ? Number(flatMatch[1]) : 0;
    const total = dieRoll + modBonus + profBonus + flat;
    setSandboxOutput(
      `Seed ${seed}: ${diceCore}(${dieRoll}) + str_mod(${modBonus}) + prof(${profBonus}) + flat(${flat}) = ${total}`,
    );
  }

  const filteredCompendium = compendium.filter((item) =>
    item.name.toLowerCase().includes(compSearch.trim().toLowerCase()),
  );

  return (
    <section className="studio-grid" aria-label="Visual Ruleset, Compendium and Command Studio">
      <AccessibleTabs
        label="Ruleset Studio Tools"
        tabs={RULESET_SUBTABS}
        activeTabId={subTab}
        onSelectTab={setSubTab}
        renderPanel={(tabId) => {
          if (tabId === "ruleset") {
            return (
              <div className="drawer-section">
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={rulesetNameId}>Ruleset Name</label>
                    <input
                      id={rulesetNameId}
                      type="text"
                      value={rulesetName}
                      onChange={(e) => setRulesetName(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={diceCoreId}>Dice Core</label>
                    <select
                      id={diceCoreId}
                      value={diceCore}
                      onChange={(e) => setDiceCore(e.target.value)}
                    >
                      <option value="1d20">1d20 + Mod vs DC</option>
                      <option value="1d100">1d100 Roll-Under</option>
                      <option value="Nd6_pool">Dice Pool (Xd6)</option>
                      <option value="2d6_pbta">2d6 PbtA Tiers</option>
                    </select>
                  </div>
                </div>

                <div>
                  <strong>Stat Blocks:</strong> {stats.join(", ")}
                  <div className="vtt-controls-row">
                    <div className="control-inline">
                      <label htmlFor={newStatId}>New Stat Block</label>
                      <input
                        id={newStatId}
                        type="text"
                        placeholder="SAN"
                        value={newStatName}
                        onChange={(e) => setNewStatName(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => {
                        const clean = newStatName.trim().toUpperCase();
                        if (!clean || stats.includes(clean)) return;
                        setStats((prev) => [...prev, clean]);
                        setNewStatName("");
                      }}
                    >
                      Add Stat Block
                    </button>
                  </div>
                </div>

                <div className="vtt-tool-subpanel">
                  <div className="control-inline">
                    <label htmlFor={formulaId}>Formula Sandbox</label>
                    <input
                      id={formulaId}
                      type="text"
                      value={formulaStr}
                      onChange={(e) => setFormulaStr(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={seedId}>Deterministic Seed</label>
                    <input
                      id={seedId}
                      type="number"
                      value={formulaSeed}
                      onChange={(e) => setFormulaSeed(e.target.value)}
                    />
                  </div>
                  <button type="button" className="btn btn-primary" onClick={runFormulaSandbox}>
                    Evaluate Formula
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      setExportedJson(
                        JSON.stringify(
                          {
                            rulesetName,
                            diceCore,
                            stats,
                            sampleFormula: formulaStr,
                            compendiumCount: compendium.length,
                          },
                          null,
                          2,
                        ),
                      )
                    }
                  >
                    Export .rpgrules Preview
                  </button>
                </div>

                {sandboxOutput && (
                  <p role="status" className="vtt-status-line" data-testid="formula-sandbox-result">
                    {sandboxOutput}
                  </p>
                )}

                {exportedJson && (
                  <pre className="theme-export-preview" aria-label="Exported .rpgrules JSON">
                    <code>{exportedJson}</code>
                  </pre>
                )}
              </div>
            );
          }

          if (tabId === "compendium") {
            return (
              <div className="drawer-section">
                <div className="control-inline">
                  <label htmlFor={compSearchId}>Filter Compendium</label>
                  <input
                    id={compSearchId}
                    type="text"
                    value={compSearch}
                    onChange={(e) => setCompSearch(e.target.value)}
                  />
                </div>

                <ul className="drawer-list">
                  {filteredCompendium.map((item) => (
                    <li key={item.id} className="mud-log-row">
                      <span>
                        <strong>{item.name}</strong> ({item.category} · {item.actionCost} ·{" "}
                        {item.aoeShape})
                      </span>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() =>
                          setCompendium((prev) => [
                            ...prev,
                            {
                              ...item,
                              id: `comp_clone_${prev.length + 1}`,
                              name: `${item.name} (Clone)`,
                            },
                          ])
                        }
                      >
                        Clone {item.name}
                      </button>
                    </li>
                  ))}
                </ul>

                <div className="vtt-tool-subpanel">
                  <div className="control-inline">
                    <label htmlFor={compNameId}>Capability Name</label>
                    <input
                      id={compNameId}
                      type="text"
                      value={newCompName}
                      onChange={(e) => setNewCompName(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={compCatId}>Category</label>
                    <select
                      id={compCatId}
                      value={newCompCategory}
                      onChange={(e) =>
                        setNewCompCategory(e.target.value as CompendiumItem["category"])
                      }
                    >
                      <option value="spell_power">Spell / Power</option>
                      <option value="action_feat">Special Action / Feat</option>
                      <option value="passive_stance">Passive / Stance</option>
                      <option value="reaction">Reaction</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={compCostId}>Action Cost</label>
                    <input
                      id={compCostId}
                      type="text"
                      value={newCompCost}
                      onChange={(e) => setNewCompCost(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={compAoeId}>Target / AoE Stencil</label>
                    <input
                      id={compAoeId}
                      type="text"
                      value={newCompAoe}
                      onChange={(e) => setNewCompAoe(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      if (!newCompName.trim()) return;
                      setCompendium((prev) => [
                        ...prev,
                        {
                          id: `comp_${prev.length + 1}`,
                          name: newCompName.trim(),
                          category: newCompCategory,
                          actionCost: newCompCost,
                          resourceCost: "1 Focus",
                          aoeShape: newCompAoe,
                        },
                      ]);
                      setNewCompName("");
                    }}
                  >
                    Add Compendium Entry
                  </button>
                </div>
              </div>
            );
          }

          return (
            <div className="drawer-section">
              <h3>Declarative ECA Custom MUD Commands (Zero Arbitrary Code)</h3>
              <div className="vtt-tool-subpanel">
                <div className="control-inline">
                  <label htmlFor={cmdVerbId}>Command Verb</label>
                  <input
                    id={cmdVerbId}
                    type="text"
                    value={cmdVerb}
                    onChange={(e) => setCmdVerb(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdPrecondId}>Step 1 Precondition AST</label>
                  <input
                    id={cmdPrecondId}
                    type="text"
                    value={cmdPrecond}
                    onChange={(e) => setCmdPrecond(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdCheckId}>Step 2 Optional Check</label>
                  <input
                    id={cmdCheckId}
                    type="text"
                    value={cmdCheck}
                    onChange={(e) => setCmdCheck(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdEffectId}>Step 3 Payload</label>
                  <input
                    id={cmdEffectId}
                    type="text"
                    value={cmdEffect}
                    onChange={(e) => setCmdEffect(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdScopeId}>Scope</label>
                  <select
                    id={cmdScopeId}
                    value={cmdScope}
                    onChange={(e) => setCmdScope(e.target.value)}
                  >
                    <option value="room_or_poi_only">Room / POI Only</option>
                    <option value="campaign_overlay">Campaign Overlay</option>
                    <option value="guild_server_global">Guild Server Global</option>
                  </select>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => {
                    if (!cmdVerb.trim()) return;
                      setCommands((prev) => [
                        ...prev,
                        {
                          verb: cmdVerb.trim(),
                          preconditionAst: cmdPrecond,
                          checkNote: cmdCheck,
                          effectPayload: cmdEffect,
                          scope: cmdScope,
                        },
                      ]);
                      if (onStudioAction) {
                        void onStudioAction("register_custom_command", {
                          verb: cmdVerb.trim(),
                          requires: cmdPrecond,
                        });
                      }
                    }}
                >
                  Register Custom Command
                </button>
              </div>

              <ul className="drawer-list">
                {commands.map((c, idx) => (
                  <li key={`${c.verb}_${idx}`} className="mud-log-row">
                    <span>
                      <code>&gt; {c.verb}</code> [{c.scope}] — Req: {c.preconditionAst} ·{" "}
                      {c.effectPayload}
                    </span>
                  </li>
                ))}
              </ul>

              <h3>Custom 3-Perspective Social Emotes</h3>
              <div className="vtt-tool-subpanel">
                <div className="control-inline">
                  <label htmlFor={emoteVerbId}>Emote Verb</label>
                  <input
                    id={emoteVerbId}
                    type="text"
                    value={emoteVerb}
                    onChange={(e) => setEmoteVerb(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={emoteValenceId}>Semantic Valence</label>
                  <input
                    id={emoteValenceId}
                    type="text"
                    value={emoteValence}
                    onChange={(e) => setEmoteValence(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    if (!emoteVerb.trim()) return;
                    setEmotes((prev) => [
                      ...prev,
                      {
                        verb: emoteVerb.trim(),
                        actorTemplate: emoteActor,
                        targetTemplate: emoteTarget,
                        roomTemplate: emoteRoom,
                        valence: emoteValence,
                      },
                    ]);
                    if (onStudioAction) {
                      void onStudioAction("register_custom_emote", {
                        verb: emoteVerb.trim(),
                        no_target_actor: emoteActor,
                        targeted_target: emoteTarget,
                        no_target_room: emoteRoom,
                      });
                    }
                    setEmoteActor(`You perform ${emoteVerb.trim()}.`);
                    setEmoteTarget(`{actor} performs ${emoteVerb.trim()} at you.`);
                    setEmoteRoom(`{actor} performs ${emoteVerb.trim()}.`);
                  }}
                >
                  Register Social Emote
                </button>
              </div>

              <ul className="drawer-list">
                {emotes.map((em, idx) => (
                  <li key={`${em.verb}_${idx}`} className="mud-log-row">
                    <span>
                      <code>:{em.verb}</code> ({em.valence}) — {em.roomTemplate}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          );
        }}
      />
    </section>
  );
}
