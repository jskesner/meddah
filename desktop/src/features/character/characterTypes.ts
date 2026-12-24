export type ApparelLayerSlot =
  | "skin_tattoo"
  | "underlayer"
  | "base_clothing"
  | "mid_layer_vest"
  | "outer_armor_coat"
  | "cloak_accessories";

export function normalizeApparelLayer(raw: string | null | undefined): ApparelLayerSlot | null {
  if (!raw) return null;
  switch (raw) {
    case "skin_tattoo":
    case "underlayer":
    case "base_clothing":
    case "mid_layer_vest":
    case "outer_armor_coat":
    case "cloak_accessories":
      return raw;
    case "base_undergarment":
    case "under_layer":
      return "underlayer";
    case "inner_clothing":
      return "base_clothing";
    case "mid_layer":
      return "mid_layer_vest";
    case "protective_armor":
    case "outer_layer":
      return "outer_armor_coat";
    case "outer_garment":
    case "cloak_mantle":
    case "accessory":
      return "cloak_accessories";
    case "accessory_and_cosmetic":
      return "skin_tattoo";
    default:
      return "outer_armor_coat";
  }
}

export type CapabilityCategory = "spell_power" | "action_feat" | "passive_stance" | "reaction";
export type ReactionPolicy = "always_ask" | "smart_ask" | "auto_trigger" | "disabled";

export interface CharacterStat {
  id: string;
  label: string;
  baseValue: number;
  overrideValue: number | null;
}

export interface ResourcePool {
  id: string;
  label: string;
  current: number;
  max: number;
}

export interface CharacterFormPreset {
  formId: string;
  label: string;
  portraitLabel: string;
  tokenBadge: string;
  anatomyTopology: string;
  statDeltas: Record<string, number>;
  defenseBonus: number;
}

export interface DisguisePreset {
  presetId: string;
  label: string;
  perceivedName: string;
  perceivedFaction: string;
  aliasHeat: number;
  outfitSummary: string;
}

export interface InventoryItemNode {
  itemId: string;
  name: string;
  weight: number;
  quantity: number;
  equippedLayer: ApparelLayerSlot | null;
  containerId: string | null;
  provenance: "starter" | "looted" | "crafted" | "stolen" | "planted" | "contraband";
  tags: readonly string[];
}

export interface ContainerNode {
  containerId: string;
  name: string;
  capacityWeight: number;
}

export interface CapabilityEntry {
  id: string;
  name: string;
  category: CapabilityCategory;
  actionCost: string;
  resourceCost: string;
  usesRemaining?: number;
  usesMax?: number;
  active?: boolean;
  sustained?: boolean;
  preparable?: boolean;
  prepared?: boolean;
  reactionPolicy?: ReactionPolicy;
  formulaNote: string;
  defenseDelta?: number;
  attackDelta?: number;
}

export interface AdvancementOption {
  id: string;
  name: string;
  kind: "level_up" | "feat" | "skill_rank";
  xpCost: number;
  prerequisite: string;
  summary: string;
  statBonus?: { statId: string; delta: number };
  applied: boolean;
}

export interface SheetAuditEntry {
  id: string;
  action: string;
  detail: string;
}

export interface CharacterSheetState {
  name: string;
  ancestry: string;
  archetype: string;
  faction: string;
  level: number;
  xp: number;
  baseDefense: number;
  activeFormId: string;
  activeDisguiseId: string;
  perceivedIdentityView: boolean;
  overrideEditMode: boolean;
  disablePlayerFacingRolls: boolean;
  reactionAvailable: boolean;
  stats: readonly CharacterStat[];
  pools: readonly ResourcePool[];
  forms: readonly CharacterFormPreset[];
  disguises: readonly DisguisePreset[];
  containers: readonly ContainerNode[];
  inventory: readonly InventoryItemNode[];
  capabilities: readonly CapabilityEntry[];
  advancements: readonly AdvancementOption[];
  auditLog: readonly SheetAuditEntry[];
}

export function computeStatModifier(score: number): number {
  return Math.floor((score - 10) / 2);
}

