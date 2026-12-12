"""Living-world Faction Progress Clocks with CoW overlay & Layer-0 VM sync."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.ruleset_vm.blocks import RulesetSchema
from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.vm import SceneState, VmEvent, apply_event, trigger_event_hooks
from app.world_gen.contracts import (
    CampaignWorldOverlay,
    FactionClockAdvanceEvent,
    FactionClockSpec,
    WorldEdge,
    WorldNode,
    WorldTemplate,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="faction_clocks",
    spec_section="1.5.1",
    label="Living-World Faction Progress Clocks & Scheduled World Mutations",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("clocks",),
        ui_panels=("FactionClockPanel",),
        event_hooks=("on_faction_clock_advanced", "on_faction_clock_completed"),
        schema_blocks=("FactionClockSpec", "FactionClockAdvanceEvent"),
    ),
    scope="campaign",
    ai_dependency="none",
)


class FactionClockTickResult(BaseModel):
    """Result of advancing one or more faction clocks across overlay and SceneState."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    overlay: CampaignWorldOverlay
    events: tuple[FactionClockAdvanceEvent, ...] = ()
    scene_state: SceneState | None = None
    vm_events: tuple[VmEvent, ...] = ()


def _next_event_id(state: SceneState) -> str:
    return f"evt_{state.scene_id}_{state.event_seq + 1:06d}"


def _apply_completion_mutations(
    world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    spec: FactionClockSpec,
) -> tuple[dict[str, WorldNode], dict[str, WorldEdge]]:
    node_overrides = dict(overlay.node_overrides)
    edge_overrides = dict(overlay.edge_overrides)

    if spec.completion_edge_unlock_id:
        eid = spec.completion_edge_unlock_id
        edge = edge_overrides.get(eid) or world.edges.get(eid)
        if edge is not None:
            edge_overrides[eid] = edge.model_copy(update={"locked": False})

    if spec.completion_node_id and spec.completion_tags:
        nid = spec.completion_node_id
        node = node_overrides.get(nid) or world.nodes.get(nid)
        if node is not None:
            merged_tags = tuple(sorted(set(node.tags) | set(spec.completion_tags)))
            node_overrides[nid] = node.model_copy(update={"tags": merged_tags})

    return node_overrides, edge_overrides


def tick_faction_clock(
    world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    clock_id: str,
    delta: int = 1,
    *,
    trigger_reason: str = "event",
    ruleset: RulesetSchema | None = None,
    scene_state: SceneState | None = None,
    actor_seat_id: str = "system",
) -> FactionClockTickResult:
    """Advance a single faction progress clock and fire completion mutations idempotently."""
    spec = world.faction_clocks.get(clock_id)
    if spec is None:
        raise KeyError(f"Unknown faction clock '{clock_id}'")

    prev_val = overlay.clock_states.get(clock_id, spec.initial_value)
    next_val = max(0, min(spec.segments, prev_val + delta))
    already_fired = clock_id in overlay.fired_clock_ids
    completed_now = (not already_fired) and next_val >= spec.segments

    clock_states = dict(overlay.clock_states)
    clock_states[clock_id] = next_val
    fired_ids = list(overlay.fired_clock_ids)
    node_overrides = dict(overlay.node_overrides)
    edge_overrides = dict(overlay.edge_overrides)

    if completed_now:
        fired_ids.append(clock_id)
        raw_nodes, raw_edges = _apply_completion_mutations(world, overlay, spec)
        node_overrides.update(raw_nodes)
        edge_overrides.update(raw_edges)

    next_overlay = overlay.model_copy(
        update={
            "clock_states": clock_states,
            "fired_clock_ids": tuple(fired_ids),
            "node_overrides": node_overrides,
            "edge_overrides": edge_overrides,
            "overlay_version": overlay.overlay_version + 1,
        }
    )

    adv_event = FactionClockAdvanceEvent(
        clock_id=clock_id,
        previous_value=prev_val,
        new_value=next_val,
        segments=spec.segments,
        completed_now=completed_now,
        trigger_reason=trigger_reason,
        summary=spec.completion_summary if completed_now else "",
    )

    cur_state = scene_state
    vm_emitted: list[VmEvent] = []
    if ruleset is not None and cur_state is not None:
        clk_evt = VmEvent(
            event_id=_next_event_id(cur_state),
            event_type="CLOCK_ADVANCED",
            actor_id=actor_seat_id,
            payload={"clock_id": clock_id, "new_value": next_val},
        )
        vm_emitted.append(clk_evt)
        cur_state = apply_event(ruleset, cur_state, clk_evt)

        cur_state, adv_hooks = trigger_event_hooks(
            ruleset,
            cur_state,
            event_name="on_faction_clock_advanced",
            actor_id=None,
            event_data={
                "clock_id": clock_id,
                "previous_value": prev_val,
                "new_value": next_val,
                "segments": spec.segments,
            },
        )
        vm_emitted.extend(adv_hooks)
        if completed_now:
            cur_state, done_hooks = trigger_event_hooks(
                ruleset,
                cur_state,
                event_name="on_faction_clock_completed",
                actor_id=None,
                event_data={"clock_id": clock_id, "faction_id": spec.faction_id},
            )
            vm_emitted.extend(done_hooks)

    return FactionClockTickResult(
        overlay=next_overlay,
        events=(adv_event,),
        scene_state=cur_state,
        vm_events=tuple(vm_emitted),
    )


