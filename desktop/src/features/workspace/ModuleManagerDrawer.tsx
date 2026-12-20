import { useEffect, useId, useRef, useState } from "react";
import type { ModuleStatusItem } from "../../services/types.ts";

const OFFLINE_MODULES: readonly ModuleStatusItem[] = [
  {
    module_id: "gm_director",
    label: "Deterministic & AI GM Director",
    spec_section: "1.5",
    scope: "campaign",
    state: "active",
    enabled_requested: true,
    missing_primitives: [],
    missing_modules: [],
    sub_options: {},
    provides: { ui_panels: ["director_deck", "quest_tracker"] },
  },
  {
    module_id: "tactical_vtt",
    label: "Tactical 2.5D VTT & Initiative Stage",
    spec_section: "1.6",
    scope: "campaign",
    state: "active",
    enabled_requested: true,
    missing_primitives: [],
    missing_modules: [],
    sub_options: {},
    provides: { ui_panels: ["tactical_vtt_stage", "turn_order_strip"] },
  },
  {
    module_id: "covert_ops",
    label: "Covert Operations (Stealth, Theft & Disguise)",
    spec_section: "1.1.4B",
    scope: "campaign",
    state: "dormant",
    enabled_requested: true,
    missing_primitives: ["any_of(covert_stealth,covert_theft,covert_disguise)"],
    missing_modules: [],
    sub_options: {},
    provides: { ui_panels: ["awareness_indicator", "disguise_badge"] },
  },
  {
    module_id: "manual_dice_mode",
    label: "Physical Tabletop Dice Prompt Mode",
    spec_section: "1.2.4",
    scope: "player_local",
    state: "available",
    enabled_requested: false,
    missing_primitives: [],
    missing_modules: [],
    sub_options: {},
    provides: { commands: ["manual-roll"] },
  },
];

