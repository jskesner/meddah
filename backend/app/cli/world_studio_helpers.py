"""Modular ruleset-agnostic helpers for G3.4/G3.5 World, Town, Faction & Encounter Studios."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.ruleset_vm import EntityState, RulesetSchema
from app.world_gen import (
    CampaignWorldOverlay,
    MultiFloorDungeonGraph,
    WorldEdge,
    WorldNode,
    WorldOverlayEngine,
    WorldTemplate,
    visible_faction_clocks,
)


def _slug(raw: str, fallback: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "_" for ch in raw.strip().lower()).strip("_")
    return cleaned or fallback


def estimate_encounter_threat(
    ruleset: RulesetSchema,
    party_entities: Sequence[EntityState],
    adversary_specs: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Compute a strictly ruleset-agnostic encounter threat tier from pool capacities."""
    primary_pool = next(iter(sorted(ruleset.resource_pools)), "vitality")
    party_pool_total = 0
    for ent in party_entities:
        val = ent.pools.get(primary_pool)
        if isinstance(val, int):
            party_pool_total += max(1, val)
        else:
            party_pool_total += 10
    party_power = max(1.0, float(party_pool_total) * max(1.0, 0.25 * len(ruleset.actions)))

    adv_power = 0.0
    for idx, adv in enumerate(adversary_specs):
        count = max(1, int(str(adv.get("count", 1))))
        rating = max(1.0, float(str(adv.get("threat_rating", 1.0))))
        pool_size = max(1, int(str(adv.get("pool_value", 10))))
        _ = idx
        adv_power += float(count * pool_size) * rating

    if adv_power <= 0.0:
        return {
            "rating": "trivial",
            "ratio": 0.0,
            "primary_pool": primary_pool,
            "party_power": round(party_power, 2),
            "adversary_power": 0.0,
            "adversary_count": 0,
            "summary": "No active adversaries configured.",
        }

    ratio = round(adv_power / party_power, 3)
    if ratio < 0.45:
        tier = "trivial"
    elif ratio < 0.9:
        tier = "balanced"
    elif ratio < 1.35:
        tier = "challenging"
    else:
        tier = "deadly"

    total_count = sum(max(1, int(str(a.get("count", 1)))) for a in adversary_specs)
    return {
        "rating": tier,
        "ratio": ratio,
        "primary_pool": primary_pool,
        "party_power": round(party_power, 2),
        "adversary_power": round(adv_power, 2),
        "adversary_count": total_count,
        "summary": (
            f"Threat tier '{tier}' (ratio {ratio:.2f}; "
            f"{total_count} adversary units vs {len(party_entities)} party actors "
            f"on '{primary_pool}')."
        ),
    }


def build_settlement_nodes_and_edges(
    parent_node_id: str,
    settlement_name: str,
    district_names: Sequence[str],
    establishment_names: Sequence[str],
    *,
    z_stratum: str = "z0_surface",
) -> tuple[list[WorldNode], list[WorldEdge]]:
    """Build Scale-3 Settlement + Districts and Scale-4 Venue nodes with reversible edges."""
    nodes: list[WorldNode] = []
    edges: list[WorldEdge] = []
    set_id = f"set_{_slug(settlement_name, 'settlement')}"
    nodes.append(
        WorldNode(
            node_id=set_id,
            name=settlement_name.strip() or "Frontier Settlement",
            scale=3,
            parent_node_id=parent_node_id or None,
            world_z_stratum=z_stratum,
            exposure_type="outdoor",
            description=f"Scale-3 settlement '{settlement_name}'.",
            provenance="gm_edit",
        )
    )
    if parent_node_id:
        edges.append(
            WorldEdge(
                edge_id=f"edge_{parent_node_id}_to_{set_id}",
                from_node_id=parent_node_id,
                to_node_id=set_id,
                direction_label=_slug(settlement_name, "settlement"),
                provenance="gm_edit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{set_id}_to_{parent_node_id}",
                from_node_id=set_id,
                to_node_id=parent_node_id,
                direction_label="out",
                provenance="gm_edit",
            )
        )

    eff_districts = [d.strip() for d in district_names if d.strip()] or ["Central Ward"]
    eff_venues = [v.strip() for v in establishment_names if v.strip()] or ["Public Exchange"]

    first_dist_id: str | None = None
    for idx, dname in enumerate(eff_districts, start=1):
        did = f"{set_id}_dist_{idx}_{_slug(dname, 'ward')}"
        if first_dist_id is None:
            first_dist_id = did
        nodes.append(
            WorldNode(
                node_id=did,
                name=dname,
                scale=3,
                parent_node_id=set_id,
                world_z_stratum=z_stratum,
                exposure_type="outdoor",
                description=f"District of {settlement_name}: {dname}.",
                provenance="gm_edit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{set_id}_to_{did}",
                from_node_id=set_id,
                to_node_id=did,
                direction_label=_slug(dname, f"ward_{idx}"),
                provenance="gm_edit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{did}_to_{set_id}",
                from_node_id=did,
                to_node_id=set_id,
                direction_label="plaza",
                provenance="gm_edit",
            )
        )

    anchor_dist = first_dist_id or set_id
    for idx, vname in enumerate(eff_venues, start=1):
        vid = f"{set_id}_venue_{idx}_{_slug(vname, 'venue')}"
        nodes.append(
            WorldNode(
                node_id=vid,
                name=vname,
                scale=4,
                parent_node_id=anchor_dist,
                world_z_stratum=z_stratum,
                exposure_type="windowed_indoor",
                description=f"Interior establishment inside {settlement_name}: {vname}.",
                provenance="gm_edit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{anchor_dist}_to_{vid}",
                from_node_id=anchor_dist,
                to_node_id=vid,
                direction_label=_slug(vname, f"enter_{idx}"),
                provenance="gm_edit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{vid}_to_{anchor_dist}",
                from_node_id=vid,
                to_node_id=anchor_dist,
                direction_label="street",
                provenance="gm_edit",
            )
        )

    return nodes, edges


