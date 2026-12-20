import { useEffect, useId, useState } from "react";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { RulesetSummary, SessionSnapshot } from "../../services/types.ts";
import { RulesetCoDesignerDrawer } from "./RulesetCoDesignerDrawer.tsx";
import { RulesetIdeToolsPanel } from "./RulesetIdeToolsPanel.tsx";
import {
  type DiscoveryCandidateItem,
  type UrlJobCaptchaState,
  UrlSubpageAndCaptchaModal,
} from "./UrlSubpageAndCaptchaModal.tsx";

const RULESET_SUBTABS = [
  { id: "ruleset", label: "Visual Ruleset & Formula Sandbox" },
  { id: "ingestion", label: "Document & URL Ingestion" },
  { id: "wizard", label: "System Wizard" },
  { id: "compendium", label: "Compendium Catalog Studio" },
  { id: "ide_tools", label: "IDE Tools, Graph & Sheet Layout" },
  { id: "commands", label: "Custom Command & Emote Studio" },
] as const;

interface CompendiumItem {
  id: string;
  name: string;
  category: string;
  actionCost: string;
  aoeShape: string;
  snippet?: string;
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

interface LiveProbeResult {
  domain_id: string;
  label: string;
  status: string;
  summary: string;
}

interface LiveStagingProposal {
  proposal_id: string;
  block_category: string;
  block_key: string;
  diff_status: string;
  decision: string;
  confidence_score?: number;
  confidence?: number;
  proposed_payload?: Record<string, unknown>;
  existing_payload?: Record<string, unknown> | null;
  source_citation?: {
    source_name?: string;
    page_number?: number | null;
    excerpt?: string;
  };
  notes?: string;
}

interface LiveStagingJob {
  job_id: string;
  source_name: string;
  status: string;
  proposals: LiveStagingProposal[];
  probe_results: LiveProbeResult[];
  warnings?: string[];
}

interface ProbabilityPointView {
  outcome_tier_id: string;
  label: string;
  probability: number;
}

export function RulesetAndCompendiumStudio({
  liveStudios,
  availableRulesets,
  readOnly = false,
  onStudioAction,
  onLibraryRpc,
  onRefreshLibrary,
}: {
  liveStudios?: SessionSnapshot["studios"] | null;
  availableRulesets?: readonly RulesetSummary[];
  readOnly?: boolean;
  onStudioAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onLibraryRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onRefreshLibrary?: () => Promise<void>;
} = {}) {
  const [subTab, setSubTab] = useState<string>("ruleset");
  const [studioError, setStudioError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);

  // Visual Ruleset Studio state
  const [selectedLibraryRulesetId, setSelectedLibraryRulesetId] = useState<string>("");
  const [rulesetName, setRulesetName] = useState("Neutral Ruleset Sandbox");
  const [diceCore, setDiceCore] = useState("1d20");
  const [stats, setStats] = useState<string[]>(["STR", "DEX", "CON", "INT", "WIS", "CHA"]);
  const [newStatName, setNewStatName] = useState("");
  const [newPropDefault, setNewPropDefault] = useState("0");
  const [formulaStr, setFormulaStr] = useState("@str_mod + @prof + 2");
  const [formulaSeed, setFormulaSeed] = useState("42");
  const [sandboxOutput, setSandboxOutput] = useState<string>("");
  const [exportedJson, setExportedJson] = useState<string | null>(null);
  const [loadedRulesetJson, setLoadedRulesetJson] = useState<Record<string, unknown> | null>(null);
  const [liveMechIds, setLiveMechIds] = useState<string[]>([]);
  const [selectedMechId, setSelectedMechId] = useState<string>("");
  const [balanceCurve, setBalanceCurve] = useState<ProbabilityPointView[] | null>(null);
  const [lintSummary, setLintSummary] = useState<string | null>(null);

  // Document & URL Ingestion + Diff Workbench state
  const [ingestSourceMode, setIngestSourceMode] = useState<"document" | "url">("document");
  const [ingestFilename, setIngestFilename] = useState("custom_rules.md");
  const [ingestText, setIngestText] = useState(
    "# Core Resolution\nRoll 2d6 + attribute against difficulty 7.\n\n| Attribute | Base |\n|---|---|\n| Resolve | 2 |\n| Agility | 1 |\n",
  );
  const [ingestBase64, setIngestBase64] = useState<string | null>(null);
  const [ingestUrl, setIngestUrl] = useState("");
  const [ingestPackageId, setIngestPackageId] = useState("custom_ingested_rules");
  const [ingestTargetRuleset, setIngestTargetRuleset] = useState("");
  const [stagingJob, setStagingJob] = useState<LiveStagingJob | null>(null);
  const [workbenchPreviewMsg, setWorkbenchPreviewMsg] = useState<string | null>(null);
  const [discoveredCandidates, setDiscoveredCandidates] = useState<DiscoveryCandidateItem[]>([]);
  const [pausedUrlJob, setPausedUrlJob] = useState<UrlJobCaptchaState | null>(null);
  const [editingPropId, setEditingPropId] = useState<string | null>(null);
  const [editingPropJson, setEditingPropJson] = useState("{}");
  const [coDesignerOpen, setCoDesignerOpen] = useState(false);
  const [spreadsheetMode, setSpreadsheetMode] = useState(false);
  const [batchCompendiumText, setBatchCompendiumText] = useState("");
  const [jitCompileOutput, setJitCompileOutput] = useState<string | null>(null);
  const [structuredSlotTag, setStructuredSlotTag] = useState("");

  // System Wizard state
  const [wizPkgId, setWizPkgId] = useState("wizard_custom_rules");
  const [wizName, setWizName] = useState("Custom Tabletop Rules");
  const [wizParadigm, setWizParadigm] = useState("tiered_2d6");
  const [wizFlowMode, setWizFlowMode] = useState("freeform");
  const [wizCreation, setWizCreation] = useState("point_buy");
  const [wizReactions, setWizReactions] = useState(false);
  const [wizForms, setWizForms] = useState(false);
  const [wizStealth, setWizStealth] = useState(false);
  const [wizTheft, setWizTheft] = useState(false);
  const [wizDisguise, setWizDisguise] = useState(false);
  const [wizOutput, setWizOutput] = useState<string | null>(null);

  // Compendium Catalog Studio state (offline sample fallback + live FTS5 when connected)
  const [compendium, setCompendium] = useState<CompendiumItem[]>([
    {
      id: "comp_ward_shield",
      name: "Ward Shield",
      category: "spell_power",
      actionCost: "1 Action",
      aoeShape: "Self / Aura",
    },
    {
      id: "comp_astrolabe_scan",
      name: "Astrolabe Scan",
      category: "action_feat",
      actionCost: "1 Action",
      aoeShape: "Cone 30ft",
    },
    {
      id: "comp_lantern_flare",
      name: "Lantern Flare",
      category: "spell_power",
      actionCost: "Bonus Action",
      aoeShape: "Sphere 15ft",
    },
  ]);
  const [compTotalCount, setCompTotalCount] = useState<number | null>(null);
  const [compSearch, setCompSearch] = useState("");
  const [compCategoryFilter, setCompCategoryFilter] = useState("");
  const [newCompName, setNewCompName] = useState("");
  const [newCompCategory, setNewCompCategory] = useState("rule_note");
  const [newCompBody, setNewCompBody] = useState("");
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
  const [cmdTestResult, setCmdTestResult] = useState<string | null>(null);

  const [emotes, setEmotes] = useState<CustomEmoteSpec[]>([
    {
      verb: "salute",
      actorTemplate: "You raise a crisp hand in greeting toward {target}.",
      targetTemplate: "{actor} renders a formal salute to you.",
      roomTemplate: "{actor} renders a formal salute to {target}.",
      valence: "respectful_greeting",
    },
  ]);
  const [emoteVerb, setEmoteVerb] = useState("flourish");
  const [emoteActor, setEmoteActor] = useState("You flourish your mantle dramatically.");
  const [emoteTarget, setEmoteTarget] = useState("{actor} flourishes their mantle toward you.");
  const [emoteRoom, setEmoteRoom] = useState("{actor} flourishes their mantle dramatically.");
  const [emoteValence, setEmoteValence] = useState("dramatic_entrance");

  const rulesetSelectId = useId();
  const rulesetNameId = useId();
  const diceCoreId = useId();
  const newStatId = useId();
  const newPropDefaultId = useId();
  const formulaId = useId();
  const seedId = useId();
  const mechSelectId = useId();
  const ingestModeId = useId();
  const ingestFileId = useId();
  const ingestPkgId = useId();
  const ingestTargetId = useId();
  const ingestTextId = useId();
  const ingestUrlId = useId();
  const wizPkgInputId = useId();
  const wizNameInputId = useId();
  const wizParadigmId = useId();
  const wizFlowId = useId();
  const wizCreationId = useId();
  const compSearchId = useId();
  const compCatFilterId = useId();
  const compNameId = useId();
  const compCatId = useId();
  const compBodyId = useId();
  const compCostId = useId();
  const compAoeId = useId();
  const cmdVerbId = useId();
  const cmdPrecondId = useId();
  const cmdCheckId = useId();
  const cmdEffectId = useId();
  const cmdScopeId = useId();
  const emoteVerbId = useId();
  const emoteValenceId = useId();
  const batchCompId = useId();
  const editBlockJsonId = useId();
  const structFieldId = useId();

  function applyLoadedRuleset(data: Record<string, unknown>) {
    const rs = (data.ruleset ?? null) as Record<string, unknown> | null;
    if (!rs) return;
    setLoadedRulesetJson(rs);
    const manifest = rs.manifest as Record<string, unknown> | undefined;
    if (manifest?.name && typeof manifest.name === "string") {
      setRulesetName(manifest.name);
    }
    const props = rs.properties as Record<string, Record<string, unknown>> | undefined;
    if (props && typeof props === "object") {
      const propKeys = Object.keys(props);
      if (propKeys.length > 0) {
        setStats(propKeys);
        const firstProp = propKeys[0];
        setFormulaStr((prev) => (prev === "@str_mod + @prof + 2" ? `@self.${firstProp}` : prev));
      }
    }
    const resolutions = rs.resolutions as Record<string, unknown> | undefined;
    if (resolutions && typeof resolutions === "object") {
      const mechs = Object.keys(resolutions);
      setLiveMechIds(mechs);
      if (mechs.length > 0) {
        setSelectedMechId((prev) => (prev && mechs.includes(prev) ? prev : mechs[0]));
      }
    }
    const lintRep = data.lint_report as
      | { is_valid?: boolean; diagnostics?: Array<{ code: string; message: string }> }
      | undefined;
    if (lintRep) {
      const diags = lintRep.diagnostics ?? [];
      setLintSummary(
        diags.length === 0
          ? "Ruleset schema valid (0 lint diagnostics)."
          : `${diags.length} diagnostic(s): ${diags.map((d) => `${d.code}: ${d.message}`).join(" | ")}`,
      );
    }
  }

  useEffect(() => {
    if (liveStudios?.ruleset_name) {
      setRulesetName(liveStudios.ruleset_name);
    }
    if (typeof liveStudios?.compendium_count === "number") {
      setCompTotalCount(liveStudios.compendium_count);
    }
    if (liveStudios?.custom_commands && Array.isArray(liveStudios.custom_commands)) {
      setCommands(
        liveStudios.custom_commands.map((c) => ({
          verb: String(c.verb ?? ""),
          preconditionAst: String(
            (c.pipeline as Record<string, unknown> | undefined)?.requires ?? "true",
          ),
          checkNote: "Pipeline",
          effectPayload: String(c.description ?? "Active"),
          scope: "campaign_overlay",
        })),
      );
    }
    if (liveStudios?.custom_emotes && Array.isArray(liveStudios.custom_emotes)) {
      setEmotes(
        liveStudios.custom_emotes.map((e) => ({
          verb: String(e.verb ?? ""),
          actorTemplate: String(e.no_target_room ?? ""),
          targetTemplate: "",
          roomTemplate: String(e.no_target_room ?? ""),
          valence: "custom",
        })),
      );
    }
  }, [liveStudios]);

  useEffect(() => {
    if (onStudioAction && subTab === "ruleset") {
      void onStudioAction("get_ruleset", {})
        .then((res) => applyLoadedRuleset(res as Record<string, unknown>))
        .catch(() => {
          // ignore initial hydration error
        });
    } else if (!onStudioAction && onLibraryRpc && subTab === "ruleset" && selectedLibraryRulesetId) {
      void onLibraryRpc("ruleset.get", { ruleset_id: selectedLibraryRulesetId })
        .then((res) => applyLoadedRuleset(res as Record<string, unknown>))
        .catch(() => {
          // ignore
        });
    }
  }, [onStudioAction, onLibraryRpc, subTab, selectedLibraryRulesetId]);

  useEffect(() => {
    if (!selectedLibraryRulesetId && availableRulesets && availableRulesets.length > 0) {
      setSelectedLibraryRulesetId(availableRulesets[0].package_id);
    }
  }, [availableRulesets, selectedLibraryRulesetId]);

  useEffect(() => {
    if (onStudioAction && subTab === "compendium") {
      void fetchLiveCompendium(compSearch, compCategoryFilter);
    }
  }, [onStudioAction, subTab]);

  async function fetchLiveCompendium(query: string, category: string) {
    if (!onStudioAction) return;
    setStudioError(null);
    try {
      const res = (await onStudioAction("compendium_search", {
        query,
        category,
        limit: 25,
      })) as {
        entries?: Array<Record<string, unknown>>;
        total_count?: number;
      };
      if (Array.isArray(res.entries)) {
        setCompendium(
          res.entries.map((e) => ({
            id: String(e.entry_id ?? ""),
            name: String(e.title ?? e.entry_id ?? ""),
            category: String(e.category ?? "rule_note"),
            actionCost: String(
              (e.structured_fields as Record<string, unknown> | undefined)?.level ??
                e.category ??
                "entry",
            ),
            aoeShape: Array.isArray(e.tags) ? e.tags.map(String).join(", ") : "",
            snippet: typeof e.snippet === "string" ? e.snippet : String(e.body ?? "").slice(0, 140),
          })),
        );
      }
      if (typeof res.total_count === "number") {
        setCompTotalCount(res.total_count);
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function runFormulaSandbox() {
    setStudioError(null);
    if (onStudioAction || onLibraryRpc) {
      try {
        const params: Record<string, unknown> = {
          formula: formulaStr,
          seed: formulaSeed,
          resolution_id: selectedMechId || undefined,
          ruleset_id: !onStudioAction ? selectedLibraryRulesetId || undefined : undefined,
        };
        const res = (
          onStudioAction
            ? await onStudioAction("evaluate_formula", params)
            : await onLibraryRpc!("ruleset.evaluate_formula", params)
        ) as {
          value?: unknown;
          explanation?: { explanation?: string };
          roll_result?: { breakdown?: string; tier_label?: string | null; tier_id?: string | null } | null;
        };
        const explText = res.explanation?.explanation ?? String(res.value ?? "");
        const rollPart = res.roll_result?.breakdown
          ? ` | Roll: ${res.roll_result.breakdown} -> ${res.roll_result.tier_label ?? res.roll_result.tier_id ?? "resolved"}`
          : "";
        setSandboxOutput(`Value: ${String(res.value)} (${explText})${rollPart}`);
      } catch (err) {
        setStudioError(err instanceof Error ? err.message : String(err));
      }
      return;
    }

    // Offline preview fallback (used when no backend session is attached)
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

  async function runBalanceSimulator() {
    setStudioError(null);
    if (!onStudioAction && !onLibraryRpc) return;
    try {
      const params: Record<string, unknown> = {
        mech_id: selectedMechId || undefined,
        ruleset_id: !onStudioAction ? selectedLibraryRulesetId || undefined : undefined,
      };
      const res = (
        onStudioAction
          ? await onStudioAction("simulate_balance", params)
          : await onLibraryRpc!("ruleset.simulate_balance", params)
      ) as {
        available_mechanisms?: string[];
        probability_curve?: {
          outcomes?: ProbabilityPointView[];
          points?: Array<{
            modifier_value: number;
            mean_total: number;
            tier_probabilities?: Record<string, number>;
          }>;
        } | null;
        lint_report?: { diagnostics?: Array<{ code: string; message: string }> };
      };
      if (Array.isArray(res.available_mechanisms)) {
        setLiveMechIds(res.available_mechanisms);
      }
      if (Array.isArray(res.probability_curve?.outcomes)) {
        setBalanceCurve(res.probability_curve.outcomes);
      } else if (Array.isArray(res.probability_curve?.points)) {
        const mapped: ProbabilityPointView[] = [];
        for (const pt of res.probability_curve.points) {
          const modLabel = pt.modifier_value >= 0 ? `+${pt.modifier_value}` : `${pt.modifier_value}`;
          const tiers = Object.entries(pt.tier_probabilities ?? {});
          if (tiers.length === 0) {
            mapped.push({
              outcome_tier_id: `mod_${pt.modifier_value}`,
              label: `Mod ${modLabel} (mean ${pt.mean_total.toFixed(1)})`,
              probability: 0,
            });
          } else {
            for (const [tierId, prob] of tiers) {
              mapped.push({
                outcome_tier_id: `mod_${pt.modifier_value}_${tierId}`,
                label: `Mod ${modLabel} · ${tierId} (mean ${pt.mean_total.toFixed(1)})`,
                probability: Number(prob),
              });
            }
          }
        }
        setBalanceCurve(mapped.length > 0 ? mapped : null);
      } else {
        setBalanceCurve(null);
      }
      if (res.lint_report) {
        const diags = res.lint_report.diagnostics ?? [];
        setLintSummary(
          diags.length === 0
            ? "Ruleset lint: 0 diagnostics."
            : `${diags.length} diagnostic(s): ${diags.map((d) => `${d.code}: ${d.message}`).join(" | ")}`,
        );
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleAddProperty() {
    const clean = newStatName.trim().toLowerCase().replace(/\s+/g, "_");
    if (!clean) return;
    setStudioError(null);
    if (onStudioAction) {
      try {
        const res = (await onStudioAction("update_ruleset_property", {
          prop_id: clean,
          label: newStatName.trim(),
          default_value: Number.isNaN(Number(newPropDefault)) ? newPropDefault : Number(newPropDefault),
        })) as Record<string, unknown>;
        applyLoadedRuleset(res);
        setNewStatName("");
        setStatusNote(`Saved property '${clean}' to active ruleset.`);
      } catch (err) {
        setStudioError(err instanceof Error ? err.message : String(err));
      }
      return;
    }
    const upper = newStatName.trim().toUpperCase();
    if (!stats.includes(upper)) {
      setStats((prev) => [...prev, upper]);
    }
    setNewStatName("");
  }

  async function handleStartIngestion(selectedUrls?: string[]) {
    if (!onLibraryRpc) return;
    setStudioError(null);
    setWorkbenchPreviewMsg(null);
    try {
      const common = {
        target_ruleset_id: ingestTargetRuleset || undefined,
        package_id: ingestPackageId.trim() || undefined,
        name: ingestPackageId.trim() || undefined,
      };
      const res =
        ingestSourceMode === "url"
          ? ((await onLibraryRpc("ruleset.ingest_url", {
              url: ingestUrl.trim(),
              selected_urls: selectedUrls && selectedUrls.length > 0 ? selectedUrls : undefined,
              ...common,
            })) as {
              job?: LiveStagingJob & UrlJobCaptchaState;
              paused_captcha?: boolean;
            })
          : ((await onLibraryRpc("ruleset.ingest_document", {
              filename: ingestFilename.trim() || "uploaded.md",
              content_text: ingestBase64 ? undefined : ingestText,
              content_base64: ingestBase64 ?? undefined,
              ...common,
            })) as { job?: LiveStagingJob; paused_captcha?: boolean });
      if (res.paused_captcha && res.job) {
        setPausedUrlJob(res.job as UrlJobCaptchaState);
        setStatusNote("URL fetch paused by anti-bot challenge; choose a recovery option.");
        return;
      }
      if (res.job) {
        setPausedUrlJob(null);
        setDiscoveredCandidates([]);
        setStagingJob(res.job);
        setStatusNote(
          `Staged ${res.job.proposals.length} proposal(s) across ${res.job.probe_results.length} semantic probes.`,
        );
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleDiscoverUrl() {
    if (!onLibraryRpc || !ingestUrl.trim()) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.discover_url", {
        url: ingestUrl.trim(),
      })) as { candidates?: DiscoveryCandidateItem[] };
      setDiscoveredCandidates(res.candidates ?? []);
      setStatusNote(`Discovered ${(res.candidates ?? []).length} same-origin SRD sub-page(s).`);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleReviewProposal(
    proposalId: string,
    decision: "accepted" | "merged" | "edited" | "skipped",
    editedPayload?: Record<string, unknown>,
  ) {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_review", {
        job_id: stagingJob.job_id,
        proposal_id: proposalId,
        decision,
        edited_payload: editedPayload,
      })) as { job?: LiveStagingJob };
      if (res.job) setStagingJob(res.job);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleConfirmProbeAbsence(domainId: string) {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_confirm_absence", {
        job_id: stagingJob.job_id,
        domain_id: domainId,
      })) as { job?: LiveStagingJob };
      if (res.job) setStagingJob(res.job);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleRunTierBProbes() {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_run_tier_b_probes", {
        job_id: stagingJob.job_id,
      })) as { job?: LiveStagingJob };
      if (res.job) {
        setStagingJob(res.job);
        setStatusNote(`Updated ${res.job.probe_results.length} Tier-B/A probes.`);
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleHotReloadCampaign() {
    if (!onLibraryRpc) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.hot_reload_campaign", {
        ruleset_id: selectedLibraryRulesetId || undefined,
        ruleset: loadedRulesetJson || undefined,
      })) as { ruleset_hash?: string; checkpoint?: { checkpoint_id?: string } };
      setStatusNote(
        `Hot-reloaded campaign ruleset (checkpoint ${res.checkpoint?.checkpoint_id ?? "saved"}, hash ${(res.ruleset_hash ?? "").slice(0, 10)}).`,
      );
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleBulkAccept() {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_bulk_accept", {
        job_id: stagingJob.job_id,
        min_confidence: 0.85,
      })) as { job?: LiveStagingJob };
      if (res.job) setStagingJob(res.job);
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handlePreviewCommit() {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_preview", {
        job_id: stagingJob.job_id,
      })) as {
        preview?: {
          valid?: boolean;
          applied_count?: number;
          skipped_count?: number;
          pending_count?: number;
          errors?: string[];
        };
      };
      const pv = res.preview;
      if (pv) {
        setWorkbenchPreviewMsg(
          pv.valid
            ? `Preview Valid: ${pv.applied_count ?? 0} applied, ${pv.skipped_count ?? 0} skipped, ${pv.pending_count ?? 0} pending.`
            : `Preview Invalid: ${(pv.errors ?? []).join("; ")}`,
        );
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleCommitWorkbench() {
    if (!onLibraryRpc || !stagingJob) return;
    setStudioError(null);
    try {
      const res = (await onLibraryRpc("ruleset.workbench_commit", {
        job_id: stagingJob.job_id,
      })) as {
        package_id?: string;
        ruleset_hash?: string;
        applied_proposal_ids?: string[];
        job?: LiveStagingJob;
      };
      if (res.job) setStagingJob(res.job);
      setWorkbenchPreviewMsg(
        `Committed package '${res.package_id ?? ""}' (${res.applied_proposal_ids?.length ?? 0} blocks, hash ${(res.ruleset_hash ?? "").slice(0, 12)}...).`,
      );
      if (onRefreshLibrary) {
        await onRefreshLibrary();
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleRunWizard() {
    if (!onLibraryRpc) return;
    setStudioError(null);
    try {
      const covert_pillars: string[] = [];
      if (wizStealth) covert_pillars.push("stealth");
      if (wizTheft) covert_pillars.push("theft");
      if (wizDisguise) covert_pillars.push("disguise");
      const res = (await onLibraryRpc("ruleset.wizard", {
        package_id: wizPkgId.trim() || "wizard_custom_rules",
        name: wizName.trim() || "Custom Ruleset",
        paradigm: wizParadigm,
        flow_mode: wizFlowMode,
        creation_paradigm: wizCreation,
        enable_reactions: wizReactions,
        enable_forms: wizForms,
        covert_pillars,
        save_to_library: true,
      })) as { package_id?: string; ruleset_hash?: string; path?: string };
      setWizOutput(
        `Generated & saved '${res.package_id ?? ""}' (hash ${(res.ruleset_hash ?? "").slice(0, 12)}...).`,
      );
      if (onRefreshLibrary) {
        await onRefreshLibrary();
      }
    } catch (err) {
      setStudioError(err instanceof Error ? err.message : String(err));
    }
  }

  const filteredCompendium = onStudioAction
    ? compendium
    : compendium.filter((item) =>
        item.name.toLowerCase().includes(compSearch.trim().toLowerCase()),
      );

  return (
    <section className="studio-grid" aria-label="Visual Ruleset, Compendium and Command Studio">
      {studioError && (
        <p role="alert" className="panel">
          {studioError}
        </p>
      )}
      {statusNote && (
        <p role="status" className="vtt-status-line">
          {statusNote}
        </p>
      )}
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
                  {availableRulesets && availableRulesets.length > 0 && !onStudioAction && (
                    <div className="control-inline">
                      <label htmlFor={rulesetSelectId}>Library Ruleset</label>
                      <select
                        id={rulesetSelectId}
                        value={selectedLibraryRulesetId}
                        onChange={(e) => setSelectedLibraryRulesetId(e.target.value)}
                      >
                        {availableRulesets.map((rs) => (
                          <option key={rs.package_id} value={rs.package_id}>
                            {rs.name} ({rs.package_id})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div className="control-inline">
                    <label htmlFor={rulesetNameId}>Ruleset Name</label>
                    <input
                      id={rulesetNameId}
                      type="text"
                      value={rulesetName}
                      disabled={readOnly}
                      onChange={(e) => setRulesetName(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={diceCoreId}>Dice Core</label>
                    <select
                      id={diceCoreId}
                      value={diceCore}
                      disabled={readOnly}
                      onChange={(e) => setDiceCore(e.target.value)}
                    >
                      <option value="1d20">1d20 + Mod vs DC</option>
                      <option value="1d100">1d100 Roll-Under</option>
                      <option value="Nd6_pool">Dice Pool (Xd6)</option>
                      <option value="2d6_pbta">2d6 Tiered Thresholds</option>
                    </select>
                  </div>
                </div>

                {lintSummary && (
                  <p role="status" data-testid="ruleset-lint-summary">
                    {lintSummary}
                  </p>
                )}

                <div>
                  <strong>Properties ({stats.length}):</strong> {stats.join(", ")}
                  <div className="vtt-controls-row">
                    <div className="control-inline">
                      <label htmlFor={newStatId}>New Property / Stat</label>
                      <input
                        id={newStatId}
                        type="text"
                        placeholder="resolve"
                        disabled={readOnly}
                        value={newStatName}
                        onChange={(e) => setNewStatName(e.target.value)}
                      />
                    </div>
                    <div className="control-inline">
                      <label htmlFor={newPropDefaultId}>Default Value</label>
                      <input
                        id={newPropDefaultId}
                        type="text"
                        disabled={readOnly}
                        value={newPropDefault}
                        onChange={(e) => setNewPropDefault(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={readOnly}
                      onClick={() => void handleAddProperty()}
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
                  {liveMechIds.length > 0 && (
                    <div className="control-inline">
                      <label htmlFor={mechSelectId}>Resolution Mechanic</label>
                      <select
                        id={mechSelectId}
                        value={selectedMechId}
                        onChange={(e) => setSelectedMechId(e.target.value)}
                      >
                        {liveMechIds.map((mid) => (
                          <option key={mid} value={mid}>
                            {mid}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => void runFormulaSandbox()}
                  >
                    Evaluate Formula
                  </button>
                  {(onStudioAction || onLibraryRpc) && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => void runBalanceSimulator()}
                    >
                      Simulate Balance Probabilities
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => setCoDesignerOpen(true)}
                  >
                    Open Co-Designer &amp; TTK Simulator
                  </button>
                  {onLibraryRpc && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={readOnly}
                      onClick={() => void handleHotReloadCampaign()}
                    >
                      Hot-Reload to Active Campaign
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() =>
                      setExportedJson(
                        JSON.stringify(
                          loadedRulesetJson ?? {
                            rulesetName,
                            diceCore,
                            stats,
                            sampleFormula: formulaStr,
                            compendiumCount: compTotalCount ?? compendium.length,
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

                {balanceCurve && balanceCurve.length > 0 && (
                  <ul className="drawer-list" data-testid="balance-curve-list">
                    {balanceCurve.map((pt) => (
                      <li key={pt.outcome_tier_id} className="mud-log-row">
                        <strong>{pt.label}</strong> ({pt.outcome_tier_id}):{" "}
                        {(pt.probability * 100).toFixed(1)}%
                      </li>
                    ))}
                  </ul>
                )}

                {exportedJson && (
                  <pre className="theme-export-preview" aria-label="Exported .rpgrules JSON">
                    <code>{exportedJson}</code>
                  </pre>
                )}
              </div>
            );
          }

          if (tabId === "ingestion") {
            return (
              <div className="drawer-section">
                <h3>Phase 2 Ingestion Pipeline (14 Semantic Probes &amp; Diff Workbench)</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={ingestModeId}>Source Kind</label>
                    <select
                      id={ingestModeId}
                      value={ingestSourceMode}
                      disabled={readOnly || !onLibraryRpc}
                      onChange={(e) => setIngestSourceMode(e.target.value as "document" | "url")}
                    >
                      <option value="document">Document / Markdown / CSV / Text</option>
                      <option value="url">Public SRD URL (Polite Fetch)</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={ingestPkgId}>Target Package ID</label>
                    <input
                      id={ingestPkgId}
                      type="text"
                      value={ingestPackageId}
                      disabled={readOnly}
                      onChange={(e) => setIngestPackageId(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={ingestTargetId}>Base Ruleset (Optional Merge)</label>
                    <select
                      id={ingestTargetId}
                      value={ingestTargetRuleset}
                      disabled={readOnly}
                      onChange={(e) => setIngestTargetRuleset(e.target.value)}
                    >
                      <option value="">New Standalone Ruleset</option>
                      {(availableRulesets ?? []).map((rs) => (
                        <option key={rs.package_id} value={rs.package_id}>
                          {rs.name} ({rs.package_id})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {ingestSourceMode === "document" ? (
                  <div className="vtt-tool-subpanel">
                    <div className="control-inline">
                      <label htmlFor={ingestFileId}>Upload Ruleset File (.md, .txt, .html, .csv, .pdf)</label>
                      <input
                        id={ingestFileId}
                        type="file"
                        accept=".md,.markdown,.txt,.html,.htm,.csv,.pdf"
                        disabled={readOnly || !onLibraryRpc}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (!file) return;
                          setIngestFilename(file.name);
                          if (file.name.toLowerCase().endsWith(".pdf")) {
                            const reader = new FileReader();
                            reader.onload = () => {
                              if (typeof reader.result === "string") {
                                const b64 = reader.result.includes(",")
                                  ? reader.result.split(",", 2)[1]
                                  : reader.result;
                                setIngestBase64(b64);
                                setStatusNote(`Loaded PDF '${file.name}' (${b64.length} b64 chars).`);
                              }
                            };
                            reader.readAsDataURL(file);
                            return;
                          }
                          setIngestBase64(null);
                          const reader = new FileReader();
                          reader.onload = () => {
                            if (typeof reader.result === "string") {
                              setIngestText(reader.result);
                            }
                          };
                          reader.readAsText(file);
                        }}
                      />
                    </div>
                    <div className="control-inline">
                      <label htmlFor={ingestTextId}>Document Source Text ({ingestFilename})</label>
                      <textarea
                        id={ingestTextId}
                        rows={5}
                        disabled={readOnly}
                        value={ingestText}
                        onChange={(e) => {
                          setIngestBase64(null);
                          setIngestText(e.target.value);
                        }}
                      />
                    </div>
                  </div>
                ) : (
                  <div className="vtt-controls-row">
                    <div className="control-inline">
                      <label htmlFor={ingestUrlId}>Public SRD URL (https://...)</label>
                      <input
                        id={ingestUrlId}
                        type="url"
                        placeholder="https://example.org/srd.md"
                        disabled={readOnly}
                        value={ingestUrl}
                        onChange={(e) => setIngestUrl(e.target.value)}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={readOnly || !onLibraryRpc || !ingestUrl.trim()}
                      onClick={() => void handleDiscoverUrl()}
                    >
                      Discover Sub-Pages
                    </button>
                  </div>
                )}

                <UrlSubpageAndCaptchaModal
                  candidates={discoveredCandidates}
                  pausedJob={pausedUrlJob}
                  readOnly={readOnly}
                  onToggleCandidate={(u) =>
                    setDiscoveredCandidates((prev) =>
                      prev.map((c) => (c.url === u ? { ...c, selected: !c.selected } : c)),
                    )
                  }
                  onIngestSelected={() =>
                    void handleStartIngestion(
                      discoveredCandidates.filter((c) => c.selected).map((c) => c.url),
                    )
                  }
                  onResumeBrowserCapture={async (url, capturedHtml) => {
                    if (!onLibraryRpc || !pausedUrlJob) return;
                    const res = (await onLibraryRpc("ruleset.url_resume_browser_capture", {
                      job_id: pausedUrlJob.job_id,
                      url,
                      captured_html: capturedHtml,
                    })) as {
                      job?: LiveStagingJob & UrlJobCaptchaState;
                      paused_captcha?: boolean;
                      completed_staging?: boolean;
                    };
                    if (res.paused_captcha && res.job) setPausedUrlJob(res.job);
                    else if (res.completed_staging && res.job) {
                      setPausedUrlJob(null);
                      setStagingJob(res.job);
                    }
                  }}
                  onSubmitManualContent={async (url, rawContent, contentKind) => {
                    if (!onLibraryRpc || !pausedUrlJob) return;
                    const res = (await onLibraryRpc("ruleset.url_submit_manual", {
                      job_id: pausedUrlJob.job_id,
                      url,
                      raw_content: rawContent,
                      content_kind: contentKind,
                    })) as {
                      job?: LiveStagingJob & UrlJobCaptchaState;
                      paused_captcha?: boolean;
                      completed_staging?: boolean;
                    };
                    if (res.paused_captcha && res.job) setPausedUrlJob(res.job);
                    else if (res.completed_staging && res.job) {
                      setPausedUrlJob(null);
                      setStagingJob(res.job);
                    }
                  }}
                  onSkipSubpage={async (url) => {
                    if (!onLibraryRpc || !pausedUrlJob) return;
                    const res = (await onLibraryRpc("ruleset.url_skip_subpage", {
                      job_id: pausedUrlJob.job_id,
                      url,
                    })) as {
                      job?: LiveStagingJob & UrlJobCaptchaState;
                      paused_captcha?: boolean;
                      completed_staging?: boolean;
                    };
                    if (res.paused_captcha && res.job) setPausedUrlJob(res.job);
                    else if (res.completed_staging && res.job) {
                      setPausedUrlJob(null);
                      setStagingJob(res.job);
                    }
                  }}
                  onClose={() => {
                    setDiscoveredCandidates([]);
                    setPausedUrlJob(null);
                  }}
                />

                <div className="vtt-controls-row">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={readOnly || !onLibraryRpc}
                    onClick={() => void handleStartIngestion()}
                  >
                    Run Ingestion &amp; 14 Probes
                  </button>
                  {stagingJob && (
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly}
                        onClick={() => void handleRunTierBProbes()}
                      >
                        Run Tier-B Micro-Probes
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly}
                        onClick={() => void handleBulkAccept()}
                      >
                        Bulk Accept High Confidence
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly}
                        onClick={() => void handlePreviewCommit()}
                      >
                        Preview Workbench Commit
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        disabled={readOnly}
                        onClick={() => void handleCommitWorkbench()}
                      >
                        Commit to Ruleset Library
                      </button>
                    </>
                  )}
                </div>

                {!onLibraryRpc && (
                  <p role="note">Connect as Host/GM to run the live backend ingestion pipeline.</p>
                )}

                {workbenchPreviewMsg && (
                  <p role="status" data-testid="workbench-preview-status">
                    {workbenchPreviewMsg}
                  </p>
                )}

                {stagingJob && (
                  <div className="drawer-section" data-testid="staging-workbench-panel">
                    <h4>
                      Staging Job {stagingJob.job_id} [{stagingJob.status}] —{" "}
                      {stagingJob.probe_results.length} Probes, {stagingJob.proposals.length}{" "}
                      Proposals
                    </h4>
                    <ul className="drawer-list" aria-label="14 Semantic Probe Results">
                      {stagingJob.probe_results.map((pr) => (
                        <li key={pr.domain_id} className="mud-log-row">
                          <span>
                            <strong>{pr.label}</strong> [{pr.status}] — {pr.summary}
                          </span>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={readOnly}
                            onClick={() => void handleConfirmProbeAbsence(pr.domain_id)}
                          >
                            Confirm Absence ({pr.domain_id})
                          </button>
                        </li>
                      ))}
                    </ul>
                    <ul className="drawer-list" aria-label="Staging Diff Workbench Proposals">
                      {stagingJob.proposals.map((prop) => {
                        const conf = prop.confidence_score ?? prop.confidence ?? 0;
                        return (
                          <li key={prop.proposal_id} className="mud-log-row">
                            <span>
                              <strong>
                                {prop.block_category}:{prop.block_key}
                              </strong>{" "}
                              ({prop.diff_status} · conf {Math.round(conf * 100)}% ·{" "}
                              {prop.decision})
                              {prop.source_citation?.source_name && (
                                <small className="vtt-muted-note">
                                  {" "}
                                  [src: {prop.source_citation.source_name}
                                  {prop.source_citation.page_number
                                    ? ` p.${prop.source_citation.page_number}`
                                    : ""}
                                  ]
                                </small>
                              )}
                              {prop.proposed_payload && (
                                <small className="vtt-muted-note">
                                  {" "}
                                  <code>{JSON.stringify(prop.proposed_payload).slice(0, 96)}</code>
                                </small>
                              )}
                            </span>
                            <div className="vtt-controls-row">
                              <button
                                type="button"
                                className="btn btn-secondary"
                                disabled={readOnly}
                                onClick={() => void handleReviewProposal(prop.proposal_id, "accepted")}
                              >
                                Accept {prop.block_key}
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                disabled={readOnly}
                                onClick={() => void handleReviewProposal(prop.proposal_id, "merged")}
                              >
                                Merge {prop.block_key}
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                disabled={readOnly}
                                onClick={() => {
                                  setEditingPropId(prop.proposal_id);
                                  setEditingPropJson(
                                    JSON.stringify(
                                      prop.proposed_payload ?? { label: `${prop.block_key} Edited` },
                                      null,
                                      2,
                                    ),
                                  );
                                }}
                              >
                                Edit Block ({prop.block_key})
                              </button>
                              <button
                                type="button"
                                className="btn btn-secondary"
                                disabled={readOnly}
                                onClick={() => void handleReviewProposal(prop.proposal_id, "skipped")}
                              >
                                Skip {prop.block_key}
                              </button>
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                    {editingPropId && (
                      <div className="vtt-tool-subpanel" role="region" aria-label="Edit Block JSON">
                        <div className="control-inline">
                          <label htmlFor={editBlockJsonId}>Edited Block JSON ({editingPropId})</label>
                          <textarea
                            id={editBlockJsonId}
                            rows={3}
                            value={editingPropJson}
                            onChange={(e) => setEditingPropJson(e.target.value)}
                          />
                        </div>
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => {
                            try {
                              const parsed = JSON.parse(editingPropJson) as Record<string, unknown>;
                              void handleReviewProposal(editingPropId, "edited", parsed);
                              setEditingPropId(null);
                            } catch (err) {
                              setStudioError(err instanceof Error ? err.message : String(err));
                            }
                          }}
                        >
                          Save Edited Block
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          }

          if (tabId === "wizard") {
            return (
              <div className="drawer-section">
                <h3>Deterministic 4-Paradigm System Wizard</h3>
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={wizPkgInputId}>Package ID</label>
                    <input
                      id={wizPkgInputId}
                      type="text"
                      disabled={readOnly}
                      value={wizPkgId}
                      onChange={(e) => setWizPkgId(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={wizNameInputId}>System Name</label>
                    <input
                      id={wizNameInputId}
                      type="text"
                      disabled={readOnly}
                      value={wizName}
                      onChange={(e) => setWizName(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={wizParadigmId}>Resolution Paradigm</label>
                    <select
                      id={wizParadigmId}
                      disabled={readOnly}
                      value={wizParadigm}
                      onChange={(e) => setWizParadigm(e.target.value)}
                    >
                      <option value="roll_over">Roll Over (d20 + Mod)</option>
                      <option value="roll_under">Roll Under (Percentile)</option>
                      <option value="tiered_2d6">Tiered 2d6</option>
                      <option value="dice_pool">Dice Pool Hits</option>
                      <option value="step_dice">Step Dice</option>
                      <option value="card_draw">Card Draw</option>
                      <option value="coin_flip">Coin Flip</option>
                      <option value="diceless">Diceless / Resource Spend</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={wizFlowId}>Turn Flow Mode</label>
                    <select
                      id={wizFlowId}
                      disabled={readOnly}
                      value={wizFlowMode}
                      onChange={(e) => setWizFlowMode(e.target.value)}
                    >
                      <option value="freeform">Freeform</option>
                      <option value="round_initiative">Round Initiative</option>
                      <option value="popcorn_spotlight">Popcorn Spotlight</option>
                    </select>
                  </div>
                  <div className="control-inline">
                    <label htmlFor={wizCreationId}>Creation Paradigm</label>
                    <select
                      id={wizCreationId}
                      disabled={readOnly}
                      value={wizCreation}
                      onChange={(e) => setWizCreation(e.target.value)}
                    >
                      <option value="point_buy">Point Buy</option>
                      <option value="standard_array">Standard Array</option>
                      <option value="random_roll">Random Roll</option>
                      <option value="lifepath">Lifepath</option>
                    </select>
                  </div>
                </div>
                <div className="vtt-controls-row">
                  <label>
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={wizReactions}
                      onChange={(e) => setWizReactions(e.target.checked)}
                    />{" "}
                    Reactions
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={wizForms}
                      onChange={(e) => setWizForms(e.target.checked)}
                    />{" "}
                    Alternate Forms
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={wizStealth}
                      onChange={(e) => setWizStealth(e.target.checked)}
                    />{" "}
                    Covert Stealth
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={wizTheft}
                      onChange={(e) => setWizTheft(e.target.checked)}
                    />{" "}
                    Covert Theft
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={wizDisguise}
                      onChange={(e) => setWizDisguise(e.target.checked)}
                    />{" "}
                    Covert Disguise
                  </label>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={readOnly || !onLibraryRpc}
                  onClick={() => void handleRunWizard()}
                >
                  Generate Ruleset (System Wizard)
                </button>
                {wizOutput && (
                  <p role="status" data-testid="wizard-output">
                    {wizOutput}
                  </p>
                )}
              </div>
            );
          }

          if (tabId === "compendium") {
            return (
              <div className="drawer-section">
                {compTotalCount !== null && (
                  <span className="status-pill" data-testid="compendium-count-badge">
                    Indexed Entries: {compTotalCount}
                  </span>
                )}
                <div className="vtt-controls-row">
                  <div className="control-inline">
                    <label htmlFor={compSearchId}>Filter Compendium</label>
                    <input
                      id={compSearchId}
                      type="text"
                      value={compSearch}
                      onChange={(e) => setCompSearch(e.target.value)}
                    />
                  </div>
                  {onStudioAction && (
                    <>
                      <div className="control-inline">
                        <label htmlFor={compCatFilterId}>Category</label>
                        <select
                          id={compCatFilterId}
                          value={compCategoryFilter}
                          onChange={(e) => setCompCategoryFilter(e.target.value)}
                        >
                          <option value="">All Categories</option>
                          <option value="action">Action</option>
                          <option value="item">Item</option>
                          <option value="creature">Creature</option>
                          <option value="condition">Condition</option>
                          <option value="rule_note">Rule Note</option>
                        </select>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => void fetchLiveCompendium(compSearch, compCategoryFilter)}
                      >
                        Search FTS5 Index
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        aria-pressed={spreadsheetMode}
                        onClick={() => setSpreadsheetMode((v) => !v)}
                      >
                        {spreadsheetMode ? "List View" : "Spreadsheet Grid"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={readOnly}
                        onClick={async () => {
                          const res = (await onStudioAction("compendium_batch_compile", {})) as {
                            compiled_count?: number;
                          };
                          setJitCompileOutput(
                            `Batch JIT compiled ${res.compiled_count ?? 0} compendium block(s).`,
                          );
                        }}
                      >
                        Batch JIT Compile
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={async () => {
                          const res = (await onStudioAction("compendium_export", {
                            format: "csv",
                          })) as { content?: string };
                          if (res.content) setBatchCompendiumText(res.content);
                        }}
                      >
                        Export CSV
                      </button>
                    </>
                  )}
                </div>

                {jitCompileOutput && (
                  <p role="status" data-testid="jit-compile-status">
                    {jitCompileOutput}
                  </p>
                )}

                {spreadsheetMode ? (
                  <table className="panel" aria-label="Compendium Spreadsheet Grid">
                    <thead>
                      <tr>
                        <th>ID</th>
                        <th>Category</th>
                        <th>Title</th>
                        <th>Summary</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredCompendium.map((item) => (
                        <tr key={item.id}>
                          <td>{item.id}</td>
                          <td>{item.category}</td>
                          <td>{item.name}</td>
                          <td>{item.snippet ?? item.actionCost}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : (
                  <ul className="drawer-list">
                    {filteredCompendium.map((item) => (
                      <li key={item.id} className="mud-log-row">
                        <span>
                          <strong>{item.name}</strong> ({item.category} · {item.actionCost}
                          {item.aoeShape ? ` · ${item.aoeShape}` : ""})
                          {item.snippet ? ` — ${item.snippet}` : ""}
                        </span>
                        <div className="vtt-controls-row">
                          {onStudioAction && (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              disabled={readOnly}
                              onClick={async () => {
                                const res = (await onStudioAction("compendium_jit_compile", {
                                  entry_id: item.id,
                                })) as { compiled?: { block_kind?: string } };
                                setJitCompileOutput(
                                  `JIT compiled '${item.name}' -> ${res.compiled?.block_kind ?? "block"}.`,
                                );
                              }}
                            >
                              JIT Compile {item.name}
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn btn-secondary"
                            disabled={readOnly}
                            onClick={async () => {
                              if (onStudioAction) {
                                await onStudioAction("compendium_upsert", {
                                  entry_id: `${item.id}_clone_${Date.now()}`,
                                  title: `${item.name} (Clone)`,
                                  category: item.category,
                                  body: item.snippet || item.name,
                                });
                                await fetchLiveCompendium(compSearch, compCategoryFilter);
                              } else {
                                setCompendium((prev) => [
                                  ...prev,
                                  {
                                    ...item,
                                    id: `comp_clone_${prev.length + 1}`,
                                    name: `${item.name} (Clone)`,
                                  },
                                ]);
                              }
                            }}
                          >
                            Clone {item.name}
                          </button>
                          {onStudioAction && (
                            <button
                              type="button"
                              className="btn btn-secondary"
                              disabled={readOnly}
                              onClick={async () => {
                                await onStudioAction("compendium_delete", { entry_id: item.id });
                                await fetchLiveCompendium(compSearch, compCategoryFilter);
                              }}
                            >
                              Delete {item.name}
                            </button>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}

                {onStudioAction && (
                  <div className="vtt-tool-subpanel">
                    <div className="control-inline">
                      <label htmlFor={batchCompId}>CSV / Markdown Batch Import</label>
                      <textarea
                        id={batchCompId}
                        rows={2}
                        disabled={readOnly}
                        value={batchCompendiumText}
                        onChange={(e) => setBatchCompendiumText(e.target.value)}
                        placeholder="entry_id,category,title,tags,body"
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={readOnly || !batchCompendiumText.trim()}
                      onClick={async () => {
                        const fmt = batchCompendiumText.trim().startsWith("|") ? "markdown" : "csv";
                        await onStudioAction("compendium_import", {
                          format: fmt,
                          content: batchCompendiumText,
                          structured_fields: structuredSlotTag
                            ? { wearable_layer: structuredSlotTag }
                            : undefined,
                        });
                        setBatchCompendiumText("");
                        await fetchLiveCompendium(compSearch, compCategoryFilter);
                      }}
                    >
                      Import CSV/Markdown Batch
                    </button>
                  </div>
                )}

                <div className="vtt-tool-subpanel">
                  <div className="control-inline">
                    <label htmlFor={structFieldId}>Structured Slot / Layer / Loot Tag</label>
                    <input
                      id={structFieldId}
                      type="text"
                      disabled={readOnly}
                      value={structuredSlotTag}
                      onChange={(e) => setStructuredSlotTag(e.target.value)}
                      placeholder="outer_cloak"
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={compNameId}>Capability Name</label>
                    <input
                      id={compNameId}
                      type="text"
                      disabled={readOnly}
                      value={newCompName}
                      onChange={(e) => setNewCompName(e.target.value)}
                    />
                  </div>
                  <div className="control-inline">
                    <label htmlFor={compCatId}>Category</label>
                    <select
                      id={compCatId}
                      disabled={readOnly}
                      value={newCompCategory}
                      onChange={(e) => setNewCompCategory(e.target.value)}
                    >
                      <option value="action">Action / Ability</option>
                      <option value="item">Item / Equipment</option>
                      <option value="creature">Creature / Adversary</option>
                      <option value="condition">Condition</option>
                      <option value="rule_note">Rule Note</option>
                    </select>
                  </div>
                  {onStudioAction ? (
                    <div className="control-inline">
                      <label htmlFor={compBodyId}>Entry Body</label>
                      <input
                        id={compBodyId}
                        type="text"
                        disabled={readOnly}
                        value={newCompBody}
                        onChange={(e) => setNewCompBody(e.target.value)}
                      />
                    </div>
                  ) : (
                    <>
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
                    </>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={readOnly}
                    onClick={async () => {
                      if (!newCompName.trim()) return;
                      if (onStudioAction) {
                        await onStudioAction("compendium_upsert", {
                          title: newCompName.trim(),
                          category: newCompCategory,
                          body: newCompBody.trim() || newCompName.trim(),
                          structured_fields: structuredSlotTag.trim()
                            ? { slot_or_tag: structuredSlotTag.trim() }
                            : {},
                        });
                        setNewCompName("");
                        setNewCompBody("");
                        await fetchLiveCompendium(compSearch, compCategoryFilter);
                      } else {
                        setCompendium((prev) => [
                          ...prev,
                          {
                            id: `comp_${prev.length + 1}`,
                            name: newCompName.trim(),
                            category: newCompCategory,
                            actionCost: newCompCost,
                            aoeShape: newCompAoe,
                          },
                        ]);
                        setNewCompName("");
                      }
                    }}
                  >
                    Add Compendium Entry
                  </button>
                </div>
              </div>
            );
          }

          if (tabId === "ide_tools") {
            return (
              <>
                <section className="panel drawer-section" aria-label="Visual Ruleset Block Graph">
                  <h4>Visual Ruleset Block Graph</h4>
                  <p className="vtt-muted-note">
                    Properties ({stats.length}) → Resource Pools → Resolutions → Actions → Conditions
                  </p>
                  <ul className="drawer-list">
                    {stats.map((stName) => (
                      <li key={stName} className="mud-log-row">
                        <span>
                          <strong>Property:</strong> {stName}
                        </span>
                        <span className="status-pill">→ feeds Resolution Formulas</span>
                      </li>
                    ))}
                  </ul>
                </section>
                <RulesetIdeToolsPanel
                  rulesetId={selectedLibraryRulesetId || liveStudios?.ruleset_id}
                  availableProperties={stats}
                  readOnly={readOnly}
                  onLibraryRpc={onLibraryRpc}
                  onInsertPrimitive={(_kind, snippet) => setNewStatName(snippet)}
                  onApplyExampleTemplate={(ex) => {
                    setWizParadigm(ex.paradigm);
                    setFormulaStr(ex.formula_example);
                  }}
                />
              </>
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
                    disabled={readOnly}
                    value={cmdVerb}
                    onChange={(e) => setCmdVerb(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdPrecondId}>Step 1 Precondition AST</label>
                  <input
                    id={cmdPrecondId}
                    type="text"
                    disabled={readOnly}
                    value={cmdPrecond}
                    onChange={(e) => setCmdPrecond(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdCheckId}>Step 2 Optional Check</label>
                  <input
                    id={cmdCheckId}
                    type="text"
                    disabled={readOnly}
                    value={cmdCheck}
                    onChange={(e) => setCmdCheck(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdEffectId}>Step 3 Payload</label>
                  <input
                    id={cmdEffectId}
                    type="text"
                    disabled={readOnly}
                    value={cmdEffect}
                    onChange={(e) => setCmdEffect(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={cmdScopeId}>Scope</label>
                  <select
                    id={cmdScopeId}
                    disabled={readOnly}
                    value={cmdScope}
                    onChange={(e) => setCmdScope(e.target.value)}
                  >
                    <option value="room_or_poi_only">Room / POI Only</option>
                    <option value="region_or_hub_only">Region / Hub Only</option>
                    <option value="campaign_overlay">Campaign Overlay</option>
                    <option value="guild_server_global">Guild Server Global</option>
                    <option value="package_bundled">Package Bundled</option>
                  </select>
                </div>
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={readOnly}
                  onClick={async () => {
                    if (!cmdVerb.trim()) return;
                    const verb = cmdVerb.trim();
                    if (onStudioAction) {
                      try {
                        await onStudioAction("register_custom_command", {
                          verb,
                          requires: cmdPrecond,
                          description: cmdEffect,
                          resolution_id: cmdCheck.trim() || undefined,
                          scope: cmdScope,
                          effects: cmdEffect.trim()
                            ? [
                                {
                                  kind: "mud_text",
                                  target_scope: "room",
                                  actor_text: cmdEffect.trim(),
                                  room_text: cmdEffect.trim(),
                                },
                              ]
                            : [],
                        });
                      } catch (err) {
                        setStudioError(err instanceof Error ? err.message : String(err));
                        return;
                      }
                    }
                    setCommands((prev) => [
                      ...prev,
                      {
                        verb,
                        preconditionAst: cmdPrecond,
                        checkNote: cmdCheck,
                        effectPayload: cmdEffect,
                        scope: cmdScope,
                      },
                    ]);
                  }}
                >
                  Register Custom Command
                </button>
              </div>

              {cmdTestResult && (
                <p role="status" data-testid="custom-cmd-test-result">
                  {cmdTestResult}
                </p>
              )}

              <ul className="drawer-list">
                {commands.map((c, idx) => (
                  <li key={`${c.verb}_${idx}`} className="mud-log-row">
                    <span>
                      <code>&gt; {c.verb}</code> [{c.scope}] — Req: {c.preconditionAst} ·{" "}
                      {c.effectPayload}
                    </span>
                    {onStudioAction && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={async () => {
                          const res = (await onStudioAction("execute_custom_command", {
                            verb: c.verb,
                          })) as {
                            status?: string;
                            effects?: Array<{ actor_text?: string; room_text?: string }>;
                          };
                          setCmdTestResult(
                            `Command '${c.verb}': ${res.status ?? "ok"} — ${
                              res.effects?.[0]?.actor_text ?? res.effects?.[0]?.room_text ?? ""
                            }`,
                          );
                        }}
                      >
                        Test &gt; {c.verb}
                      </button>
                    )}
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
                    disabled={readOnly}
                    value={emoteVerb}
                    onChange={(e) => setEmoteVerb(e.target.value)}
                  />
                </div>
                <div className="control-inline">
                  <label htmlFor={emoteValenceId}>Semantic Valence</label>
                  <input
                    id={emoteValenceId}
                    type="text"
                    disabled={readOnly}
                    value={emoteValence}
                    onChange={(e) => setEmoteValence(e.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={readOnly}
                  onClick={async () => {
                    if (!emoteVerb.trim()) return;
                    const verb = emoteVerb.trim();
                    if (onStudioAction) {
                      try {
                        await onStudioAction("register_custom_emote", {
                          verb,
                          no_target_actor: emoteActor,
                          targeted_target: emoteTarget,
                          no_target_room: emoteRoom,
                        });
                      } catch (err) {
                        setStudioError(err instanceof Error ? err.message : String(err));
                        return;
                      }
                    }
                    setEmotes((prev) => [
                      ...prev,
                      {
                        verb,
                        actorTemplate: emoteActor,
                        targetTemplate: emoteTarget,
                        roomTemplate: emoteRoom,
                        valence: emoteValence,
                      },
                    ]);
                    setEmoteActor(`You perform ${verb}.`);
                    setEmoteTarget(`{actor} performs ${verb} at you.`);
                    setEmoteRoom(`{actor} performs ${verb}.`);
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
      <RulesetCoDesignerDrawer
        open={coDesignerOpen}
        rulesetId={selectedLibraryRulesetId || liveStudios?.ruleset_id || ""}
        availableActions={Object.keys(
          (loadedRulesetJson?.actions as Record<string, unknown> | undefined) ?? { strike: true },
        )}
        availablePools={Object.keys(
          (loadedRulesetJson?.resource_pools as Record<string, unknown> | undefined) ?? {
            vitality: true,
          },
        )}
        readOnly={readOnly}
        onLibraryRpc={onLibraryRpc}
        onStagedJobReceived={(job) => {
          setStagingJob(job as unknown as LiveStagingJob);
          setSubTab("ingestion");
        }}
        onCompiledFormula={(f) => setFormulaStr(f)}
        onClose={() => setCoDesignerOpen(false)}
      />
    </section>
  );
}
