"""Data-driven showcase adventure loader and agnostic starter fallback."""

from __future__ import annotations

import os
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
    DEFAULT_BODY_LOCATIONS,
    DEFAULT_WEARABLE_LAYERS,
    CapacityRule,
    CreationGraphSpec,
    EntityState,
    InventoryGraphState,
    ItemNode,
    PackageOptionSpec,
    PackagePickStepSpec,
    ProvenanceState,
    RulesetSchema,
    ScalarValue,
    WearableLayerSpec,
    add_item,
    equip_to_node,
    move_item,
    sync_inventory_auras_to_entity,
    wear_item,
)


def resolve_sample_rulesets_dir() -> Path:
    """Resolve sample_rulesets across env override, editable checkout, and Docker /opt layout."""
    env_dir = os.environ.get("MEDDAH_SAMPLE_RULESETS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    repo_dir = Path(__file__).resolve().parents[3] / "sample_rulesets"
    if repo_dir.is_dir():
        return repo_dir
    opt_dir = Path("/opt/meddah/sample_rulesets")
    if opt_dir.is_dir():
        return opt_dir
    return repo_dir


DEFAULT_SAMPLE_RULESETS_DIR = resolve_sample_rulesets_dir()


def build_neutral_sandbox_rooms() -> dict[str, RoomNodeSpec]:
    """Return a minimal 2-room Z0 <-> Z-1 neutral sandbox graph."""
    rooms = (
        RoomNodeSpec(
            room_id="sandbox_origin",
            name="Sandbox Origin",
            floor_index=0,
            description=(
                "A clean, genre-neutral staging chamber with an inspection pylon and lower stair."
            ),
            exits={"down": "sandbox_lower"},
            npc_ids=("npc_guide",),
            prop_notes=("inspection pylon", "lower stair"),
        ),
        RoomNodeSpec(
            room_id="sandbox_lower",
            name="Sandbox Lower Chamber",
            floor_index=-1,
            description=(
                "A quiet testing sub-chamber beneath the staging floor with a practice station."
            ),
            exits={"up": "sandbox_origin"},
            npc_ids=("npc_sparring_dummy",),
            prop_notes=("calibration marker",),
        ),
    )
    return {room.room_id: room for room in rooms}


def build_neutral_sandbox_adventure(ruleset: RulesetSchema) -> AdventureModuleSpec:
    """Build a minimal genre-neutral sandbox AdventureModuleSpec when no module is bundled."""
    sandbox = build_neutral_sandbox_rooms()
    rooms = (
        sandbox["sandbox_origin"],
        sandbox["sandbox_lower"].model_copy(
            update={
                "props": (
                    RoomPropSpec(
                        prop_id="sandbox_marker",
                        name="Calibration Marker",
                        aliases=("marker", "pylon"),
                        short_description="A neutral geometric survey pedestal in the lower room.",
                        examine_text="Baseline spatial coordinates are etched along the rim.",
                        search_text="You confirm the calibration marker registers cleanly.",
                        grants_flag="sandbox_surveyed",
                        one_time=True,
                    ),
                )
            }
        ),
    )
    npcs = (
        AdventureNpcSpec(
            entity_id="npc_guide",
            name="Guide",
            room_id="sandbox_origin",
            role="companion",
            description="A calm attendant standing beside the staging stairwell.",
            greeting='"Descend via `down`, inspect `actions`, or test covert and item systems."',
            stat_offset=0,
            topics=(
                DialogueTopicSpec(
                    topic_id="overview",
                    keywords=("help", "overview", "sandbox"),
                    response='"The practice chamber lies below (`down`)."',
                    grants_flag="briefed_by_guide",
                ),
            ),
        ),
        AdventureNpcSpec(
            entity_id="npc_sparring_dummy",
            name="Sparring Construct",
            room_id="sandbox_lower",
            role="hostile",
            description="An inert calibration automaton holding a removable practice token.",
            greeting="The Sparring Construct hums softly at ready stance.",
            stat_offset=-1,
            pool_overrides={},
            carried_item_ids=("sandbox_token",),
        ),
    )
    items = (
        RoomItemSpec(
            item_id="sandbox_kit",
            name="Field Kit",
            description="A general-purpose utility pouch for testing inventory and equip flows.",
            tags=("utility",),
        ),
        RoomItemSpec(
            item_id="sandbox_token",
            name="Practice Token",
            description="A brass numbered disc carried by the Sparring Construct.",
            concealable=True,
            tags=("token",),
        ),
    )
    stages = (
        QuestStageSpec(
            stage_id="sandbox_explore",
            title="Inspect the Lower Chamber",
            objective="Descend (`down`) and survey the Calibration Marker.",
            hint="Use `down` and `search sandbox_marker`.",
            complete_if_flags=("sandbox_surveyed",),
            completion_narrative="Sandbox calibration objective verified.",
        ),
    )
    return AdventureModuleSpec(
        module_id=f"sandbox_{ruleset.manifest.package_id}",
        title=f"{ruleset.manifest.name} Sandbox",
        subtitle=f"{ruleset.manifest.name} — Neutral Agnostic Sandbox",
        ruleset_id=ruleset.manifest.package_id,
        opening_briefing=(
            f"Loaded ruleset '{ruleset.manifest.name}' into the neutral sandbox.",
            "Move between levels (`down`/`up`), test `actions`, inventory, or covert checks.",
        ),
        victory_epilogue=(
            "Sandbox objective complete! Load an adventure module or continue testing.",
        ),
        start_room_id="sandbox_origin",
        starter_item_ids=("sandbox_kit",),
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
    """Resolve matching showcase `adventure.json` for ruleset, or fall back to neutral sandbox."""
    candidates: list[Path] = []
    if ruleset_path is not None:
        candidates.append(Path(ruleset_path).parent / "adventure.json")
    samples_root = sample_rulesets_dir or DEFAULT_SAMPLE_RULESETS_DIR
    candidates.append(samples_root / "showcase" / ruleset.manifest.package_id / "adventure.json")

    for adv_path in candidates:
        if adv_path.is_file():
            return AdventureModuleSpec.model_validate_json(adv_path.read_text(encoding="utf-8"))
    return build_neutral_sandbox_adventure(ruleset)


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
    concealed = spec.concealable or spec.slot_accessibility == "concealed"
    layer = spec.wearable_layer or spec.apparel_layer
    wearable = (
        WearableLayerSpec(
            layer_id=layer or "protective_armor",
            covered_locations=(spec.wearable_slot or "torso",),
            mitigation_value=spec.mitigation_value,
        )
        if (spec.wearable_slot or layer)
        else None
    )
    valid_prov: set[str] = {"legitimate", "stolen", "planted", "contraband"}
    prov_state: ProvenanceState = (
        spec.provenance  # type: ignore[assignment]
        if spec.provenance in valid_prov
        else "legitimate"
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
        provenance_state=prov_state,
        slot_accessibility=spec.slot_accessibility or ("concealed" if concealed else "pouched"),
        owner_entity_id=owner_entity_id,
        tags=spec.tags,
    )


def _nest_contained_items(
    inv: InventoryGraphState,
    item_specs: Mapping[str, RoomItemSpec],
) -> InventoryGraphState:
    cur = inv
    for iid in list(cur.items):
        spec = item_specs.get(iid)
        if spec is None or not spec.container_id:
            continue
        cid = spec.container_id
        if cid == iid or cid not in cur.items:
            continue
        try:
            cur = move_item(cur, iid, cid)
        except (ValueError, KeyError):
            continue
    return cur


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
) -> tuple[
    dict[str, ScalarValue],
    tuple[str, ...],
    tuple[str, ...],
    dict[str, int],
    tuple[str, ...],
]:
    """Apply PackageOptionSpec property sets, bonuses, tags, actions, pools & prepared list."""
    if option is None:
        return base_props, (), (), {}, ()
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
    return (
        props,
        option.granted_tags,
        option.granted_actions,
        dict(option.pool_sets),
        option.starting_prepared_actions,
    )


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
        if wear_flag or (
            node.wearable is not None
            and (not isinstance(slot, str) or slot not in updated.attachment_nodes)
        ):
            updated = wear_item(updated, item_id)
        elif isinstance(slot, str) and slot:
            updated = equip_to_node(updated, item_id, slot)
        elif node.wearable is not None:
            updated = wear_item(updated, item_id)
        elif node.attachable_nodes:
            updated = equip_to_node(updated, item_id, node.attachable_nodes[0])
    return updated


def _new_inventory_for_ruleset(ruleset: RulesetSchema) -> InventoryGraphState:
    cfg = ruleset.inventory_config
    if cfg is None:
        return InventoryGraphState(root_capacity=CapacityRule(mode="unlimited"))
    return InventoryGraphState(
        root_capacity=CapacityRule(mode="unlimited"),
        attachment_nodes=cfg.attachment_nodes or InventoryGraphState().attachment_nodes,
        layer_order=cfg.layer_order or DEFAULT_WEARABLE_LAYERS,
        body_locations=cfg.body_locations or DEFAULT_BODY_LOCATIONS,
    )


def _sync_with_base_actions(
    ruleset: RulesetSchema,
    entity: EntityState,
    inv: InventoryGraphState,
    base_actions: tuple[str, ...],
) -> EntityState:
    """Sync active inventory auras & equipped slots while preserving base/archetype actions."""
    slot_aliases = ruleset.inventory_config.slot_aliases if ruleset.inventory_config else None
    synced = sync_inventory_auras_to_entity(entity, inv, slot_aliases=slot_aliases)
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
    lead_props, pc_tags, pc_actions, pc_pool_sets, pc_prepared = _apply_archetype_option(
        ruleset, lead_props, pc_archetype
    )
    if adventure.pc_archetype_id and creation_graph is not None:
        for pool_k, pool_val in creation_graph.starting_pools.items():
            if pool_k in lead_pools or pool_k in ruleset.resource_pools:
                lead_pools[pool_k] = pool_val
    for pool_k, pool_val in pc_pool_sets.items():
        if pool_k in lead_pools or pool_k in ruleset.resource_pools:
            lead_pools[pool_k] = max(0, int(pool_val))
    for pool_k, pool_val in adventure.pc_starting_pools.items():
        if pool_k in lead_pools or pool_k in ruleset.resource_pools:
            lead_pools[pool_k] = pool_val

    forms_list = tuple(sorted(ruleset.forms))

    effective_pc_name = (
        adventure.pc_name.strip()
        if (actor_name == "Traveler" and adventure.pc_name and adventure.pc_name.strip())
        else actor_name
    )

    lead_entity = EntityState(
        entity_id="pc_lead",
        name=effective_pc_name,
        base_properties=lead_props,
        pools=lead_pools,
        tags=pc_tags,
        granted_actions=pc_actions,
        prepared_actions=pc_prepared,
        available_forms=forms_list,
        is_player_controlled=True,
    )
    lead_explicit_pools = set(pc_pool_sets) | set(adventure.pc_starting_pools)
    if any(isinstance(p.default_current, str) for p in ruleset.resource_pools.values()):
        from app.ruleset_vm import compute_entity_view, evaluate_formula

        l_view = compute_entity_view(ruleset, lead_entity)
        l_ctx: dict[str, object] = {"@self": l_view.to_eval_context()}
        l_pools = dict(lead_entity.pools)
        for pool_k, pool_def in sorted(ruleset.resource_pools.items()):
            if isinstance(pool_def.default_current, str) and pool_k not in lead_explicit_pools:
                raw_v = evaluate_formula(pool_def.default_current, l_ctx)
                if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                    l_pools[pool_k] = max(0, int(raw_v))
        lead_entity = lead_entity.model_copy(update={"pools": l_pools})

    entity_rooms: dict[str, str] = {"pc_lead": adventure.start_room_id}
    inventories: dict[str, InventoryGraphState] = {
        "pc_lead": _new_inventory_for_ruleset(ruleset),
        "__scene_stash__": _new_inventory_for_ruleset(ruleset),
        "__consumed__": _new_inventory_for_ruleset(ruleset),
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

    inventories["pc_lead"] = _nest_contained_items(
        _apply_loadout(
            inventories["pc_lead"],
            adventure.pc_loadout,
            item_specs,
            owner_entity_id="pc_lead",
            placed_in_owner=placed_in_owner,
        ),
        item_specs,
    )
    lead_entity = _sync_with_base_actions(ruleset, lead_entity, inventories["pc_lead"], pc_actions)
    entities: list[EntityState] = [lead_entity]

    for npc in adventure.npcs:
        npc_props, npc_pools = _baseline_maps_from_ruleset(ruleset, stat_offset=npc.stat_offset)
        npc_archetype = _find_archetype_option(creation_graph, npc.archetype_id)
        npc_props, npc_tags, npc_actions, npc_pool_sets, npc_prepared = _apply_archetype_option(
            ruleset, npc_props, npc_archetype
        )
        for pool_k, pool_val in npc_pool_sets.items():
            if pool_k in npc_pools or pool_k in ruleset.resource_pools:
                npc_pools[pool_k] = max(0, int(pool_val))
        if npc.role in {"hostile", "boss"} and not npc.pool_overrides:
            npc_pools = {k: max(1, min(v, 8)) for k, v in npc_pools.items()}
        for pool_k, override_val in npc.pool_overrides.items():
            if pool_k in npc_pools or pool_k in ruleset.resource_pools:
                npc_pools[pool_k] = override_val

        npc_inv = _new_inventory_for_ruleset(ruleset)
        for item_id in npc.carried_item_ids:
            spec = item_specs.get(item_id)
            if spec is not None and item_id not in placed_in_owner:
                npc_inv = add_item(npc_inv, _to_item_node(spec, owner_entity_id=npc.entity_id))
                placed_in_owner.add(item_id)
        npc_inv = _nest_contained_items(
            _apply_loadout(
                npc_inv,
                npc.loadout,
                item_specs,
                owner_entity_id=npc.entity_id,
                placed_in_owner=placed_in_owner,
            ),
            item_specs,
        )
        merged_npc_tags = tuple(dict.fromkeys([*npc_tags, *npc.safety_tags]))

        npc_entity = EntityState(
            entity_id=npc.entity_id,
            name=npc.name,
            base_properties=npc_props,
            pools=npc_pools,
            tags=merged_npc_tags,
            granted_actions=npc_actions,
            prepared_actions=npc_prepared,
            available_forms=forms_list if npc.role == "companion" else (),
            is_player_controlled=False,
        )
        npc_explicit_pools = set(npc_pool_sets) | set(npc.pool_overrides)
        if any(isinstance(p.default_current, str) for p in ruleset.resource_pools.values()):
            from app.ruleset_vm import compute_entity_view, evaluate_formula

            n_view = compute_entity_view(ruleset, npc_entity)
            n_ctx: dict[str, object] = {"@self": n_view.to_eval_context()}
            n_pools = dict(npc_entity.pools)
            for pool_k, pool_def in sorted(ruleset.resource_pools.items()):
                if isinstance(pool_def.default_current, str) and pool_k not in npc_explicit_pools:
                    raw_v = evaluate_formula(pool_def.default_current, n_ctx)
                    if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                        n_pools[pool_k] = max(0, int(raw_v))
            npc_entity = npc_entity.model_copy(update={"pools": n_pools})
        npc_entity = _sync_with_base_actions(ruleset, npc_entity, npc_inv, npc_actions)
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
    inventories["__scene_stash__"] = _nest_contained_items(
        inventories["__scene_stash__"], item_specs
    )

    return entities, inventories, entity_rooms, item_locations


def bootstrap_entities_for_ruleset(
    ruleset: RulesetSchema,
    *,
    actor_name: str = "Traveler",
) -> tuple[list[EntityState], dict[str, InventoryGraphState]]:
    """Backwards-compatible entity + inventory initializer backed by neutral sandbox."""
    adventure = build_neutral_sandbox_adventure(ruleset)
    entities, inventories, _, _ = bootstrap_adventure_state(
        ruleset,
        adventure,
        actor_name=actor_name,
    )
    return entities, inventories
