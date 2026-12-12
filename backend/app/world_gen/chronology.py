"""World Calendar, Multi-Moon/Eclipse Engine, Markov Weather, Cyclical Phenomena & LUT."""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict

from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.rng import DeterministicRngStream
from app.ruleset_vm.time_skip import advance_world_time
from app.ruleset_vm.vm import ActiveTimedActivity, SceneState, VmEvent, trigger_event_hooks
from app.world_gen.contracts import (
    CalendarMonthSpec,
    ChronologySnapshot,
    CyclicalPhenomenonBlock,
    ExposureType,
    MoonPhaseName,
    SeasonSpec,
    TimeBand,
    WorldNode,
    WorldTemplate,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="world_chronology",
    spec_section="1.5.6",
    label="Campaign World Calendar, Celestial Sky, Weather & Cyclical Engine",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("time", "date", "calendar", "weather", "sky"),
        ui_panels=(
            "TopBarChronologyPill",
            "TimepieceWidget",
            "WorldCalendarModal",
            "CelestialDomeWidget",
        ),
        event_hooks=(
            "on_world_time_advanced",
            "on_season_changed",
            "on_weather_changed",
            "on_eclipse_started",
        ),
        schema_blocks=(
            "CalendarSpec",
            "CelestialBodySpec",
            "WeatherProfileSpec",
            "CyclicalPhenomenonBlock",
            "ChronologySnapshot",
        ),
    ),
    scope="campaign",
    ai_dependency="none",
)

_MOON_PHASE_NAMES: tuple[MoonPhaseName, ...] = (
    "new",
    "waxing_crescent",
    "first_quarter",
    "waxing_gibbous",
    "full",
    "waning_gibbous",
    "last_quarter",
    "waning_crescent",
)

_LUT_BY_TIME_BAND: dict[TimeBand, str] = {
    "dawn": "#ffd7b5",
    "morning": "#fff8ee",
    "midday": "#ffffff",
    "afternoon": "#fff2dd",
    "dusk": "#e89872",
    "night": "#5c709e",
    "dead_of_night": "#3a496b",
}

_DEFAULT_MARKOV: dict[str, dict[str, int]] = {
    "clear": {"clear": 5, "overcast": 3, "mist": 1, "rain": 1},
    "overcast": {"overcast": 4, "clear": 2, "rain": 3, "fog": 1},
    "rain": {"rain": 4, "overcast": 3, "storm": 2, "clear": 1},
    "fog": {"fog": 4, "mist": 3, "overcast": 2, "clear": 1},
    "mist": {"mist": 4, "clear": 3, "overcast": 2, "fog": 1},
    "storm": {"storm": 3, "rain": 4, "overcast": 3},
    "snow": {"snow": 5, "overcast": 3, "blizzard": 1, "clear": 1},
    "blizzard": {"blizzard": 3, "snow": 5, "overcast": 2},
}


