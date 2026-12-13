"""Data-driven showcase adventure loader and agnostic starter fallback."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    DialogueTopicSpec,
    QuestStageSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.ruleset_vm import (
    CapacityRule,
    CreationGraphSpec,
    EntityState,
    InventoryGraphState,
    ItemNode,
    PackageOptionSpec,
    PackagePickStepSpec,
    RulesetSchema,
    ScalarValue,
    WearableLayerSpec,
    add_item,
    equip_to_node,
    sync_inventory_auras_to_entity,
    wear_item,
)

DEFAULT_SAMPLE_RULESETS_DIR = Path(__file__).resolve().parents[3] / "sample_rulesets"


def build_ashfall_rooms() -> dict[str, RoomNodeSpec]:
    """Return the default 6-room Z0 <-> Z-1 starter graph (Ashfall fallback)."""
    rooms = (
        RoomNodeSpec(
            room_id="ashfall_courtyard",
            name="Ashfall Courtyard",
            floor_index=0,
            description=(
                "Weathered flagstone surrounds a moss-grown well beside the sinkhole stairs."
            ),
            exits={"south": "gatehouse_arch", "down": "sunken_vestibule"},
            npc_ids=("comp_vane",),
            prop_notes=("iron brazier", "sunken stairwell"),
        ),
        RoomNodeSpec(
            room_id="gatehouse_arch",
            name="Broken Gatehouse",
            floor_index=0,
            description=(
                "Rusted portcullis chains hang beside a carved lintel overlooking the yard."
            ),
            exits={"north": "ashfall_courtyard", "east": "watchtower_ruin"},
            npc_ids=(),
            prop_notes=("weathered notice board",),
        ),
        RoomNodeSpec(
            room_id="watchtower_ruin",
            name="Collapsed Watchtower",
            floor_index=0,
            description=(
                "Cold wind sweeps cracked battlements where a translucent scholar lingers."
            ),
            exits={"west": "gatehouse_arch"},
            npc_ids=("npc_archivist_shade",),
            prop_notes=("fallen astrolabe",),
        ),
        RoomNodeSpec(
            room_id="sunken_vestibule",
            name="Sunken Vestibule",
            floor_index=-1,
            description=(
                "Damp slate steps descend beneath the earth into a pillared ante-chamber."
            ),
            exits={
                "up": "ashfall_courtyard",
                "north": "ossuary_nave",
                "east": "scriptorium_alcove",
            },
            npc_ids=("npc_crypt_warden",),
            prop_notes=("sealed bronze urn", "hanging oil sconce"),
        ),
        RoomNodeSpec(
            room_id="scriptorium_alcove",
            name="Drowned Scriptorium",
            floor_index=-1,
            description=(
                "Stone lecterns jut above ink-dark puddles with copper canisters sealed in wax."
            ),
            exits={"west": "sunken_vestibule"},
            npc_ids=(),
            prop_notes=("wax-sealed canister",),
        ),
        RoomNodeSpec(
            room_id="ossuary_nave",
            name="Ossuary Nave",
            floor_index=-1,
            description=(
                "Vaulted ribs frame a central altar guarded by a rattling reliquary sentinel."
            ),
            exits={"south": "sunken_vestibule"},
            npc_ids=("npc_bone_sentinel",),
            prop_notes=("ash-covered altar",),
        ),
    )
    return {room.room_id: room for room in rooms}


def build_fallback_ashfall_adventure(ruleset: RulesetSchema) -> AdventureModuleSpec:
    """Build an agnostic default AdventureModuleSpec when no adventure.json is bundled."""
    ashfall = build_ashfall_rooms()
    rooms = (
        ashfall["ashfall_courtyard"],
        ashfall["gatehouse_arch"],
        ashfall["watchtower_ruin"],
        ashfall["sunken_vestibule"],
        ashfall["scriptorium_alcove"],
        ashfall["ossuary_nave"].model_copy(
            update={
                "props": (
                    RoomPropSpec(
                        prop_id="ash_altar",
                        name="Ash-Covered Altar",
                        aliases=("altar",),
                        short_description="A cracked basalt slab overlooking the ossuary.",
                        examine_text="Solar grooves wait to be consecrated.",
                        search_text="You brush away soot from the solar sigil.",
                        grants_flag="altar_surveyed",
                        one_time=True,
                    ),
                )
            }
        ),
    )
    npcs = (
        AdventureNpcSpec(
            entity_id="comp_vane",
            name="Vane",
            room_id="ashfall_courtyard",
            role="companion",
            description="A scarred scout watching the sunken stairwell.",
            greeting='"Watch your footing on the wet slate stairs (`down`)."',
            stat_offset=0,
            topics=(
                DialogueTopicSpec(
                    topic_id="crypt",
                    keywords=("crypt", "stairs", "warden"),
                    response='"The Crypt Warden holds a Signet Vault Key in the vestibule below."',
                    grants_flag="briefed_by_vane",
                ),
            ),
        ),
        AdventureNpcSpec(
            entity_id="npc_archivist_shade",
            name="Archivist Shade",
            room_id="watchtower_ruin",
            role="neutral",
            description="A translucent scholar drifting beside shattered battlements.",
            greeting='"Seek the inner nave beneath the abbey flagstones."',
            stat_offset=0,
        ),
        AdventureNpcSpec(
            entity_id="npc_crypt_warden",
            name="Crypt Warden",
            room_id="sunken_vestibule",
            role="hostile",
            description="An iron-clad guardian blocking the lower stairs.",
            greeting="The Crypt Warden hefts a rusted blade across the threshold.",
            stat_offset=-1,
            pool_overrides={},
            carried_item_ids=("crypt_vault_key",),
        ),
        AdventureNpcSpec(
            entity_id="npc_bone_sentinel",
            name="Bone Sentinel",
            room_id="ossuary_nave",
            role="boss",
            description="A towering bronze-and-bone guardian before the central altar.",
            greeting="Cobalt sparks hiss inside the Bone Sentinel's ribs.",
            stat_offset=-1,
        ),
    )
    items = (
        RoomItemSpec(
            item_id="ashfall_lantern",
            name="Brass Storm Lantern",
            description="Casts warm amber light through dark corridors.",
            tags=("light_source",),
        ),
        RoomItemSpec(
            item_id="brass_lockpicks",
            name="Fine Pickroll",
            description="Tempered steel picks wrapped in oiled leather.",
            tags=("tools",),
        ),
        RoomItemSpec(
            item_id="crypt_vault_key",
            name="Signet Vault Key",
            description="An etched bronze key carried by the Crypt Warden.",
            tags=("key",),
        ),
    )
    stages = (
        QuestStageSpec(
            stage_id="fallback_explore",
            title="Descend into the Sunken Crypt",
            objective=(
                "Explore the lower level (`down` -> `north`) and inspect the Ash-Covered Altar."
            ),
            hint="Use `down`, `north`, and `search ash_altar`.",
            complete_if_flags=("altar_surveyed",),
            completion_narrative="You complete your survey of the Sunken Crypt.",
        ),
    )
    return AdventureModuleSpec(
        module_id=f"ashfall_{ruleset.manifest.package_id}",
        title="The Sunken Crypt of Ashfall",
        subtitle=f"{ruleset.manifest.name} — Agnostic Sandbox Scenario",
        ruleset_id=ruleset.manifest.package_id,
        opening_briefing=(
            f"Loaded ruleset '{ruleset.manifest.name}' onto the Ashfall sandbox.",
            (
                "Explore the courtyard and lower crypt, test capabilities with `actions`, "
                "or talk to Vane."
            ),
        ),
        victory_epilogue=(
            "Sandbox objective complete! Continue exploring or try another ruleset.",
        ),
        start_room_id="ashfall_courtyard",
        starter_item_ids=("ashfall_lantern", "brass_lockpicks"),
        rooms=rooms,
        npcs=npcs,
        items=items,
        quest_stages=stages,
    )


def load_adventure_for_ruleset(
    ruleset: RulesetSchema,
    *,
    ruleset_path: Path | None = None,
    sample_rulesets_dir: Path | None = None,
) -> AdventureModuleSpec:
    """Resolve matching showcase `adventure.json` for ruleset, or fall back to Ashfall."""
    candidates: list[Path] = []
    if ruleset_path is not None:
        candidates.append(Path(ruleset_path).parent / "adventure.json")
    samples_root = sample_rulesets_dir or DEFAULT_SAMPLE_RULESETS_DIR
    candidates.append(samples_root / "showcase" / ruleset.manifest.package_id / "adventure.json")

    for adv_path in candidates:
        if adv_path.is_file():
            return AdventureModuleSpec.model_validate_json(adv_path.read_text(encoding="utf-8"))
    return build_fallback_ashfall_adventure(ruleset)


def _baseline_maps_from_ruleset(
    ruleset: RulesetSchema,
    *,
    stat_offset: int = 0,
) -> tuple[dict[str, ScalarValue], dict[str, int]]:
    base_props: dict[str, ScalarValue] = {}
    for pid, pdef in sorted(ruleset.properties.items()):
        if pdef.formula is not None:
            continue
        default_val = pdef.default_value
        if isinstance(default_val, int) and not isinstance(default_val, bool):
            shifted = default_val + stat_offset
            if pdef.min_value is not None:
                shifted = max(int(pdef.min_value), shifted)
            if pdef.max_value is not None:
                shifted = min(int(pdef.max_value), shifted)
            base_props[pid] = shifted
        else:
            base_props[pid] = default_val

    base_pools: dict[str, int] = {}
    for pool_id, pool in sorted(ruleset.resource_pools.items()):
        if isinstance(pool.default_current, int) and not isinstance(pool.default_current, bool):
            base_pools[pool_id] = max(0, pool.default_current)
        else:
            base_pools[pool_id] = 10
    return base_props, base_pools


def _to_item_node(spec: RoomItemSpec, *, owner_entity_id: str | None = None) -> ItemNode:
    concealed = "tools" in spec.tags or "key" in spec.tags
    wearable = (
        WearableLayerSpec(
            layer_id=spec.wearable_layer or "protective_armor",
            covered_locations=(spec.wearable_slot,),
            mitigation_value=spec.mitigation_value,
        )
        if spec.wearable_slot
        else None
    )
    return ItemNode(
        item_id=spec.item_id,
        template_id=spec.item_id,
        name=spec.name,
        unit_weight=spec.weight,
        load_cost=spec.load_cost,
        attachable_nodes=spec.attachable_nodes,
        wearable=wearable,
        passive_aura_modifiers=dict(spec.passive_aura_modifiers),
        item_stats=dict(spec.item_stats),
        granted_actions=spec.granted_actions,
        concealable=concealed,
        slot_accessibility=spec.slot_accessibility or ("concealed" if concealed else "pouched"),
        owner_entity_id=owner_entity_id,
        tags=spec.tags,
    )


def _load_creation_graph(
    ruleset: RulesetSchema,
    *,
    ruleset_path: Path | None = None,
    sample_rulesets_dir: Path | None = None,
) -> CreationGraphSpec | None:
    """Resolve matching `creation.json` beside ruleset or inside showcase directory."""
    candidates: list[Path] = []
    if ruleset_path is not None:
        candidates.append(Path(ruleset_path).parent / "creation.json")
    samples_root = sample_rulesets_dir or DEFAULT_SAMPLE_RULESETS_DIR
    candidates.append(samples_root / "showcase" / ruleset.manifest.package_id / "creation.json")
    for creation_path in candidates:
        if creation_path.is_file():
            return CreationGraphSpec.model_validate_json(creation_path.read_text(encoding="utf-8"))
    return None


def _find_archetype_option(
    creation_graph: CreationGraphSpec | None,
    archetype_id: str | None,
) -> PackageOptionSpec | None:
    """Locate a matching PackageOptionSpec by option_id across creation package_pick steps."""
    if creation_graph is None or not archetype_id:
        return None
    for step in creation_graph.steps:
        if isinstance(step, PackagePickStepSpec):
            for option in step.options:
                if option.option_id == archetype_id:
                    return option
    return None


def _apply_archetype_option(
    ruleset: RulesetSchema,
    base_props: dict[str, ScalarValue],
    option: PackageOptionSpec | None,
) -> tuple[dict[str, ScalarValue], tuple[str, ...], tuple[str, ...]]:
    """Apply PackageOptionSpec property sets, bonuses, tags, and granted actions."""
    if option is None:
        return base_props, (), ()
    props = dict(base_props)
    for k, val in option.property_sets.items():
        props[k] = val
    for k, delta in option.property_bonuses.items():
        cur = props.get(k, 0)
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            updated: int | float = cur + delta
            pdef = ruleset.properties.get(k)
            if pdef is not None:
                if pdef.min_value is not None and updated < pdef.min_value:
                    updated = pdef.min_value
                if pdef.max_value is not None and updated > pdef.max_value:
                    updated = pdef.max_value
            if isinstance(cur, int) and isinstance(delta, int) and isinstance(updated, float):
                updated = int(updated)
            props[k] = updated
        else:
            props[k] = delta
    return props, option.granted_tags, option.granted_actions


def _apply_loadout(
    inv: InventoryGraphState,
    loadout: Sequence[dict[str, object]],
    item_specs: Mapping[str, RoomItemSpec],
    *,
    owner_entity_id: str,
    placed_in_owner: set[str],
) -> InventoryGraphState:
    """Ensure loadout items exist in inventory and attach/wear them into requested slots."""
    updated = inv
    for entry in loadout:
        item_id = entry.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            continue
        if item_id not in updated.items:
            spec = item_specs.get(item_id)
            if spec is None:
                raise ValueError(f"Unknown loadout item_id '{item_id}'.")
            updated = add_item(updated, _to_item_node(spec, owner_entity_id=owner_entity_id))
            placed_in_owner.add(item_id)
        slot = entry.get("slot")
        wear_flag = bool(entry.get("wear") or entry.get("worn"))
        node = updated.items[item_id]
        if wear_flag or slot == "worn_armor":
            updated = wear_item(updated, item_id)
        elif isinstance(slot, str) and slot:
            updated = equip_to_node(updated, item_id, slot)
        elif node.wearable is not None:
            updated = wear_item(updated, item_id)
        elif node.attachable_nodes:
            updated = equip_to_node(updated, item_id, node.attachable_nodes[0])
    return updated


def _sync_with_base_actions(
    entity: EntityState,
    inv: InventoryGraphState,
    base_actions: tuple[str, ...],
) -> EntityState:
    """Sync active inventory auras & equipped slots while preserving base/archetype actions."""
    synced = sync_inventory_auras_to_entity(entity, inv)
    if base_actions:
        merged = tuple(dict.fromkeys([*base_actions, *synced.granted_actions]))
        synced = synced.model_copy(update={"granted_actions": merged})
    return synced


def bootstrap_adventure_state(
    ruleset: RulesetSchema,
    adventure: AdventureModuleSpec,
    *,
    actor_name: str = "Traveler",
    ruleset_path: Path | None = None,
    sample_rulesets_dir: Path | None = None,
) -> tuple[list[EntityState], dict[str, InventoryGraphState], dict[str, str], dict[str, str]]:
    """Build entities, event-sourceable inventories, room map, and visible item locations."""
    creation_graph = _load_creation_graph(
        ruleset,
        ruleset_path=ruleset_path,
        sample_rulesets_dir=sample_rulesets_dir,
    )
    lead_props, lead_pools = _baseline_maps_from_ruleset(ruleset, stat_offset=2)
    pc_archetype = _find_archetype_option(creation_graph, adventure.pc_archetype_id)
    lead_props, pc_tags, pc_actions = _apply_archetype_option(ruleset, lead_props, pc_archetype)
    if adventure.pc_archetype_id and creation_graph is not None:
        for pool_k, pool_val in creation_graph.starting_pools.items():
            if pool_k in lead_pools or pool_k in ruleset.resource_pools:
                lead_pools[pool_k] = pool_val
    for pool_k, pool_val in adventure.pc_starting_pools.items():
        if pool_k in lead_pools or pool_k in ruleset.resource_pools:
            lead_pools[pool_k] = pool_val

    forms_list = tuple(sorted(ruleset.forms))

    lead_entity = EntityState(
        entity_id="pc_lead",
        name=actor_name,
        base_properties=lead_props,
        pools=lead_pools,
        tags=pc_tags,
        granted_actions=pc_actions,
        available_forms=forms_list,
        is_player_controlled=True,
    )

    entity_rooms: dict[str, str] = {"pc_lead": adventure.start_room_id}
    inventories: dict[str, InventoryGraphState] = {
        "pc_lead": InventoryGraphState(root_capacity=CapacityRule(mode="unlimited")),
        "__scene_stash__": InventoryGraphState(root_capacity=CapacityRule(mode="unlimited")),
        "__consumed__": InventoryGraphState(root_capacity=CapacityRule(mode="unlimited")),
    }

    item_specs = {item.item_id: item for item in adventure.items}
    placed_in_owner: set[str] = set()

    for item_id in adventure.starter_item_ids:
        spec = item_specs.get(item_id)
        if spec is None:
            continue
        inventories["pc_lead"] = add_item(
            inventories["pc_lead"],
            _to_item_node(spec, owner_entity_id="pc_lead"),
        )
        placed_in_owner.add(item_id)

    inventories["pc_lead"] = _apply_loadout(
        inventories["pc_lead"],
        adventure.pc_loadout,
        item_specs,
        owner_entity_id="pc_lead",
        placed_in_owner=placed_in_owner,
    )
    lead_entity = _sync_with_base_actions(lead_entity, inventories["pc_lead"], pc_actions)
    entities: list[EntityState] = [lead_entity]

    for npc in adventure.npcs:
        npc_props, npc_pools = _baseline_maps_from_ruleset(ruleset, stat_offset=npc.stat_offset)
        npc_archetype = _find_archetype_option(creation_graph, npc.archetype_id)
        npc_props, npc_tags, npc_actions = _apply_archetype_option(
            ruleset, npc_props, npc_archetype
        )
        if npc.role in {"hostile", "boss"} and not npc.pool_overrides:
            npc_pools = {k: max(1, min(v, 8)) for k, v in npc_pools.items()}
        for pool_k, override_val in npc.pool_overrides.items():
            if pool_k in npc_pools or pool_k in ruleset.resource_pools:
                npc_pools[pool_k] = override_val

        npc_inv = InventoryGraphState(root_capacity=CapacityRule(mode="unlimited"))
        for item_id in npc.carried_item_ids:
            spec = item_specs.get(item_id)
            if spec is not None and item_id not in placed_in_owner:
                npc_inv = add_item(npc_inv, _to_item_node(spec, owner_entity_id=npc.entity_id))
                placed_in_owner.add(item_id)
        npc_inv = _apply_loadout(
            npc_inv,
            npc.loadout,
            item_specs,
            owner_entity_id=npc.entity_id,
            placed_in_owner=placed_in_owner,
        )

        npc_entity = EntityState(
            entity_id=npc.entity_id,
            name=npc.name,
            base_properties=npc_props,
            pools=npc_pools,
            tags=npc_tags,
            granted_actions=npc_actions,
            available_forms=forms_list if npc.role == "companion" else (),
            is_player_controlled=False,
        )
        npc_entity = _sync_with_base_actions(npc_entity, npc_inv, npc_actions)
        entities.append(npc_entity)
        entity_rooms[npc.entity_id] = npc.room_id
        inventories[npc.entity_id] = npc_inv

    item_locations: dict[str, str] = {}
    for item in adventure.items:
        if item.item_id not in placed_in_owner:
            inventories["__scene_stash__"] = add_item(
                inventories["__scene_stash__"],
                _to_item_node(item),
            )
        if item.room_id is not None and not item.hidden and item.dropped_by_npc_id is None:
            item_locations[item.item_id] = item.room_id

    return entities, inventories, entity_rooms, item_locations


def bootstrap_entities_for_ruleset(
    ruleset: RulesetSchema,
    *,
    actor_name: str = "Traveler",
) -> tuple[list[EntityState], dict[str, InventoryGraphState]]:
    """Backwards-compatible entity + inventory initializer backed by Ashfall fallback."""
    adventure = build_fallback_ashfall_adventure(ruleset)
    entities, inventories, _, _ = bootstrap_adventure_state(
        ruleset,
        adventure,
        actor_name=actor_name,
    )
    return entities, inventories
