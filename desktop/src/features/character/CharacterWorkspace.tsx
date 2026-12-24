import { useEffect, useId, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { ModuleStatusItem, SessionSnapshot } from "../../services/types.ts";
import { AdvancementDrawer } from "./AdvancementDrawer.tsx";
import { CapabilitiesDeck } from "./CapabilitiesDeck.tsx";
import { CharacterBuilderModal, type BuilderApplyPayload } from "./CharacterBuilderModal.tsx";
import { InventoryApparelPanel } from "./InventoryApparelPanel.tsx";
import {
  computeStatModifier,
  createInitialCharacterState,
  normalizeApparelLayer,
  type CapabilityEntry,
  type ReactionPolicy,
} from "./characterTypes.ts";

const SHEET_SUB_TABS = [
  { id: "deck", label: "Capabilities Deck" },
  { id: "inventory", label: "Layered Inventory & Apparel" },
  { id: "audit", label: "Sheet Audit Log" },
] as const;

export function CharacterWorkspace({
  liveCharacter,
  moduleStates,
  seatRole = "gm",
  onSheetAction,
  onSendCommand,
  onPinCapabilityToHotbar,
}: {
  liveCharacter?: SessionSnapshot["character"] | null;
  moduleStates?: readonly ModuleStatusItem[];
  seatRole?: string;
  onSheetAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onSendCommand?: (command: string) => void;
  onPinCapabilityToHotbar?: (cap: CapabilityEntry) => void;
}) {
  const isModActive = (modId: string) => {
    const found = moduleStates?.find((m) => m.module_id === modId);
    return !found || found.state === "active";
  };
  const showLoot = isModActive("loot");
  const showAdvancement = isModActive("advancement_studio");
  const showBuilder = isModActive("character_builder");
  const showForms = isModActive("polymorph_and_forms") && (!liveCharacter || liveCharacter.available_forms.length > 0);
  const showDisguise = isModActive("covert_ops");
  const visibleSubTabs = SHEET_SUB_TABS.filter((t) => t.id !== "inventory" || showLoot);
  const isGm = seatRole === "host" || seatRole === "gm" || seatRole === "co_gm";
  const isSpectator = seatRole === "spectator";
  const canEditSheet =
    !isSpectator && (isGm || !liveCharacter || Boolean(liveCharacter.can_edit_sheet));
  const [sheet, setSheet] = useState(() => createInitialCharacterState());
  const [subTab, setSubTab] = useState<string>("deck");
  const [builderOpen, setBuilderOpen] = useState(false);
  const [advancementOpen, setAdvancementOpen] = useState(false);
  const [overrideDrafts, setOverrideDrafts] = useState<Record<string, string>>({});
  const [statusNote, setStatusNote] = useState<string>("");
  const [exportedSheetText, setExportedSheetText] = useState<string>("");
  const [exportedPackageB64, setExportedPackageB64] = useState<string>("");
  const [importPackageB64, setImportPackageB64] = useState<string>("");
  const [lastAdvDiff, setLastAdvDiff] = useState<Record<string, unknown> | null>(null);

  const disguiseSelectId = useId();
  const importPkgInputId = useId();
  const { announce } = useAccessibility();

  useEffect(() => {
    if (!liveCharacter) return;
    setSheet((prev) => {
      const propDefs = liveCharacter.property_defs ?? [];
      const nextStats =
        propDefs.length > 0
          ? propDefs
              .filter(
                (d) =>
                  typeof liveCharacter.properties[d.prop_id] === "number" ||
                  d.value_kind === "int" ||
                  d.value_kind === "float",
              )
              .map((d) => ({
                id: d.prop_id,
                label: d.label,
                baseValue:
                  typeof liveCharacter.properties[d.prop_id] === "number"
                    ? Number(liveCharacter.properties[d.prop_id])
                    : 0,
                overrideValue: null as number | null,
              }))
          : Object.entries(liveCharacter.properties)
              .filter(([, v]) => typeof v === "number")
              .map(([pid, val]) => ({
                id: pid,
                label: pid.replace(/_/g, " ").toUpperCase(),
                baseValue: Number(val),
                overrideValue: null as number | null,
              }));

      const poolDefs = liveCharacter.pool_defs ?? [];
      const nextPools =
        poolDefs.length > 0
          ? poolDefs.map((pd) => ({
              id: pd.pool_id,
              label: pd.label,
              current: liveCharacter.pools[pd.pool_id] ?? 0,
              max: liveCharacter.pool_maxes[pd.pool_id] ?? liveCharacter.pools[pd.pool_id] ?? 0,
            }))
          : Object.entries(liveCharacter.pools).map(([pid, cur]) => ({
              id: pid,
              label: pid.replace(/_/g, " ").toUpperCase(),
              current: cur,
              max: liveCharacter.pool_maxes[pid] ?? cur,
            }));

      const liveForms =
        liveCharacter.available_forms.length > 0
          ? [
              ...(liveCharacter.available_forms.some((f) => f.form_id === "base")
                ? []
                : [
                    {
                      formId: "base",
                      label: "Base Form",
                      portraitLabel: liveCharacter.name,
                      tokenBadge: "Standard",
                      anatomyTopology: "Standard",
                      defenseBonus: 0,
                      statDeltas: {},
                    },
                  ]),
              ...liveCharacter.available_forms.map((f) => ({
                formId: f.form_id,
                label: f.label,
                portraitLabel: f.portrait_desc || f.label,
                tokenBadge: f.token_desc || f.label,
                anatomyTopology: f.label,
                defenseBonus: 0,
                statDeltas: {},
              })),
            ]
          : [
              {
                formId: "base",
                label: "Base Form",
                portraitLabel: liveCharacter.name,
                tokenBadge: "Standard",
                anatomyTopology: "Standard",
                defenseBonus: 0,
                statDeltas: {},
              },
            ];

      const liveDisguises = [
        {
          presetId: "none",
          label: "True Identity",
          perceivedName: liveCharacter.true_name || liveCharacter.name,
          perceivedFaction: "",
          aliasHeat: 0,
          outfitSummary: "",
        },
        ...liveCharacter.disguise_presets.map((d) => ({
          presetId: d.preset_id,
          label: d.label,
          perceivedName: d.presented_name,
          perceivedFaction: "Alias",
          outfitSummary: d.label,
          aliasHeat: 0,
        })),
      ];

      const liveCaps: readonly CapabilityEntry[] = liveCharacter.capabilities.map((c) => {
        const cat: CapabilityEntry["category"] =
          c.category === "reaction"
            ? "reaction"
            : c.category === "passive_stance" || c.category === "stance"
              ? "passive_stance"
              : c.category === "spell_power" || c.category === "power" || c.category === "spell"
                ? "spell_power"
                : "action_feat";
        const activeSet = new Set(liveCharacter.active_stances ?? []);
        const sustainedSet = new Set(liveCharacter.sustained_capabilities ?? []);
        const preparedSet = new Set(liveCharacter.prepared_actions ?? []);
        const rawCosts = (c as { resource_costs?: unknown }).resource_costs;
        const firstCost = Array.isArray(rawCosts)
          ? (rawCosts[0] as { pool_id?: string; amount?: number } | undefined)
          : undefined;
        const poolCostEntries =
          c.pool_costs && typeof c.pool_costs === "object" ? Object.entries(c.pool_costs) : [];
        const usesPoolId = firstCost?.pool_id ?? poolCostEntries[0]?.[0];
        const liveUsesRem =
          usesPoolId && typeof liveCharacter.pools[usesPoolId] === "number"
            ? liveCharacter.pools[usesPoolId]
            : undefined;
        const liveUsesMax =
          usesPoolId && typeof liveCharacter.pool_maxes[usesPoolId] === "number"
            ? liveCharacter.pool_maxes[usesPoolId]
            : liveUsesRem;
        const costLabel =
          c.unlocked === false
            ? `Locked: ${c.lock_reason ?? "locked"}`
            : poolCostEntries.length > 0
              ? poolCostEntries.map(([pk, amt]) => `${amt} ${pk}`).join(", ")
              : firstCost?.pool_id
                ? `${firstCost.amount ?? 1} ${firstCost.pool_id}`
                : "VM";
        return {
          id: c.action_id,
          name: c.label || c.name || c.action_id,
          category: cat,
          actionCost: "1 Action",
          resourceCost: costLabel,
          usesRemaining: liveUsesRem,
          usesMax: liveUsesMax,
          formulaNote: c.description || c.action_id,
          command: c.action_id,
          active: activeSet.has(c.action_id),
          sustained: sustainedSet.has(c.action_id),
          preparable: Boolean(c.preparable),
          prepared: Boolean(c.prepared) || preparedSet.has(c.action_id),
          reactionPolicy:
            (liveCharacter.reaction_policies[c.action_id] as ReactionPolicy | undefined) ??
            "always_ask",
        };
      });

      const rawInvItems = liveCharacter.inventory?.items;
      let nextInventory: typeof prev.inventory = [];
      let nextContainers: typeof prev.containers = [];
      if (rawInvItems && !Array.isArray(rawInvItems) && typeof rawInvItems === "object") {
        const attachments = liveCharacter.inventory?.attachments ?? {};
        const worn = new Set(liveCharacter.inventory?.worn_items ?? []);
        const parents = liveCharacter.inventory?.parent_container ?? {};
        const attachByItem = new Map<string, string>();
        for (const [slotId, itemId] of Object.entries(attachments)) {
          attachByItem.set(itemId, slotId);
        }
        const mappedItems = Object.values(rawInvItems).map((raw) => {
          const itemId = String(raw.item_id ?? "");
          const equippedSlot = attachByItem.get(itemId);
          const wearable = raw.wearable as { layer_id?: string } | null | undefined;
          const layer = worn.has(itemId)
            ? (normalizeApparelLayer(wearable?.layer_id) ?? "outer_armor_coat")
            : equippedSlot
              ? ("cloak_accessories" as const)
              : null;
          const rawProv = String(raw.provenance_state ?? "starter");
          const mappedProv:
            | "starter"
            | "looted"
            | "crafted"
            | "stolen"
            | "planted"
            | "contraband" =
            rawProv === "looted"
              ? "looted"
              : rawProv === "crafted"
                ? "crafted"
                : rawProv === "stolen"
                  ? "stolen"
                  : rawProv === "planted"
                    ? "planted"
                    : rawProv === "contraband"
                      ? "contraband"
                      : "starter";
          return {
            itemId,
            name: String(raw.name ?? itemId),
            weight: Number(raw.unit_weight ?? 1),
            quantity: Number(raw.quantity ?? 1),
            equippedLayer: layer,
            containerId: parents[itemId] ?? "root_carry",
            provenance: mappedProv,
            tags: Array.isArray(raw.tags) ? raw.tags.map(String) : [],
          };
        });
        const foundContainers = Object.values(rawInvItems)
          .filter((raw) => raw.container_capacity != null)
          .map((raw) => ({
            containerId: String(raw.item_id ?? ""),
            name: String(raw.name ?? "Container"),
            capacityWeight: Number(
              (raw.container_capacity as { max_weight?: number } | undefined)?.max_weight ?? 30,
            ),
          }));
        nextInventory = mappedItems;
        nextContainers = [
          { containerId: "root_carry", name: "Root Carry", capacityWeight: 60 },
          ...foundContainers,
        ];
      }

      const rawProps = liveCharacter.properties;
      const liveAncestry = typeof rawProps.ancestry === "string" ? rawProps.ancestry : "";
      const liveArchetype = typeof rawProps.archetype === "string" ? rawProps.archetype : "";
      const liveFaction = typeof rawProps.faction === "string" ? rawProps.faction : "";
      const liveLevel = typeof rawProps.level === "number" ? rawProps.level : 0;
      const liveDefense =
        typeof rawProps.defense === "number"
          ? rawProps.defense
          : typeof rawProps.armor_rating === "number"
            ? rawProps.armor_rating
            : 0;

      return {
        ...prev,
        name: liveCharacter.true_name || liveCharacter.name,
        ancestry: liveAncestry,
        archetype: liveArchetype,
        faction: liveFaction,
        level: liveLevel,
        xp:
          typeof (liveCharacter.advancement as unknown as { xp?: unknown } | null | undefined)
            ?.xp === "number"
            ? Number((liveCharacter.advancement as unknown as { xp: number }).xp)
            : prev.xp,
        baseDefense: liveDefense,
        disablePlayerFacingRolls: liveCharacter.disable_player_facing_rolls,
        reactionAvailable: liveCharacter.reaction_available,
        activeFormId: liveCharacter.active_form_id || "base",
        activeDisguiseId: liveCharacter.active_disguise?.preset_id || "none",
        stats: nextStats,
        pools: nextPools,
        forms: liveForms,
        disguises: liveDisguises,
        capabilities: liveCaps,
        inventory: nextInventory,
        containers: nextContainers,
        auditLog: liveCharacter.audit_log.map((a, idx) => ({
          id: `live_audit_${idx}`,
          action: a.action,
          detail: a.detail,
        })),
      };
    });
  }, [liveCharacter]);

  const activeForm =
    sheet.forms.find((f) => f.formId === sheet.activeFormId) ?? sheet.forms[0];
  const activeDisguise =
    sheet.disguises.find((d) => d.presetId === sheet.activeDisguiseId) ?? sheet.disguises[0];

  const activeDefenseStanceBonus = sheet.capabilities
    .filter((c) => c.category === "passive_stance" && c.active)
    .reduce((sum, c) => sum + (c.defenseDelta ?? 0), 0);

  const totalDefense = sheet.baseDefense + activeForm.defenseBonus + activeDefenseStanceBonus;
  const showingMasked = sheet.perceivedIdentityView && activeDisguise.presetId !== "none";
  const displayedIdentityName = showingMasked ? activeDisguise.perceivedName : sheet.name;
  const displayedFaction = showingMasked ? activeDisguise.perceivedFaction : sheet.faction;

  function appendAudit(action: string, detail: string) {
    setSheet((prev) => ({
      ...prev,
      auditLog: [
        { id: `audit_${prev.auditLog.length + 1}`, action, detail },
        ...prev.auditLog,
      ],
    }));
  }

  function handleSaveOverrides() {
    setSheet((prev) => ({
      ...prev,
      stats: prev.stats.map((stat) => {
        const raw = overrideDrafts[stat.id];
        if (raw === undefined || raw.trim() === "") return stat;
        const parsed = Number(raw);
        if (!Number.isFinite(parsed)) return stat;
        return { ...stat, overrideValue: parsed };
      }),
      auditLog: [
        {
          id: `audit_${prev.auditLog.length + 1}`,
          action: "SHEET_OVERRIDE",
          detail: `Updated direct-sheet overrides (${Object.entries(overrideDrafts)
            .map(([k, v]) => `${k.toUpperCase()}=${v}`)
            .join(", ") || "unchanged"}).`,
        },
        ...prev.auditLog,
      ],
    }));
    const msg = "Committed SHEET_OVERRIDE changes to Character Vault.";
    setStatusNote(msg);
    announce(msg);
    if (onSheetAction) {
      const numericOverrides: Record<string, number> = {};
      for (const [k, raw] of Object.entries(overrideDrafts)) {
        const parsed = Number(raw);
        if (raw.trim() !== "" && Number.isFinite(parsed)) numericOverrides[k] = parsed;
      }
      if (Object.keys(numericOverrides).length > 0) {
        void onSheetAction("sheet_override", {
          property_overrides: numericOverrides,
          reason: "desktop_sheet_edit",
        });
      }
    }
  }

  function handleCommitAdvancement(advancementId: string, paradigm?: string) {
    if (onSheetAction) {
      void onSheetAction("commit_advancement", {
        advancement_id: advancementId,
        ...(paradigm ? { paradigm } : {}),
      }).then((res) => {
        const typed = res as { summary?: Record<string, unknown> } | undefined;
        if (typed?.summary) setLastAdvDiff(typed.summary);
        setStatusNote(`Committed ruleset advancement: ${advancementId}.`);
      });
    }
    const target = sheet.advancements.find((a) => a.id === advancementId);
    if (!target || target.applied || sheet.xp < target.xpCost) return;
    setSheet((prev) => ({
      ...prev,
      level: target.kind === "level_up" ? prev.level + 1 : prev.level,
      xp: prev.xp - target.xpCost,
      stats: target.statBonus
        ? prev.stats.map((s) =>
            s.id === target.statBonus?.statId
              ? { ...s, baseValue: s.baseValue + target.statBonus.delta }
              : s,
          )
        : prev.stats,
      pools:
        target.kind === "level_up"
          ? prev.pools.map((p) =>
              p.id === "hp"
                ? { ...p, max: p.max + 6, current: p.current + 6 }
                : p.id === "ward"
                  ? { ...p, max: p.max + 1, current: p.current + 1 }
                  : p,
            )
          : prev.pools,
      advancements: prev.advancements.map((a) =>
        a.id === advancementId ? { ...a, applied: true } : a,
      ),
      auditLog: [
        {
          id: `audit_${prev.auditLog.length + 1}`,
          action: "ADVANCEMENT",
          detail: `Applied ${target.name} (-${target.xpCost} XP).`,
        },
        ...prev.auditLog,
      ],
    }));
    const msg = `Committed advancement: ${target.name}.`;
    setStatusNote(msg);
    announce(msg);
  }

  function handleApplyBuilder(payload: BuilderApplyPayload) {
    if (onSheetAction) {
      const sels = payload.selections ?? {};
      void (async () => {
        await onSheetAction("apply_character_creation", {
          name: payload.name,
          selections: sels,
        });
        if (Object.keys(sels).length === 0 && Object.keys(payload.statsPatch ?? {}).length > 0) {
          await onSheetAction("sheet_override", {
            property_overrides: payload.statsPatch,
          });
        }
      })();
    }
    setSheet((prev) => ({
      ...prev,
      name: payload.name,
      ancestry: payload.ancestry,
      archetype: payload.archetype,
      stats: prev.stats.map((s) =>
        payload.statsPatch[s.id] !== undefined
          ? { ...s, baseValue: payload.statsPatch[s.id], overrideValue: null }
          : s,
      ),
      auditLog: [
        {
          id: `audit_${prev.auditLog.length + 1}`,
          action: "BUILDER_APPLY",
          detail: `Rebuilt character via ${payload.mode} as ${payload.name} (${payload.ancestry} ${payload.archetype}).`,
        },
        ...prev.auditLog,
      ],
    }));
    const msg = `Applied ${payload.mode} build for ${payload.name}.`;
    setStatusNote(msg);
    announce(msg);
  }

  function handleUseCapability(id: string) {
    if (isSpectator) return;
    const target = sheet.capabilities.find((c) => c.id === id);
    if (!target) return;
    if (onSheetAction) {
      void onSheetAction("use_capability", { action_id: id });
    } else if (onSendCommand) {
      onSendCommand(`use ${target.id || id}`);
    }
    setSheet((prev) => ({
      ...prev,
      capabilities: prev.capabilities.map((c) =>
        c.id === id && c.usesRemaining !== undefined
          ? { ...c, usesRemaining: Math.max(0, c.usesRemaining - 1) }
          : c,
      ),
    }));
    const msg = sheet.disablePlayerFacingRolls
      ? `Applied ${target.name} directly (player-facing roll bypassed).`
      : `Resolved ${target.name} deterministically.`;
    setStatusNote(msg);
    announce(msg);
  }

  return (
    <section className="char-workspace" aria-label="Dynamic Character Sheet">
      {/* Hero Portrait, Token Auto-Swap, Form Switcher & Disguise Wardrobe */}
      <div className="char-hero-card">
        <div style={{ display: "flex", alignItems: "center", gap: "1rem" }}>
          {liveCharacter?.portrait_svg && (
            <img
              className="char-portrait-svg"
              alt={`Portrait of ${displayedIdentityName}`}
              src={`data:image/svg+xml;utf8,${encodeURIComponent(liveCharacter.portrait_svg)}`}
              width={72}
              height={72}
            />
          )}
          <div>
            <h3 data-testid="char-display-name">
              {displayedIdentityName}
              {(!liveCharacter || sheet.level > 0 || sheet.ancestry || sheet.archetype) && (
                <>
                  {" "}
                  ·{sheet.level > 0 ? ` Level ${sheet.level}` : ""}
                  {sheet.ancestry ? ` ${sheet.ancestry}` : ""}
                  {sheet.archetype ? ` ${sheet.archetype}` : ""}
                </>
              )}
            </h3>
            {(!liveCharacter || displayedFaction || sheet.baseDefense > 0) && (
              <p>
                {displayedFaction && (
                  <>
                    Faction: <strong>{displayedFaction}</strong>
                  </>
                )}
                {displayedFaction && (!liveCharacter || sheet.baseDefense > 0) ? " · " : ""}
                {(!liveCharacter || sheet.baseDefense > 0) && (
                  <>
                    Derived Defense: <strong data-testid="char-defense">{totalDefense}</strong>{" "}
                    (Base {sheet.baseDefense} + Form {activeForm.defenseBonus} + Stance{" "}
                    {activeDefenseStanceBonus})
                  </>
                )}
              </p>
            )}
            <div className="vtt-badge-row">
              <span className="status-pill" data-testid="char-portrait-preview">
                Portrait: {activeForm.portraitLabel}
              </span>
              <span className="status-pill" data-testid="char-token-preview">
                Token: {activeForm.tokenBadge}
              </span>
              <span className="status-pill" data-testid="char-topology-badge">
                Anatomy: {activeForm.anatomyTopology}
              </span>
              {activeDisguise.presetId !== "none" && (
                <span className="status-pill">
                  Disguise: {activeDisguise.label} (Heat {activeDisguise.aliasHeat})
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="vtt-badge-row">
          {canEditSheet && (
            <button
              type="button"
              className="btn btn-secondary"
              aria-pressed={sheet.overrideEditMode}
              onClick={() =>
                setSheet((prev) => ({ ...prev, overrideEditMode: !prev.overrideEditMode }))
              }
            >
              SHEET_OVERRIDE Edit Mode
            </button>
          )}
          {(isGm || !liveCharacter) && (
            <button
              type="button"
              className="btn btn-secondary"
              aria-pressed={sheet.disablePlayerFacingRolls}
              onClick={() => {
                setSheet((prev) => ({
                  ...prev,
                  disablePlayerFacingRolls: !prev.disablePlayerFacingRolls,
                }));
                if (onSheetAction) {
                  void onSheetAction("toggle_roll_bypass", {});
                }
              }}
            >
              Bypass Player Rolls
            </button>
          )}
          {!isSpectator && (
            <>
              {showBuilder && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setBuilderOpen(true)}
                >
                  3-Mode Builder
                </button>
              )}
              {showAdvancement && (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => setAdvancementOpen(true)}
                >
                  Advancement Drawer ({sheet.xp} XP)
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {/* Form Switcher Pill + Disguise Wardrobe Preset Switcher */}
      <div className="vtt-controls-row">
        {showForms && (
          <div role="group" aria-label="Form Switcher Pill" className="vtt-toolbar-group">
            {sheet.forms.map((form) => (
              <button
                key={form.formId}
                type="button"
                className="btn btn-secondary"
                aria-pressed={sheet.activeFormId === form.formId}
                onClick={() => {
                  setSheet((prev) => ({ ...prev, activeFormId: form.formId }));
                  announce(`Transformed into ${form.label}`);
                  if (onSheetAction) {
                    void onSheetAction(
                      form.formId === "base" ? "revert_form" : "shift_form",
                      { form_id: form.formId },
                    );
                  }
                }}
              >
                {form.label}
              </button>
            ))}
          </div>
        )}

        {showDisguise && (
          <div className="control-inline">
            <label htmlFor={disguiseSelectId}>Disguise Wardrobe</label>
            <select
              id={disguiseSelectId}
              value={sheet.activeDisguiseId}
              onChange={(e) => {
                const presetId = e.target.value;
                setSheet((prev) => ({ ...prev, activeDisguiseId: presetId }));
                if (onSheetAction) {
                  if (presetId === "none") {
                    void onSheetAction("blow_disguise", {});
                  } else {
                    const chosen = sheet.disguises.find((d) => d.presetId === presetId);
                    void onSheetAction("don_disguise", {
                      preset_id: presetId,
                      apparent_name: chosen?.perceivedName ?? presetId,
                    });
                  }
                }
              }}
            >
              {sheet.disguises.map((preset) => (
                <option key={preset.presetId} value={preset.presetId}>
                  {preset.label}
                </option>
              ))}
            </select>
          </div>
        )}

        <button
          type="button"
          className="btn btn-secondary"
          aria-pressed={sheet.perceivedIdentityView}
          onClick={() =>
            setSheet((prev) => ({
              ...prev,
              perceivedIdentityView: !prev.perceivedIdentityView,
            }))
          }
        >
          Perceived Identity View
        </button>
      </div>

      {statusNote && (
        <p role="status" className="vtt-status-line">
          {statusNote}
        </p>
      )}

      {/* Derived Stats & Inline SHEET_OVERRIDE Mode */}
      <div className="char-stat-grid">
        {sheet.stats.map((stat) => {
          const formDelta = activeForm.statDeltas[stat.id] ?? 0;
          const baseOrOverride = stat.overrideValue ?? stat.baseValue;
          const effective = baseOrOverride + formDelta;
          const mod = computeStatModifier(effective);
          const inputId = `override-${stat.id}`;

          return (
            <div key={stat.id} className="char-stat-card">
              <strong>{stat.label}</strong>
              <span data-testid={`stat-value-${stat.id}`}>
                {liveCharacter
                  ? effective
                  : `${effective} (${mod >= 0 ? `+${mod}` : mod})`}
              </span>
              <span className="vtt-muted-note">
                Base {stat.baseValue}
                {stat.overrideValue !== null ? ` · Override ${stat.overrideValue}` : ""}
                {formDelta !== 0 ? ` · Form +${formDelta}` : ""}
              </span>
              {sheet.overrideEditMode && (
                <div className="control-inline">
                  <label htmlFor={inputId}>Override {stat.label}</label>
                  <input
                    id={inputId}
                    type="number"
                    value={overrideDrafts[stat.id] ?? String(baseOrOverride)}
                    onChange={(e) =>
                      setOverrideDrafts((prev) => ({ ...prev, [stat.id]: e.target.value }))
                    }
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {sheet.overrideEditMode && (
        <div>
          <button type="button" className="btn btn-primary" onClick={handleSaveOverrides}>
            Save SHEET_OVERRIDE Values
          </button>
        </div>
      )}

      {/* Resource Pools */}
      <div className="vtt-controls-row">
        {sheet.pools.map((pool) => (
          <div key={pool.id} className="status-pill">
            <span>
              {pool.label}: {pool.current}/{pool.max}
            </span>
            {canEditSheet && (
              <>
                <button
                  type="button"
                  className="btn-bookmark"
                  aria-label={`Spend ${pool.label}`}
                  onClick={() => {
                    if (onSheetAction) {
                      void onSheetAction("adjust_pool", { pool_id: pool.id, delta: -1 });
                    }
                    setSheet((prev) => ({
                      ...prev,
                      pools: prev.pools.map((p) =>
                        p.id === pool.id ? { ...p, current: Math.max(0, p.current - 1) } : p,
                      ),
                    }));
                  }}
                >
                  -1
                </button>
                <button
                  type="button"
                  className="btn-bookmark"
                  aria-label={`Restore ${pool.label}`}
                  onClick={() => {
                    if (onSheetAction) {
                      void onSheetAction("adjust_pool", { pool_id: pool.id, delta: 1 });
                    }
                    setSheet((prev) => ({
                      ...prev,
                      pools: prev.pools.map((p) =>
                        p.id === pool.id ? { ...p, current: Math.min(p.max, p.current + 1) } : p,
                      ),
                    }));
                  }}
                >
                  +1
                </button>
              </>
            )}
          </div>
        ))}
      </div>

      {/* Sub-Tabs: 4-Tab Capabilities Deck, Layered Inventory & Apparel, Audit Log */}
      <AccessibleTabs
        label="Character Sheet Sections"
        tabs={visibleSubTabs}
        activeTabId={showLoot || subTab !== "inventory" ? subTab : "deck"}
        onSelectTab={setSubTab}
        renderPanel={(tabId) => {
          if (tabId === "deck") {
            return (
              <CapabilitiesDeck
                capabilities={sheet.capabilities}
                disablePlayerFacingRolls={sheet.disablePlayerFacingRolls}
                reactionAvailable={sheet.reactionAvailable}
                preparationLimit={liveCharacter?.preparation_limit ?? null}
                onUseCapability={handleUseCapability}
                onTogglePrepared={(id) => {
                  if (isSpectator) return;
                  if (onSheetAction) {
                    void onSheetAction("prepare_capabilities", { toggle_action_id: id });
                  }
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, prepared: !c.prepared } : c,
                    ),
                  }));
                }}
                onToggleSustained={(id) => {
                  if (isSpectator) return;
                  if (onSheetAction) {
                    void onSheetAction("toggle_sustained", { action_id: id });
                  }
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, sustained: !c.sustained } : c,
                    ),
                  }));
                }}
                onToggleStance={(id) => {
                  if (isSpectator) return;
                  if (onSheetAction) {
                    void onSheetAction("toggle_stance", { action_id: id });
                  }
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, active: !c.active } : c,
                    ),
                  }));
                }}
                onToggleReactionAvailable={() => {
                  setSheet((prev) => ({ ...prev, reactionAvailable: !prev.reactionAvailable }));
                  if (onSheetAction) {
                    void onSheetAction("toggle_reaction", {});
                  }
                }}
                onChangeReactionPolicy={(id: string, policy: ReactionPolicy) => {
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, reactionPolicy: policy } : c,
                    ),
                  }));
                  if (onSheetAction) {
                    void onSheetAction("set_reaction_policy", {
                      capability_id: id,
                      policy,
                    });
                  }
                }}
                onPinToHotbar={(cap) => {
                  onPinCapabilityToHotbar?.(cap);
                  setStatusNote(`Pinned "${cap.name}" to MUD quick-action hotbar.`);
                }}
              />
            );
          }

          if (tabId === "inventory") {
            const presets = liveCharacter?.inventory?.outfit_presets
              ? Object.values(liveCharacter.inventory.outfit_presets)
              : [];
            const rawInvMeta = liveCharacter?.inventory as
              | { root_capacity?: { mode?: string }; body_locations?: string[] }
              | undefined;
            const capMode = rawInvMeta?.root_capacity?.mode;
            const weightUnit =
              capMode === "slot_count"
                ? "slots"
                : capMode === "bulk_points"
                  ? "bulk"
                  : "lb";
            const bodyLocations = Array.isArray(rawInvMeta?.body_locations)
              ? rawInvMeta.body_locations.map(String)
              : [];
            return (
              <InventoryApparelPanel
                inventory={sheet.inventory}
                containers={sheet.containers}
                outfitPresets={presets}
                weightUnit={weightUnit}
                bodyLocations={bodyLocations}
                cosmeticTransmogEnabled={Boolean(
                  liveCharacter?.inventory?.cosmetic_transmog_enabled,
                )}
                canToggleTransmog={
                  Boolean(onSheetAction) && ["host", "gm", "co_gm"].includes(seatRole)
                }
                transmogOverrides={liveCharacter?.inventory?.transmog_overrides ?? {}}
                appearanceSummary={liveCharacter?.appearance ?? null}
                onSetTransmogOverride={(location, itemId) => {
                  if (onSheetAction) {
                    void onSheetAction("set_transmog_override", {
                      location,
                      item_id: itemId,
                    });
                  }
                }}
                onToggleEquip={(itemId) => {
                  const target = sheet.inventory.find((i) => i.itemId === itemId);
                  if (onSheetAction) {
                    if (target?.equippedLayer) {
                      const slotMap = liveCharacter?.inventory?.attachments ?? {};
                      const boundSlot = Object.entries(slotMap).find(([, iid]) => iid === itemId)?.[0];
                      if (boundSlot) {
                        void onSheetAction("unequip_item", { slot_id: boundSlot });
                      } else {
                        void onSheetAction("doff_item", { item_id: itemId });
                      }
                    } else {
                      const firstSlot = liveCharacter?.inventory?.attachment_nodes?.[0] ?? "main_hand";
                      void onSheetAction("equip_item", { item_id: itemId, slot_id: firstSlot });
                    }
                  }
                  setSheet((prev) => {
                    const fallbackContainer = prev.containers[0]?.containerId ?? "root_carry";
                    return {
                      ...prev,
                      inventory: prev.inventory.map((item) => {
                        if (item.itemId !== itemId) return item;
                        if (item.equippedLayer) {
                          return { ...item, equippedLayer: null, containerId: fallbackContainer };
                        }
                        return { ...item, equippedLayer: "cloak_accessories", containerId: null };
                      }),
                    };
                  });
                  appendAudit("INVENTORY_EQUIP", `Toggled equip state on item '${itemId}'.`);
                }}
                onMoveToContainer={(itemId, containerId) => {
                  if (onSheetAction) {
                    void onSheetAction("move_to_container", {
                      item_id: itemId,
                      container_id: containerId === "root_carry" ? null : containerId,
                    });
                  }
                  setSheet((prev) => ({
                    ...prev,
                    inventory: prev.inventory.map((item) =>
                      item.itemId === itemId ? { ...item, containerId, equippedLayer: null } : item,
                    ),
                  }));
                }}
                onWearDoff={(itemId, shouldWear) => {
                  if (onSheetAction) {
                    void onSheetAction(shouldWear ? "wear_item" : "doff_item", { item_id: itemId });
                  }
                }}
                onSaveOutfitPreset={(presetId, label) => {
                  if (onSheetAction) {
                    void onSheetAction("save_outfit_preset", { preset_id: presetId, label });
                  }
                }}
                onApplyOutfitPreset={(presetId) => {
                  if (onSheetAction) {
                    void onSheetAction("apply_outfit_preset", { preset_id: presetId });
                  }
                }}
                onToggleTransmog={(enabled) => {
                  if (onSheetAction) {
                    void onSheetAction("toggle_cosmetic_transmog", { enabled });
                  }
                }}
              />
            );
          }

          return (
            <ul className="drawer-list" aria-label="Sheet Override Audit Log">
              {sheet.auditLog.map((entry) => (
                <li key={entry.id} className="mud-log-row">
                  <span>
                    <strong>[{entry.action}]</strong> {entry.detail}
                  </span>
                </li>
              ))}
            </ul>
          );
        }}
      />

      {/* Sheet & Portable .rpgcharacter Archive Bar */}
      <div className="vtt-controls-row" role="group" aria-label="Character Sheet and Archives">
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            if (onSheetAction) {
              void onSheetAction("export_sheet_text", { format: "markdown" }).then((res) => {
                const typed = res as { content?: string };
                setExportedSheetText(typed.content ?? "");
              });
            } else {
              setExportedSheetText(`# ${sheet.name}\n- Defense: ${totalDefense}`);
            }
          }}
        >
          Export Sheet (Markdown)
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            if (onSheetAction) {
              void onSheetAction("export_sheet_text", { format: "html" }).then((res) => {
                const typed = res as { content?: string };
                setExportedSheetText(typed.content ?? "");
              });
            } else {
              setExportedSheetText(`<h1>${sheet.name}</h1><p>Defense: ${totalDefense}</p>`);
            }
          }}
        >
          Export HTML Sheet
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            if (window.meddahDesktop?.printToPDF) {
              void window.meddahDesktop.printToPDF({ defaultFilename: `${sheet.name}-sheet.pdf` });
            } else if (typeof window.print === "function") {
              window.print();
            }
          }}
        >
          Print / Save PDF Sheet
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => {
            if (!onSheetAction) return;
            void onSheetAction("export_character_package", {}).then((res) => {
              const typed = res as { archive_base64?: string; filename?: string };
              setExportedPackageB64(typed.archive_base64 ?? "");
              setStatusNote(`Exported ${typed.filename ?? "character.rpgcharacter"}.`);
            });
          }}
        >
          Export .rpgcharacter
        </button>
        <div className="control-inline">
          <label htmlFor={importPkgInputId}>Import .rpgcharacter (base64)</label>
          <input
            id={importPkgInputId}
            type="text"
            value={importPackageB64}
            onChange={(e) => setImportPackageB64(e.target.value)}
            placeholder="paste base64 archive..."
          />
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!importPackageB64.trim() || !onSheetAction}
            onClick={() => {
              if (!onSheetAction) return;
              void onSheetAction("import_character_package", {
                archive_base64: importPackageB64.trim(),
              }).then((res) => {
                const typed = res as { status?: string };
                setStatusNote(`Character import status: ${typed.status ?? "processed"}.`);
              });
            }}
          >
            Import .rpgcharacter
          </button>
        </div>
      </div>

      {liveCharacter?.pending_character_imports &&
        liveCharacter.pending_character_imports.length > 0 && (
          <div className="vtt-inspector-card" role="region" aria-label="Pending Character Imports">
            <strong>Pending Guest .rpgcharacter Imports:</strong>
            <ul className="drawer-list">
              {liveCharacter.pending_character_imports.map((imp) => (
                <li key={imp.import_id} className="mud-log-row">
                  <span>
                    {imp.report.name} ({imp.import_id} · hash: {imp.report.hash_match})
                  </span>
                  <div className="vtt-badge-row">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() =>
                        void onSheetAction?.("approve_character_import", {
                          import_id: imp.import_id,
                          approve: true,
                        })
                      }
                    >
                      Approve Import {imp.report.name}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        void onSheetAction?.("approve_character_import", {
                          import_id: imp.import_id,
                          approve: false,
                        })
                      }
                    >
                      Reject {imp.report.name}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

      {exportedSheetText && (
        <pre
          className="theme-export-preview"
          role="region"
          aria-label="Exported Character Sheet"
          tabIndex={0}
        >
          <code>{exportedSheetText}</code>
        </pre>
      )}
      {exportedPackageB64 && (
        <pre
          className="theme-export-preview"
          role="region"
          aria-label="Exported .rpgcharacter Archive"
          tabIndex={0}
        >
          <code>{exportedPackageB64}</code>
        </pre>
      )}

      <CharacterBuilderModal
        open={builderOpen}
        initialName={sheet.name}
        initialAncestry={sheet.ancestry}
        initialArchetype={sheet.archetype}
        creationGraph={liveCharacter?.creation_graph ?? null}
        onMatchConcept={
          onSheetAction
            ? async (concept) =>
                ((await onSheetAction("match_concept_draft", { concept })) as Record<
                  string,
                  unknown
                >) ?? {}
            : undefined
        }
        onRollPool={
          onSheetAction
            ? async (stepId, diceFormula, count, inOrder) =>
                ((await onSheetAction("roll_creation_pool", {
                  step_id: stepId,
                  dice_formula: diceFormula,
                  count,
                  in_order: inOrder,
                })) as { rolled_values?: number[]; in_order?: boolean }) ?? {}
            : undefined
        }
        onApplyBuild={handleApplyBuilder}
        onClose={() => setBuilderOpen(false)}
      />

      <AdvancementDrawer
        open={advancementOpen}
        level={sheet.level}
        xp={sheet.xp}
        advancements={sheet.advancements}
        liveAdvancement={liveCharacter?.advancement ?? null}
        lastDiff={lastAdvDiff}
        onCommitAdvancement={handleCommitAdvancement}
        onClose={() => setAdvancementOpen(false)}
      />
    </section>
  );
}
