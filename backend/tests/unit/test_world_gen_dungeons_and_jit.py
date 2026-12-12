"""Unit tests for Multi-Floor Dungeon Graph & <5ms Procedural JIT Expander."""

from __future__ import annotations

import pytest

from app.world_gen import (
    CampaignWorldOverlay,
    FloorNode,
    MultiFloorDungeonGraph,
    SettingOntologyBlock,
    VerticalConnector,
    WorldNode,
    WorldTemplate,
    entities_by_floor,
    evaluate_cross_floor_perception,
    expand_stub_node,
    lint_dungeon_floors,
    move_within_floor,
    place_entity_on_floor,
    traverse_vertical_connector,
)


@pytest.mark.zero_ai
def test_multi_floor_dungeon_preserves_z_stratum_and_cross_floor_perception() -> None:
    """Verify multi-floor traversal preserves Z-stratum except explicit breach."""
    dungeon = MultiFloorDungeonGraph(
        dungeon_id="tower_spire",
        name="Astral Observatory Tower",
        world_z_stratum="z0_surface",
        traversal_mode="same_canvas_side_by_side",
        floors={
            1: FloorNode(
                floor_index=1,
                label="1F Atrium",
                room_ids=("atrium",),
                canvas_offset_x=0,
                canvas_offset_y=0,
                local_elevations={"3,3": 0},
            ),
            2: FloorNode(
                floor_index=2,
                label="2F Balcony Gallery",
                room_ids=("gallery",),
                canvas_offset_x=30,
                canvas_offset_y=0,
                local_elevations={"2,2": 5},
            ),
            -1: FloorNode(
                floor_index=-1,
                label="B1 Sealed Vault",
                room_ids=("vault",),
                canvas_offset_x=60,
                canvas_offset_y=0,
                solid_wall_cells=((9, 9),),
            ),
        },
        connectors={
            "stair_grand": VerticalConnector(
                connector_id="stair_grand",
                kind="stairs",
                from_floor=1,
                from_room_id="atrium",
                from_xy=(3, 3),
                to_floor=2,
                to_room_id="gallery",
                to_xy=(2, 2),
                bidirectional=True,
                open_los=True,
                open_audio=True,
            ),
            "chasm_breach": VerticalConnector(
                connector_id="chasm_breach",
                kind="chasm",
                from_floor=1,
                from_room_id="atrium",
                from_xy=(4, 4),
                to_floor=-1,
                to_room_id="vault",
                to_xy=(1, 1),
                bidirectional=False,
                locked=True,
                key_item_id="vault_sigil",
                breaches_world_z_stratum="z-2_underdark",
            ),
        },
    )

    # Place two characters on floor 1 and move pc_scout up stairs -> same Z-stratum!
    dungeon = place_entity_on_floor(dungeon, "pc_guard", 1, "atrium", 3, 3)
    dungeon = place_entity_on_floor(dungeon, "pc_scout", 1, "atrium", 3, 3)
    step_up = traverse_vertical_connector(dungeon, "pc_scout", "stair_grand")
    assert step_up.allowed is True
    assert step_up.z_stratum_changed is False
    assert step_up.scene_reload_required is False
    assert step_up.location is not None
    assert step_up.location.floor_index == 2
    assert step_up.location.world_z_stratum == "z0_surface"
    assert step_up.location.local_elevation_offset == 5
    # Side-by-side canvas coordinates reflect floor 2 offset (30 + 2, 0 + 2)
    assert step_up.global_canvas_xy == (32, 2)

    dungeon = step_up.graph
    grouped = entities_by_floor(dungeon)
    assert [e.entity_id for e in grouped[1]] == ["pc_guard"]
    assert [e.entity_id for e in grouped[2]] == ["pc_scout"]

    # Open gallery stair allows cross-floor LoS & audio perception (+20 ft delta = 15 + 5)
    perc = evaluate_cross_floor_perception(dungeon, "pc_scout", "pc_guard")
    assert perc.same_floor is False
    assert perc.has_los is True
    assert perc.has_audio is True
    assert perc.vertical_delta_ft == -20
    assert perc.via_connector_id == "stair_grand"

    # Intra-floor micro-elevation step keeps same floor & Z-stratum
    dais = move_within_floor(dungeon, "pc_guard", "atrium", 5, 5, local_elevation_offset=5)
    assert dais.allowed is True
    assert dais.z_stratum_changed is False
    assert dais.location is not None
    assert dais.location.local_elevation_offset == 5

    # Explicit world Z-stratum breach gate requires key and updates world_z_stratum
    denied = traverse_vertical_connector(dais.graph, "pc_guard", "chasm_breach")
    assert denied.allowed is False
    breach = traverse_vertical_connector(
        dais.graph, "pc_guard", "chasm_breach", held_keys=("vault_sigil",)
    )
    assert breach.allowed is True
    assert breach.z_stratum_changed is True
    assert breach.location is not None
    assert breach.location.world_z_stratum == "z-2_underdark"

    # Floor linter flags connectors landing in solid wall cells
    bad_dungeon = dungeon.model_copy(
        update={
            "connectors": {
                **dungeon.connectors,
                "bad_drop": VerticalConnector(
                    connector_id="bad_drop",
                    kind="pit_trap",
                    from_floor=1,
                    from_room_id="atrium",
                    from_xy=(1, 1),
                    to_floor=-1,
                    to_room_id="vault",
                    to_xy=(9, 9),
                ),
            }
        }
    )
    lint_issues = lint_dungeon_floors(bad_dungeon)
    assert any(
        iss.code == "FLOOR-WALL-LANDING" and iss.connector_id == "bad_drop" for iss in lint_issues
    )


