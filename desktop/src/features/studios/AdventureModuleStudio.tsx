import { useCallback, useEffect, useId, useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type {
  AdventureLintReport,
  AdventureRulesetContext,
  AdventureSummary,
  RulesetSummary,
} from "../../services/types.ts";
import {
  createBlankAdventure,
  type EditableAdventureDoc,
  type EditableItem,
  type EditableNpc,
  type EditableProp,
  type EditableQuestGraph,
  type EditableRoom,
  type EditableVttMap,
} from "./adventureStudioTypes.ts";

const STUDIO_SUBTABS = [
  { id: "overview", label: "Overview & Default PC" },
  { id: "rooms_vtt", label: "Rooms, Props, Gates & 2.5D VTT Stage" },
  { id: "cast_items", label: "Cast, Items & Compendium Encounters" },
  { id: "quests_clues", label: "Quests, 3-Clue Matrix, Fronts & Handouts" },
] as const;

function slugify(raw: string, fallback: string): string {
  const cleaned = raw
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return cleaned || fallback;
}

export function AdventureModuleStudio({
  availableRulesets = [],
  activeSessionMode = false,
  readOnly = false,
  onLibraryRpc,
  onLaunchAdventure,
}: {
  availableRulesets?: readonly RulesetSummary[];
  activeSessionMode?: boolean;
  readOnly?: boolean;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onLaunchAdventure?: (moduleId: string, rulesetId: string, title: string) => Promise<void>;
}) {
  const defaultRsId = availableRulesets[0]?.package_id ?? "generic_ruleset";
  const [subTab, setSubTab] = useState<string>("overview");
  const [adventures, setAdventures] = useState<AdventureSummary[]>([]);
  const [selectedModuleId, setSelectedModuleId] = useState<string>("");
  const [selectedSource, setSelectedSource] = useState<string>("new");
  const [doc, setDoc] = useState<EditableAdventureDoc>(() => createBlankAdventure(defaultRsId));
  const [rsCtx, setRsCtx] = useState<AdventureRulesetContext | null>(null);
  const [lintReport, setLintReport] = useState<AdventureLintReport | null>(null);
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [importJsonText, setImportJsonText] = useState<string>("");
  const [showImportBox, setShowImportBox] = useState<boolean>(false);

  // Selected indices inside editors
  const [selRoomId, setSelRoomId] = useState<string>("starting_chamber");
  const [selNpcId, setSelNpcId] = useState<string>("");
  const [selQuestId, setSelQuestId] = useState<string>("");
  const [selRevId, setSelRevId] = useState<string>("");

  // Quick-add input state
  const [newRoomName, setNewRoomName] = useState("");
  const [newExitDir, setNewExitDir] = useState("north");
  const [newExitTarget, setNewExitTarget] = useState("");
  const [newPropName, setNewPropName] = useState("");
  const [newItemName, setNewItemName] = useState("");
  const [newNpcName, setNewNpcName] = useState("");
  const [compQuery, setCompQuery] = useState("");
  const [compCategory, setCompCategory] = useState<"creature" | "item">("creature");
  const [threatSummary, setThreatSummary] = useState("");
  const [newQuestTitle, setNewQuestTitle] = useState("");
  const [newStageTitle, setNewStageTitle] = useState("");
  const [newRevTitle, setNewRevTitle] = useState("");
  const [newClueLabel, setNewClueLabel] = useState("");
  const [newClueKind, setNewClueKind] = useState<
    "npc_dialogue" | "room_prop" | "handout" | "item" | "rumor"
  >("room_prop");
  const [newClueTarget, setNewClueTarget] = useState("");
  const [newFrontTitle, setNewFrontTitle] = useState("");
  const [newEpTitle, setNewEpTitle] = useState("");
  const [newHandoutTitle, setNewHandoutTitle] = useState("");
  const [newLangId, setNewLangId] = useState("");
  const [newChanId, setNewChanId] = useState("");
  const [newChanFreq, setNewChanFreq] = useState("");
  const [newEndingTitle, setNewEndingTitle] = useState("");
  const [newTopicKeyword, setNewTopicKeyword] = useState("");
  const [newTopicResponse, setNewTopicResponse] = useState("");
  const [wallX1, setWallX1] = useState("0");
  const [wallY1, setWallY1] = useState("0");
  const [wallX2, setWallX2] = useState("4");
  const [wallY2, setWallY2] = useState("0");
  const [lightX, setLightX] = useState("3");
  const [lightY, setLightY] = useState("3");

  // WCAG unique IDs
  const uid = useId();
  const id = (suffix: string) => `${uid}-${suffix}`;

  const refreshAdventures = useCallback(async () => {
    if (!onLibraryRpc) return;
    try {
      const list = await onLibraryRpc<AdventureSummary[]>("adventure.list", {});
      if (Array.isArray(list)) {
        setAdventures(list);
      }
    } catch {
      // Offline or mock without adventure.list handler
    }
  }, [onLibraryRpc]);

  const loadRulesetContext = useCallback(
    async (rulesetId: string, query = "", category: string = "creature") => {
      if (!onLibraryRpc || !rulesetId) return;
      try {
        const ctx = await onLibraryRpc<AdventureRulesetContext>("adventure.ruleset_context", {
          ruleset_id: rulesetId,
          compendium_query: query,
          category,
          limit: 20,
        });
        if (ctx && typeof ctx === "object" && Array.isArray(ctx.actions)) {
          setRsCtx(ctx);
        }
      } catch {
        setRsCtx(null);
      }
    },
    [onLibraryRpc],
  );

  useEffect(() => {
    void refreshAdventures();
  }, [refreshAdventures]);

  useEffect(() => {
    void loadRulesetContext(doc.ruleset_id, compQuery, compCategory);
  }, [doc.ruleset_id, loadRulesetContext, compQuery, compCategory]);

  const activeRoom: EditableRoom | undefined =
    doc.rooms.find((r) => r.room_id === selRoomId) ?? doc.rooms[0];
  const activeNpc: EditableNpc | undefined =
    doc.npcs.find((n) => n.entity_id === selNpcId) ?? doc.npcs[0];
  const activeQuest: EditableQuestGraph | undefined =
    doc.quest_graphs.find((q) => q.quest_id === selQuestId) ?? doc.quest_graphs[0];
  const revelationsMap = doc.clue_matrix?.revelations ?? {};
  const revList = Object.values(revelationsMap);
  const activeRev = revelationsMap[selRevId] ?? revList[0];

  function updateRoom(roomId: string, updater: (r: EditableRoom) => EditableRoom) {
    setDoc((prev) => ({
      ...prev,
      rooms: prev.rooms.map((r) => (r.room_id === roomId ? updater(r) : r)),
    }));
  }

  function updateNpc(npcId: string, updater: (n: EditableNpc) => EditableNpc) {
    setDoc((prev) => ({
      ...prev,
      npcs: prev.npcs.map((n) => (n.entity_id === npcId ? updater(n) : n)),
    }));
  }

  function updateItem(itemId: string, updater: (it: EditableItem) => EditableItem) {
    setDoc((prev) => ({
      ...prev,
      items: prev.items.map((it) => (it.item_id === itemId ? updater(it) : it)),
    }));
  }

  async function handleLoadSelected(fromActive = false) {
    if (!onLibraryRpc) return;
    setErrorMsg("");
    try {
      const res = await onLibraryRpc<{
        adventure: EditableAdventureDoc;
        source: string;
        lint?: AdventureLintReport;
      }>(
        "adventure.get",
        fromActive ? { from_active_session: true } : { module_id: selectedModuleId },
      );
      if (res.adventure) {
        setDoc(res.adventure);
        setSelectedSource(res.source);
        setSelRoomId(res.adventure.start_room_id || res.adventure.rooms[0]?.room_id || "");
        setSelNpcId(res.adventure.npcs[0]?.entity_id ?? "");
        setSelQuestId(res.adventure.quest_graphs[0]?.quest_id ?? "");
        setSelRevId(Object.keys(res.adventure.clue_matrix?.revelations ?? {})[0] ?? "");
        setLintReport(res.lint ?? null);
        setStatusMsg(`Loaded adventure '${res.adventure.title}' (${res.source}).`);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleRunLint() {
    if (!onLibraryRpc) {
      setStatusMsg("Connect to a server to run server-side adventure linting.");
      return;
    }
    setErrorMsg("");
    try {
      const report = await onLibraryRpc<AdventureLintReport>("adventure.lint", {
        adventure: doc,
      });
      setLintReport(report);
      setStatusMsg(
        report.valid
          ? `Lint passed with 0 errors (${report.diagnostics.length} warning(s)).`
          : `Lint found errors (${report.diagnostics.length} diagnostic(s)).`,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleSave(applyLive = false) {
    if (!onLibraryRpc) {
      setStatusMsg("Saved locally in preview (connect to persist to library).");
      return;
    }
    setErrorMsg("");
    try {
      const res = await onLibraryRpc<{
        module_id: string;
        path: string;
        lint?: AdventureLintReport;
        applied_to_active_session?: boolean;
      }>("adventure.save", {
        adventure: doc,
        apply_to_active_session: applyLive,
      });
      setLintReport(res.lint ?? null);
      setSelectedModuleId(res.module_id);
      setSelectedSource("user");
      setStatusMsg(
        res.applied_to_active_session
          ? `Saved '${res.module_id}' and applied live to active session.`
          : `Saved adventure module '${res.module_id}'.`,
      );
      await refreshAdventures();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleDelete() {
    if (!onLibraryRpc || selectedSource !== "user" || !selectedModuleId) return;
    setErrorMsg("");
    try {
      await onLibraryRpc("adventure.delete", { module_id: selectedModuleId });
      setStatusMsg(`Deleted user adventure '${selectedModuleId}'.`);
      setSelectedModuleId("");
      setSelectedSource("new");
      await refreshAdventures();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }

  function handleExportJson() {
    const blob = new Blob([JSON.stringify(doc, null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${slugify(doc.module_id, "adventure")}.adventure.json`;
    a.click();
    URL.revokeObjectURL(url);
    setStatusMsg(`Exported ${doc.module_id}.adventure.json.`);
  }

  function handleImportParsed(rawText: string) {
    setErrorMsg("");
    try {
      const parsed = JSON.parse(rawText) as EditableAdventureDoc;
      if (!parsed || typeof parsed !== "object" || !Array.isArray(parsed.rooms)) {
        throw new Error("JSON must be an AdventureModuleSpec object with a 'rooms' array.");
      }
      setDoc(parsed);
      setSelRoomId(parsed.start_room_id || parsed.rooms[0]?.room_id || "");
      setSelNpcId(parsed.npcs?.[0]?.entity_id ?? "");
      setShowImportBox(false);
      setImportJsonText("");
      setStatusMsg(`Imported '${parsed.title || parsed.module_id}' into editor.`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <section className="panel drawer-section" aria-label="Adventure Module Studio">
      <h2>Adventure Module Authoring Studio</h2>

      <div className="mud-toolbar-row">
        <div className="control-inline">
          <label htmlFor={id("module-select")}>Adventure Module</label>
          <select
            id={id("module-select")}
            value={selectedModuleId}
            onChange={(e) => setSelectedModuleId(e.target.value)}
          >
            <option value="">— Select Module —</option>
            {adventures.map((adv) => (
              <option key={`${adv.source}:${adv.module_id}`} value={adv.module_id}>
                [{adv.source === "user" ? "User" : "Showcase"}] {adv.title} ({adv.ruleset_id})
              </option>
            ))}
          </select>
        </div>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!selectedModuleId || !onLibraryRpc}
          onClick={() => void handleLoadSelected(false)}
        >
          Load
        </button>
        {activeSessionMode && (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!onLibraryRpc}
            onClick={() => void handleLoadSelected(true)}
          >
            Load Active Session
          </button>
        )}
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => {
            const fresh = createBlankAdventure(defaultRsId);
            setDoc(fresh);
            setSelRoomId("starting_chamber");
            setSelectedSource("new");
            setLintReport(null);
            setStatusMsg("Started a new blank adventure module.");
          }}
        >
          New Blank Adventure
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => {
            const clonedId = `${slugify(doc.module_id, "custom")}_copy`;
            setDoc((prev) => ({
              ...prev,
              module_id: clonedId,
              title: `${prev.title} (Custom Copy)`,
            }));
            setSelectedSource("new");
            setStatusMsg(`Cloned as '${clonedId}'. Save to store your custom copy.`);
          }}
        >
          Clone as Custom Copy
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly || selectedSource !== "user" || !selectedModuleId}
          onClick={() => void handleDelete()}
        >
          Delete User Module
        </button>
      </div>

      <div className="mud-toolbar-row">
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => void handleRunLint()}
        >
          Run Consistency Linter
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={readOnly}
          onClick={() => setShowImportBox((v) => !v)}
        >
          Import JSON
        </button>
        <button type="button" className="btn btn-secondary" onClick={handleExportJson}>
          Export adventure.json
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={readOnly}
          onClick={() => void handleSave(false)}
        >
          Save Adventure Module
        </button>
        {activeSessionMode && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={readOnly}
            onClick={() => void handleSave(true)}
          >
            Save &amp; Apply Live
          </button>
        )}
        {onLaunchAdventure && (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={readOnly || !doc.module_id.trim()}
            onClick={async () => {
              await handleSave(false);
              await onLaunchAdventure(slugify(doc.module_id, "custom"), doc.ruleset_id, doc.title);
            }}
          >
            Launch New Campaign
          </button>
        )}
      </div>

      {statusMsg && (
        <p role="status" data-testid="adventure-studio-status">
          {statusMsg}
        </p>
      )}
      {errorMsg && (
        <p role="alert" data-testid="adventure-studio-error">
          {errorMsg}
        </p>
      )}

      {showImportBox && (
        <div className="vtt-tool-subpanel">
          <div className="field-group">
            <label htmlFor={id("import-file")}>Upload adventure.json File</label>
            <input
              id={id("import-file")}
              type="file"
              accept=".json"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                void file.text().then((txt) => handleImportParsed(txt));
              }}
            />
          </div>
          <div className="field-group">
            <label htmlFor={id("import-json")}>Or Paste adventure.json</label>
            <textarea
              id={id("import-json")}
              rows={5}
              value={importJsonText}
              onChange={(e) => setImportJsonText(e.target.value)}
            />
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => handleImportParsed(importJsonText)}
          >
            Load Pasted JSON
          </button>
        </div>
      )}

      {lintReport && (
        <div className="vtt-tool-subpanel" data-testid="adventure-lint-report">
          <strong>
            Consistency Linter: {lintReport.valid ? "VALID" : "ERRORS FOUND"} (
            {lintReport.summary.rooms} rooms, {lintReport.summary.reachable_rooms} reachable,{" "}
            {lintReport.summary.npcs} NPCs, {lintReport.summary.items} items,{" "}
            {lintReport.summary.revelations} revelation(s))
          </strong>
          {lintReport.diagnostics.length === 0 ? (
            <p>0 errors, 0 warnings.</p>
          ) : (
            <ul className="drawer-list" aria-label="Adventure Lint Diagnostics">
              {lintReport.diagnostics.map((d, idx) => (
                <li key={`${d.code}-${d.target}-${idx}`} className="mud-log-row">
                  [{d.severity.toUpperCase()}] <code>{d.code}</code> ({d.target}): {d.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <AccessibleTabs
        label="Adventure Module Studio Sections"
        tabs={STUDIO_SUBTABS}
        activeTabId={subTab}
        onSelectTab={setSubTab}
        renderPanel={(tabId) => {
          if (tabId === "overview") {
            return (
              <div className="drawer-section">
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("mod-id")}>Module ID</label>
                    <input
                      id={id("mod-id")}
                      type="text"
                      disabled={readOnly}
                      value={doc.module_id}
                      onChange={(e) => setDoc((p) => ({ ...p, module_id: e.target.value }))}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("mod-title")}>Adventure Title</label>
                    <input
                      id={id("mod-title")}
                      type="text"
                      disabled={readOnly}
                      value={doc.title}
                      onChange={(e) => setDoc((p) => ({ ...p, title: e.target.value }))}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("mod-rs")}>Target Ruleset</label>
                    <select
                      id={id("mod-rs")}
                      disabled={readOnly}
                      value={doc.ruleset_id}
                      onChange={(e) => setDoc((p) => ({ ...p, ruleset_id: e.target.value }))}
                    >
                      {!availableRulesets.some((r) => r.package_id === doc.ruleset_id) && (
                        <option value={doc.ruleset_id}>{doc.ruleset_id}</option>
                      )}
                      {availableRulesets.map((r) => (
                        <option key={r.package_id} value={r.package_id}>
                          {r.name} ({r.package_id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("mod-flow")}>Flow Mode</label>
                    <select
                      id={id("mod-flow")}
                      disabled={readOnly}
                      value={doc.flow_mode}
                      onChange={(e) =>
                        setDoc((p) => ({
                          ...p,
                          flow_mode: e.target.value as EditableAdventureDoc["flow_mode"],
                        }))
                      }
                    >
                      <option value="round_initiative">Round Initiative</option>
                      <option value="freeform">Freeform</option>
                      <option value="popcorn_spotlight">Popcorn Spotlight</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("mod-struct")}>Campaign Structure</label>
                    <select
                      id={id("mod-struct")}
                      disabled={readOnly}
                      value={doc.campaign_structure_mode}
                      onChange={(e) =>
                        setDoc((p) => ({
                          ...p,
                          campaign_structure_mode: e.target
                            .value as EditableAdventureDoc["campaign_structure_mode"],
                        }))
                      }
                    >
                      <option value="serialized_acts">Serialized Acts</option>
                      <option value="episodic_series">Episodic Series</option>
                      <option value="open_sandbox_west_marches">Open Sandbox / West Marches</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("mod-defeat-pool")}>Defeat Pool</label>
                    <select
                      id={id("mod-defeat-pool")}
                      disabled={readOnly}
                      value={doc.defeat_pool_id ?? ""}
                      onChange={(e) =>
                        setDoc((p) => ({ ...p, defeat_pool_id: e.target.value || null }))
                      }
                    >
                      <option value="">None</option>
                      {(rsCtx?.resource_pools ?? []).map((pl) => (
                        <option key={pl.pool_id} value={pl.pool_id}>
                          {pl.label} ({pl.pool_id})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <h3>Default Player Character</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("pc-name")}>Default PC Name</label>
                    <input
                      id={id("pc-name")}
                      type="text"
                      disabled={readOnly}
                      value={doc.pc_name ?? ""}
                      onChange={(e) => setDoc((p) => ({ ...p, pc_name: e.target.value }))}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("pc-arch")}>Default PC Archetype</label>
                    <select
                      id={id("pc-arch")}
                      disabled={readOnly}
                      value={doc.pc_archetype_id ?? ""}
                      onChange={(e) =>
                        setDoc((p) => ({ ...p, pc_archetype_id: e.target.value || null }))
                      }
                    >
                      <option value="">None</option>
                      {(rsCtx?.archetypes ?? []).map((a) => (
                        <option key={`${a.step_id}:${a.option_id}`} value={a.option_id}>
                          {a.label} ({a.option_id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("pc-bg")}>Background</label>
                    <input
                      id={id("pc-bg")}
                      type="text"
                      disabled={readOnly}
                      value={doc.pc_background}
                      onChange={(e) => setDoc((p) => ({ ...p, pc_background: e.target.value }))}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("pc-mot")}>Motivation</label>
                    <input
                      id={id("pc-mot")}
                      type="text"
                      disabled={readOnly}
                      value={doc.pc_motivation}
                      onChange={(e) => setDoc((p) => ({ ...p, pc_motivation: e.target.value }))}
                    />
                  </div>
                </div>

                <h3>Languages &amp; Diegetic Comms Channels</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("lang-id")}>New Language ID</label>
                    <input
                      id={id("lang-id")}
                      type="text"
                      disabled={readOnly}
                      value={newLangId}
                      onChange={(e) => setNewLangId(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !newLangId.trim()}
                    onClick={() => {
                      const lid = slugify(newLangId, "lang");
                      setDoc((p) => ({
                        ...p,
                        languages: [
                          ...p.languages,
                          { language_id: lid, label: newLangId.trim() },
                        ],
                      }));
                      setNewLangId("");
                    }}
                  >
                    Add Language
                  </button>
                  <div className="control-inline">
                    <label htmlFor={id("chan-id")}>New Channel Label</label>
                    <input
                      id={id("chan-id")}
                      type="text"
                      disabled={readOnly}
                      value={newChanId}
                      onChange={(e) => setNewChanId(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("chan-freq")}>Frequency / Address</label>
                    <input
                      id={id("chan-freq")}
                      type="text"
                      disabled={readOnly}
                      value={newChanFreq}
                      onChange={(e) => setNewChanFreq(e.target.value)}
                      placeholder="156.8 MHz"
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !newChanId.trim()}
                    onClick={() => {
                      const pid = slugify(newChanId, "channel");
                      setDoc((p) => ({
                        ...p,
                        comms_channels: [
                          ...p.comms_channels,
                          {
                            preset_id: pid,
                            label: newChanId.trim(),
                            frequency_or_address: newChanFreq.trim() || `#${pid}`,
                          },
                        ],
                      }));
                      setNewChanId("");
                      setNewChanFreq("");
                    }}
                  >
                    Add Comms Channel
                  </button>
                </div>

                <h3>Moral Endings ({doc.endings.length})</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("ending-title")}>New Ending Title</label>
                    <input
                      id={id("ending-title")}
                      type="text"
                      disabled={readOnly}
                      value={newEndingTitle}
                      onChange={(e) => setNewEndingTitle(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !newEndingTitle.trim()}
                    onClick={() => {
                      const eid = slugify(newEndingTitle, `ending_${doc.endings.length + 1}`);
                      setDoc((p) => ({
                        ...p,
                        endings: [
                          ...p.endings,
                          {
                            ending_id: eid,
                            title: newEndingTitle.trim(),
                            required_flags: [],
                            epilogue: `${newEndingTitle.trim()} concluded.`,
                          },
                        ],
                      }));
                      setNewEndingTitle("");
                    }}
                  >
                    Add Ending
                  </button>
                </div>
              </div>
            );
          }

          if (tabId === "rooms_vtt") {
            return (
              <div className="drawer-section">
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("new-room-name")}>New Room Name</label>
                    <input
                      id={id("new-room-name")}
                      type="text"
                      disabled={readOnly}
                      value={newRoomName}
                      onChange={(e) => setNewRoomName(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={readOnly || !newRoomName.trim()}
                    onClick={() => {
                      const rid = slugify(newRoomName, `room_${doc.rooms.length + 1}`);
                      const rm: EditableRoom = {
                        room_id: rid,
                        name: newRoomName.trim(),
                        description: `Description for ${newRoomName.trim()}.`,
                        floor_index: 0,
                        z_stratum: "Z0",
                        exposure_type: "outdoor",
                        exits: {},
                        exit_gates: {},
                        props: [],
                        npc_ids: [],
                        vtt_map: null,
                      };
                      setDoc((p) => ({ ...p, rooms: [...p.rooms, rm] }));
                      setSelRoomId(rid);
                      setNewRoomName("");
                    }}
                  >
                    Add Room
                  </button>
                  <div className="control-inline">
                    <label htmlFor={id("sel-room")}>Selected Room</label>
                    <select
                      id={id("sel-room")}
                      value={activeRoom?.room_id ?? ""}
                      onChange={(e) => setSelRoomId(e.target.value)}
                    >
                      {doc.rooms.map((r) => (
                        <option key={r.room_id} value={r.room_id}>
                          {r.name} ({r.room_id})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("start-room")}>Start Room</label>
                    <select
                      id={id("start-room")}
                      disabled={readOnly}
                      value={doc.start_room_id}
                      onChange={(e) => setDoc((p) => ({ ...p, start_room_id: e.target.value }))}
                    >
                      {doc.rooms.map((r) => (
                        <option key={r.room_id} value={r.room_id}>
                          {r.name} ({r.room_id})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {activeRoom && (
                  <>
                    <div className="vtt-controls-row">
                      <div className="control-inline">
                        <label htmlFor={id("room-desc")}>Room Description</label>
                        <input
                          id={id("room-desc")}
                          type="text"
                          disabled={readOnly}
                          value={activeRoom.description}
                          onChange={(e) =>
                            updateRoom(activeRoom.room_id, (r) => ({
                              ...r,
                              description: e.target.value,
                            }))
                          }
                        />
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("room-floor")}>Floor Index</label>
                        <input
                          id={id("room-floor")}
                          type="number"
                          disabled={readOnly}
                          value={activeRoom.floor_index}
                          onChange={(e) =>
                            updateRoom(activeRoom.room_id, (r) => ({
                              ...r,
                              floor_index: Number(e.target.value) || 0,
                            }))
                          }
                        />
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("room-hazard")}>Entry Hazard Action</label>
                        <select
                          id={id("room-hazard")}
                          disabled={readOnly}
                          value={activeRoom.entry_hazard_action_id ?? ""}
                          onChange={(e) =>
                            updateRoom(activeRoom.room_id, (r) => ({
                              ...r,
                              entry_hazard_action_id: e.target.value || null,
                            }))
                          }
                        >
                          <option value="">None</option>
                          {(rsCtx?.actions ?? []).map((a) => (
                            <option key={a.action_id} value={a.action_id}>
                              {a.label} ({a.action_id})
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <h3>Exits &amp; Exit Gates</h3>
                    <div className="vtt-controls-row">
                      <div className="control-inline">
                        <label htmlFor={id("exit-dir")}>Exit Direction</label>
                        <input
                          id={id("exit-dir")}
                          type="text"
                          disabled={readOnly}
                          value={newExitDir}
                          onChange={(e) => setNewExitDir(e.target.value)}
                        />
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("exit-target")}>Target Room</label>
                        <select
                          id={id("exit-target")}
                          disabled={readOnly}
                          value={newExitTarget}
                          onChange={(e) => setNewExitTarget(e.target.value)}
                        >
                          <option value="">— Select Target —</option>
                          {doc.rooms
                            .filter((r) => r.room_id !== activeRoom.room_id)
                            .map((r) => (
                              <option key={r.room_id} value={r.room_id}>
                                {r.name} ({r.room_id})
                              </option>
                            ))}
                        </select>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly || !newExitDir.trim() || !newExitTarget}
                        onClick={() =>
                          updateRoom(activeRoom.room_id, (r) => ({
                            ...r,
                            exits: { ...r.exits, [newExitDir.trim().toLowerCase()]: newExitTarget },
                          }))
                        }
                      >
                        Add Exit
                      </button>
                    </div>
                    <ul className="drawer-list" aria-label="Room Exits">
                      {Object.entries(activeRoom.exits).map(([dir, dest]) => (
                        <li key={dir} className="mud-log-row">
                          <span>
                            <strong>{dir}</strong> → {dest}
                            {activeRoom.exit_gates[dir]?.required_item_id
                              ? ` [Gate Key: ${activeRoom.exit_gates[dir].required_item_id}]`
                              : ""}
                          </span>
                          <div className="control-inline">
                            <label htmlFor={id(`gate-key-${dir}`)}>Gate Key ({dir})</label>
                            <select
                              id={id(`gate-key-${dir}`)}
                              disabled={readOnly}
                              value={activeRoom.exit_gates[dir]?.required_item_id ?? ""}
                              onChange={(e) => {
                                const keyId = e.target.value || null;
                                updateRoom(activeRoom.room_id, (r) => {
                                  const nextGates = { ...r.exit_gates };
                                  if (!keyId) {
                                    delete nextGates[dir];
                                  } else {
                                    nextGates[dir] = {
                                      required_item_id: keyId,
                                      locked_description: "The passage is locked.",
                                      unlock_description: "You unlock the passage.",
                                    };
                                  }
                                  return { ...r, exit_gates: nextGates };
                                });
                              }}
                            >
                              <option value="">Unlocked</option>
                              {doc.items.map((it) => (
                                <option key={it.item_id} value={it.item_id}>
                                  {it.name} ({it.item_id})
                                </option>
                              ))}
                            </select>
                          </div>
                        </li>
                      ))}
                    </ul>

                    <h3>Interactive Props ({activeRoom.props.length})</h3>
                    <div className="vtt-controls-row">
                      <div className="control-inline">
                        <label htmlFor={id("new-prop")}>New Prop Name</label>
                        <input
                          id={id("new-prop")}
                          type="text"
                          disabled={readOnly}
                          value={newPropName}
                          onChange={(e) => setNewPropName(e.target.value)}
                        />
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly || !newPropName.trim()}
                        onClick={() => {
                          const pid = slugify(newPropName, `prop_${activeRoom.props.length + 1}`);
                          const prop: EditableProp = {
                            prop_id: pid,
                            name: newPropName.trim(),
                            short_description: newPropName.trim(),
                            examine_text: `You examine ${newPropName.trim()}.`,
                            search_text: `You search ${newPropName.trim()}.`,
                            check_action_id: null,
                            reveals_item_id: null,
                            grants_flag: null,
                            one_time: true,
                          };
                          updateRoom(activeRoom.room_id, (r) => ({
                            ...r,
                            props: [...r.props, prop],
                          }));
                          setNewPropName("");
                        }}
                      >
                        Add Prop
                      </button>
                    </div>
                    <ul className="drawer-list" aria-label="Room Props">
                      {activeRoom.props.map((pr) => (
                        <li key={pr.prop_id} className="mud-log-row">
                          <span>
                            <strong>{pr.name}</strong> ({pr.prop_id})
                          </span>
                          <div className="control-inline">
                            <label htmlFor={id(`prop-act-${pr.prop_id}`)}>
                              Check ({pr.prop_id})
                            </label>
                            <select
                              id={id(`prop-act-${pr.prop_id}`)}
                              disabled={readOnly}
                              value={pr.check_action_id ?? ""}
                              onChange={(e) =>
                                updateRoom(activeRoom.room_id, (r) => ({
                                  ...r,
                                  props: r.props.map((x) =>
                                    x.prop_id === pr.prop_id
                                      ? { ...x, check_action_id: e.target.value || null }
                                      : x,
                                  ),
                                }))
                              }
                            >
                              <option value="">Auto</option>
                              {(rsCtx?.actions ?? []).map((a) => (
                                <option key={a.action_id} value={a.action_id}>
                                  {a.action_id}
                                </option>
                              ))}
                            </select>
                          </div>
                        </li>
                      ))}
                    </ul>

                    <h3>2.5D VTT Tactical Stage</h3>
                    <div className="vtt-controls-row">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly}
                        onClick={() =>
                          updateRoom(activeRoom.room_id, (r) => ({
                            ...r,
                            vtt_map: r.vtt_map
                              ? null
                              : ({
                                  scene_id: `scene_${r.room_id}`,
                                  room_id: r.room_id,
                                  floor_id: `floor_${r.floor_index}`,
                                  scale: {
                                    topology: "square",
                                    diagonal_metric: "chebyshev",
                                    cell_distance: 5,
                                    distance_unit: "ft",
                                    scale_preset: "skirmish",
                                    width_cells: 10,
                                    height_cells: 10,
                                  },
                                  cell_elevations: {},
                                  difficult_cells: [],
                                  walls: [],
                                  lights: [],
                                } satisfies EditableVttMap),
                          }))
                        }
                      >
                        {activeRoom.vtt_map ? "Disable 2.5D VTT Map" : "Enable 2.5D VTT Map"}
                      </button>
                      {activeRoom.vtt_map && (
                        <>
                          <span className="status-pill" data-testid="vtt-stage-badge">
                            {activeRoom.vtt_map.scale.width_cells}x
                            {activeRoom.vtt_map.scale.height_cells}{" "}
                            {activeRoom.vtt_map.scale.topology} ·{" "}
                            {activeRoom.vtt_map.walls.length} walls ·{" "}
                            {activeRoom.vtt_map.lights.length} lights
                          </span>
                          <div className="control-inline">
                            <label htmlFor={id("vtt-w")}>Width</label>
                            <input
                              id={id("vtt-w")}
                              type="number"
                              min={4}
                              max={40}
                              disabled={readOnly}
                              value={activeRoom.vtt_map.scale.width_cells}
                              onChange={(e) =>
                                updateRoom(activeRoom.room_id, (r) =>
                                  r.vtt_map
                                    ? {
                                        ...r,
                                        vtt_map: {
                                          ...r.vtt_map,
                                          scale: {
                                            ...r.vtt_map.scale,
                                            width_cells: Number(e.target.value) || 10,
                                          },
                                        },
                                      }
                                    : r,
                                )
                              }
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("vtt-h")}>Height</label>
                            <input
                              id={id("vtt-h")}
                              type="number"
                              min={4}
                              max={40}
                              disabled={readOnly}
                              value={activeRoom.vtt_map.scale.height_cells}
                              onChange={(e) =>
                                updateRoom(activeRoom.room_id, (r) =>
                                  r.vtt_map
                                    ? {
                                        ...r,
                                        vtt_map: {
                                          ...r.vtt_map,
                                          scale: {
                                            ...r.vtt_map.scale,
                                            height_cells: Number(e.target.value) || 10,
                                          },
                                        },
                                      }
                                    : r,
                                )
                              }
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("wall-x1")}>Wall x1</label>
                            <input
                              id={id("wall-x1")}
                              type="number"
                              value={wallX1}
                              onChange={(e) => setWallX1(e.target.value)}
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("wall-y1")}>Wall y1</label>
                            <input
                              id={id("wall-y1")}
                              type="number"
                              value={wallY1}
                              onChange={(e) => setWallY1(e.target.value)}
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("wall-x2")}>Wall x2</label>
                            <input
                              id={id("wall-x2")}
                              type="number"
                              value={wallX2}
                              onChange={(e) => setWallX2(e.target.value)}
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("wall-y2")}>Wall y2</label>
                            <input
                              id={id("wall-y2")}
                              type="number"
                              value={wallY2}
                              onChange={(e) => setWallY2(e.target.value)}
                            />
                          </div>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={readOnly}
                            onClick={() =>
                              updateRoom(activeRoom.room_id, (r) =>
                                r.vtt_map
                                  ? {
                                      ...r,
                                      vtt_map: {
                                        ...r.vtt_map,
                                        walls: [
                                          ...r.vtt_map.walls,
                                          {
                                            wall_id: `wall_${r.vtt_map.walls.length + 1}`,
                                            x1: Number(wallX1) || 0,
                                            y1: Number(wallY1) || 0,
                                            x2: Number(wallX2) || 4,
                                            y2: Number(wallY2) || 0,
                                            movement_block: "normal",
                                            sight_block: "normal",
                                            light_block: true,
                                          },
                                        ],
                                      },
                                    }
                                  : r,
                              )
                            }
                          >
                            Add Wall Segment
                          </button>
                          <div className="control-inline">
                            <label htmlFor={id("light-x")}>Light x</label>
                            <input
                              id={id("light-x")}
                              type="number"
                              value={lightX}
                              onChange={(e) => setLightX(e.target.value)}
                            />
                          </div>
                          <div className="control-inline">
                            <label htmlFor={id("light-y")}>Light y</label>
                            <input
                              id={id("light-y")}
                              type="number"
                              value={lightY}
                              onChange={(e) => setLightY(e.target.value)}
                            />
                          </div>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={readOnly}
                            onClick={() =>
                              updateRoom(activeRoom.room_id, (r) =>
                                r.vtt_map
                                  ? {
                                      ...r,
                                      vtt_map: {
                                        ...r.vtt_map,
                                        lights: [
                                          ...r.vtt_map.lights,
                                          {
                                            light_id: `light_${r.vtt_map.lights.length + 1}`,
                                            x: Number(lightX) || 3,
                                            y: Number(lightY) || 3,
                                            bright_radius_cells: 4,
                                            dim_radius_cells: 6,
                                            enabled: true,
                                          },
                                        ],
                                      },
                                    }
                                  : r,
                              )
                            }
                          >
                            Add Light Source
                          </button>
                        </>
                      )}
                    </div>
                  </>
                )}
              </div>
            );
          }

          if (tabId === "cast_items") {
            return (
              <div className="drawer-section">
                <h3>Clone from Ruleset Compendium</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("comp-cat")}>Category</label>
                    <select
                      id={id("comp-cat")}
                      value={compCategory}
                      onChange={(e) => setCompCategory(e.target.value as "creature" | "item")}
                    >
                      <option value="creature">Creatures / Adversaries</option>
                      <option value="item">Items / Equipment</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("comp-q")}>Search Compendium</label>
                    <input
                      id={id("comp-q")}
                      type="text"
                      value={compQuery}
                      onChange={(e) => setCompQuery(e.target.value)}
                      placeholder="Filter by keyword"
                    />
                  </div>
                </div>
                {(rsCtx?.compendium_entries ?? []).length > 0 && (
                  <ul className="drawer-list" aria-label="Compendium Results">
                    {(rsCtx?.compendium_entries ?? []).slice(0, 6).map((ce) => (
                      <li key={ce.entry_id} className="mud-log-row">
                        <span>
                          <strong>{ce.name}</strong> ({ce.category}) — {ce.summary.slice(0, 80)}
                        </span>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={readOnly}
                          onClick={() => {
                            if (ce.category === "item") {
                              const iid = slugify(ce.name, ce.entry_id);
                              setDoc((p) => ({
                                ...p,
                                items: [
                                  ...p.items,
                                  {
                                    item_id: iid,
                                    name: ce.name,
                                    description: ce.summary || ce.name,
                                    room_id: activeRoom?.room_id ?? p.start_room_id,
                                  },
                                ],
                              }));
                            } else {
                              const eid = slugify(ce.name, ce.entry_id);
                              setDoc((p) => ({
                                ...p,
                                npcs: [
                                  ...p.npcs,
                                  {
                                    entity_id: eid,
                                    name: ce.name,
                                    room_id: activeRoom?.room_id ?? p.start_room_id,
                                    role: "hostile",
                                    description: ce.summary || ce.name,
                                    greeting: `${ce.name} notices you.`,
                                    retaliates_on_attack: true,
                                    topics: [],
                                  },
                                ],
                              }));
                              setSelNpcId(eid);
                            }
                            setStatusMsg(`Cloned '${ce.name}' from compendium.`);
                          }}
                        >
                          Clone {ce.name}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                <h3>Adventure Items ({doc.items.length})</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("new-item")}>New Item Name</label>
                    <input
                      id={id("new-item")}
                      type="text"
                      disabled={readOnly}
                      value={newItemName}
                      onChange={(e) => setNewItemName(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !newItemName.trim()}
                    onClick={() => {
                      const iid = slugify(newItemName, `item_${doc.items.length + 1}`);
                      setDoc((p) => ({
                        ...p,
                        items: [
                          ...p.items,
                          {
                            item_id: iid,
                            name: newItemName.trim(),
                            description: newItemName.trim(),
                            room_id: activeRoom?.room_id ?? p.start_room_id,
                          },
                        ],
                      }));
                      setNewItemName("");
                    }}
                  >
                    Add Item
                  </button>
                </div>
                <ul className="drawer-list" aria-label="Adventure Items">
                  {doc.items.map((it) => (
                    <li key={it.item_id} className="mud-log-row">
                      <span>
                        <strong>{it.name}</strong> ({it.item_id}) · Room: {it.room_id ?? "none"}
                      </span>
                      <div className="control-inline">
                        <label htmlFor={id(`it-room-${it.item_id}`)}>Room ({it.item_id})</label>
                        <select
                          id={id(`it-room-${it.item_id}`)}
                          disabled={readOnly}
                          value={it.room_id ?? ""}
                          onChange={(e) =>
                            updateItem(it.item_id, (x) => ({
                              ...x,
                              room_id: e.target.value || null,
                            }))
                          }
                        >
                          <option value="">Held / Hidden</option>
                          {doc.rooms.map((r) => (
                            <option key={r.room_id} value={r.room_id}>
                              {r.name}
                            </option>
                          ))}
                        </select>
                      </div>
                    </li>
                  ))}
                </ul>

                <h3>NPCs, Companions &amp; Encounters ({doc.npcs.length})</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("new-npc")}>New NPC Name</label>
                    <input
                      id={id("new-npc")}
                      type="text"
                      disabled={readOnly}
                      value={newNpcName}
                      onChange={(e) => setNewNpcName(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={readOnly || !newNpcName.trim()}
                    onClick={() => {
                      const eid = slugify(newNpcName, `npc_${doc.npcs.length + 1}`);
                      setDoc((p) => ({
                        ...p,
                        npcs: [
                          ...p.npcs,
                          {
                            entity_id: eid,
                            name: newNpcName.trim(),
                            room_id: activeRoom?.room_id ?? p.start_room_id,
                            role: "neutral",
                            description: newNpcName.trim(),
                            greeting: `${newNpcName.trim()} greets you.`,
                            topics: [],
                          },
                        ],
                      }));
                      setSelNpcId(eid);
                      setNewNpcName("");
                    }}
                  >
                    Add NPC
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !onLibraryRpc}
                    onClick={async () => {
                      if (!onLibraryRpc) return;
                      const hostiles = doc.npcs.filter(
                        (n) => n.role === "hostile" || n.role === "boss",
                      );
                      const res = await onLibraryRpc<{ summary?: string }>(
                        "adventure.estimate_threat",
                        {
                          ruleset_id: doc.ruleset_id,
                          party_size: 2,
                          adversaries: hostiles.map((h) => ({
                            count: 1,
                            threat_rating: h.role === "boss" ? 1.5 : 1.0,
                            pool_value: Object.values(h.pool_overrides ?? {})[0] ?? 12,
                          })),
                        },
                      );
                      setThreatSummary(res.summary ?? "Threat estimated.");
                    }}
                  >
                    Estimate Encounter Threat
                  </button>
                </div>
                {threatSummary && (
                  <p role="status" data-testid="adv-threat-summary">
                    {threatSummary}
                  </p>
                )}

                {activeNpc && (
                  <div className="vtt-tool-subpanel">
                    <div className="vtt-controls-row">
                      <div className="control-inline">
                        <label htmlFor={id("sel-npc")}>Edit NPC</label>
                        <select
                          id={id("sel-npc")}
                          value={activeNpc.entity_id}
                          onChange={(e) => setSelNpcId(e.target.value)}
                        >
                          {doc.npcs.map((n) => (
                            <option key={n.entity_id} value={n.entity_id}>
                              {n.name} ({n.role})
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("npc-role")}>Role</label>
                        <select
                          id={id("npc-role")}
                          disabled={readOnly}
                          value={activeNpc.role}
                          onChange={(e) =>
                            updateNpc(activeNpc.entity_id, (n) => ({
                              ...n,
                              role: e.target.value as EditableNpc["role"],
                            }))
                          }
                        >
                          <option value="companion">Companion</option>
                          <option value="neutral">Neutral</option>
                          <option value="hostile">Hostile</option>
                          <option value="boss">Boss</option>
                        </select>
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("npc-room")}>Room</label>
                        <select
                          id={id("npc-room")}
                          disabled={readOnly}
                          value={activeNpc.room_id}
                          onChange={(e) =>
                            updateNpc(activeNpc.entity_id, (n) => ({
                              ...n,
                              room_id: e.target.value,
                            }))
                          }
                        >
                          {doc.rooms.map((r) => (
                            <option key={r.room_id} value={r.room_id}>
                              {r.name}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                    <div className="vtt-controls-row">
                      <div className="control-inline">
                        <label htmlFor={id("topic-kw")}>Topic Keyword</label>
                        <input
                          id={id("topic-kw")}
                          type="text"
                          disabled={readOnly}
                          value={newTopicKeyword}
                          onChange={(e) => setNewTopicKeyword(e.target.value)}
                        />
                      </div>
                      <div className="control-inline">
                        <label htmlFor={id("topic-resp")}>Topic Response</label>
                        <input
                          id={id("topic-resp")}
                          type="text"
                          disabled={readOnly}
                          value={newTopicResponse}
                          onChange={(e) => setNewTopicResponse(e.target.value)}
                        />
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly || !newTopicKeyword.trim() || !newTopicResponse.trim()}
                        onClick={() => {
                          const tid = slugify(newTopicKeyword, "topic");
                          updateNpc(activeNpc.entity_id, (n) => ({
                            ...n,
                            topics: [
                              ...n.topics,
                              {
                                topic_id: tid,
                                keywords: [newTopicKeyword.trim().toLowerCase()],
                                min_disposition_tier: "neutral",
                                response: newTopicResponse.trim(),
                              },
                            ],
                          }));
                          setNewTopicKeyword("");
                          setNewTopicResponse("");
                        }}
                      >
                        Add Dialogue Topic
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          }

          return (
            <div className="drawer-section">
              <h3>Branching Quest Graphs ({doc.quest_graphs.length})</h3>
              <div className="vtt-controls-row">
                <div className="control-inline">
                  <label htmlFor={id("new-quest")}>New Quest Title</label>
                  <input
                    id={id("new-quest")}
                    type="text"
                    disabled={readOnly}
                    value={newQuestTitle}
                    onChange={(e) => setNewQuestTitle(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={readOnly || !newQuestTitle.trim()}
                  onClick={() => {
                    const qid = slugify(newQuestTitle, `quest_${doc.quest_graphs.length + 1}`);
                    const qg: EditableQuestGraph = {
                      quest_id: qid,
                      title: newQuestTitle.trim(),
                      current_stage_id: "stage_1",
                      stages: {
                        stage_1: {
                          stage_id: "stage_1",
                          title: "Opening Lead",
                          player_summary: newQuestTitle.trim(),
                          objectives: [],
                        },
                      },
                    };
                    setDoc((p) => ({ ...p, quest_graphs: [...p.quest_graphs, qg] }));
                    setSelQuestId(qid);
                    setNewQuestTitle("");
                  }}
                >
                  Add Quest Graph
                </button>
              </div>
              {activeQuest && (
                <div className="vtt-tool-subpanel">
                  <strong>
                    {activeQuest.title} ({Object.keys(activeQuest.stages).length} stage(s))
                  </strong>
                  <div className="vtt-controls-row">
                    <div className="control-inline">
                      <label htmlFor={id("new-stage")}>New Stage Title</label>
                      <input
                        id={id("new-stage")}
                        type="text"
                        disabled={readOnly}
                        value={newStageTitle}
                        onChange={(e) => setNewStageTitle(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={readOnly || !newStageTitle.trim()}
                      onClick={() => {
                        const sid = slugify(
                          newStageTitle,
                          `stage_${Object.keys(activeQuest.stages).length + 1}`,
                        );
                        setDoc((p) => ({
                          ...p,
                          quest_graphs: p.quest_graphs.map((q) =>
                            q.quest_id === activeQuest.quest_id
                              ? {
                                  ...q,
                                  stages: {
                                    ...q.stages,
                                    [sid]: {
                                      stage_id: sid,
                                      title: newStageTitle.trim(),
                                      objectives: [],
                                    },
                                  },
                                }
                              : q,
                          ),
                        }));
                        setNewStageTitle("");
                      }}
                    >
                      Add Quest Stage
                    </button>
                  </div>
                </div>
              )}

              <h3>Multi-Revelation 3-Clue Matrix ({revList.length} revelation(s))</h3>
              <div className="vtt-controls-row">
                <div className="control-inline">
                  <label htmlFor={id("new-rev")}>New Revelation Title</label>
                  <input
                    id={id("new-rev")}
                    type="text"
                    disabled={readOnly}
                    value={newRevTitle}
                    onChange={(e) => setNewRevTitle(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly || !newRevTitle.trim()}
                  onClick={() => {
                    const rid = slugify(newRevTitle, `rev_${revList.length + 1}`);
                    setDoc((p) => {
                      const mat = p.clue_matrix ?? {
                        matrix_id: "main_matrix",
                        title: "Investigation Matrix",
                        revelations: {},
                      };
                      return {
                        ...p,
                        clue_matrix: {
                          ...mat,
                          revelations: {
                            ...mat.revelations,
                            [rid]: {
                              revelation_id: rid,
                              title: newRevTitle.trim(),
                              clue_sources: [],
                            },
                          },
                        },
                      };
                    });
                    setSelRevId(rid);
                    setNewRevTitle("");
                  }}
                >
                  Add Revelation
                </button>
              </div>
              {revList.map((rev) => (
                <div key={rev.revelation_id} className="vtt-tool-subpanel">
                  <strong>
                    {rev.title} ({rev.clue_sources.length}/3 clue sources)
                    {rev.clue_sources.length < 3 ? " — needs more clues" : ""}
                  </strong>
                  <ul className="drawer-list" aria-label={`Clues for ${rev.title}`}>
                    {rev.clue_sources.map((src) => (
                      <li key={src.source_id} className="mud-log-row">
                        [{src.kind}] {src.label}
                        {src.target_id ? ` -> ${src.target_id}` : ""}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
              {activeRev && (
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={id("sel-rev")}>Target Revelation</label>
                    <select
                      id={id("sel-rev")}
                      value={activeRev.revelation_id}
                      onChange={(e) => setSelRevId(e.target.value)}
                    >
                      {revList.map((rv) => (
                        <option key={rv.revelation_id} value={rv.revelation_id}>
                          {rv.title}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("clue-kind")}>Clue Kind</label>
                    <select
                      id={id("clue-kind")}
                      value={newClueKind}
                      onChange={(e) =>
                        setNewClueKind(e.target.value as typeof newClueKind)
                      }
                    >
                      <option value="room_prop">Room Prop</option>
                      <option value="npc_dialogue">NPC Dialogue</option>
                      <option value="item">Item</option>
                      <option value="handout">Handout</option>
                      <option value="rumor">Rumor</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("clue-lbl")}>Clue Label</label>
                    <input
                      id={id("clue-lbl")}
                      type="text"
                      value={newClueLabel}
                      onChange={(e) => setNewClueLabel(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={id("clue-tgt")}>Target ID</label>
                    <input
                      id={id("clue-tgt")}
                      type="text"
                      value={newClueTarget}
                      onChange={(e) => setNewClueTarget(e.target.value)}
                    />
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={readOnly || !newClueLabel.trim()}
                    onClick={() => {
                      const sid = slugify(newClueLabel, `clue_${Date.now()}`);
                      setDoc((p) => {
                        if (!p.clue_matrix) return p;
                        const cur = p.clue_matrix.revelations[activeRev.revelation_id];
                        if (!cur) return p;
                        return {
                          ...p,
                          clue_matrix: {
                            ...p.clue_matrix,
                            revelations: {
                              ...p.clue_matrix.revelations,
                              [activeRev.revelation_id]: {
                                ...cur,
                                clue_sources: [
                                  ...cur.clue_sources,
                                  {
                                    source_id: sid,
                                    kind: newClueKind,
                                    label: newClueLabel.trim(),
                                    target_id: newClueTarget.trim() || null,
                                  },
                                ],
                              },
                            },
                          },
                        };
                      });
                      setNewClueLabel("");
                      setNewClueTarget("");
                    }}
                  >
                    Add Clue Source
                  </button>
                </div>
              )}

              <h3>Fronts ({doc.fronts.length}), Episodes ({doc.episodes.length}) &amp; Handouts ({doc.handouts.length})</h3>
              <div className="vtt-controls-row">
                <div className="control-inline">
                  <label htmlFor={id("new-front")}>Front Title</label>
                  <input
                    id={id("new-front")}
                    type="text"
                    value={newFrontTitle}
                    onChange={(e) => setNewFrontTitle(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly || !newFrontTitle.trim()}
                  onClick={() => {
                    const fid = slugify(newFrontTitle, `front_${doc.fronts.length + 1}`);
                    setDoc((p) => ({
                      ...p,
                      fronts: [
                        ...p.fronts,
                        {
                          front_id: fid,
                          title: newFrontTitle.trim(),
                          segments: 6,
                          impending_doom: "Escalating threat.",
                        },
                      ],
                    }));
                    setNewFrontTitle("");
                  }}
                >
                  Add Front
                </button>
                <div className="control-inline">
                  <label htmlFor={id("new-ep")}>Episode Title</label>
                  <input
                    id={id("new-ep")}
                    type="text"
                    value={newEpTitle}
                    onChange={(e) => setNewEpTitle(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly || !newEpTitle.trim()}
                  onClick={() => {
                    const eid = slugify(newEpTitle, `ep_${doc.episodes.length + 1}`);
                    setDoc((p) => ({
                      ...p,
                      episodes: [
                        ...p.episodes,
                        {
                          episode_id: eid,
                          title: newEpTitle.trim(),
                          target_turns: 40,
                        },
                      ],
                    }));
                    setNewEpTitle("");
                  }}
                >
                  Add Episode
                </button>
                <div className="control-inline">
                  <label htmlFor={id("new-ho")}>Handout Title</label>
                  <input
                    id={id("new-ho")}
                    type="text"
                    value={newHandoutTitle}
                    onChange={(e) => setNewHandoutTitle(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly || !newHandoutTitle.trim()}
                  onClick={() => {
                    const hid = slugify(newHandoutTitle, `handout_${doc.handouts.length + 1}`);
                    setDoc((p) => ({
                      ...p,
                      handouts: [
                        ...p.handouts,
                        {
                          handout_id: hid,
                          title: newHandoutTitle.trim(),
                          markdown_body: `Notes for ${newHandoutTitle.trim()}.`,
                          discovered_all_party: false,
                        },
                      ],
                    }));
                    setNewHandoutTitle("");
                  }}
                >
                  Add Handout
                </button>
              </div>
            </div>
          );
        }}
      />
    </section>
  );
}
