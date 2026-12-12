"""Multi-scale cosmology (Scales 0-4), Z-Strata, dimensional phases & world linter."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.world_gen.contracts import (
    CelestialBodyKind,
    SettingOntologyBlock,
    WorldCoordinate,
    WorldNode,
    WorldScale,
    WorldTemplate,
    cascade_ontology,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="world_cosmology",
    spec_section="1.5.3",
    label="Multi-Scale Cosmology, Z-Strata & Dimensional Phases",
    requires_primitives=("world_cosmology",),
    provides=ModuleProvides(
        commands=("strata", "phase", "cosmos", "map_scale"),
        ui_panels=("ScaleBreadcrumbBar", "ZStrataSwitcher", "DimensionPhaseSwitcher"),
        schema_blocks=(
            "ScaleBlock",
            "ZStratumBlock",
            "DimensionPhaseBlock",
            "TraversalRequirement",
            "EnvironmentRuleBlock",
        ),
        studio_editors=("WorldAndDungeonCanvas", "WorldValidationLinter"),
    ),
    scope="campaign",
    ai_dependency="none",
)


class TopologyCapabilities(BaseModel):
    """Resolved Scale-0, Z-Strata & Dimension UI/engine capabilities for the active ruleset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    module_active: bool
    scale_zero_enabled: bool
    z_strata_enabled: bool
    dimensions_enabled: bool
    available_scales: tuple[WorldScale, ...]
    active_strata: tuple[str, ...]
    active_dimensions: tuple[str, ...]


class ActorTraversalContext(BaseModel):
    """Deterministic party or vessel capabilities checked against TraversalRequirement edges."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    actor_tags: tuple[str, ...] = ()
    item_ids: tuple[str, ...] = ()
    vessel_class: str | None = None
    vessel_capabilities: tuple[str, ...] = ()
    available_fuel: int = Field(default=0, ge=0)
    protection_tags: tuple[str, ...] = ()


class TraversalDecision(BaseModel):
    """Deterministic pass/fail traversal verdict with unmet preconditions & travel cost."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    edge_id: str
    from_node_id: str
    to_node_id: str
    blocked_reasons: tuple[str, ...] = ()
    environment_tags: tuple[str, ...] = ()
    fuel_cost: int = 0
    travel_seconds: int = 0


class CelestialNavigationTarget(BaseModel):
    """Dual-bound celestial body navigation view (Scale-1 world link + Gas Giant Z-strata)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    body_id: str
    name: str
    kind: CelestialBodyKind
    linked_world_node_id: str | None
    child_moon_ids: tuple[str, ...] = ()
    z_strata_ids: tuple[str, ...] = ()
    environment_tags: tuple[str, ...] = ()


class WorldLintIssue(BaseModel):
    """Zero-AI adventure/world consistency warning or soft-lock error."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    severity: Literal["error", "warning"]
    code: str
    node_id: str | None = None
    edge_id: str | None = None
    message: str


def resolve_active_topology(
    ruleset: RulesetSchema,
    world: WorldTemplate,
) -> TopologyCapabilities:
    """Enforce ADR-0025 zero-assumption gating based on declared_primitives and world blocks."""
    has_prim = "world_cosmology" in ruleset.declared_primitives
    if not has_prim:
        return TopologyCapabilities(
            module_active=False,
            scale_zero_enabled=False,
            z_strata_enabled=False,
            dimensions_enabled=False,
            available_scales=(2, 3, 4),
            active_strata=(),
            active_dimensions=("prime",),
        )

    declared_scales = tuple(sorted({sb.scale for sb in world.scales if sb.enabled} | {2, 3, 4}))
    if world.cosmology_topology != "single_world" and 0 not in declared_scales:
        declared_scales = tuple(sorted(set(declared_scales) | {0, 1}))

    strata_ids = tuple(
        sb.stratum_id
        for sb in sorted(world.z_strata.values(), key=lambda s: (-s.z_order, s.stratum_id))
    )
    dim_ids = tuple(sorted(world.dimensions.keys())) or ("prime",)

    return TopologyCapabilities(
        module_active=True,
        scale_zero_enabled=(0 in declared_scales or world.cosmology_topology != "single_world"),
        z_strata_enabled=len(strata_ids) > 1,
        dimensions_enabled=len(dim_ids) > 1,
        available_scales=tuple(declared_scales),  # type: ignore[arg-type]
        active_strata=strata_ids,
        active_dimensions=dim_ids,
    )


