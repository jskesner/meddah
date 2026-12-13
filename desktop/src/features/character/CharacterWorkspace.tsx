import { useEffect, useId, useState } from "react";
import { useAccessibility } from "../../accessibility/AccessibilityContext.tsx";
import { AccessibleTabs } from "../../components/AccessibleTabs.tsx";
import type { SessionSnapshot } from "../../services/types.ts";
import { AdvancementDrawer } from "./AdvancementDrawer.tsx";
import { CapabilitiesDeck } from "./CapabilitiesDeck.tsx";
import { CharacterBuilderModal, type BuilderApplyPayload } from "./CharacterBuilderModal.tsx";
import { InventoryApparelPanel } from "./InventoryApparelPanel.tsx";
import {
  computeStatModifier,
  createInitialCharacterState,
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
  onSheetAction,
  onPinCapabilityToHotbar,
}: {
  liveCharacter?: SessionSnapshot["character"] | null;
  onSheetAction?: (action: string, params?: Record<string, unknown>) => Promise<unknown>;
  onPinCapabilityToHotbar?: (cap: CapabilityEntry) => void;
}) {
  const [sheet, setSheet] = useState(() => createInitialCharacterState());
  const [subTab, setSubTab] = useState<string>("deck");
  const [builderOpen, setBuilderOpen] = useState(false);
  const [advancementOpen, setAdvancementOpen] = useState(false);
  const [overrideDrafts, setOverrideDrafts] = useState<Record<string, string>>({});
  const [statusNote, setStatusNote] = useState<string>("");

  const disguiseSelectId = useId();
  const { announce } = useAccessibility();

  useEffect(() => {
    if (!liveCharacter) return;
    setSheet((prev) => ({
      ...prev,
      name: liveCharacter.true_name || liveCharacter.name,
      disablePlayerFacingRolls: liveCharacter.disable_player_facing_rolls,
      reactionAvailable: liveCharacter.reaction_available,
      activeFormId: liveCharacter.active_form_id || prev.activeFormId,
      activeDisguiseId: liveCharacter.active_disguise?.preset_id || "none",
      stats: prev.stats.map((s) => {
        const liveVal = liveCharacter.properties[s.id];
        return typeof liveVal === "number" ? { ...s, baseValue: liveVal } : s;
      }),
      pools: prev.pools.map((p) => {
        const cur = liveCharacter.pools[p.id];
        const max = liveCharacter.pool_maxes[p.id];
        return typeof cur === "number"
          ? { ...p, current: cur, max: typeof max === "number" ? max : p.max }
          : p;
      }),
      auditLog:
        liveCharacter.audit_log.length > 0
          ? liveCharacter.audit_log.map((a, idx) => ({
              id: `live_audit_${idx}`,
              action: a.action,
              detail: a.detail,
            }))
          : prev.auditLog,
    }));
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

  function handleCommitAdvancement(advancementId: string) {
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
    if (onSheetAction) {
      void onSheetAction("commit_advancement", { option_id: advancementId });
    }
  }

  function handleApplyBuilder(payload: BuilderApplyPayload) {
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
    const target = sheet.capabilities.find((c) => c.id === id);
    if (!target) return;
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
        <div>
          <h3 data-testid="char-display-name">
            {displayedIdentityName} · Level {sheet.level} {sheet.ancestry} {sheet.archetype}
          </h3>
          <p>
            Faction: <strong>{displayedFaction}</strong> · Derived Defense:{" "}
            <strong data-testid="char-defense">{totalDefense}</strong> (Base {sheet.baseDefense} +
            Form {activeForm.defenseBonus} + Stance {activeDefenseStanceBonus})
          </p>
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

        <div className="vtt-badge-row">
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
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setBuilderOpen(true)}
          >
            3-Mode Builder
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setAdvancementOpen(true)}
          >
            Advancement Drawer ({sheet.xp} XP)
          </button>
        </div>
      </div>

      {/* Form Switcher Pill + Disguise Wardrobe Preset Switcher */}
      <div className="vtt-controls-row">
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
                {effective} ({mod >= 0 ? `+${mod}` : mod})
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
            <button
              type="button"
              className="btn-bookmark"
              aria-label={`Spend ${pool.label}`}
              onClick={() =>
                setSheet((prev) => ({
                  ...prev,
                  pools: prev.pools.map((p) =>
                    p.id === pool.id ? { ...p, current: Math.max(0, p.current - 1) } : p,
                  ),
                }))
              }
            >
              -1
            </button>
            <button
              type="button"
              className="btn-bookmark"
              aria-label={`Restore ${pool.label}`}
              onClick={() =>
                setSheet((prev) => ({
                  ...prev,
                  pools: prev.pools.map((p) =>
                    p.id === pool.id ? { ...p, current: Math.min(p.max, p.current + 1) } : p,
                  ),
                }))
              }
            >
              +1
            </button>
          </div>
        ))}
      </div>

      {/* Sub-Tabs: 4-Tab Capabilities Deck, Layered Inventory & Apparel, Audit Log */}
      <AccessibleTabs
        label="Character Sheet Sections"
        tabs={SHEET_SUB_TABS}
        activeTabId={subTab}
        onSelectTab={setSubTab}
        renderPanel={(tabId) => {
          if (tabId === "deck") {
            return (
              <CapabilitiesDeck
                capabilities={sheet.capabilities}
                disablePlayerFacingRolls={sheet.disablePlayerFacingRolls}
                reactionAvailable={sheet.reactionAvailable}
                onUseCapability={handleUseCapability}
                onToggleSustained={(id) =>
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, sustained: !c.sustained } : c,
                    ),
                  }))
                }
                onToggleStance={(id) =>
                  setSheet((prev) => ({
                    ...prev,
                    capabilities: prev.capabilities.map((c) =>
                      c.id === id ? { ...c, active: !c.active } : c,
                    ),
                  }))
                }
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
            return (
              <InventoryApparelPanel
                inventory={sheet.inventory}
                containers={sheet.containers}
                onToggleEquip={(itemId) => {
                  setSheet((prev) => ({
                    ...prev,
                    inventory: prev.inventory.map((item) => {
                      if (item.itemId !== itemId) return item;
                      if (item.equippedLayer) {
                        return { ...item, equippedLayer: null, containerId: "expedition_pack" };
                      }
                      return { ...item, equippedLayer: "accessory", containerId: null };
                    }),
                  }));
                  appendAudit("INVENTORY_EQUIP", `Toggled equip state on item '${itemId}'.`);
                }}
                onMoveToContainer={(itemId, containerId) => {
                  setSheet((prev) => ({
                    ...prev,
                    inventory: prev.inventory.map((item) =>
                      item.itemId === itemId ? { ...item, containerId, equippedLayer: null } : item,
                    ),
                  }));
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

      <CharacterBuilderModal
        open={builderOpen}
        initialName={sheet.name}
        initialAncestry={sheet.ancestry}
        initialArchetype={sheet.archetype}
        onApplyBuild={handleApplyBuilder}
        onClose={() => setBuilderOpen(false)}
      />

      <AdvancementDrawer
        open={advancementOpen}
        level={sheet.level}
        xp={sheet.xp}
        advancements={sheet.advancements}
        onCommitAdvancement={handleCommitAdvancement}
        onClose={() => setAdvancementOpen(false)}
      />
    </section>
  );
}
