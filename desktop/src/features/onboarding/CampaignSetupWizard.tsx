import { useEffect, useId, useRef, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import type { GpuCheckResult } from "../../services/types.ts";

export interface OnboardingConfig {
  playMode: "solo" | "gmless_coop" | "hosted_multiplayer" | "headless_remote";
  hardwareTier: "tier_a" | "tier_b" | "tier_c";
  rulesetId: string;
  moduleProfile: "minimal" | "classic_tabletop" | "full_simulation" | "custom";
  paradigm: "serialized_epic" | "episodic" | "west_marches";
  worldStarter: string;
  contentRating: "everyone" | "teen" | "mature" | "custom";
  lines: string[];
  characterName: string;
}

const DEFAULT_CONFIG: OnboardingConfig = {
  playMode: "solo",
  hardwareTier: "tier_a",
  rulesetId: "",
  moduleProfile: "classic_tabletop",
  paradigm: "serialized_epic",
  worldStarter: "blank_sandbox",
  contentRating: "teen",
  lines: [],
  characterName: "Traveler",
};

const DEFAULT_WORLD_STARTERS: readonly { id: string; label: string }[] = [
  { id: "blank_sandbox", label: "Blank Sandbox" },
];

const TRIGGER_OPTIONS = ["Arachnophobia", "Body Horror", "Claustrophobia"] as const;

export function CampaignSetupWizard({
  open,
  availableRulesets,
  worldStarters,
  gpuInfo,
  onRunGpuCheck,
  onTestProvider,
  onOpenCharacterBuilder,
  hasSidecarBridge = false,
  isConnected = false,
  onComplete,
  onClose,
}: {
  open: boolean;
  availableRulesets?: readonly { package_id: string; name: string }[];
  worldStarters?: readonly { id: string; label: string }[];
  gpuInfo?: GpuCheckResult | null;
  onRunGpuCheck?: () => Promise<void>;
  onTestProvider?: (tier: OnboardingConfig["hardwareTier"]) => Promise<string>;
  onOpenCharacterBuilder?: () => void;
  hasSidecarBridge?: boolean;
  isConnected?: boolean;
  onComplete: (config: OnboardingConfig) => void;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const titleId = useId();
  const playModeId = useId();
  const tierId = useId();
  const rulesetId = useId();
  const profileId = useId();
  const paradigmId = useId();
  const worldId = useId();
  const ratingId = useId();
  const charNameId = useId();

  const { announce } = useAccessibility();
  const [step, setStep] = useState(1);
  const [config, setConfig] = useState<OnboardingConfig>(DEFAULT_CONFIG);
  const [pingStatus, setPingStatus] = useState("");
  const [showTutorial, setShowTutorial] = useState(false);

  const gpuReport = gpuInfo?.gpu_report as
    | { vram_gb_estimate?: number; total_vram_gb?: number; recommended_ollama_model?: string }
    | undefined;
  const totalVramGb = Number(gpuReport?.vram_gb_estimate ?? gpuReport?.total_vram_gb ?? 0);
  const recommendedOllamaModel =
    gpuReport?.recommended_ollama_model ??
    (totalVramGb >= 16 ? "qwen2.5:14b" : totalVramGb >= 8 ? "qwen2.5:7b" : "llama3.2:3b");

  useEffect(() => {
    if (availableRulesets && availableRulesets.length > 0 && !config.rulesetId) {
      setConfig((prev) =>
        prev.rulesetId ? prev : { ...prev, rulesetId: availableRulesets[0].package_id },
      );
    }
  }, [availableRulesets, config.rulesetId]);

  useEffect(() => {
    if (open && step === 2 && isConnected && onRunGpuCheck) {
      void Promise.resolve(onRunGpuCheck()).catch(() => undefined);
    }
  }, [open, step, isConnected, onRunGpuCheck]);

  useEffect(() => {
    const hwTier = gpuInfo?.allocation_plan?.hardware_tier;
    if (!hwTier) return;
    if (hwTier.startsWith("tier_b")) {
      setConfig((prev) =>
        prev.hardwareTier === "tier_a" ? { ...prev, hardwareTier: "tier_b" } : prev,
      );
    }
  }, [gpuInfo]);

  const starterOptions =
    worldStarters && worldStarters.length > 0 ? worldStarters : DEFAULT_WORLD_STARTERS;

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

  function finish(chosen: OnboardingConfig) {
    onComplete(chosen);
    announce(`Launched ${chosen.worldStarter} in ${chosen.hardwareTier} mode`);
    onClose();
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      className="a11y-dialog"
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onClose();
      }}
    >
      <div className="a11y-dialog-body">
        <header className="a11y-dialog-header">
          <h1 id={titleId}>Campaign Setup Wizard (Step {step} of 5)</h1>
          <div className="header-controls">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => finish(config)}
            >
              Quick Launch
            </button>
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Close
            </button>
          </div>
        </header>

        <progress value={step} max={5} aria-label="Onboarding setup progress" />

        {step === 1 && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={playModeId}>1. Select Play Mode</label>
              <select
                id={playModeId}
                value={config.playMode}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    playMode: e.target.value as OnboardingConfig["playMode"],
                  }))
                }
              >
                <option value="solo">Solo Play (Oracle &amp; Director)</option>
                <option value="gmless_coop">GMless Co-Op (Spoiler-Shielded)</option>
                <option value="hosted_multiplayer">Private Hosted Multiplayer</option>
                <option value="headless_remote">Connect to Remote / Headless Server</option>
              </select>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={tierId}>2. AI &amp; Hardware Capability Tier</label>
              <select
                id={tierId}
                value={config.hardwareTier}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    hardwareTier: e.target.value as OnboardingConfig["hardwareTier"],
                  }))
                }
              >
                <option value="tier_a">Play Without AI (Tier A — 100% Deterministic)</option>
                <option value="tier_b">Local AI via Ollama (Tier B — 7–14B Reference)</option>
                <option value="tier_c">Cloud API (Tier C — Budget Capped)</option>
              </select>
            </div>
            <div className="vtt-badge-row">
              {gpuInfo && (
                <span className="status-pill">
                  Detected Tier: {gpuInfo.allocation_plan.hardware_tier}
                  {gpuInfo.gpu_report.gpu_names?.length
                    ? ` (${gpuInfo.gpu_report.gpu_names[0]})`
                    : ""}
                </span>
              )}
              {onRunGpuCheck && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void Promise.resolve(onRunGpuCheck()).catch(() => undefined)}
                >
                  Detect GPU Tier
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                onClick={async () => {
                  if (config.hardwareTier === "tier_a") {
                    setPingStatus("Tier A Zero-AI mode active (no external ping needed).");
                    return;
                  }
                  if (onTestProvider) {
                    try {
                      const msg = await onTestProvider(config.hardwareTier);
                      setPingStatus(msg);
                    } catch (err) {
                      setPingStatus(err instanceof Error ? err.message : String(err));
                    }
                    return;
                  }
                  setPingStatus(`Provider ping check ready for ${config.hardwareTier}.`);
                }}
              >
                Test Provider Ping
              </button>
              <span className="status-pill" data-testid="ollama-model-recommendation">
                Recommended Ollama Model: {recommendedOllamaModel}
              </span>
            </div>
            {pingStatus && (
              <p role="status" data-testid="provider-ping-status">
                {pingStatus}
              </p>
            )}
            {!isConnected && hasSidecarBridge && (
              <p className="vtt-muted-note">
                Offline Electron mode: launching will auto-start the bundled Python sidecar.
              </p>
            )}
          </div>
        )}

        {step === 3 && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={rulesetId}>3a. Showcase or Custom Ruleset</label>
              <select
                id={rulesetId}
                value={config.rulesetId}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    rulesetId: e.target.value,
                  }))
                }
              >
                {availableRulesets && availableRulesets.length > 0 ? (
                  availableRulesets.map((rs) => (
                    <option key={rs.package_id} value={rs.package_id}>
                      {rs.name}
                    </option>
                  ))
                ) : (
                  <option value="">Select or import a ruleset...</option>
                )}
              </select>
            </div>
            <div className="field-group">
              <label htmlFor={profileId}>3b. Module Profile</label>
              <select
                id={profileId}
                value={config.moduleProfile}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    moduleProfile: e.target.value as OnboardingConfig["moduleProfile"],
                  }))
                }
              >
                <option value="minimal">Minimal</option>
                <option value="classic_tabletop">Classic Tabletop</option>
                <option value="full_simulation">Full Simulation</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            <div className="field-group">
              <label htmlFor={paradigmId}>3c. Campaign Paradigm</label>
              <select
                id={paradigmId}
                value={config.paradigm}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    paradigm: e.target.value as OnboardingConfig["paradigm"],
                  }))
                }
              >
                <option value="serialized_epic">Serialized Epic</option>
                <option value="episodic">Episodic</option>
                <option value="west_marches">West Marches</option>
              </select>
            </div>
          </div>
        )}

        {step === 4 && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={worldId}>4a. Starter Adventure / World Template</label>
              <select
                id={worldId}
                value={config.worldStarter}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    worldStarter: e.target.value as OnboardingConfig["worldStarter"],
                  }))
                }
              >
                {starterOptions.map((st) => (
                  <option key={st.id} value={st.id}>
                    {st.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="field-group">
              <label htmlFor={ratingId}>4b. Content Rating Matrix</label>
              <select
                id={ratingId}
                value={config.contentRating}
                onChange={(e) =>
                  setConfig((prev) => ({
                    ...prev,
                    contentRating: e.target.value as OnboardingConfig["contentRating"],
                  }))
                }
              >
                <option value="everyone">Everyone (E / Family)</option>
                <option value="teen">Teen (T / PG-13)</option>
                <option value="mature">Mature (M / Grimdark)</option>
                <option value="custom">Custom</option>
              </select>
            </div>
            {TRIGGER_OPTIONS.map((trig) => {
              const checked = config.lines.includes(trig);
              const cid = `wiz-line-${trig}`;
              return (
                <div key={trig} className="field-check">
                  <input
                    id={cid}
                    type="checkbox"
                    checked={checked}
                    onChange={(e) => {
                      const nextLines = e.target.checked
                        ? [...config.lines, trig]
                        : config.lines.filter((l) => l !== trig);
                      setConfig((prev) => ({ ...prev, lines: nextLines }));
                    }}
                  />
                  <label htmlFor={cid}>Hard Line: {trig}</label>
                </div>
              );
            })}
          </div>
        )}

        {step === 5 && (
          <div className="a11y-field-grid">
            <div className="field-group">
              <label htmlFor={charNameId}>5. Lead Character Name</label>
              <input
                id={charNameId}
                type="text"
                value={config.characterName}
                onChange={(e) =>
                  setConfig((prev) => ({ ...prev, characterName: e.target.value }))
                }
              />
            </div>
            <div className="panel">
              <p>
                Ready to launch <strong>{config.characterName || "Traveler"}</strong> in{" "}
                <strong>{config.worldStarter}</strong> ({config.rulesetId || "unselected"} ·{" "}
                {config.hardwareTier})
              </p>
              <div className="vtt-controls-row">
                {onOpenCharacterBuilder && (
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={onOpenCharacterBuilder}
                  >
                    Open Character Builder
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-expanded={showTutorial}
                  onClick={() => setShowTutorial((v) => !v)}
                >
                  {showTutorial ? "Hide Quick-Start Tutorial" : "Interactive Quick-Start Tutorial"}
                </button>
              </div>
              {showTutorial && (
                <ul className="drawer-list" aria-label="Quick-Start Tutorial Checklist">
                  <li>1. Type <code>look</code> in the MUD Terminal to survey your starting room.</li>
                  <li>2. Open the VTT tab to inspect lighting, cover, and multi-floor walls.</li>
                  <li>3. Use the Character tab to review pools, layered gear, and capabilities.</li>
                </ul>
              )}
            </div>
          </div>
        )}

        <div className="dialog-footer-actions">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={step === 1}
            onClick={() => setStep((s) => Math.max(1, s - 1))}
          >
            Back
          </button>
          {step < 5 ? (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setStep((s) => Math.min(5, s + 1))}
            >
              Next Step
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => finish(config)}
            >
              Launch Campaign
            </button>
          )}
        </div>
      </div>
    </dialog>
  );
}