def evaluate_traversal(
    world: WorldTemplate,
    edge_id: str,
    actor: ActorTraversalContext,
    *,
    blocked_edge_tags: Sequence[str] = (),
    opened_edge_tags: Sequence[str] = (),
) -> TraversalDecision:
    """Evaluate locks, keys, cyclical phenomena, vessel/flight/diving/hyperdrive gates."""
    edge = world.edges.get(edge_id)
    if edge is None:
        return TraversalDecision(
            allowed=False,
            edge_id=edge_id,
            from_node_id="",
            to_node_id="",
            blocked_reasons=(f"Unknown edge '{edge_id}'",),
        )

    reasons: list[str] = []
    if edge.cyclical_gate_tag:
        if edge.cyclical_gate_tag in set(blocked_edge_tags):
            reasons.append(f"Blocked by active cycle phase tag '{edge.cyclical_gate_tag}'")
        elif edge.cyclical_gate_tag not in set(opened_edge_tags):
            reasons.append(f"Requires active cycle gate '{edge.cyclical_gate_tag}'")

    actor_tags = set(actor.actor_tags)
    actor_items = set(actor.item_ids)
    vessel_caps = set(actor.vessel_capabilities)

    if edge.locked:
        if edge.key_item_id:
            if edge.key_item_id not in actor_items:
                reasons.append(f"Locked; requires key '{edge.key_item_id}'")
        else:
            reasons.append("Locked barrier with no matching key")

    req = edge.traversal_requirement
    env_tags: tuple[str, ...] = ()
    fuel_cost = 0
    travel_seconds = 0
    if req is not None:
        env_tags = req.environment_tags
        fuel_cost = req.fuel_cost
        travel_seconds = req.travel_seconds
        for req_tag in req.requires_all_tags:
            if req_tag not in actor_tags and req_tag not in vessel_caps:
                reasons.append(f"Missing required traversal tag '{req_tag}'")
        if req.requires_any_tags and not (
            (set(req.requires_any_tags) & actor_tags) or (set(req.requires_any_tags) & vessel_caps)
        ):
            reasons.append(f"Requires one of traversal options: {', '.join(req.requires_any_tags)}")
        if req.requires_vessel_class and actor.vessel_class != req.requires_vessel_class:
            reasons.append(f"Requires vessel class '{req.requires_vessel_class}'")
        if req.requires_vessel_capability and req.requires_vessel_capability not in vessel_caps:
            reasons.append(f"Requires vessel capability '{req.requires_vessel_capability}'")
        if req.required_item_id and req.required_item_id not in actor_items:
            reasons.append(f"Requires transit item '{req.required_item_id}'")
        if req.fuel_cost > actor.available_fuel:
            reasons.append(f"Insufficient fuel ({actor.available_fuel} < {req.fuel_cost})")

    return TraversalDecision(
        allowed=len(reasons) == 0,
        edge_id=edge.edge_id,
        from_node_id=edge.from_node_id,
        to_node_id=edge.to_node_id,
        blocked_reasons=tuple(reasons),
        environment_tags=env_tags,
        fuel_cost=fuel_cost,
        travel_seconds=travel_seconds,
    )


