"""Unit tests for Chronology, Celestials, Weather, Ambient Ticker & Faction Clocks."""

from __future__ import annotations

import pytest

from app.ruleset_vm import (
    EffectSpec,
    EntityState,
    EventHookBlock,
    PackageManifest,
    RulesetSchema,
    initialize_scene_state,
    start_timed_activity,
)
from app.world_gen import (
    AmbientEntrySpec,
    AmbientTickContext,
    AmbientTickerEngine,
    CalendarMonthSpec,
    CalendarSpec,
    CampaignWorldOverlay,
    CelestialBodySpec,
    CyclicalPhaseSpec,
    CyclicalPhenomenonBlock,
    FactionClockSpec,
    FestivalSpec,
    NeighborBleedSource,
    SeasonSpec,
    WorldEdge,
    WorldNode,
    WorldTemplate,
    advance_campaign_chronology,
    advance_faction_clocks_for_elapsed_time,
    assemble_room_description,
    evaluate_chronology,
    tick_faction_clock,
    visible_faction_clocks,
)


def _chronology_world() -> WorldTemplate:
    cal = CalendarSpec(
        calendar_id="jovian_cycle",
        hours_per_day=36,
        minutes_per_hour=60,
        seconds_per_minute=60,
        start_year=500,
        months=(
            CalendarMonthSpec(month_id="m_ash", name="Ashfall", days=10, season_id="ash_season"),
            CalendarMonthSpec(month_id="m_thaw", name="Frostthaw", days=10, season_id="spring"),
        ),
        seasons={
            "ash_season": SeasonSpec(
                season_id="ash_season",
                name="Ash-Fall",
                daylight_start_hour=8,
                daylight_end_hour=26,
                temperature_band="dry_warm",
            ),
            "spring": SeasonSpec(
                season_id="spring",
                name="Spring",
                daylight_start_hour=6,
                daylight_end_hour=28,
                temperature_band="cool",
            ),
        },
        festivals=(
            FestivalSpec(
                festival_id="ember_eve",
                name="Ember Eve",
                month_id="m_ash",
                day_of_month=2,
            ),
        ),
    )
    return WorldTemplate(
        world_id="jovian_moon",
        name="Europa Reach",
        calendar=cal,
        timepiece_style="orrery",
        celestial_bodies={
            "jove_parent": CelestialBodySpec(
                body_id="jove_parent",
                name="Jove",
                kind="gas_giant",
                orbital_period_days=1.0,
                eclipse_duration_seconds=7200,
            ),
            "silver_moon": CelestialBodySpec(
                body_id="silver_moon",
                name="Silvara",
                kind="moon",
                orbital_period_days=8.0,
            ),
            "crimson_moon": CelestialBodySpec(
                body_id="crimson_moon",
                name="Khor",
                kind="moon",
                orbital_period_days=16.0,
                phase_offset_days=4.0,
            ),
        },
        cyclical_phenomena={
            "tide_cycle": CyclicalPhenomenonBlock(
                cycle_id="tide_cycle",
                label="Harbor King Tides",
                category="oceanographic",
                scale=2,
                z_stratum="z0_surface",
                period_days=4,
                phases=(
                    CyclicalPhaseSpec(
                        phase_id="low_tide",
                        label="Low Tide",
                        weight_days=2,
                        opens_edge_tags=("tidal_causeway",),
                    ),
                    CyclicalPhaseSpec(
                        phase_id="king_tide",
                        label="King Tide",
                        weight_days=2,
                        blocks_edge_tags=("tidal_causeway",),
                    ),
                ),
            ),
            "lava_crust": CyclicalPhenomenonBlock(
                cycle_id="lava_crust",
                label="Caldera Flow",
                category="geoactive",
                scale=2,
                period_days=6,
                phases=(
                    CyclicalPhaseSpec(phase_id="cooled", label="Cooled Basalt", weight_days=3),
                    CyclicalPhaseSpec(phase_id="molten", label="Molten River", weight_days=3),
                ),
            ),
        },
        nodes={
            "courtyard": WorldNode(
                node_id="courtyard",
                name="Flagstone Courtyard",
                scale=4,
                exposure_type="outdoor",
                ambient_profile="high_activity",
                seasonal_variants={"ash_season": "Ash dust coats the flagstones."},
                time_variants={"night": "Lanterns flicker across empty stone."},
            ),
            "deep_vault": WorldNode(
                node_id="deep_vault",
                name="Deep Subterranean Vault",
                scale=4,
                world_z_stratum="z-2_abyss",
                exposure_type="deep_indoor",
                ambient_profile="quiet",
                description="Cold granite walls seal out the surface.",
            ),
        },
        edges={
            "edge_seal": WorldEdge(
                edge_id="edge_seal",
                from_node_id="courtyard",
                to_node_id="deep_vault",
                direction_label="down",
                locked=True,
                key_item_id="seal_key",
            )
        },
        faction_clocks={
            "clk_ritual": FactionClockSpec(
                clock_id="clk_ritual",
                faction_id="cult_ash",
                label="Vault Unsealing",
                segments=3,
                tick_interval_seconds=3600,
                gm_only=True,
                completion_edge_unlock_id="edge_seal",
                completion_node_id="courtyard",
                completion_tags=("vault_unsealed",),
                completion_summary="The deep seal grinds open!",
            ),
            "clk_guild": FactionClockSpec(
                clock_id="clk_guild",
                faction_id="merchants",
                label="Caravan Arrival",
                segments=4,
                gm_only=False,
            ),
        },
    )


