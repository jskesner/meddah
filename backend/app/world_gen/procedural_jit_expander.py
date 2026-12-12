"""Deterministic <5ms Procedural JIT Stub Expander with Wang bitmasks & anti-anachronism."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.rng import DeterministicRngStream
from app.world_gen.contracts import (
    AmbientEntrySpec,
    CampaignWorldOverlay,
    PropPlacement,
    SettingOntologyBlock,
    TacticalRoomLayout,
    TimeBand,
    WorldEdge,
    WorldNode,
    WorldTemplate,
    cascade_ontology,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="procedural_jit_expander",
    spec_section="1.5.1",
    label="Deterministic Seeded Procedural JIT Stub Expander",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("expand_stub",),
        ui_panels=("JitExpandedBadge",),
        schema_blocks=("TacticalRoomLayout", "PropPlacement"),
    ),
    scope="campaign",
    ai_dependency="none",
)


class JitExpansionResult(BaseModel):
    """Result of expanding an unexplored stub node into the Campaign CoW Overlay."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    overlay: CampaignWorldOverlay
    expanded_node: WorldNode
    child_nodes: tuple[WorldNode, ...] = ()
    created_edges: tuple[WorldEdge, ...] = ()
    already_expanded: bool = False


def _resolve_ontology(
    base_world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    node_id: str,
) -> SettingOntologyBlock:
    chain: list[WorldNode] = []
    visited: set[str] = set()
    cur_id: str | None = node_id
    while cur_id is not None and cur_id not in visited:
        node = overlay.node_overrides.get(cur_id) or base_world.nodes.get(cur_id)
        if node is None:
            break
        visited.add(cur_id)
        chain.append(node)
        cur_id = node.parent_node_id

    effective = base_world.default_ontology
    for node in reversed(chain):
        effective = cascade_ontology(effective, node.ontology_override)
    return effective


def _carve_room_layout(
    rng: DeterministicRngStream,
    ontology: SettingOntologyBlock,
    width: int = 12,
    height: int = 10,
) -> TacticalRoomLayout:
    grid: list[list[str]] = [
        [
            "#" if (x == 0 or y == 0 or x == width - 1 or y == height - 1) else "."
            for x in range(width)
        ]
        for y in range(height)
    ]

    # Deterministic BSP-style interior partition with doorway
    split_x = rng.randint(4, width - 5)
    door_y = rng.randint(2, height - 3)
    for y in range(1, height - 1):
        if y != door_y:
            grid[y][split_x] = "#"

    mid_x = width // 2
    mid_y = height // 2
    exit_anchors = {
        "north": (mid_x, 0),
        "south": (mid_x, height - 1),
        "west": (0, mid_y),
        "east": (width - 1, mid_y),
    }
    for ax, ay in exit_anchors.values():
        grid[ay][ax] = "."

    # Compute 4-bit Wang wall auto-tile masks (N=1, E=2, S=4, W=8)
    wang_bitmasks: dict[str, int] = {}
    for y in range(height):
        for x in range(width):
            if grid[y][x] != "#":
                continue
            mask = 0
            if y > 0 and grid[y - 1][x] == "#":
                mask |= 1
            if x + 1 < width and grid[y][x + 1] == "#":
                mask |= 2
            if y + 1 < height and grid[y + 1][x] == "#":
                mask |= 4
            if x > 0 and grid[y][x - 1] == "#":
                mask |= 8
            wang_bitmasks[f"{x},{y}"] = mask

    banned = set(ontology.forbidden_anachronisms)
    candidate_props = [
        item
        for item in (
            *ontology.local_vehicle_catalog,
            *ontology.ambient_tags,
            "crate",
            "pillar",
            "terminal",
        )
        if item and item not in banned
    ]
    if not candidate_props:
        candidate_props = ["stone_marker", "supply_crate"]

    floor_cells = [
        (x, y)
        for y in range(2, height - 2)
        for x in range(2, width - 2)
        if grid[y][x] == "." and abs(x - mid_x) + abs(y - mid_y) > 0
    ]
    placements: list[PropPlacement] = []
    if floor_cells:
        prop_count = min(3, len(floor_cells))
        used_xy: set[tuple[int, int]] = set()
        for idx in range(prop_count):
            px, py = rng.choice(floor_cells)
            if (px, py) in used_xy:
                continue
            used_xy.add((px, py))
            label = rng.choice(candidate_props)
            placements.append(
                PropPlacement(
                    prop_id=f"prop_{label}_{idx}",
                    label=label.replace("_", " ").title(),
                    x=px,
                    y=py,
                    tags=(label, ontology.era_and_genre_profile),
                )
            )

    tile_rows = tuple("".join(row) for row in grid)
    return TacticalRoomLayout(
        width=width,
        height=height,
        tile_rows=tile_rows,
        wang_bitmasks=wang_bitmasks,
        prop_placements=tuple(placements),
        exit_anchors=exit_anchors,
        tileset_id=ontology.default_tileset_id,
    )