def resolve_coterminous_projection(
    world: WorldTemplate,
    node_id: str,
    target_dimension_id: str,
) -> WorldNode:
    """Resolve explicit mirror node or 1:1 project a Prime node into a coterminous dimension."""
    base_node = world.nodes[node_id]
    if base_node.dimension_id == target_dimension_id:
        return base_node

    dim = world.dimensions.get(target_dimension_id)
    if dim is None:
        raise KeyError(f"Unknown dimension '{target_dimension_id}'")
    if dim.coupling_mode != "coterminous_mirror":
        raise ValueError(
            f"Dimension '{target_dimension_id}' is '{dim.coupling_mode}', not coterminous_mirror."
        )

    explicit_id = f"{node_id}__{target_dimension_id}"
    if explicit_id in world.nodes:
        return world.nodes[explicit_id]

    prefix = f"[{dim.label}] "
    if dim.mirror_style_modifier:
        prefix = f"[{dim.label}: {dim.mirror_style_modifier}] "
    desc = f"{prefix}{base_node.description}".strip()
    merged_tags = tuple(sorted(set(base_node.tags) | set(dim.environment_tags)))
    return base_node.model_copy(
        update={
            "dimension_id": target_dimension_id,
            "description": desc,
            "tags": merged_tags,
        }
    )


def resolve_split_phase_visibility(
    coord_a: WorldCoordinate,
    coord_b: WorldCoordinate,
    *,
    dimensions: dict[str, str] | None = None,
) -> Literal["same_phase", "ghosted_coterminous", "separate"]:
    """Determine perceptual overlap between two party members sharing or splitting phases."""
    if (
        coord_a.scale == coord_b.scale
        and coord_a.node_id == coord_b.node_id
        and coord_a.world_z_stratum == coord_b.world_z_stratum
        and coord_a.dimension_id == coord_b.dimension_id
    ):
        return "same_phase"

    if coord_a.node_id == coord_b.node_id and coord_a.world_z_stratum == coord_b.world_z_stratum:
        if dimensions is None:
            return "ghosted_coterminous"
        mode_a = dimensions.get(coord_a.dimension_id, "prime")
        mode_b = dimensions.get(coord_b.dimension_id, "prime")
        if "coterminous_mirror" in {mode_a, mode_b}:
            return "ghosted_coterminous"

    return "separate"


def resolve_navigable_celestial_body(
    world: WorldTemplate,
    body_id: str,
) -> CelestialNavigationTarget:
    """Resolve dual-bound Scale-1 world link and Gas Giant atmospheric/lunar hierarchy."""
    body = world.celestial_bodies.get(body_id)
    if body is None:
        raise KeyError(f"Unknown celestial body '{body_id}'")
    child_moons = tuple(
        sorted(
            b.body_id
            for b in world.celestial_bodies.values()
            if b.parent_body_id == body_id and b.kind in {"moon", "ring_belt"}
        )
    )
    return CelestialNavigationTarget(
        body_id=body.body_id,
        name=body.name,
        kind=body.kind,
        linked_world_node_id=body.linked_world_node_id,
        child_moon_ids=child_moons,
        z_strata_ids=body.z_strata_ids,
        environment_tags=body.environment_tags,
    )


def get_effective_ontology(world: WorldTemplate, node_id: str) -> SettingOntologyBlock:
    """Cascade SettingOntologyBlock along parent chain down to node_id."""
    chain: list[WorldNode] = []
    visited: set[str] = set()
    cur_id: str | None = node_id
    while cur_id is not None and cur_id not in visited:
        node = world.nodes.get(cur_id)
        if node is None:
            break
        visited.add(cur_id)
        chain.append(node)
        cur_id = node.parent_node_id

    effective = world.default_ontology
    for node in reversed(chain):
        effective = cascade_ontology(effective, node.ontology_override)
    return effective


def filter_anachronisms(
    ontology: SettingOntologyBlock,
    candidates: Sequence[str],
) -> tuple[str, ...]:
    """Deterministically exclude forbidden out-of-era tags from spawned props/vehicles."""
    banned = set(ontology.forbidden_anachronisms)
    return tuple(item for item in candidates if item not in banned)