export function createInitialCharacterState(): CharacterSheetState {
  return {
    name: "Rowan",
    ancestry: "Human",
    archetype: "Crypt Warden",
    faction: "Ashfall Watch",
    level: 1,
    xp: 650,
    baseDefense: 14,
    activeFormId: "humanoid",
    activeDisguiseId: "none",
    perceivedIdentityView: false,
    overrideEditMode: false,
    disablePlayerFacingRolls: false,
    reactionAvailable: true,
    stats: [
      { id: "str", label: "STR", baseValue: 16, overrideValue: null },
      { id: "dex", label: "DEX", baseValue: 14, overrideValue: null },
      { id: "con", label: "CON", baseValue: 15, overrideValue: null },
      { id: "int", label: "INT", baseValue: 12, overrideValue: null },
      { id: "wis", label: "WIS", baseValue: 14, overrideValue: null },
      { id: "cha", label: "CHA", baseValue: 10, overrideValue: null },
    ],
    pools: [
      { id: "hp", label: "Hit Points", current: 28, max: 32 },
      { id: "ward", label: "Ward Charges", current: 2, max: 3 },
      { id: "focus", label: "Focus", current: 4, max: 4 },
    ],
    forms: [
      {
        formId: "humanoid",
        label: "Humanoid (Base)",
        portraitLabel: "Rowan — Armored Warden",
        tokenBadge: "Rowan",
        anatomyTopology: "biped_standard",
        statDeltas: {},
        defenseBonus: 0,
      },
      {
        formId: "dire_wolf",
        label: "Dire Wolf (Wild Shape)",
        portraitLabel: "Rowan — Silver-Furred Wolf",
        tokenBadge: "Dire Wolf [Rowan]",
        anatomyTopology: "quadruped_beast",
        statDeltas: { str: 4, dex: 2 },
        defenseBonus: 1,
      },
      {
        formId: "mist_form",
        label: "Aether Mist (Spectral)",
        portraitLabel: "Rowan — Translucent Mist",
        tokenBadge: "Mist Wisp [Rowan]",
        anatomyTopology: "amorphous_ethereal",
        statDeltas: { dex: 4 },
        defenseBonus: 3,
      },
    ],
    disguises: [
      {
        presetId: "none",
        label: "True Identity",
        perceivedName: "Rowan",
        perceivedFaction: "Ashfall Watch",
        aliasHeat: 0,
        outfitSummary: "Ashfall Watch surcoat over iron mail",
      },
      {
        presetId: "crypt_acolyte",
        label: "Crypt Acolyte",
        perceivedName: "Brother Corvus",
        perceivedFaction: "Sunken Order",
        aliasHeat: 1,
        outfitSummary: "Ashen cowl, bone rosary, and stamped censer",
      },
      {
        presetId: "guild_envoy",
        label: "Guild Envoy",
        perceivedName: "Factor Halen",
        perceivedFaction: "Lantern Guild",
        aliasHeat: 2,
        outfitSummary: "Brass-trimmed cape and velvet ledger satchel",
      },
    ],
    containers: [
      { containerId: "belt_pouch", name: "Belt Pouch", capacityWeight: 6 },
      { containerId: "expedition_pack", name: "Expedition Pack", capacityWeight: 30 },
    ],
    inventory: [
      {
        itemId: "item_tunic",
        name: "Padded Gambeson",
        weight: 3,
        quantity: 1,
        equippedLayer: "underlayer",
        containerId: null,
        provenance: "starter",
        tags: ["light_armor", "cloth"],
      },
      {
        itemId: "item_mail",
        name: "Iron Mail Hauberk",
        weight: 12,
        quantity: 1,
        equippedLayer: "outer_armor_coat",
        containerId: null,
        provenance: "starter",
        tags: ["metal", "armor"],
      },
      {
        itemId: "item_cloak",
        name: "Cryptwarden Mantle",
        weight: 2,
        quantity: 1,
        equippedLayer: "cloak_accessories",
        containerId: null,
        provenance: "looted",
        tags: ["warded", "stealth"],
      },
      {
        itemId: "item_sigil",
        name: "Ward Sigil Medallion",
        weight: 1,
        quantity: 1,
        equippedLayer: "cloak_accessories",
        containerId: null,
        provenance: "crafted",
        tags: ["focus", "ward"],
      },
      {
        itemId: "item_chalk",
        name: "Silver Chalk",
        weight: 1,
        quantity: 2,
        equippedLayer: null,
        containerId: "belt_pouch",
        provenance: "starter",
        tags: ["tool"],
      },
      {
        itemId: "item_lantern",
        name: "Storm Lantern",
        weight: 4,
        quantity: 1,
        equippedLayer: null,
        containerId: "expedition_pack",
        provenance: "looted",
        tags: ["light_source"],
      },
    ],
    capabilities: [
      {
        id: "cap_ward_shield",
        name: "Ward Litany Aegis",
        category: "spell_power",
        actionCost: "1 Action",
        resourceCost: "1 Ward Charge",
        usesRemaining: 2,
        usesMax: 3,
        sustained: true,
        formulaNote: "+2 Ward Defense until end of scene",
      },
      {
        id: "cap_astrolabe_pulse",
        name: "Astrolabe Sight Pulse",
        category: "spell_power",
        actionCost: "1 Action",
        resourceCost: "1 Focus",
        usesRemaining: 3,
        usesMax: 3,
        sustained: false,
        formulaNote: "Reveal hidden exits within 30 ft",
      },
      {
        id: "cap_warden_strike",
        name: "Sun-Steel Cleave",
        category: "action_feat",
        actionCost: "1 Action",
        resourceCost: "At Will",
        usesRemaining: 1,
        usesMax: 1,
        formulaNote: "1d20 + @str_mod + prof -> 1d10 + @str_mod radiant",
      },
      {
        id: "cap_defensive_stance",
        name: "Defensive Stance",
        category: "passive_stance",
        actionCost: "Toggle Stance",
        resourceCost: "Passive",
        active: false,
        defenseDelta: 2,
        formulaNote: "+2 Defense while shielding allies",
      },
      {
        id: "cap_power_attack",
        name: "Heavy Cleave Stance",
        category: "passive_stance",
        actionCost: "Toggle Stance",
        resourceCost: "Passive",
        active: false,
        attackDelta: -2,
        formulaNote: "-2 Hit / +4 Damage on melee strikes",
      },
      {
        id: "cap_opp_attack",
        name: "Opportunity Attack",
        category: "reaction",
        actionCost: "Reaction",
        resourceCost: "1 Reaction",
        reactionPolicy: "always_ask",
        formulaNote: "Triggers when foe leaves melee reach",
      },
      {
        id: "cap_ward_intercept",
        name: "Ward Shield Intercept",
        category: "reaction",
        actionCost: "Reaction",
        resourceCost: "1 Ward Charge",
        reactionPolicy: "smart_ask",
        formulaNote: "+4 AC when targeted by ranged/spell attack",
      },
    ],
    advancements: [
      {
        id: "adv_level_2",
        name: "Level 2 Warden Tier",
        kind: "level_up",
        xpCost: 500,
        prerequisite: "Level 1",
        summary: "+1 Level, +6 Max HP, +1 Ward Charge",
        applied: false,
      },
      {
        id: "adv_sentinel_reflex",
        name: "Feat: Sentinel Reflexes",
        kind: "feat",
        xpCost: 150,
        prerequisite: "DEX 12+",
        summary: "+2 DEX and smart reaction trigger discount",
        statBonus: { statId: "dex", delta: 2 },
        applied: false,
      },
      {
        id: "adv_arcana_rank",
        name: "Skill Rank: Crypt Lore +2",
        kind: "skill_rank",
        xpCost: 100,
        prerequisite: "None",
        summary: "+2 INT for cipher & astrolabe checks",
        statBonus: { statId: "int", delta: 2 },
        applied: false,
      },
    ],
    auditLog: [
      {
        id: "audit_1",
        action: "SESSION_INIT",
        detail: "Initialized Rowan (Ashfall Watch) in deterministic Zero-AI mode.",
      },
    ],
  };
}