class ChronologyAdvanceResult(BaseModel):
    """Synchronized Layer-0 SceneState + World Chronology transition audit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_state: SceneState
    vm_events: tuple[VmEvent, ...]
    before: ChronologySnapshot
    after: ChronologySnapshot
    completed_activities: tuple[ActiveTimedActivity, ...] = ()
    season_changed: bool = False
    weather_changed: bool = False
    eclipse_started: bool = False
    festival_started: tuple[str, ...] = ()


def _weighted_pick(rng: DeterministicRngStream, weights: dict[str, int]) -> str:
    items = [(k, w) for k, w in sorted(weights.items()) if w > 0]
    if not items:
        return "clear"
    total = sum(w for _, w in items)
    roll = rng.randint(1, total)
    acc = 0
    for key, w in items:
        acc += w
        if roll <= acc:
            return key
    return items[-1][0]


def _classify_time_band(
    hour: int,
    hours_per_day: int,
    daylight_start: int,
    daylight_end: int,
) -> tuple[TimeBand, bool]:
    eff_start = max(0, min(daylight_start, hours_per_day - 1))
    eff_end = max(eff_start + 1, min(daylight_end, hours_per_day))
    if hour == eff_start:
        return "dawn", True
    if hour == eff_end - 1:
        return "dusk", True
    if eff_start < hour < eff_end - 1:
        span = max(1, (eff_end - 1) - (eff_start + 1))
        rel = hour - (eff_start + 1)
        if rel * 3 < span:
            return "morning", True
        if rel * 3 < span * 2:
            return "midday", True
        return "afternoon", True
    if hour == 0 or hour == hours_per_day - 1:
        return "dead_of_night", False
    return "night", False


def _resolve_cycle_phase(
    cycle: CyclicalPhenomenonBlock,
    total_days: int,
) -> tuple[str, tuple[str, ...], tuple[str, ...], dict[str, str | int | bool]]:
    pos = (total_days + cycle.phase_offset_days) % cycle.period_days
    acc = 0
    chosen = cycle.phases[-1]
    for phase in cycle.phases:
        acc += phase.weight_days
        if pos < acc:
            chosen = phase
            break
    return (
        chosen.phase_id,
        chosen.blocks_edge_tags,
        chosen.opens_edge_tags,
        chosen.vm_modifiers,
    )


def evaluate_chronology(
    world: WorldTemplate,
    elapsed_world_seconds: int,
    *,
    biome: str = "temperate",
    exposure_type: ExposureType = "outdoor",
    seed: str = "world_seed",
    weather_override: str | None = None,
    high_contrast_mode: bool = False,
    timepiece_available: bool = True,
    z_stratum: str = "z0_surface",
    dimension_id: str = "prime",
) -> ChronologySnapshot:
    """Pure deterministic evaluation of calendar date, sky, Markov weather, cycles & LUT."""
    if elapsed_world_seconds < 0:
        raise ValueError("elapsed_world_seconds must be >= 0")

    cal = world.calendar
    sec_per_hour = cal.seconds_per_minute * cal.minutes_per_hour
    sec_per_day = sec_per_hour * cal.hours_per_day
    total_days = elapsed_world_seconds // sec_per_day
    sec_in_day = elapsed_world_seconds % sec_per_day
    hour = sec_in_day // sec_per_hour
    minute = (sec_in_day % sec_per_hour) // cal.seconds_per_minute

    months = cal.months or (
        CalendarMonthSpec(month_id="m01", name="Month 1", days=30, season_id="spring"),
    )
    days_per_year = sum(m.days for m in months)
    year = cal.start_year + (total_days // days_per_year)
    day_of_year = total_days % days_per_year

    rem = day_of_year
    cur_month = months[0]
    for month in months:
        if rem < month.days:
            cur_month = month
            break
        rem -= month.days
    day_of_month = rem + 1

    season = cal.seasons.get(cur_month.season_id) or SeasonSpec(
        season_id=cur_month.season_id,
        name=cur_month.season_id.replace("_", " ").title(),
    )
    time_band, is_daylight = _classify_time_band(
        hour,
        cal.hours_per_day,
        season.daylight_start_hour,
        season.daylight_end_hour,
    )

    active_festivals = tuple(
        f.festival_id
        for f in cal.festivals
        if f.month_id == cur_month.month_id and f.day_of_month == day_of_month
    )

    # Multi-moon orbital phase & eclipses
    exact_days = elapsed_world_seconds / float(sec_per_day)
    moon_phases: dict[str, MoonPhaseName] = {}
    eclipse_bodies: list[str] = []
    for body_id in sorted(world.celestial_bodies):
        body = world.celestial_bodies[body_id]
        if body.kind == "moon":
            frac = ((exact_days + body.phase_offset_days) / body.orbital_period_days) % 1.0
            bucket = math.floor(frac * 8.0) % 8
            moon_phases[body_id] = _MOON_PHASE_NAMES[bucket]
        if body.eclipse_duration_seconds > 0:
            period_sec = max(1, round(body.orbital_period_days * sec_per_day))
            offset_sec = round(body.phase_offset_days * sec_per_day)
            cycle_pos = (elapsed_world_seconds + offset_sec) % period_sec
            if cycle_pos < body.eclipse_duration_seconds:
                eclipse_bodies.append(body_id)

    is_eclipse = bool(eclipse_bodies)
    constellations = cal.constellations or ("Northern Crown",)
    ascendant_constellation = constellations[(total_days + hour) % len(constellations)]

    # Markov weather progression (O(1) bounded replay window over recent 6-hour epochs)
    wp = world.weather_profile
    cur_weather = wp.default_weather_by_biome.get(biome, "clear")
    if weather_override is not None:
        cur_weather = weather_override
    else:
        epoch_idx = elapsed_world_seconds // max(1, sec_per_day // 4)
        start_epoch = max(0, epoch_idx - 11)
        biome_table = wp.transitions_by_biome_season.get(biome, {}).get(season.season_id, {})
        for step in range(start_epoch, epoch_idx + 1):
            step_rng = DeterministicRngStream(seed, f"weather:{biome}:{step}")
            weights = biome_table.get(cur_weather) or _DEFAULT_MARKOV.get(
                cur_weather, _DEFAULT_MARKOV["clear"]
            )
            cur_weather = _weighted_pick(step_rng, weights)

    w_eff = wp.weather_effects.get(cur_weather, {})
    wind_speed = int(w_eff.get("wind_speed", 1))
    sky_visibility = str(w_eff.get("visibility", "full"))
    if is_eclipse:
        sky_visibility = "eclipse_dim"

    # Cyclical phenomena across Scales 0-4
    cyclical_states: dict[str, str] = {}
    blocked_tags: set[str] = set()
    opened_tags: set[str] = set()
    cyclical_vm: dict[str, object] = {}
    for cid in sorted(world.cyclical_phenomena):
        cycle = world.cyclical_phenomena[cid]
        phase_id, blk, opns, mods = _resolve_cycle_phase(cycle, total_days)
        cyclical_states[cid] = phase_id
        blocked_tags.update(blk)
        opened_tags.update(opns)
        cyclical_vm[cid] = {"phase": phase_id, "category": cycle.category, **mods}

    stratum_spec = world.z_strata.get(z_stratum)
    dim_spec = world.dimensions.get(dimension_id)
    masked = (
        (not timepiece_available)
        or (world.timepiece_style == "masked_unknown")
        or (stratum_spec is not None and stratum_spec.timepiece_masked)
        or (dim_spec is not None and dim_spec.timepiece_masked)
    )
    eff_style = "masked_unknown" if masked else world.timepiece_style

    if high_contrast_mode or exposure_type == "deep_indoor":
        lut_hex = "#ffffff"
    elif is_eclipse:
        lut_hex = "#4a3b5c"
    else:
        lut_hex = _LUT_BY_TIME_BAND[time_band]

    vm_context: dict[str, dict[str, object]] = {
        "weather": {
            "state": cur_weather,
            "wind_speed": wind_speed,
            "sky_visibility": sky_visibility,
        },
        "season": {
            "season_id": season.season_id,
            "name": season.name,
            "temperature_band": season.temperature_band,
        },
        "celestial": {
            "is_night": not is_daylight,
            "is_eclipse": is_eclipse,
            "ascendant_constellation": ascendant_constellation,
            "moon_phases": moon_phases,
        },
        "cyclical": cyclical_vm,
    }
    stamp = (
        f"[Date: {cur_month.name} {day_of_month}, Year {year} | Season: {season.name} | "
        f"Time: {hour:02d}:{minute:02d} ({time_band}) | Weather: {cur_weather}]"
    )
    return ChronologySnapshot(
        elapsed_world_seconds=elapsed_world_seconds,
        year=year,
        month_id=cur_month.month_id,
        month_name=cur_month.name,
        day_of_month=day_of_month,
        day_of_year=day_of_year,
        hour=hour,
        minute=minute,
        time_band=time_band,
        is_daylight=is_daylight,
        season_id=season.season_id,
        season_name=season.name,
        active_festivals=active_festivals,
        weather_state=cur_weather,
        wind_speed=wind_speed,
        sky_visibility=sky_visibility,
        moon_phases=moon_phases,
        is_eclipse=is_eclipse,
        eclipse_body_ids=tuple(eclipse_bodies),
        ascendant_constellation=ascendant_constellation,
        cyclical_states=cyclical_states,
        blocked_edge_tags=tuple(sorted(blocked_tags)),
        opened_edge_tags=tuple(sorted(opened_tags)),
        timepiece_style=eff_style,
        timepiece_masked=masked,
        lut_hex_tint=lut_hex,
        micro_prompt_stamp=stamp,
        vm_context=vm_context,
    )


def advance_campaign_chronology(
    ruleset: RulesetSchema,
    state: SceneState,
    world: WorldTemplate,
    seconds: int,
    *,
    seed: str = "world_seed",
    biome: str = "temperate",
    exposure_type: ExposureType = "outdoor",
    actor_seat_id: str = "system",
    reason: str = "chronology_advance",
    weather_override: str | None = None,
) -> ChronologyAdvanceResult:
    """Advance Layer-0 elapsed_world_seconds & evaluate calendar, weather, moons & hooks."""
    before = evaluate_chronology(
        world,
        state.elapsed_world_seconds,
        biome=biome,
        exposure_type=exposure_type,
        seed=seed,
        weather_override=weather_override,
    )
    time_res = advance_world_time(
        ruleset,
        state,
        seconds,
        actor_seat_id=actor_seat_id,
        reason=reason,
    )
    next_state = time_res.state
    emitted: list[VmEvent] = list(time_res.events)

    after = evaluate_chronology(
        world,
        next_state.elapsed_world_seconds,
        biome=biome,
        exposure_type=exposure_type,
        seed=seed,
        weather_override=weather_override,
    )

    season_changed = before.season_id != after.season_id
    weather_changed = before.weather_state != after.weather_state
    eclipse_started = (not before.is_eclipse) and after.is_eclipse
    festival_started = tuple(
        f for f in after.active_festivals if f not in set(before.active_festivals)
    )

    if season_changed:
        next_state, hook_evts = trigger_event_hooks(
            ruleset,
            next_state,
            event_name="on_season_changed",
            actor_id=None,
            event_data={"from_season": before.season_id, "to_season": after.season_id},
        )
        emitted.extend(hook_evts)
    if weather_changed:
        next_state, hook_evts = trigger_event_hooks(
            ruleset,
            next_state,
            event_name="on_weather_changed",
            actor_id=None,
            event_data={"from_weather": before.weather_state, "to_weather": after.weather_state},
        )
        emitted.extend(hook_evts)
    if eclipse_started:
        next_state, hook_evts = trigger_event_hooks(
            ruleset,
            next_state,
            event_name="on_eclipse_started",
            actor_id=None,
            event_data={"eclipse_body_ids": list(after.eclipse_body_ids)},
        )
        emitted.extend(hook_evts)

    return ChronologyAdvanceResult(
        scene_state=next_state,
        vm_events=tuple(emitted),
        before=before,
        after=after,
        completed_activities=time_res.completed_activities,
        season_changed=season_changed,
        weather_changed=weather_changed,
        eclipse_started=eclipse_started,
        festival_started=festival_started,
    )


def assemble_room_description(node: WorldNode, snapshot: ChronologySnapshot) -> str:
    """Assemble a 0ms deterministic room description obeying variants & exposure insulation."""
    parts: list[str] = []
    seasonal_text = node.seasonal_variants.get(snapshot.season_id)
    if seasonal_text:
        parts.append(seasonal_text)
    elif node.description:
        parts.append(node.description)
    else:
        parts.append(f"You stand in {node.name}.")

    day_or_night = "day" if snapshot.is_daylight else "night"
    t_var = node.time_variants.get(snapshot.time_band) or node.time_variants.get(day_or_night)
    if t_var:
        parts.append(t_var)

    if node.exposure_type == "outdoor":
        parts.append(
            f"Overhead during {snapshot.time_band}, {snapshot.weather_state} skies hang above."
        )
    elif node.exposure_type in {"semi_sheltered", "windowed_indoor"}:
        parts.append(
            f"Through the openings outside, {snapshot.weather_state} weather "
            f"shows in {snapshot.season_name} air."
        )

    if snapshot.active_festivals and node.scale >= 3:
        parts.append(f"Banners mark the celebration of {', '.join(snapshot.active_festivals)}.")

    return " ".join(p.strip() for p in parts if p.strip())
