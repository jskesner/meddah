import { useId, useState } from "react";
import type {
  ApparelLayerSlot,
  ContainerNode,
  InventoryItemNode,
} from "./characterTypes.ts";

const APPAREL_SLOTS: readonly { slot: ApparelLayerSlot; label: string }[] = [
  { slot: "skin_tattoo", label: "Skin / Tattoo" },
  { slot: "underlayer", label: "Underlayer" },
  { slot: "base_clothing", label: "Base Clothing" },
  { slot: "mid_layer_vest", label: "Mid-Layer / Vest" },
  { slot: "outer_armor_coat", label: "Outer Armor / Coat" },
  { slot: "cloak_accessories", label: "Cloak & Accessories" },
];

export function InventoryApparelPanel({
  inventory,
  containers,
  onToggleEquip,
  onMoveToContainer,
  outfitPresets = [],
  cosmeticTransmogEnabled = false,
  canToggleTransmog = false,
  transmogOverrides = {},
  appearanceSummary,
  onWearDoff,
  onSaveOutfitPreset,
  onApplyOutfitPreset,
  onToggleTransmog,
  onSetTransmogOverride,
  weightUnit = "lb",
  bodyLocations = [],
}: {
  inventory: readonly InventoryItemNode[];
  containers: readonly ContainerNode[];
  onToggleEquip: (itemId: string) => void;
  onMoveToContainer: (itemId: string, containerId: string) => void;
  outfitPresets?: readonly { preset_id: string; label: string }[];
  cosmeticTransmogEnabled?: boolean;
  canToggleTransmog?: boolean;
  transmogOverrides?: Record<string, string>;
  appearanceSummary?: {
    visible_by_location: Record<string, string>;
    active_appearance_tags: string[];
    active_climate_tags: string[];
  } | null;
  onWearDoff?: (itemId: string, wearing: boolean) => void;
  onSaveOutfitPreset?: (presetId: string, label: string) => void;
  onApplyOutfitPreset?: (presetId: string) => void;
  onToggleTransmog?: (enabled: boolean) => void;
  onSetTransmogOverride?: (location: string, itemId: string | null) => void;
  weightUnit?: string;
  bodyLocations?: readonly string[];
}) {
  const [presetName, setPresetName] = useState("");
  const [transmogLoc, setTransmogLoc] = useState("torso");
  const [transmogItemId, setTransmogItemId] = useState<string>("");
  const presetInputId = useId();
  const transmogLocId = useId();
  const transmogItemIdInput = useId();
  const totalWeight = inventory.reduce((sum, item) => sum + item.weight * item.quantity, 0);
  const totalCapacity = containers.reduce((sum, c) => sum + c.capacityWeight, 0);

  return (
    <section className="drawer-section" aria-label="Layered Inventory and Apparel">
      <div className="mud-toolbar-row">
        <span className="status-pill" data-testid="inventory-weight-readout">
          Encumbrance: {totalWeight} / {totalCapacity} {weightUnit}
        </span>
        {bodyLocations.length > 0 && (
          <span className="status-pill" data-testid="inventory-body-locations">
            Locations: {bodyLocations.join(", ")}
          </span>
        )}
        {appearanceSummary && appearanceSummary.active_appearance_tags.length > 0 && (
          <span className="status-pill">
            Tags: {appearanceSummary.active_appearance_tags.join(", ")}
          </span>
        )}
        {canToggleTransmog && onToggleTransmog && (
          <button
            type="button"
            className="btn btn-secondary"
            aria-pressed={cosmeticTransmogEnabled}
            onClick={() => onToggleTransmog(!cosmeticTransmogEnabled)}
          >
            Cosmetic Transmog: {cosmeticTransmogEnabled ? "Enabled" : "RAW Off"}
          </button>
        )}
      </div>

      {(onSaveOutfitPreset || outfitPresets.length > 0) && (
        <div className="vtt-controls-row" role="group" aria-label="Outfit Presets">
          {onSaveOutfitPreset && (
            <div className="control-inline">
              <label htmlFor={presetInputId}>Outfit Name</label>
              <input
                id={presetInputId}
                type="text"
                value={presetName}
                onChange={(e) => setPresetName(e.target.value)}
                placeholder="delve_kit"
              />
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  const clean = (presetName.trim() || "kit").toLowerCase().replace(/\s+/g, "_");
                  onSaveOutfitPreset(clean, presetName.trim() || "Saved Outfit");
                  setPresetName("");
                }}
              >
                Save Outfit
              </button>
            </div>
          )}
          {outfitPresets.map((preset) => (
            <button
              key={preset.preset_id}
              type="button"
              className="btn btn-secondary"
              onClick={() => onApplyOutfitPreset?.(preset.preset_id)}
            >
              Apply Outfit: {preset.label}
            </button>
          ))}
        </div>
      )}

      {cosmeticTransmogEnabled && onSetTransmogOverride && (
        <div className="vtt-tool-subpanel" role="group" aria-label="Cosmetic Transmog Overrides">
          <div className="vtt-controls-row">
            <div className="control-inline">
              <label htmlFor={transmogLocId}>Transmog Location</label>
              <select
                id={transmogLocId}
                value={transmogLoc}
                onChange={(e) => setTransmogLoc(e.target.value)}
              >
                <option value="head">Head</option>
                <option value="torso">Torso</option>
                <option value="shoulders">Shoulders</option>
                <option value="hands">Hands</option>
                <option value="legs">Legs</option>
                <option value="feet">Feet</option>
              </select>
            </div>
            <div className="control-inline">
              <label htmlFor={transmogItemIdInput}>Visual Appearance Item</label>
              <select
                id={transmogItemIdInput}
                value={transmogItemId}
                onChange={(e) => setTransmogItemId(e.target.value)}
              >
                <option value="">Select item...</option>
                {inventory.map((item) => (
                  <option key={item.itemId} value={item.itemId}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!transmogItemId}
              onClick={() => onSetTransmogOverride(transmogLoc, transmogItemId || null)}
            >
              Apply Transmog Override
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onSetTransmogOverride(transmogLoc, null)}
            >
              Clear Transmog
            </button>
          </div>
          {Object.keys(transmogOverrides).length > 0 && (
            <p className="vtt-muted-note">
              Active overrides:{" "}
              {Object.entries(transmogOverrides)
                .map(([loc, iid]) => `${loc}: ${iid}`)
                .join(", ")}
            </p>
          )}
        </div>
      )}

      <h3>Layered Apparel Stack</h3>
      <div className="apparel-grid">
        {APPAREL_SLOTS.map(({ slot, label }) => {
          const item = inventory.find((entry) => entry.equippedLayer === slot) ?? null;
          return (
            <div key={slot} className="vtt-inspector-card">
              <strong>{label}</strong>
              {item ? (
                <>
                  <span>
                    {item.name} ({item.weight} {weightUnit} · {item.provenance})
                  </span>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => onToggleEquip(item.itemId)}
                  >
                    Unequip {item.name}
                  </button>
                </>
              ) : (
                <span>Empty layer</span>
              )}
            </div>
          );
        })}
      </div>

      <h3>Containers &amp; Provenance</h3>
      <div className="apparel-grid">
        {containers.map((container) => {
          const items = inventory.filter((item) => item.containerId === container.containerId);
          const containerWeight = items.reduce(
            (sum, item) => sum + item.weight * item.quantity,
            0,
          );
          const otherContainer = containers.find((c) => c.containerId !== container.containerId);

          return (
            <div key={container.containerId} className="vtt-inspector-card">
              <strong>
                {container.name} ({containerWeight} / {container.capacityWeight} {weightUnit})
              </strong>
              <ul className="drawer-list">
                {items.map((item) => (
                  <li key={item.itemId} className="mud-log-row">
                    <span>
                      {item.name} ×{item.quantity} ({item.weight * item.quantity} {weightUnit} ·{" "}
                      <code>{item.provenance}</code>)
                    </span>
                    <div className="vtt-badge-row">
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => onToggleEquip(item.itemId)}
                      >
                        {item.equippedLayer ? `Unequip ${item.name}` : `Equip ${item.name}`}
                      </button>
                      {onWearDoff && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => onWearDoff(item.itemId, !item.equippedLayer)}
                        >
                          {item.equippedLayer ? `Doff ${item.name}` : `Wear ${item.name}`}
                        </button>
                      )}
                      {otherContainer && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() =>
                            onMoveToContainer(item.itemId, otherContainer.containerId)
                          }
                        >
                          Move {item.name} to {otherContainer.name}
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </section>
  );
}