def advance_faction_clocks_for_elapsed_time(
    world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    *,
    previous_elapsed_seconds: int,
    new_elapsed_seconds: int,
    ruleset: RulesetSchema | None = None,
    scene_state: SceneState | None = None,
    actor_seat_id: str = "system",
) -> FactionClockTickResult:
    """Deterministically advance scheduled faction clocks across elapsed time boundaries."""
    if new_elapsed_seconds <= previous_elapsed_seconds:
        return FactionClockTickResult(overlay=overlay, scene_state=scene_state)

    cur_overlay = overlay
    cur_state = scene_state
    all_events: list[FactionClockAdvanceEvent] = []
    all_vm: list[VmEvent] = []

    for clock_id in sorted(world.faction_clocks):
        spec = world.faction_clocks[clock_id]
        if spec.tick_interval_seconds <= 0:
            continue
        if clock_id in cur_overlay.fired_clock_ids:
            continue
        ticks = (new_elapsed_seconds // spec.tick_interval_seconds) - (
            previous_elapsed_seconds // spec.tick_interval_seconds
        )
        if ticks <= 0:
            continue
        res = tick_faction_clock(
            world,
            cur_overlay,
            clock_id,
            delta=ticks,
            trigger_reason="elapsed_time",
            ruleset=ruleset,
            scene_state=cur_state,
            actor_seat_id=actor_seat_id,
        )
        cur_overlay = res.overlay
        cur_state = res.scene_state
        all_events.extend(res.events)
        all_vm.extend(res.vm_events)

    return FactionClockTickResult(
        overlay=cur_overlay,
        events=tuple(all_events),
        scene_state=cur_state,
        vm_events=tuple(all_vm),
    )


def visible_faction_clocks(
    world: WorldTemplate,
    overlay: CampaignWorldOverlay,
    *,
    is_gm: bool,
) -> dict[str, tuple[FactionClockSpec, int]]:
    """Return active faction clocks filtered by Fog-of-War gm_only visibility."""
    result: dict[str, tuple[FactionClockSpec, int]] = {}
    for clock_id in sorted(world.faction_clocks):
        spec = world.faction_clocks[clock_id]
        if spec.gm_only and not is_gm:
            continue
        val = overlay.clock_states.get(clock_id, spec.initial_value)
        result[clock_id] = (spec, val)
    return result