@pytest.mark.zero_ai
def test_chronology_cycles_lut_masking_and_layer0_sync() -> None:
    """Verify 36h day calendar, eclipses, weather, LUT/masking & Layer-0 VM clock hooks."""
    world = _chronology_world()
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="chrono_sys", name="Chrono", version="0.1.0"
        ),
        event_hooks={
            "hk_season": EventHookBlock(
                hook_id="hk_season",
                event_name="on_season_changed",
                effects=(EffectSpec(kind="advance_clock", target_key="seasons_seen", formula="1"),),
            )
        },
    )
    ent = EntityState(entity_id="pc_1", name="Astronomer", is_player_controlled=True)
    init = initialize_scene_state(ruleset, "scene_chr", [ent], scene_seed="chr_seed")
    act_res = start_timed_activity(ruleset, init, "pc_1", "Tune Orrery", 3600)
    state = act_res.state

    # Check Day 2 (Ember Eve festival, 36h * 3600 = 129600s/day) during Gas Giant eclipse window
    snap_day2 = evaluate_chronology(
        world, 129_600 + 600, biome="temperate", exposure_type="outdoor"
    )
    assert snap_day2.year == 500
    assert snap_day2.month_name == "Ashfall"
    assert snap_day2.day_of_month == 2
    assert snap_day2.active_festivals == ("ember_eve",)
    assert snap_day2.is_eclipse is True
    assert snap_day2.eclipse_body_ids == ("jove_parent",)
    assert snap_day2.lut_hex_tint == "#4a3b5c"
    assert snap_day2.cyclical_states["tide_cycle"] == "low_tide"
    assert "tidal_causeway" in snap_day2.opened_edge_tags

    # Deep indoor insulates LUT color and hides exterior weather clauses in prose
    snap_vault = evaluate_chronology(
        world,
        129_600 + 600,
        exposure_type="deep_indoor",
        timepiece_available=False,
    )
    assert snap_vault.lut_hex_tint == "#ffffff"
    assert snap_vault.timepiece_masked is True
    assert snap_vault.timepiece_style == "masked_unknown"
    vault_desc = assemble_room_description(world.nodes["deep_vault"], snap_vault)
    assert "weather" not in vault_desc.lower()

    # WCAG high contrast overrides exterior LUT tint cleanly
    snap_hc = evaluate_chronology(world, 129_600 + 18 * 3600, high_contrast_mode=True)
    assert snap_hc.lut_hex_tint == "#ffffff"

    # Advance 11 days (> 10 days of Ashfall) -> updates elapsed time, finishes task & fires hook
    adv = advance_campaign_chronology(
        ruleset,
        state,
        world,
        11 * 36 * 3600,
        biome="temperate",
        exposure_type="outdoor",
    )
    assert adv.scene_state.elapsed_world_seconds == 11 * 36 * 3600
    assert len(adv.completed_activities) == 1
    assert adv.season_changed is True
    assert adv.after.season_id == "spring"
    assert adv.scene_state.clocks.get("seasons_seen") == 1