export function ModuleManagerDrawer({
  open,
  modules = OFFLINE_MODULES,
  pendingOverrides = [],
  canToggleCampaign = true,
  isAdmin = false,
  onModuleAction,
  onClose,
}: {
  open: boolean;
  modules?: readonly ModuleStatusItem[];
  pendingOverrides?: readonly Record<string, unknown>[];
  canToggleCampaign?: boolean;
  isAdmin?: boolean;
  onModuleAction?: (action: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const headingId = useId();
  const boundarySelectId = useId();
  const importProfileId = useId();
  const [boundary, setBoundary] = useState<string>("next_scene_rest_or_session");
  const [statusMessage, setStatusMessage] = useState<string>("");
  const [sandboxNote, setSandboxNote] = useState<string>("");
  const [exportedProfileJson, setExportedProfileJson] = useState<string>("");
  const [importProfileText, setImportProfileText] = useState<string>("");

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open) {
      if (!el.open) {
        if (typeof el.showModal === "function") {
          el.showModal();
        } else {
          el.setAttribute("open", "");
        }
      }
    } else if (el.open) {
      if (typeof el.close === "function") {
        el.close();
      } else {
        el.removeAttribute("open");
      }
    }
  }, [open]);

  if (!open) return null;

  async function handleToggle(mod: ModuleStatusItem) {
    if (!onModuleAction) {
      setStatusMessage(`Offline preview: ${mod.label} would toggle (${boundary}).`);
      return;
    }
    try {
      await onModuleAction("toggle", {
        module_id: mod.module_id,
        enabled: !mod.enabled_requested,
        boundary,
      });
      setStatusMessage(
        `${mod.label}: ${!mod.enabled_requested ? "enabled" : "disabled"} (${boundary}).`,
      );
    } catch (err) {
      setStatusMessage(err instanceof Error ? err.message : "Module toggle failed.");
    }
  }

  async function handleSandboxPreview(mod: ModuleStatusItem) {
    if (!onModuleAction) {
      setSandboxNote(`Offline preview: ${mod.module_id} next state evaluated without mutating registry.`);
      return;
    }
    try {
      const res = await onModuleAction("sandbox_preview", {
        module_id: mod.module_id,
        enabled: !mod.enabled_requested,
      });
      const deps = Array.isArray(res.dependent_modules) ? res.dependent_modules.join(", ") : "none";
      setSandboxNote(
        `Sandbox preview (${mod.module_id} -> ${!mod.enabled_requested ? "on" : "off"}): dependents = ${deps || "none"}.`,
      );
    } catch (err) {
      setSandboxNote(err instanceof Error ? err.message : "Sandbox preview failed.");
    }
  }

  return (
    <dialog
      ref={dialogRef}
      className="a11y-dialog"
      aria-labelledby={headingId}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <div className="a11y-dialog-header">
          <h1 id={headingId}>Module Manager &amp; Profiles (§1.0)</h1>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>

        <div className="vtt-controls-row">
          <div className="control-inline">
            <label htmlFor={boundarySelectId}>Safe Toggle Boundary</label>
            <select
              id={boundarySelectId}
              value={boundary}
              onChange={(e) => setBoundary(e.target.value)}
            >
              <option value="immediate">Immediate + Checkpoint</option>
              <option value="end_of_current_turn">End of Current Turn</option>
              <option value="next_scene_rest_or_session">Next Scene / Rest / Session</option>
            </select>
          </div>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={!isAdmin && !canToggleCampaign}
            onClick={() => {
              if (!onModuleAction) return;
              void onModuleAction("apply_profile", { profile_id: "minimal" }).then(() =>
                setStatusMessage("Applied Theater of the Mind / Minimal profile."),
              );
            }}
          >
            Preset: Minimal
          </button>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={!isAdmin && !canToggleCampaign}
            onClick={() => {
              if (!onModuleAction) return;
              void onModuleAction("apply_profile", { profile_id: "classic_tabletop" }).then(() =>
                setStatusMessage("Applied Classic Tabletop profile."),
              );
            }}
          >
            Preset: Classic Tabletop
          </button>

          <button
            type="button"
            className="btn btn-secondary"
            disabled={!isAdmin && !canToggleCampaign}
            onClick={() => {
              if (!onModuleAction) return;
              void onModuleAction("apply_profile", { profile_id: "full_simulation" }).then(() =>
                setStatusMessage("Applied Full Simulation profile."),
              );
            }}
          >
            Preset: Full Simulation
          </button>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              if (!onModuleAction) {
                setExportedProfileJson(
                  JSON.stringify(
                    {
                      profile_id: "offline_profile",
                      label: "Offline Module Profile",
                      enabled_modules: modules
                        .filter((m) => m.enabled_requested)
                        .map((m) => m.module_id),
                    },
                    null,
                    2,
                  ),
                );
                return;
              }
              void onModuleAction("export_profile", {}).then((res) => {
                setExportedProfileJson(JSON.stringify(res.profile ?? res, null, 2));
                setStatusMessage("Exported .rpgprofile bundle.");
              });
            }}
          >
            Export .rpgprofile
          </button>

          {pendingOverrides.length > 0 && isAdmin && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                if (!onModuleAction) return;
                void onModuleAction("flush_boundary", {
                  boundary: boundary === "immediate" ? "end_of_current_turn" : boundary,
                }).then(() => setStatusMessage("Flushed pending module overrides."));
              }}
            >
              Flush Pending Overrides ({pendingOverrides.length})
            </button>
          )}
        </div>

        {statusMessage && (
          <p role="status" className="vtt-status-line">
            {statusMessage}
          </p>
        )}
        {sandboxNote && (
          <p role="status" className="vtt-muted-note">
            {sandboxNote}
          </p>
        )}

        <ul className="drawer-list" aria-label="Registered Meddah Modules">
          {modules.map((mod) => {
            const isDormant = mod.state === "dormant";
            const allowed =
              mod.scope === "player_local" || isAdmin || canToggleCampaign;
            return (
              <li key={mod.module_id} className="mud-log-row">
                <div>
                  <strong>{mod.label}</strong>{" "}
                  <span className="status-pill" data-testid={`module-state-${mod.module_id}`}>
                    {mod.state}
                  </span>{" "}
                  <span className="vtt-muted-note">
                    §{mod.spec_section} · scope: {mod.scope}
                  </span>
                  {isDormant && mod.missing_primitives.length > 0 && (
                    <div className="vtt-muted-note">
                      Dormant (missing primitives: {mod.missing_primitives.join(", ")})
                    </div>
                  )}
                </div>
                <div className="vtt-badge-row">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => void handleSandboxPreview(mod)}
                  >
                    Preview {mod.module_id}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={isDormant || !allowed}
                    aria-pressed={mod.enabled_requested}
                    onClick={() => void handleToggle(mod)}
                  >
                    {mod.enabled_requested ? `Disable ${mod.module_id}` : `Enable ${mod.module_id}`}
                  </button>
                </div>
              </li>
            );
          })}
        </ul>

        <div className="a11y-field-grid">
          <div className="field-group">
            <label htmlFor={importProfileId}>Import .rpgprofile JSON</label>
            <textarea
              id={importProfileId}
              rows={3}
              value={importProfileText}
              onChange={(e) => setImportProfileText(e.target.value)}
              placeholder='{"profile_id":"custom","label":"Custom","enabled_modules":["quests"]}'
            />
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!importProfileText.trim() || (!isAdmin && !canToggleCampaign)}
            onClick={() => {
              if (!onModuleAction) return;
              void onModuleAction("import_profile", { profile: importProfileText }).then(() =>
                setStatusMessage("Imported and applied .rpgprofile bundle."),
              );
            }}
          >
            Apply Imported .rpgprofile
          </button>
        </div>

        {exportedProfileJson && (
          <pre
            className="theme-export-preview"
            role="region"
            aria-label="Exported .rpgprofile JSON"
            tabIndex={0}
          >
            <code>{exportedProfileJson}</code>
          </pre>
        )}
      </div>
    </dialog>
  );
}
