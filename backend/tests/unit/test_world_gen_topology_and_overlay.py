"""Unit tests for Cosmology Scales 0-4, Z-Strata, Dimensions, CoW Overlay & Linter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.ruleset_vm import (
    ActionBlock,
    EffectSpec,
    EntityState,
    ModuleRegistry,
    PackageManifest,
    RulesetSchema,
    execute_action,
    initialize_scene_state,
    replay_events,
    state_hash,
)
from app.storage import export_world_package, import_world_package
from app.world_gen import (
    WORLD_GEN_MODULE_MANIFESTS,
    ActorTraversalContext,
    CelestialBodySpec,
    DimensionPhaseBlock,
    EnvironmentRuleBlock,
    FactionClockSpec,
    ScaleBlock,
    SettingOntologyBlock,
    TraversalRequirement,
    WorldCoordinate,
    WorldEdge,
    WorldNode,
    WorldOverlayEngine,
    WorldTemplate,
    ZStratumBlock,
    evaluate_traversal,
    filter_anachronisms,
    get_effective_ontology,
    lint_world_consistency,
    resolve_active_topology,
    resolve_coterminous_projection,
    resolve_navigable_celestial_body,
    resolve_split_phase_visibility,
)


def _sample_world() -> WorldTemplate:
    return WorldTemplate(
        world_id="world_helios",
        name="Helios Sector",
        version="0.1.0",
        cosmology_topology="hybrid",
        scales=(
            ScaleBlock(scale=0, label="Star Sector", unit_label="parsec"),
            ScaleBlock(scale=1, label="Planet", unit_label="km"),
            ScaleBlock(scale=2, label="Region", unit_label="hex"),
            ScaleBlock(scale=3, label="Settlement", unit_label="district"),
            ScaleBlock(scale=4, label="Local Room", unit_label="ft"),
        ),
        z_strata={
            "z+2_orbit": ZStratumBlock(stratum_id="z+2_orbit", label="High Orbit", z_order=2),
            "z+1_sky": ZStratumBlock(stratum_id="z+1_sky", label="Sky Stratum", z_order=1),
            "z0_surface": ZStratumBlock(stratum_id="z0_surface", label="Surface", z_order=0),
            "z-1_sewers": ZStratumBlock(stratum_id="z-1_sewers", label="Undercity", z_order=-1),
            "z-2_abyss": ZStratumBlock(
                stratum_id="z-2_abyss",
                label="Abyssal Trench",
                z_order=-2,
                timepiece_masked=True,
            ),
        },
        dimensions={
            "prime": DimensionPhaseBlock(
                dimension_id="prime",
                label="Prime Reality",
                coupling_mode="prime",
            ),
            "umbral_mirror": DimensionPhaseBlock(
                dimension_id="umbral_mirror",
                label="Shadow Mirror",
                coupling_mode="coterminous_mirror",
                coterminous_with_node_id="planet_ur",
                mirror_style_modifier="gray mist and silent echoes",
                environment_tags=("spectral_fog",),
            ),
            "hyperspace": DimensionPhaseBlock(
                dimension_id="hyperspace",
                label="Hyperspace Transit",
                coupling_mode="transit_corridor",
                timepiece_masked=True,
            ),
            "outer_forge": DimensionPhaseBlock(
                dimension_id="outer_forge",
                label="Elemental Forge",
                coupling_mode="independent",
            ),
        },
        default_ontology=SettingOntologyBlock(
            era_and_genre_profile="gaslamp_skyship",
            transit_paradigm=("airship", "steam_rail"),
            local_vehicle_catalog=("brass_skiff", "steam_tram"),
            forbidden_anachronisms=("plasma_bike", "ox_cart"),
            default_tileset_id="gaslamp_stone",
        ),
        celestial_bodies={
            "gas_giant_jove": CelestialBodySpec(
                body_id="gas_giant_jove",
                name="Jove",
                kind="gas_giant",
                orbital_period_days=30.0,
                z_strata_ids=("z+2_orbit", "z+1_cloud_cities", "z-2_metallic_abyss"),
            ),
            "luna_prime": CelestialBodySpec(
                body_id="luna_prime",
                name="Luna",
                kind="moon",
                parent_body_id="gas_giant_jove",
                linked_world_node_id="moon_crater_city",
                orbital_period_days=28.0,
                eclipse_duration_seconds=3600,
                environment_tags=("low_gravity", "hard_vacuum"),
            ),
        },
        nodes={
            "planet_ur": WorldNode(
                node_id="planet_ur",
                name="Ur",
                scale=1,
                world_z_stratum="z0_surface",
                description="Harbor world.",
                gm_notes="Secret moon gate beneath harbor.",
            ),
            "city_port_vane": WorldNode(
                node_id="city_port_vane",
                name="Port Vane",
                scale=3,
                parent_node_id="planet_ur",
                description="Bustling skyport district.",
                ontology_override=SettingOntologyBlock(
                    era_and_genre_profile="cyber_spire",
                    local_vehicle_catalog=("hover_limo", "mag_shuttle", "ox_cart"),
                    forbidden_anachronisms=("ox_cart",),
                ),
            ),
            "dock_tavern": WorldNode(
                node_id="dock_tavern",
                name="Lantern Dock",
                scale=4,
                parent_node_id="city_port_vane",
                description="Timber dockside tavern.",
                props=("ferry_token", "brass_key"),
            ),
            "sky_citadel": WorldNode(
                node_id="sky_citadel",
                name="Cloud Bastion",
                scale=4,
                parent_node_id="city_port_vane",
                world_z_stratum="z+1_sky",
                description="Floating bastion high above the harbor.",
            ),
            "moon_crater_city": WorldNode(
                node_id="moon_crater_city",
                name="Tycho Dome",
                scale=1,
                world_z_stratum="z0_surface",
                description="Sealed lunar outpost.",
            ),
        },
        edges={
            "edge_dock_sky": WorldEdge(
                edge_id="edge_dock_sky",
                from_node_id="dock_tavern",
                to_node_id="sky_citadel",
                direction_label="ascend",
                one_way=True,
                traversal_requirement=TraversalRequirement(
                    requires_any_tags=("flight", "vehicle:airship"),
                ),
            ),
            "edge_orbit_moon": WorldEdge(
                edge_id="edge_orbit_moon",
                from_node_id="dock_tavern",
                to_node_id="moon_crater_city",
                direction_label="launch",
                one_way=True,
                locked=True,
                key_item_id="brass_key",
                cyclical_gate_tag="lunar_alignment",
                traversal_requirement=TraversalRequirement(
                    requires_vessel_capability="orbital_thrusters",
                    fuel_cost=10,
                    travel_seconds=7200,
                ),
            ),
        },
        faction_clocks={
            "clk_secret": FactionClockSpec(
                clock_id="clk_secret",
                faction_id="syndicate",
                label="Vault Heist",
                segments=4,
                gm_only=True,
            ),
            "clk_public": FactionClockSpec(
                clock_id="clk_public",
                faction_id="harbor_guild",
                label="Festival Prep",
                segments=4,
                gm_only=False,
            ),
        },
    )


@pytest.mark.zero_ai
def test_dormancy_and_module_toggle_round_trip(tmp_path: Path) -> None:
    """Verify ADR-0025 dormancy against rules_light_narrative + replay hash toggle round-trip."""
    _ = tmp_path
    light_path = (
        Path(__file__).resolve().parents[3]
        / "sample_rulesets"
        / "conformance"
        / "rules_light_narrative"
        / "ruleset.json"
    )
    light_ruleset = RulesetSchema.model_validate(json.loads(light_path.read_text(encoding="utf-8")))
    world = _sample_world()

    reg = ModuleRegistry()
    for manifest in WORLD_GEN_MODULE_MANIFESTS:
        reg.register(manifest)

    # rules_light_narrative does NOT declare world_cosmology -> dormant!
    reg.set_enabled("world_cosmology", True)
    assert (
        reg.resolve_status("world_cosmology", light_ruleset.declared_primitives).state == "dormant"
    )
    caps_dormant = resolve_active_topology(light_ruleset, world)
    assert caps_dormant.module_active is False
    assert caps_dormant.scale_zero_enabled is False
    assert caps_dormant.z_strata_enabled is False
    assert caps_dormant.dimensions_enabled is False
    assert caps_dormant.available_scales == (2, 3, 4)

    # Toggle round-trip replay-hash invariance on a minimal ruleset
    cosmo_ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="cosmo_sys", name="Cosmology Test", version="0.1.0"
        ),
        declared_primitives=("world_cosmology",),
        actions={
            "step": ActionBlock(
                action_id="step",
                label="Step",
                default_effects=(
                    EffectSpec(kind="advance_clock", target_key="turn_clk", formula="1"),
                ),
            )
        },
    )
    caps_active = resolve_active_topology(cosmo_ruleset, world)
    assert caps_active.module_active is True
    assert caps_active.scale_zero_enabled is True
    assert caps_active.z_strata_enabled is True
    assert caps_active.dimensions_enabled is True

    ent = EntityState(entity_id="pc_1", name="Surveyor", is_player_controlled=True)
    init = initialize_scene_state(cosmo_ruleset, "scene_tog", [ent], scene_seed="tog_seed")
    res = execute_action(cosmo_ruleset, init, "pc_1", "step")
    h1 = state_hash(res.state)
    reg.set_enabled("world_cosmology", False)
    reg.set_enabled("world_cosmology", True)
    replayed = replay_events(cosmo_ruleset, init, res.events)
    assert state_hash(replayed) == h1


@pytest.mark.zero_ai
def test_traversal_coterminous_split_phase_celestial_and_ontology() -> None:
    """Verify traversal preconditions, coterminous mirror projection, Gas Giant & ontology."""
    world = _sample_world()

    # Traversal blocks unequipped ground actor vs airship actor
    ground = ActorTraversalContext(actor_tags=("pedestrian",))
    denied = evaluate_traversal(world, "edge_dock_sky", ground)
    assert denied.allowed is False
    assert any("traversal options" in r for r in denied.blocked_reasons)

    flyer = ActorTraversalContext(actor_tags=("flight",))
    assert evaluate_traversal(world, "edge_dock_sky", flyer).allowed is True

    # Orbital + cyclical gate + key + fuel check
    shuttle = ActorTraversalContext(
        item_ids=("brass_key",),
        vessel_capabilities=("orbital_thrusters",),
        available_fuel=12,
    )
    blocked_cycle = evaluate_traversal(
        world, "edge_orbit_moon", shuttle, blocked_edge_tags=("lunar_alignment",)
    )
    assert blocked_cycle.allowed is False
    opened = evaluate_traversal(
        world, "edge_orbit_moon", shuttle, opened_edge_tags=("lunar_alignment",)
    )
    assert opened.allowed is True
    assert opened.fuel_cost == 10
    assert opened.travel_seconds == 7200

    # Coterminous 1:1 mirror projection + split-phase visibility
    projected = resolve_coterminous_projection(world, "dock_tavern", "umbral_mirror")
    assert projected.dimension_id == "umbral_mirror"
    assert "gray mist" in projected.description
    assert "spectral_fog" in projected.tags

    dim_modes = {k: v.coupling_mode for k, v in world.dimensions.items()}
    c_prime = WorldCoordinate(node_id="dock_tavern", dimension_id="prime")
    c_mirror = WorldCoordinate(node_id="dock_tavern", dimension_id="umbral_mirror")
    c_elsewhere = WorldCoordinate(node_id="moon_crater_city", dimension_id="outer_forge")
    assert (
        resolve_split_phase_visibility(c_prime, c_mirror, dimensions=dim_modes)
        == "ghosted_coterminous"
    )
    assert resolve_split_phase_visibility(c_prime, c_elsewhere, dimensions=dim_modes) == "separate"

    # Navigable Moon & Gas Giant hierarchical target
    jove = resolve_navigable_celestial_body(world, "gas_giant_jove")
    assert jove.child_moon_ids == ("luna_prime",)
    assert "z+1_cloud_cities" in jove.z_strata_ids
    luna = resolve_navigable_celestial_body(world, "luna_prime")
    assert luna.linked_world_node_id == "moon_crater_city"

    # Cascading ontology & anti-anachronism filtering
    eff_ont = get_effective_ontology(world, "dock_tavern")
    assert eff_ont.era_and_genre_profile == "cyber_spire"
    filtered = filter_anachronisms(eff_ont, eff_ont.local_vehicle_catalog)
    assert filtered == ("hover_limo", "mag_shuttle")
    assert "ox_cart" not in filtered


@pytest.mark.zero_ai
def test_world_linter_cow_overlay_bake_and_rpgworld_roundtrip(tmp_path: Path) -> None:
    """Verify linter catches soft-locks, CoW keeps base intact & .rpgworld roundtrips."""
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="lint_sys", name="Lint", version="0.1.0"
        )
    )
    softlock_world = WorldTemplate(
        world_id="w_lint",
        name="Locked Keep",
        environment_rules={
            "bad_rule": EnvironmentRuleBlock(
                rule_id="bad_rule",
                label="Broken",
                hazard_condition_id="nonexistent_condition",
            )
        },
        nodes={
            "entry": WorldNode(node_id="entry", name="Gate", props=()),
            "vault": WorldNode(node_id="vault", name="Vault", props=("vault_key",)),
            "orphan": WorldNode(node_id="orphan", name="Floating Alcove"),
        },
        edges={
            "e_lock": WorldEdge(
                edge_id="e_lock",
                from_node_id="entry",
                to_node_id="vault",
                locked=True,
                key_item_id="vault_key",
            ),
            "e_broken": WorldEdge(
                edge_id="e_broken",
                from_node_id="entry",
                to_node_id="missing_room",
            ),
        },
    )
    issues = lint_world_consistency(softlock_world, "entry", ruleset=ruleset)
    codes = {iss.code for iss in issues}
    assert {"WORLD-SOFTLOCK", "WORLD-ORPHAN", "WORLD-BROKEN-EDGE", "WORLD-RULESET-REF"} <= codes

    # CoW Overlay isolation + Bake + player_safe export_world_package roundtrip
    world = _sample_world()
    base_hash = world.content_hash()
    cow = WorldOverlayEngine(world, campaign_id="camp_01")
    new_room = WorldNode(
        node_id="secret_cove",
        name="Smuggler Cove",
        gm_notes="GM trap inside cove.",
        description="Dark sea cave.",
    )
    cow.upsert_node(new_room)
    assert world.content_hash() == base_hash
    assert "secret_cove" not in world.nodes
    assert cow.resolve_node("secret_cove") is not None

    # Player-safe payload strips gm_notes and gm_only faction clocks
    safe_payload = cow.export_world_payload(include_overlay=True, player_safe=True)
    safe_nodes = safe_payload["nodes"]
    assert isinstance(safe_nodes, dict)
    assert safe_nodes["planet_ur"]["gm_notes"] == ""
    archive_path = tmp_path / "helios_safe.rpgworld"
    manifest = export_world_package(
        safe_payload,
        archive_path,
        package_id="world_helios",
        name="Helios Safe",
        player_safe=True,
    )
    imported, imp_manifest, _ = import_world_package(archive_path)
    assert imp_manifest.content_hash == manifest.content_hash
    imported_nodes = imported["nodes"]
    assert isinstance(imported_nodes, dict)
    assert "gm_notes" not in imported_nodes["planet_ur"]
    imported_clocks = imported["faction_clocks"]
    assert isinstance(imported_clocks, dict)
    assert "clk_secret" not in imported_clocks
    assert "clk_public" in imported_clocks

    # Explicit Bake promotes secret_cove to a new base WorldTemplate cleanly
    baked_world, clean_overlay = cow.bake_to_base_template(new_version="0.2.0")
    assert baked_world.version == "0.2.0"
    assert "secret_cove" in baked_world.nodes
    assert baked_world.nodes["secret_cove"].provenance == "base_template"
    assert clean_overlay.node_overrides == {}