@pytest.mark.zero_ai
def test_ambient_ticker_pools_suppressions_lru_and_faction_clocks() -> None:
    """Verify 5-pool ambient ticker, suppressions, AFK cap, LRU dedup & faction clock mutations."""
    world = _chronology_world()
    snap = evaluate_chronology(world, 14 * 3600, exposure_type="outdoor")

    open_edge = WorldEdge(
        edge_id="e_bakery",
        from_node_id="courtyard",
        to_node_id="bakery",
        direction_label="east",
        locked=False,
        acoustic_bleed=True,
    )
    locked_edge = WorldEdge(
        edge_id="e_vault",
        from_node_id="courtyard",
        to_node_id="deep_vault",
        direction_label="down",
        locked=True,
        acoustic_bleed=True,
    )
    bakery = WorldNode(node_id="bakery", name="Stone Bakery")
    pools = {
        "courtyard": (
            AmbientEntrySpec(
                entry_id="p_room",
                pool="room_micro",
                text="Bootsteps echo across {room_name}.",
            ),
            AmbientEntrySpec(
                entry_id="p_weather",
                pool="weather_season",
                text="Drifting {weather_noun} cools {room_name} in {season_name}.",
            ),
        ),
        "__global__": (
            AmbientEntrySpec(
                entry_id="p_crowd",
                pool="district_crowd",
                text="{npc_name} calls out an offer across {room_name}.",
            ),
        ),
    }
    idle_entries = (
        AmbientEntrySpec(
            entry_id="p_comp",
            pool="entity_idle",
            text="{companion_name} glances toward the gate.",
        ),
    )
    bleed_open = NeighborBleedSource(
        edge=open_edge,
        neighbor_node=bakery,
        bleed_entries=(
            AmbientEntrySpec(
                entry_id="p_bleed_open",
                pool="neighbor_bleed",
                text="From the {neighbor_exit} ({neighbor_name}), warm oven scents drift in.",
            ),
        ),
    )
    bleed_locked = NeighborBleedSource(
        edge=locked_edge,
        neighbor_node=world.nodes["deep_vault"],
        bleed_entries=(
            AmbientEntrySpec(
                entry_id="p_bleed_locked",
                pool="neighbor_bleed",
                text="Locked secret scent should never leak.",
            ),
        ),
    )

    engine = AmbientTickerEngine(seed="tick_seed", max_idle_consecutive_ticks=3, lru_capacity=10)
    assert engine.next_interval_seconds("courtyard", "high_activity", "off") == 0
    ctx = AmbientTickContext(
        room=world.nodes["courtyard"],
        chronology=snap,
        neighbors=(bleed_open, bleed_locked),
        present_npc_names=("Master Baker",),
        present_companion_names=("Vane",),
        entity_idle_entries=idle_entries,
        seconds_since_user_typing=12.0,
        preset="frequent",
    )

    seen_ids: list[str] = []
    for _ in range(3):
        tick = engine.tick(ctx, world_pools=pools)
        assert tick.emitted is True
        assert "Locked secret scent" not in tick.rendered_text
        assert "{" not in tick.rendered_text
        assert tick.entry_id is not None
        seen_ids.append(tick.entry_id)

    # Distinct entries emitted without repeats thanks to LRU buffer
    assert len(set(seen_ids)) == 3

    # 4th consecutive tick hits AFK cap=3; player activity resets it cleanly
    afk = engine.tick(ctx, world_pools=pools)
    assert afk.emitted is False
    assert afk.suppression_reason == "afk_idle_cap"
    engine.record_player_activity("courtyard")
    resumed = engine.tick(ctx, world_pools=pools)
    assert resumed.emitted is True

    # Combat & typing suppressions
    assert (
        engine.tick(
            ctx.model_copy(update={"in_combat": True}), world_pools=pools
        ).suppression_reason
        == "in_combat"
    )
    assert (
        engine.tick(
            ctx.model_copy(update={"seconds_since_user_typing": 1.2}), world_pools=pools
        ).suppression_reason
        == "user_typing"
    )

    # Faction Clocks: Fog-of-War, elapsed-time advancement & idempotent edge unlock
    ov = CampaignWorldOverlay(campaign_id="camp_clk", base_world_id=world.world_id)
    assert list(visible_faction_clocks(world, ov, is_gm=False)) == ["clk_guild"]
    assert sorted(visible_faction_clocks(world, ov, is_gm=True)) == ["clk_guild", "clk_ritual"]

    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset", package_id="clk_sys", name="Clocks", version="0.1.0"
        )
    )
    ent = EntityState(entity_id="pc_1", name="Hero", is_player_controlled=True)
    state = initialize_scene_state(ruleset, "scene_clk", [ent], scene_seed="cseed")

    adv_clk = advance_faction_clocks_for_elapsed_time(
        world,
        ov,
        previous_elapsed_seconds=0,
        new_elapsed_seconds=3 * 3600,
        ruleset=ruleset,
        scene_state=state,
    )
    assert adv_clk.events[0].completed_now is True
    assert adv_clk.overlay.edge_overrides["edge_seal"].locked is False
    assert "vault_unsealed" in adv_clk.overlay.node_overrides["courtyard"].tags
    assert adv_clk.scene_state is not None
    assert adv_clk.scene_state.clocks["clk_ritual"] == 3

    # Re-ticking a completed clock does not fire completion again
    re_tick = tick_faction_clock(world, adv_clk.overlay, "clk_ritual", delta=1)
    assert re_tick.events[0].completed_now is False