def _node_discoverable_keys(node: WorldNode) -> set[str]:
    keys = set(node.props)
    if node.tactical_layout is not None:
        for prop in node.tactical_layout.prop_placements:
            keys.add(prop.prop_id)
            if prop.key_item_id:
                keys.add(prop.key_item_id)
    return keys


def lint_world_consistency(
    world: WorldTemplate,
    start_node_id: str,
    *,
    ruleset: RulesetSchema | None = None,
) -> tuple[WorldLintIssue, ...]:
    """Run zero-AI static consistency lint: soft-locks, orphans, broken/asymmetric edges, refs."""
    issues: list[WorldLintIssue] = []

    for edge in sorted(world.edges.values(), key=lambda e: e.edge_id):
        if edge.from_node_id not in world.nodes or edge.to_node_id not in world.nodes:
            issues.append(
                WorldLintIssue(
                    severity="error",
                    code="WORLD-BROKEN-EDGE",
                    edge_id=edge.edge_id,
                    message=(
                        f"Edge '{edge.edge_id}' connects missing node "
                        f"'{edge.from_node_id}' -> '{edge.to_node_id}'."
                    ),
                )
            )
            continue
        if not edge.one_way:
            has_reverse = any(
                other.from_node_id == edge.to_node_id and other.to_node_id == edge.from_node_id
                for other in world.edges.values()
            )
            if not has_reverse:
                issues.append(
                    WorldLintIssue(
                        severity="warning",
                        code="WORLD-ASYMMETRIC-EDGE",
                        edge_id=edge.edge_id,
                        message=(
                            f"Two-way edge '{edge.edge_id}' ({edge.from_node_id} -> "
                            f"{edge.to_node_id}) lacks a return edge."
                        ),
                    )
                )

    if start_node_id in world.nodes:
        reachable: set[str] = {start_node_id}
        held_keys: set[str] = set(_node_discoverable_keys(world.nodes[start_node_id]))
        changed = True
        while changed:
            changed = False
            for edge in sorted(world.edges.values(), key=lambda e: e.edge_id):
                if edge.from_node_id not in reachable or edge.to_node_id not in world.nodes:
                    continue
                if edge.locked and (not edge.key_item_id or edge.key_item_id not in held_keys):
                    continue
                if edge.to_node_id not in reachable:
                    reachable.add(edge.to_node_id)
                    held_keys.update(_node_discoverable_keys(world.nodes[edge.to_node_id]))
                    changed = True

        for nid in sorted(world.nodes):
            if nid not in reachable:
                issues.append(
                    WorldLintIssue(
                        severity="warning",
                        code="WORLD-ORPHAN",
                        node_id=nid,
                        message=f"Node '{nid}' is not reachable from start node '{start_node_id}'.",
                    )
                )

        for edge in sorted(world.edges.values(), key=lambda e: e.edge_id):
            if edge.locked and edge.from_node_id in reachable:
                if not edge.key_item_id:
                    issues.append(
                        WorldLintIssue(
                            severity="error",
                            code="WORLD-SOFTLOCK",
                            edge_id=edge.edge_id,
                            message=f"Locked edge '{edge.edge_id}' defines no key_item_id.",
                        )
                    )
                elif edge.key_item_id not in held_keys:
                    issues.append(
                        WorldLintIssue(
                            severity="error",
                            code="WORLD-SOFTLOCK",
                            edge_id=edge.edge_id,
                            message=(
                                f"Locked edge '{edge.edge_id}' requires unreachable key "
                                f"'{edge.key_item_id}'."
                            ),
                        )
                    )

    if ruleset is not None:
        for rule in sorted(world.environment_rules.values(), key=lambda r: r.rule_id):
            if rule.hazard_condition_id and rule.hazard_condition_id not in ruleset.conditions:
                issues.append(
                    WorldLintIssue(
                        severity="error",
                        code="WORLD-RULESET-REF",
                        message=(
                            f"EnvironmentRule '{rule.rule_id}' references unknown ruleset "
                            f"condition '{rule.hazard_condition_id}'."
                        ),
                    )
                )

    return tuple(issues)