def serialize_world_studio_state(
    world_overlay: WorldOverlayEngine,
    dungeon_graph: MultiFloorDungeonGraph,
    *,
    is_gm_view: bool,
    faction_dispositions: Mapping[str, Mapping[str, str]] | None = None,
) -> dict[str, object]:
    """Serialize live Scale 0-4 world nodes, edges, clocks, stubs & ontology."""
    world_now: WorldTemplate = world_overlay.materialize_world()
    overlay: CampaignWorldOverlay = world_overlay.overlay

    nodes_out: list[dict[str, object]] = []
    stub_ids: list[str] = []
    for nid, node in sorted(world_now.nodes.items()):
        if node.is_stub:
            stub_ids.append(nid)
            if not is_gm_view:
                continue
        entry: dict[str, object] = {
            "node_id": nid,
            "name": node.name,
            "scale": node.scale,
            "parent_node_id": node.parent_node_id,
            "world_z_stratum": node.world_z_stratum,
            "exposure_type": node.exposure_type,
            "is_stub": node.is_stub,
            "provenance": node.provenance,
        }
        if is_gm_view:
            entry["gm_notes"] = node.gm_notes
            entry["stub_hook"] = node.stub_hook
        if node.ontology_override is not None:
            entry["ontology_override"] = node.ontology_override.model_dump(mode="json")
        nodes_out.append(entry)

    edges_out = [
        {
            "edge_id": eid,
            "from_node_id": edge.from_node_id,
            "to_node_id": edge.to_node_id,
            "direction_label": edge.direction_label,
            "locked": edge.locked,
            "key_item_id": edge.key_item_id,
        }
        for eid, edge in sorted(world_now.edges.items())
    ]

    clocks_map = visible_faction_clocks(world_now, overlay, is_gm=is_gm_view)
    clocks_out = [
        {
            **spec.model_dump(mode="json"),
            "current_value": val,
            "completed": cid in overlay.fired_clock_ids,
        }
        for cid, (spec, val) in clocks_map.items()
    ]

    return {
        "world_id": world_now.world_id,
        "world_name": world_now.name,
        "timepiece_style": world_now.timepiece_style,
        "overlay_version": overlay.overlay_version,
        "default_ontology": world_now.default_ontology.model_dump(mode="json"),
        "nodes": nodes_out,
        "edges": edges_out,
        "stub_node_ids": stub_ids if is_gm_view else [],
        "faction_clocks": clocks_out,
        "faction_dispositions": (
            {
                str(k): {str(dk): str(dv) for dk, dv in v.items()}
                for k, v in faction_dispositions.items()
            }
            if faction_dispositions
            else {}
        ),
        "floor_count": len(dungeon_graph.floors),
        "dungeon_floors": [
            {
                "floor_index": fl.floor_index,
                "label": fl.label,
                "room_ids": list(fl.room_ids),
            }
            for fl in sorted(dungeon_graph.floors.values(), key=lambda f: f.floor_index)
        ],
    }


__all__ = [
    "build_settlement_nodes_and_edges",
    "estimate_encounter_threat",
    "serialize_world_studio_state",
]