@pytest.mark.zero_ai
def test_procedural_jit_expander_determinism_wang_masks_and_anti_anachronism() -> None:
    """Verify JIT stub expansion generates Wang masks, settlement stubs & no anachronisms."""
    cyber_world = WorldTemplate(
        world_id="neo_veridia",
        name="Neo Veridia",
        default_ontology=SettingOntologyBlock(
            era_and_genre_profile="cyber_spire",
            transit_paradigm=("repulsor_hover", "maglev_rail"),
            local_vehicle_catalog=("hover_taxi", "street_cycle"),
            forbidden_anachronisms=("ox_cart", "horse_wagon"),
            default_tileset_id="neon_metro",
            ambient_tags=("neon_buzz", "rain_slick"),
            sensory_palette=("ozone", "wet synth-concrete"),
        ),
        nodes={
            "sector_7_hub": WorldNode(
                node_id="sector_7_hub",
                name="Sector 7 Undercrown",
                scale=3,
                is_stub=True,
                stub_hook="Crowded market bridges suspended over neon shafts.",
                props=("ox_cart",),  # existing prop left alone or filtered cleanly
            ),
            "alley_stub": WorldNode(
                node_id="alley_stub",
                name="Rain Alley",
                scale=4,
                parent_node_id="sector_7_hub",
                is_stub=True,
                stub_hook="Narrow drainage passage humming with transformers.",
            ),
        },
    )
    base_hash = cyber_world.content_hash()
    ov_a = CampaignWorldOverlay(campaign_id="c1", base_world_id=cyber_world.world_id)
    ov_b = CampaignWorldOverlay(campaign_id="c1", base_world_id=cyber_world.world_id)

    res_a = expand_stub_node(
        cyber_world, ov_a, "sector_7_hub", seed="jit_seed_42", season_id="autumn", time_band="dusk"
    )
    res_b = expand_stub_node(
        cyber_world, ov_b, "sector_7_hub", seed="jit_seed_42", season_id="autumn", time_band="dusk"
    )
    assert cyber_world.content_hash() == base_hash
    assert res_a.already_expanded is False
    assert res_a.expanded_node == res_b.expanded_node
    assert res_a.expanded_node.provenance == "procedural_jit"
    assert res_a.expanded_node.tactical_layout is not None
    assert len(res_a.expanded_node.tactical_layout.wang_bitmasks) > 0
    assert "ox_cart" not in res_a.expanded_node.sensory_tags
    for placement in res_a.expanded_node.tactical_layout.prop_placements:
        assert placement.label.lower() not in {"ox cart", "horse wagon"}

    # Scale 3 settlement generates 3 child rooms + bidirectional edges + ambient entries
    assert len(res_a.child_nodes) == 3
    assert len(res_a.created_edges) == 6
    assert "sector_7_hub" in res_a.overlay.custom_ambient_entries

    # Expanding an already-expanded node is idempotent
    again = expand_stub_node(cyber_world, res_a.overlay, "sector_7_hub", seed="jit_seed_42")
    assert again.already_expanded is True