def _settlement_child_stubs(
    parent: WorldNode,
    ontology: SettingOntologyBlock,
    rng: DeterministicRngStream,
) -> tuple[tuple[WorldNode, ...], tuple[WorldEdge, ...]]:
    suffixes = (
        ("plaza", "Central Plaza", "A busy crossroads shaped by local traffic."),
        ("market", "Exchange Quarter", "Stalls and depot counters bustle with trade."),
        ("tavern", "Wayfarer Commons", "Travelers swap rumors and seek shelter."),
    )
    children: list[WorldNode] = []
    edges: list[WorldEdge] = []
    sensory = rng.choice(ontology.sensory_palette or ("stone dust", "woodsmoke"))
    for slug, label, hook in suffixes:
        cid = f"{parent.node_id}__{slug}"
        children.append(
            WorldNode(
                node_id=cid,
                name=f"{parent.name} {label}",
                scale=4,
                parent_node_id=parent.node_id,
                world_z_stratum=parent.world_z_stratum,
                dimension_id=parent.dimension_id,
                biome=parent.biome,
                exposure_type="windowed_indoor" if slug != "plaza" else "outdoor",
                ambient_profile="high_activity",
                is_stub=True,
                stub_hook=f"{hook} Scented by {sensory}.",
                ontology_override=parent.ontology_override,
                provenance="procedural_jit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{parent.node_id}_to_{cid}",
                from_node_id=parent.node_id,
                to_node_id=cid,
                direction_label=slug,
                provenance="procedural_jit",
            )
        )
        edges.append(
            WorldEdge(
                edge_id=f"edge_{cid}_to_{parent.node_id}",
                from_node_id=cid,
                to_node_id=parent.node_id,
                direction_label="out",
                provenance="procedural_jit",
            )
        )
    return tuple(children), tuple(edges)


def expand_stub_node(
    base_world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    node_id: str,
    *,
    seed: str,
    season_id: str | None = None,
    time_band: TimeBand | None = None,
) -> JitExpansionResult:
    """Deterministically expand an unexplored stub node into the Campaign CoW Overlay in <5ms."""
    if node_id in overlay.deleted_node_ids:
        raise KeyError(f"Node '{node_id}' is deleted in campaign overlay.")
    node = overlay.node_overrides.get(node_id) or base_world.nodes.get(node_id)
    if node is None:
        raise KeyError(f"Unknown node '{node_id}'")
    if not node.is_stub:
        return JitExpansionResult(overlay=overlay, expanded_node=node, already_expanded=True)

    rng = DeterministicRngStream(seed, f"jit:{node_id}")
    ontology = _resolve_ontology(base_world, overlay, node_id)
    layout = _carve_room_layout(rng, ontology)

    sensory = (
        rng.choice(ontology.sensory_palette)
        if ontology.sensory_palette
        else "cool air and quiet echoes"
    )
    prop_names = tuple(p.prop_id for p in layout.prop_placements)
    vehicle_tags = tuple(
        v
        for v in ontology.local_vehicle_catalog[:2]
        if v not in set(ontology.forbidden_anachronisms)
    )
    hook_text = node.stub_hook or f"{node.name} stretches out across {node.biome} terrain."
    env_tag = f" Active season: {season_id}." if season_id else ""
    band_tag = f" Time: {time_band}." if time_band else ""
    desc = f"{hook_text} The air carries {sensory}.{env_tag}{band_tag}".strip()

    seasonal_variants = dict(node.seasonal_variants) or {
        "spring": f"{hook_text} Fresh damp breezes sweep through {node.name}.",
        "summer": f"{hook_text} Warm light lingers over {node.name}.",
        "autumn": f"{hook_text} Crisp air drifts past {node.name}.",
        "winter": f"{hook_text} Frost clings to surfaces across {node.name}.",
    }
    time_variants = dict(node.time_variants) or {
        "day": f"Clear visibility reveals details across {node.name}.",
        "night": f"Deep shadows gather in the corners of {node.name}.",
    }

    expanded_node = node.model_copy(
        update={
            "is_stub": False,
            "description": node.description or desc,
            "seasonal_variants": seasonal_variants,
            "time_variants": time_variants,
            "sensory_tags": tuple(
                sorted(set(node.sensory_tags) | set(ontology.ambient_tags) | set(vehicle_tags))
            ),
            "props": tuple(sorted(set(node.props) | set(prop_names))),
            "tactical_layout": layout,
            "provenance": "procedural_jit",
        }
    )

    node_overrides = dict(overlay.node_overrides)
    node_overrides[node_id] = expanded_node
    edge_overrides = dict(overlay.edge_overrides)
    child_nodes: tuple[WorldNode, ...] = ()
    created_edges: tuple[WorldEdge, ...] = ()

    if node.scale == 3:
        child_nodes, created_edges = _settlement_child_stubs(expanded_node, ontology, rng)
        for child in child_nodes:
            node_overrides[child.node_id] = child
        for edge in created_edges:
            edge_overrides[edge.edge_id] = edge

    ambient_map = dict(overlay.custom_ambient_entries)
    ambient_map[node_id] = (
        AmbientEntrySpec(
            entry_id=f"amb_{node_id}_01",
            pool="room_micro",
            text=f"A subtle trace of {sensory} drifts through {{room_name}}.",
            weight=2,
        ),
        AmbientEntrySpec(
            entry_id=f"amb_{node_id}_02",
            pool="environment_hum",
            text="Distant activity stirs along {room_name} beneath {weather_noun} skies.",
            weight=1,
        ),
    )

    next_overlay = overlay.model_copy(
        update={
            "node_overrides": node_overrides,
            "edge_overrides": edge_overrides,
            "custom_ambient_entries": ambient_map,
            "overlay_version": overlay.overlay_version + 1,
        }
    )
    return JitExpansionResult(
        overlay=next_overlay,
        expanded_node=expanded_node,
        child_nodes=child_nodes,
        created_edges=created_edges,
        already_expanded=False,
    )
