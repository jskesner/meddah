"""Deterministic Zero-AI Terminal MUD Session Engine backed by the Ruleset VM."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    CheckpointSummary,
    ExitGateSpec,
    MudTurnResult,
    QuestStageSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.cli.starter_adventure import bootstrap_adventure_state, load_adventure_for_ruleset
from app.mud_parser import (
    BUILTIN_EMOTES,
    RoomTopologyEdge,
    parse_mixed_pose,
    parse_mud_command,
    render_emote,
    render_mixed_pose,
    resolve_shout_propagation,
    resolve_whisper_eavesdrop,
)
from app.ruleset_vm import (
    ActionBlock,
    ActiveDisguiseState,
    DeterministicRngStream,
    DisguisePreset,
    InventoryGraphState,
    RandomizerSpec,
    RulesetSchema,
    ScalarValue,
    SceneState,
    SeatRole,
    TimeSkipVoteChoice,
    VmEvent,
    advance_turn,
    advance_world_time,
    apply_disguise,
    apply_event,
    apply_outfit_preset,
    apply_sheet_override,
    blow_disguise,
    compute_entity_view,
    delay_turn,
    don_disguise_preset,
    equip_to_node,
    execute_action,
    gm_trigger_time_skip,
    handoff_spotlight,
    initialize_scene_state,
    interrupt_time_skip,
    is_pillar_active,
    is_target_visible_to_observer,
    list_available_forms,
    list_disguise_presets,
    prepare_capabilities,
    propose_time_skip,
    remove_worn_item,
    replay_events,
    resolve_pending_reaction,
    resolve_perceived_identity,
    resolve_randomizer,
    revert_form,
    save_disguise_preset,
    save_outfit_preset,
    schedule_concurrent_activity,
    set_awareness_level,
    shift_into_form,
    start_round_initiative,
    state_hash,
    tick_active_form,
    tick_missing_item_notices,
    transfer_scene_item,
    trigger_event_hooks,
    unequip_node,
    vote_on_time_skip,
    wear_item,
)

_DIR_ALIASES: dict[str, str] = {
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
    "u": "up",
    "d": "down",
    "ne": "northeast",
    "nw": "northwest",
    "se": "southeast",
    "sw": "southwest",
}


def _parse_scalar(raw: str) -> ScalarValue:
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw


def _is_internal_entity(entity_id: str) -> bool:
    return entity_id.startswith("__")


def _default_observer_for_room(
    state: SceneState,
    room: RoomNodeSpec,
    entity_rooms: Mapping[str, str],
    actor_id: str,
) -> str | None:
    for eid in sorted(entity_rooms):
        if (
            eid != actor_id
            and not _is_internal_entity(eid)
            and entity_rooms[eid] == room.room_id
            and eid in state.entities
        ):
            return eid
    for eid in sorted(state.entities):
        if eid != actor_id and not _is_internal_entity(eid):
            return eid
    return None


def _coerce_str_set(raw: object) -> set[str]:
    if isinstance(raw, (list, tuple, set)):
        return {str(x) for x in raw}
    return set()


class MudSessionEngine:
    """In-memory deterministic MUD engine bridging terminal/WS commands and the Ruleset VM."""

    def __init__(
        self,
        campaign: CampaignMetadata,
        ruleset: RulesetSchema,
        *,
        rooms: Mapping[str, RoomNodeSpec] | None = None,
        adventure: AdventureModuleSpec | None = None,
        ruleset_path: Path | None = None,
        sample_rulesets_dir: Path | None = None,
        actor_name: str = "Traveler",
        initial_state: SceneState | None = None,
        state: SceneState | None = None,
        event_log: Sequence[VmEvent] = (),
        entity_rooms: Mapping[str, str] | None = None,
        checkpoints: Sequence[CheckpointSummary] = (),
        active_entity_id: str = "pc_lead",
        active_seat_id: str = "seat_host",
        active_seat_role: SeatRole = "gm",
        manual_roll_mode: bool = False,
        disable_player_facing_rolls: bool = False,
        interactive_reactions_enabled: bool = False,
        story_flags: Iterable[str] = (),
        visited_rooms: Iterable[str] = (),
        revealed_items: Iterable[str] = (),
        item_locations: Mapping[str, str] | None = None,
        searched_props: Iterable[str] = (),
        defeated_npcs: Iterable[str] = (),
        completed_stages: Iterable[str] = (),
        triggered_hazards: Iterable[str] = (),
        adventure_outcome: Literal["active", "victory", "defeat"] = "active",
        matched_ending: Mapping[str, object] | None = None,
        pending_reaction_context: Mapping[str, object] | None = None,
        pending_manual_action: Mapping[str, object] | None = None,
    ) -> None:
        self.campaign = campaign
        self.ruleset = ruleset
        eff_ruleset_path = (
            ruleset_path
            if ruleset_path is not None
            else (Path(campaign.ruleset_path) if campaign.ruleset_path else None)
        )
        self.adventure: AdventureModuleSpec = adventure or load_adventure_for_ruleset(
            ruleset,
            ruleset_path=eff_ruleset_path,
            sample_rulesets_dir=sample_rulesets_dir,
        )
        self.rooms: dict[str, RoomNodeSpec] = (
            dict(rooms) if rooms is not None else {rm.room_id: rm for rm in self.adventure.rooms}
        )
        self._npc_specs: dict[str, AdventureNpcSpec] = {
            npc.entity_id: npc for npc in self.adventure.npcs
        }
        self._item_specs: dict[str, RoomItemSpec] = {
            item.item_id: item for item in self.adventure.items
        }
        start_room = (
            self.adventure.start_room_id
            if self.adventure.start_room_id in self.rooms
            else next(iter(self.rooms))
        )

        entities, inventories, adv_rooms, adv_item_locs = bootstrap_adventure_state(
            ruleset,
            self.adventure,
            actor_name=actor_name,
            ruleset_path=eff_ruleset_path,
            sample_rulesets_dir=sample_rulesets_dir,
        )
        if initial_state is None:
            init_state = initialize_scene_state(
                ruleset,
                campaign.campaign_id,
                entities,
                scene_seed=campaign.scene_seed,
                entity_inventories=inventories,
            )
            init_updates: dict[str, object] = {}
            if self.adventure.world_clock_start_seconds > 0:
                init_updates["elapsed_world_seconds"] = self.adventure.world_clock_start_seconds
            if self.adventure.flow_mode != init_state.flow.mode:
                init_updates["flow"] = init_state.flow.model_copy(
                    update={"mode": self.adventure.flow_mode}
                )
            updated_entities = dict(init_state.entities)
            updated_awareness: dict[str, dict[str, str]] = {
                k: dict(v) for k, v in init_state.awareness_map.items()
            }
            for npc in self.adventure.npcs:
                ent = updated_entities.get(npc.entity_id)
                if ent is not None and npc.disguise_alias:
                    updated_entities[npc.entity_id] = ent.model_copy(
                        update={
                            "active_disguise": ActiveDisguiseState(
                                alias_id=f"disguise_{npc.entity_id}",
                                presented_name=npc.disguise_alias,
                            )
                        }
                    )
                if npc.awareness_state in {"unaware", "suspecting", "detected"}:
                    updated_awareness.setdefault(npc.entity_id, {})[active_entity_id] = (
                        npc.awareness_state
                    )
            if updated_entities != init_state.entities:
                init_updates["entities"] = updated_entities
            if updated_awareness != init_state.awareness_map:
                init_updates["awareness_map"] = updated_awareness
            if init_updates:
                init_state = init_state.model_copy(update=init_updates)
            default_rooms: dict[str, str] = dict(adv_rooms)
            if rooms is not None:
                for rm_id, rm in self.rooms.items():
                    for npc_id in rm.npc_ids:
                        default_rooms[npc_id] = rm_id
            default_rooms[active_entity_id] = start_room
            for eid in sorted(init_state.entities):
                default_rooms.setdefault(eid, start_room)
        else:
            init_state = initial_state
            default_rooms = dict(adv_rooms)
            for eid in sorted(init_state.entities):
                default_rooms.setdefault(eid, start_room)

        self._initial_entity_rooms: dict[str, str] = dict(default_rooms)
        self._initial_item_locations: dict[str, str] = dict(adv_item_locs)
        self.initial_state: SceneState = init_state
        self.event_log: list[VmEvent] = list(event_log)
        self.state: SceneState = (
            state
            if state is not None
            else (
                replay_events(ruleset, init_state, self.event_log) if self.event_log else init_state
            )
        )
        self.entity_rooms: dict[str, str] = (
            dict(entity_rooms) if entity_rooms is not None else dict(default_rooms)
        )
        self.checkpoints: list[CheckpointSummary] = list(checkpoints)
        self.active_entity_id = active_entity_id
        self.active_seat_id = active_seat_id
        self.active_seat_role: SeatRole = active_seat_role
        self.manual_roll_mode = manual_roll_mode
        self.disable_player_facing_rolls = disable_player_facing_rolls
        self.interactive_reactions_enabled = interactive_reactions_enabled
        self.pending_manual_action: dict[str, object] | None = (
            dict(pending_manual_action) if pending_manual_action is not None else None
        )
        self.pending_reaction_context: dict[str, object] | None = (
            dict(pending_reaction_context) if pending_reaction_context is not None else None
        )
        self._manual_roll_counter = 0

        self.story_flags: set[str] = set(story_flags)
        cur_rm_id = self.entity_rooms.get(active_entity_id, start_room)
        self.visited_rooms: set[str] = set(visited_rooms) | {cur_rm_id}
        self.revealed_items: set[str] = set(revealed_items) | set(adv_item_locs)
        self.item_locations: dict[str, str] = (
            dict(item_locations) if item_locations is not None else dict(adv_item_locs)
        )
        self.searched_props: set[str] = set(searched_props)
        self.defeated_npcs: set[str] = set(defeated_npcs)
        self.discovered_clues: set[str] = set()
        self.last_interacted_prop_id: str | None = None
        self.last_talked_topic: tuple[str, str] | None = None
        self.completed_stages: set[str] = set(completed_stages)
        self.triggered_hazards: set[str] = set(triggered_hazards)
        self.adventure_outcome: Literal["active", "victory", "defeat"] = adventure_outcome
        self.matched_ending: dict[str, object] | None = (
            dict(matched_ending) if matched_ending is not None else None
        )
        self._evaluate_world_progress()

    def _current_room(self) -> RoomNodeSpec:
        fallback = (
            self.adventure.start_room_id
            if self.adventure.start_room_id in self.rooms
            else next(iter(self.rooms))
        )
        rm_id = self.entity_rooms.get(self.active_entity_id, fallback)
        return self.rooms.get(rm_id, self.rooms[fallback])

    def _next_event_id(self) -> str:
        return f"evt_{self.state.scene_id}_{self.state.event_seq + 1:06d}"

    def _append_events(self, events: Sequence[VmEvent], next_state: SceneState) -> None:
        self.event_log.extend(events)
        self.state = next_state

    def _apply_new_event(self, event: VmEvent) -> SceneState:
        next_state = apply_event(self.ruleset, self.state, event)
        self.event_log.append(event)
        self.state = next_state
        return next_state

    def _resolve_entity_token(self, token: str) -> str | None:
        cleaned = token.lstrip("@").strip().lower()
        if not cleaned or _is_internal_entity(cleaned):
            return None
        if cleaned in self.state.entities:
            return cleaned
        room_id = self._current_room().room_id
        in_room = [
            eid
            for eid, rm in self.entity_rooms.items()
            if rm == room_id and not _is_internal_entity(eid)
        ]
        for eid in in_room + [e for e in sorted(self.state.entities) if not _is_internal_entity(e)]:
            ent = self.state.entities.get(eid)
            if ent is None:
                continue
            if cleaned in ent.name.lower() or cleaned in eid.lower():
                return eid
        return None

    def _pc_has_item(self, item_id: str) -> bool:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        return inv is not None and item_id in inv.items

    def _find_item_inventory_owner(self, item_id: str) -> str | None:
        preferred = ["__scene_stash__", *sorted(self.state.entity_inventories)]
        seen: set[str] = set()
        for owner_id in preferred:
            if owner_id in seen or owner_id == "__consumed__":
                continue
            seen.add(owner_id)
            inv = self.state.entity_inventories.get(owner_id)
            if inv is not None and item_id in inv.items:
                return owner_id
        return None

    def _transfer_inventory_item(
        self,
        src_id: str,
        dst_id: str,
        item_id: str,
        *,
        provenance_state: str = "legitimate",
    ) -> bool:
        src_inv = self.state.entity_inventories.get(src_id)
        if src_inv is None or item_id not in src_inv.items:
            return False
        evt = VmEvent(
            event_id=self._next_event_id(),
            event_type="ITEM_TRANSFERRED",
            actor_id=self.active_entity_id,
            payload={
                "from_entity_id": src_id,
                "to_entity_id": dst_id,
                "item_id": item_id,
                "provenance_state": provenance_state,
            },
        )
        self._apply_new_event(evt)
        return True

    def _reveal_item_in_room(self, item_id: str, room_id: str) -> str | None:
        if self._pc_has_item(item_id):
            self.revealed_items.add(item_id)
            return None
        owner_id = self._find_item_inventory_owner(item_id)
        if owner_id is None:
            return None
        if owner_id != "__scene_stash__":
            self._transfer_inventory_item(owner_id, "__scene_stash__", item_id)
        self.item_locations[item_id] = room_id
        self.revealed_items.add(item_id)
        spec = self._item_specs.get(item_id)
        return f"Item revealed here: {spec.name} ({item_id})." if spec else f"Revealed {item_id}."

    def _is_gate_unlocked(self, gate: ExitGateSpec) -> bool:
        checks: list[bool] = []
        if gate.required_item_id is not None:
            checks.append(self._pc_has_item(gate.required_item_id))
        if gate.required_flag is not None:
            checks.append(gate.required_flag in self.story_flags)
        if gate.required_defeated_npc_id is not None:
            checks.append(gate.required_defeated_npc_id in self.defeated_npcs)
        if gate.required_clock_key is not None:
            checks.append(
                self.state.clocks.get(gate.required_clock_key, 0) >= gate.required_clock_min
            )
        if not checks:
            return True
        return any(checks)

    def _is_stage_complete(self, stage: QuestStageSpec) -> bool:
        checks: list[bool] = []
        for flag in stage.complete_if_flags:
            checks.append(flag in self.story_flags)
        for item_id in stage.complete_if_items:
            checks.append(self._pc_has_item(item_id))
        for room_id in stage.complete_if_visited_rooms:
            checks.append(room_id in self.visited_rooms)
        for npc_id in stage.complete_if_defeated_npcs:
            checks.append(npc_id in self.defeated_npcs)
        for clk_key, min_val in stage.complete_if_clocks.items():
            checks.append(self.state.clocks.get(clk_key, 0) >= min_val)
        if not checks:
            return False
        return any(checks)

    def _is_action_unlocked(self, action_id: str) -> tuple[bool, str | None]:
        req = self.adventure.action_unlock_requirements.get(action_id)
        if req is None:
            return True, None
        if req.required_flag is not None and req.required_flag not in self.story_flags:
            return False, req.locked_description
        if req.required_item_id is not None and not self._pc_has_item(req.required_item_id):
            return False, req.locked_description
        return True, None

    def _format_pool_changes(
        self,
        entity_id: str,
        before_pools: Mapping[str, int],
    ) -> str | None:
        ent = self.state.entities.get(entity_id)
        if ent is None:
            return None
        changes: list[str] = []
        view = compute_entity_view(self.ruleset, ent)
        for pid in sorted(set(before_pools) | set(ent.pools)):
            old_v = before_pools.get(pid)
            new_v = ent.pools.get(pid)
            if old_v == new_v or new_v is None:
                continue
            max_v = view.pool_maxes.get(pid)
            if max_v is not None:
                changes.append(f"{pid}={new_v}/{max_v}")
            else:
                changes.append(f"{pid}={new_v}")
        if not changes:
            return None
        return f"  -> {ent.name}: {', '.join(changes)}"

    def _execute_npc_counter_attack(self, target_id: str) -> list[str]:
        lines: list[str] = []
        if target_id not in self._npc_specs or target_id in self.defeated_npcs:
            return lines
        if self.entity_rooms.get(target_id) != self._current_room().room_id:
            return lines
        if self.adventure_outcome != "active":
            return lines
        npc_spec = self._npc_specs[target_id]
        combat_action_id = npc_spec.combat_action_id or npc_spec.counter_action_id
        if (
            (npc_spec.role not in {"hostile", "boss"} and not npc_spec.retaliates_on_attack)
            or combat_action_id is None
            or combat_action_id not in self.ruleset.actions
        ):
            return lines

        counter_act = self.ruleset.actions[combat_action_id]
        pc_before = dict(self.state.entities[self.active_entity_id].pools)
        try:
            c_res = execute_action(
                self.ruleset,
                self.state,
                target_id,
                counter_act.action_id,
                target_id=self.active_entity_id,
                manual_roll_mode=False,
                bypass_reactions=not self.interactive_reactions_enabled,
            )
        except (ValueError, KeyError, PermissionError):
            return lines
        if c_res.status == "manual_roll_required":
            return lines
        if c_res.status == "pending_reaction" and c_res.pending_window is not None:
            win = c_res.pending_window
            pc_respondents = [
                pr.target_id
                for pr in win.prompts
                if (
                    self.state.entities.get(pr.target_id) is not None
                    and self.state.entities[pr.target_id].is_player_controlled
                )
            ]
            if pc_respondents:
                self._append_events(c_res.events, c_res.state)
                self.pending_reaction_context = {
                    "command_raw": f"counter:{target_id}",
                    "action_id": counter_act.action_id,
                    "target_id": self.active_entity_id,
                    "actor_id": target_id,
                }
                lines.append(
                    f"[REACTION WINDOW] {npc_spec.name} attacks with {counter_act.label}! "
                    f"Respond via UI or `react <reaction_id|decline>`."
                )
                return lines
            auto_declines = tuple((pr.target_id, None) for pr in win.prompts)
            c_res = resolve_pending_reaction(
                self.ruleset,
                c_res.state,
                responses=auto_declines,
            )

        self._append_events(c_res.events, c_res.state)
        if npc_spec.counter_narrative:
            lines.append(npc_spec.counter_narrative)
        if c_res.roll_result is not None:
            c_tier = c_res.roll_result.tier_label or c_res.roll_result.tier_id or "resolved"
            lines.append(
                f"{npc_spec.name} ({counter_act.label}): {c_res.roll_result.breakdown} -> {c_tier}"
            )
        pc_delta = self._format_pool_changes(self.active_entity_id, pc_before)
        if pc_delta:
            lines.append(pc_delta)
        fresh_pc = self.state.entities[self.active_entity_id]
        for cond_id in sorted(fresh_pc.conditions):
            cond_def = self.ruleset.conditions.get(cond_id)
            if cond_def is not None and cond_def.alert_message:
                lines.append(cond_def.alert_message)
        lines.extend(self._evaluate_world_progress())
        return lines

    def _active_quest_stage(self) -> QuestStageSpec | None:
        for stage in self.adventure.quest_stages:
            if stage.stage_id not in self.completed_stages:
                return stage
        return None

    def _evaluate_world_progress(self) -> list[str]:
        notes: list[str] = []
        for npc in self.adventure.npcs:
            if npc.entity_id in self.defeated_npcs:
                continue
            ent = self.state.entities.get(npc.entity_id)
            if ent is None:
                continue
            defeated = False
            if npc.defeat_pool_id is not None and ent.pools.get(npc.defeat_pool_id, 1) <= 0:
                defeated = True
            if (
                npc.defeat_clock_key is not None
                and npc.defeat_clock_threshold > 0
                and self.state.clocks.get(npc.defeat_clock_key, 0) >= npc.defeat_clock_threshold
            ):
                defeated = True
            if not defeated:
                continue

            self.defeated_npcs.add(npc.entity_id)
            if npc.defeat_grants_flag:
                self.story_flags.add(npc.defeat_grants_flag)
            if npc.defeat_narrative:
                notes.append(npc.defeat_narrative)
            npc_room = self.entity_rooms.get(npc.entity_id, npc.room_id)
            drop_ids: list[str] = list(npc.carried_item_ids)
            for item_id, spec in sorted(self._item_specs.items()):
                if spec.dropped_by_npc_id == npc.entity_id and item_id not in drop_ids:
                    drop_ids.append(item_id)
            for item_id in drop_ids:
                reveal_line = self._reveal_item_in_room(item_id, npc_room)
                if reveal_line:
                    notes.append(reveal_line)

        for stage in self.adventure.quest_stages:
            if stage.stage_id in self.completed_stages:
                continue
            if not self._is_stage_complete(stage):
                break
            self.completed_stages.add(stage.stage_id)
            if stage.completion_narrative:
                notes.append(f"[QUEST COMPLETE] {stage.title}: {stage.completion_narrative}")
            else:
                notes.append(f"[QUEST COMPLETE] {stage.title}")
            nxt = self._active_quest_stage()
            if nxt is not None:
                notes.append(f"[NEW OBJECTIVE] {nxt.title} — {nxt.objective}")

        for aid in sorted(self.adventure.action_unlock_requirements):
            unlocked, _ = self._is_action_unlocked(aid)
            unlock_marker = f"__action_unlocked_{aid}"
            if unlocked and unlock_marker not in self.story_flags:
                self.story_flags.add(unlock_marker)
                act = self.ruleset.actions.get(aid)
                lbl = f"{act.label} ({aid})" if act is not None else aid
                notes.append(f"[ABILITY UNLOCKED] {lbl} is now available!")

        if (
            self.adventure_outcome == "active"
            and self.adventure.quest_stages
            and all(s.stage_id in self.completed_stages for s in self.adventure.quest_stages)
        ):
            self.adventure_outcome = "victory"
            matched = self._select_matching_ending("victory")
            self.matched_ending = matched
            ending_title = (
                str(matched["title"]) if matched and matched.get("title") else self.adventure.title
            )
            notes.append(f"=== VICTORY: {ending_title} ===")
            if matched and matched.get("epilogue"):
                raw_epi = matched["epilogue"]
                if isinstance(raw_epi, str):
                    notes.append(raw_epi)
                elif isinstance(raw_epi, list):
                    notes.extend(str(line) for line in raw_epi)
            else:
                notes.extend(self.adventure.victory_epilogue)

        if self.adventure_outcome == "active":
            pc_entities = [e for e in self.state.entities.values() if e.is_player_controlled]
            if not pc_entities and (act_pc := self.state.entities.get(self.active_entity_id)):
                pc_entities = [act_pc]
            pc_lost = False
            if (
                pc_entities
                and self.adventure.defeat_pool_id is not None
                and all(e.pools.get(self.adventure.defeat_pool_id, 1) <= 0 for e in pc_entities)
            ):
                pc_lost = True
            if (
                self.adventure.defeat_clock_key is not None
                and self.adventure.defeat_clock_threshold > 0
                and self.state.clocks.get(self.adventure.defeat_clock_key, 0)
                >= self.adventure.defeat_clock_threshold
            ):
                pc_lost = True
            if pc_lost:
                self.adventure_outcome = "defeat"
                matched = self._select_matching_ending("defeat")
                self.matched_ending = matched
                ending_title = (
                    str(matched["title"])
                    if matched and matched.get("title")
                    else self.adventure.title
                )
                notes.append(f"=== DEFEAT: {ending_title} ===")
                if matched and matched.get("epilogue"):
                    raw_epi = matched["epilogue"]
                    if isinstance(raw_epi, str):
                        notes.append(raw_epi)
                    elif isinstance(raw_epi, list):
                        notes.extend(str(line) for line in raw_epi)
                else:
                    notes.extend(self.adventure.defeat_epilogue)

        return notes

    def _select_matching_ending(
        self, outcome: Literal["victory", "defeat"]
    ) -> dict[str, object] | None:
        for raw in self.adventure.endings:
            if not isinstance(raw, Mapping):
                continue
            raw_out = raw.get("outcome")
            if raw_out is not None and str(raw_out).lower() != outcome:
                continue
            req_flags: list[str] = []
            if isinstance(raw.get("required_flag"), str) and raw["required_flag"]:
                req_flags.append(str(raw["required_flag"]))
            raw_reqs = raw.get("required_flags")
            if isinstance(raw_reqs, (list, tuple)):
                req_flags.extend(str(f) for f in raw_reqs if f)
            if any(f not in self.story_flags for f in req_flags):
                continue
            raw_forb = raw.get("forbidden_flags")
            if isinstance(raw_forb, (list, tuple)) and any(
                str(f) in self.story_flags for f in raw_forb if f
            ):
                continue
            return dict(raw)
        return None

    def _tick_turn_durations(self, *, actor_seat_id: str | None = None) -> list[str]:
        """Decrement condition/form/missing-notice turn durations and fire on_turn_end hooks."""
        notes: list[str] = []
        for eid in sorted(self.state.entities):
            ent = self.state.entities.get(eid)
            if ent is None:
                continue
            for cond_id in sorted(ent.conditions):
                cond = ent.conditions[cond_id]
                if cond.remaining_turns is None:
                    continue
                if cond.remaining_turns - 1 <= 0:
                    evt = VmEvent(
                        event_id=self._next_event_id(),
                        event_type="CONDITION_CHANGED",
                        actor_id=actor_seat_id or eid,
                        payload={
                            "entity_id": eid,
                            "op": "remove",
                            "condition_id": cond_id,
                        },
                    )
                    self._apply_new_event(evt)
                    notes.append(f"Condition '{cond_id}' expired on {ent.name}.")
                else:
                    evt = VmEvent(
                        event_id=self._next_event_id(),
                        event_type="CONDITION_CHANGED",
                        actor_id=actor_seat_id or eid,
                        payload={
                            "entity_id": eid,
                            "op": "add",
                            "condition_id": cond_id,
                            "duration_turns": cond.remaining_turns - 1,
                        },
                    )
                    self._apply_new_event(evt)
            ent_after = self.state.entities.get(eid)
            if (
                ent_after is not None
                and ent_after.active_form is not None
                and ent_after.active_form.remaining_turns is not None
            ):
                form_res = tick_active_form(
                    self.ruleset,
                    self.state,
                    eid,
                    turns=1,
                    actor_seat_id=actor_seat_id,
                )
                if form_res.events:
                    self._append_events(form_res.events, form_res.state)
        if self.state.pending_missing_notices:
            notice_res = tick_missing_item_notices(
                self.ruleset,
                self.state,
                turns=1,
                actor_seat_id=actor_seat_id,
            )
            if notice_res.events:
                self._append_events(notice_res.events, notice_res.state)
        hook_state, hook_events = trigger_event_hooks(
            self.ruleset,
            self.state,
            event_name="on_turn_end",
            broadcast_to_entities=True,
        )
        if hook_events:
            self._append_events(hook_events, hook_state)
        reset_pool_ids: set[str] = set(self.ruleset.flow_config.turn_pool_resets)
        for pid, pdef in self.ruleset.resource_pools.items():
            if pdef.reset_on == "turn":
                reset_pool_ids.add(pid)
        if reset_pool_ids:
            if (
                self.state.flow.mode == "round_initiative"
                and self.state.flow.turn_order
                and self.state.flow.active_entity_id in self.state.entities
            ):
                reset_targets = [self.state.flow.active_entity_id]
            else:
                reset_targets = sorted(self.state.entities)
            for eid in reset_targets:
                ent = self.state.entities.get(eid)
                if ent is None or eid.startswith("__"):
                    continue
                view = compute_entity_view(self.ruleset, ent)
                pool_updates: dict[str, int] = {}
                for pid in sorted(reset_pool_ids):
                    pdef = self.ruleset.resource_pools.get(pid)
                    if pdef is None:
                        continue
                    target_val = view.pool_maxes.get(pid)
                    if target_val is None:
                        target_val = (
                            int(pdef.default_current)
                            if isinstance(pdef.default_current, int)
                            and not isinstance(pdef.default_current, bool)
                            else None
                        )
                    if target_val is not None and ent.pools.get(pid) != target_val:
                        pool_updates[pid] = target_val
                if pool_updates:
                    next_state, evt = apply_sheet_override(
                        self.ruleset,
                        self.state,
                        entity_id=eid,
                        pool_overrides=pool_updates,
                        actor_seat_id=actor_seat_id or eid,
                        reason="turn_pool_reset",
                    )
                    self._append_events((evt,), next_state)
        notes.extend(self._evaluate_world_progress())
        return notes

    def _find_prop_in_room(self, token: str, room: RoomNodeSpec) -> RoomPropSpec | None:
        cleaned = token.strip().lower()
        if not cleaned or not room.props:
            return None
        for prop in room.props:
            if prop.prop_id.lower() == cleaned or prop.name.lower() == cleaned:
                return prop
            if any(alias.lower() == cleaned for alias in prop.aliases):
                return prop
        for prop in room.props:
            if cleaned in prop.prop_id.lower() or cleaned in prop.name.lower():
                return prop
            if any(cleaned in alias.lower() for alias in prop.aliases):
                return prop
        return None

    def _find_item_in_map(self, token: str, candidate_ids: Iterable[str]) -> str | None:
        cleaned = token.strip().lower()
        if not cleaned:
            return None
        ordered = sorted(candidate_ids)
        for item_id in ordered:
            spec = self._item_specs.get(item_id)
            if item_id.lower() == cleaned:
                return item_id
            if spec is not None and spec.name.lower() == cleaned:
                return item_id
        for item_id in ordered:
            spec = self._item_specs.get(item_id)
            if cleaned in item_id.lower():
                return item_id
            if spec is not None and cleaned in spec.name.lower():
                return item_id
        return None

    def _narrate_action_result(self, action_id: str, tier_id: str | None) -> str | None:
        bank = self.adventure.action_narratives.get(action_id)
        if not bank:
            return None
        if tier_id and tier_id in bank:
            return bank[tier_id]
        return bank.get("default")

    def _render_room_lines(self, observer_id: str | None = None) -> tuple[str, ...]:
        obs = observer_id or self.active_entity_id
        room = self._current_room()
        exits_parts: list[str] = []
        for direction, dest in sorted(room.exits.items()):
            dest_name = self.rooms[dest].name if dest in self.rooms else dest
            gate = room.exit_gates.get(direction)
            locked_tag = (
                " [LOCKED]" if gate is not None and not self._is_gate_unlocked(gate) else ""
            )
            exits_parts.append(f"[[exit:{direction}|{direction} -> {dest_name}{locked_tag}]]")
        exits_str = ", ".join(exits_parts)
        lines: list[str] = [
            f"== {room.name} [Z{room.floor_index}] ({room.room_id}) ==",
            room.description,
        ]
        if room.ambient_entry_text:
            lines.append(room.ambient_entry_text)
        lines.append(f"Exits: {exits_str or 'none'}")
        if room.props:
            props_str = ", ".join(
                f"[[entity:{prop.prop_id}|{prop.name} ({prop.prop_id})]]" for prop in room.props
            )
            lines.append(f"Interactables: {props_str}")
        elif room.prop_notes:
            lines.append(f"Notable features: {', '.join(room.prop_notes)}")

        items_here = sorted(
            iid for iid, rm_id in self.item_locations.items() if rm_id == room.room_id
        )
        if items_here:
            items_fmt = ", ".join(
                f"[[item:{iid}|{self._item_specs[iid].name} ({iid})]]"
                if iid in self._item_specs
                else f"[[item:{iid}|{iid}]]"
                for iid in items_here
            )
            lines.append(f"Items here: {items_fmt}")

        visible_occupants: list[str] = []
        for eid in sorted(self.state.entities):
            if _is_internal_entity(eid):
                continue
            if self.entity_rooms.get(eid) != room.room_id:
                continue
            if eid == obs:
                continue
            if not is_target_visible_to_observer(self.ruleset, self.state, obs, eid):
                continue
            perceived = resolve_perceived_identity(self.ruleset, self.state, eid, observer_id=obs)
            npc_spec = self._npc_specs.get(eid)
            role_tag = ""
            if eid in self.defeated_npcs:
                role_tag = " [defeated]"
            elif npc_spec is not None:
                role_tag = f" [{npc_spec.role}]"
            marker = f" [disguised as {perceived.perceived_name}]" if perceived.is_disguised else ""
            visible_occupants.append(
                f"[[entity:{eid}|{perceived.perceived_name} ({eid})]]{role_tag}{marker}"
            )
        lines.append(f"Present: {', '.join(visible_occupants) if visible_occupants else 'nobody'}")
        stage = self._active_quest_stage()
        if stage is not None:
            lines.append(f"Objective: {stage.title} — {stage.objective}")
        elif self.adventure_outcome == "victory":
            lines.append(f"Adventure complete: {self.adventure.title} [VICTORY]")
        return tuple(lines)

    def _make_turn_result(
        self,
        *,
        raw: str,
        category: str,
        lines: Sequence[str],
        error: str | None = None,
    ) -> MudTurnResult:
        pending_skip = (
            self.state.pending_time_skip.model_dump(mode="json")
            if self.state.pending_time_skip is not None
            else None
        )
        stage = self._active_quest_stage()
        return MudTurnResult(
            command_raw=raw,
            category=category,
            output_lines=tuple(lines),
            state_hash=state_hash(self.state),
            event_seq=self.state.event_seq,
            elapsed_world_seconds=self.state.elapsed_world_seconds,
            current_room_id=self._current_room().room_id,
            pending_manual_roll=dict(self.pending_manual_action)
            if self.pending_manual_action is not None
            else None,
            pending_time_skip=cast(dict[str, object] | None, pending_skip),
            active_quest_title=stage.title if stage is not None else self.adventure.title,
            adventure_outcome=self.adventure_outcome,
            error=error,
        )

    def _room_topology_edges(self) -> tuple[RoomTopologyEdge, ...]:
        edges: list[RoomTopologyEdge] = []
        for rm_id, rm in sorted(self.rooms.items()):
            for direction, dest_id in sorted(rm.exits.items()):
                dest_room = self.rooms.get(dest_id)
                is_shaft = dest_room is not None and dest_room.floor_index != rm.floor_index
                edges.append(
                    RoomTopologyEdge(
                        from_room_id=rm_id,
                        to_room_id=dest_id,
                        direction_label=direction,
                        from_room_name=rm.name,
                        is_vertical_shaft=is_shaft,
                    )
                )
        return tuple(edges)

    _BUILTIN_COMMAND_VERBS: frozenset[str] = frozenset(
        {
            "go",
            "move",
            "walk",
            "enter",
            "look",
            "l",
            "examine",
            "inspect",
            "read",
            "study",
            "search",
            "investigate",
            "open",
            "take",
            "get",
            "grab",
            "loot",
            "pick",
            "drop",
            "equip",
            "wield",
            "ready",
            "unequip",
            "stow",
            "wear",
            "don",
            "doff",
            "remove",
            "gear",
            "loadout",
            "equipment",
            "unlock",
            "rest",
            "recover",
            "camp",
            "use",
            "talk",
            "speak",
            "ask",
            "sheet",
            "stats",
            "status",
            "inventory",
            "inv",
            "i",
            "help",
            "?",
            "actions",
            "clocks",
            "time",
            "timeskip",
            "briefing",
            "intro",
            "quest",
            "quests",
            "journal",
            "hint",
            "manual-roll",
            "manual_roll",
            "reactions",
            "reaction",
            "react",
            "outfit",
            "form",
            "turn",
            "spotlight",
            "attack",
            "hit",
            "strike",
            "cast",
            "roll",
            "steal",
            "pickpocket",
            "hide",
            "sneak",
            "disguise",
            "checkpoint",
            "checkpoints",
            "rewind",
            "history",
            "confirm_blunder",
            "stunt",
            "xcard",
            "veil",
            "alias",
            "aliases",
            "unalias",
        }
    )

    def is_known_command_verb(self, verb: str) -> bool:
        """Return True if `verb` matches a direction alias, built-in verb, or ruleset action."""
        cleaned = verb.strip().lower()
        if not cleaned:
            return False
        return (
            cleaned in _DIR_ALIASES
            or cleaned in self._BUILTIN_COMMAND_VERBS
            or cleaned in self.ruleset.actions
        )

    def resolve_exit_direction(self, target: str) -> tuple[str, str | None]:
        """Resolve a direction alias, destination room_id, or room name to `(dir, dest_id)`."""
        raw_target = target.strip().lower()
        direction = _DIR_ALIASES.get(raw_target, raw_target)
        room = self._current_room()
        dest_id = room.exits.get(direction)
        if dest_id is None:
            for cand_dir, cand_dest in sorted(room.exits.items()):
                dest_room = self.rooms.get(cand_dest)
                if cand_dest.lower() == raw_target or (
                    dest_room is not None and dest_room.name.lower() == raw_target
                ):
                    return cand_dir, cand_dest
        return direction, dest_id

    def _handle_movement(self, raw: str, verb: str, args: tuple[str, ...]) -> MudTurnResult:
        raw_target = (" ".join(args) if (verb == "go" and args) else verb).strip().lower()
        room = self._current_room()
        direction, dest_id = self.resolve_exit_direction(raw_target)
        if dest_id is None:
            return self._make_turn_result(
                raw=raw,
                category="movement",
                lines=(f"No exit '{direction}' from {room.name}.",),
                error=f"Invalid direction '{direction}'.",
            )
        gate = room.exit_gates.get(direction)
        if gate is not None and not self._is_gate_unlocked(gate):
            return self._make_turn_result(
                raw=raw,
                category="movement",
                lines=(gate.locked_description,),
                error="Exit is locked.",
            )

        prev_floor = room.floor_index
        self.entity_rooms[self.active_entity_id] = dest_id
        self.visited_rooms.add(dest_id)
        new_room = self.rooms[dest_id]
        prefix_lines: list[str] = []
        if gate is not None:
            unlock_key = f"__unlocked_{room.room_id}_{direction}"
            if unlock_key not in self.story_flags:
                self.story_flags.add(unlock_key)
                if gate.unlock_description:
                    prefix_lines.append(gate.unlock_description)
        if new_room.floor_index != prev_floor:
            prefix_lines.append(f"Floor transition: Z{prev_floor} -> Z{new_room.floor_index}.")

        if new_room.entry_hazard_action_id:
            hz_key = new_room.entry_hazard_flag or f"__hazard_{dest_id}"
            if hz_key not in self.triggered_hazards:
                self.triggered_hazards.add(hz_key)
                if new_room.entry_hazard_flag:
                    self.story_flags.add(new_room.entry_hazard_flag)
                if new_room.entry_hazard_text:
                    prefix_lines.append(new_room.entry_hazard_text)
                hz_act = self.ruleset.actions.get(new_room.entry_hazard_action_id)
                if hz_act is not None:
                    tgt = (
                        _default_observer_for_room(
                            self.state, new_room, self.entity_rooms, self.active_entity_id
                        )
                        if hz_act.requires_target
                        else None
                    )
                    try:
                        hz_res = execute_action(
                            self.ruleset,
                            self.state,
                            self.active_entity_id,
                            hz_act.action_id,
                            target_id=tgt,
                            manual_roll_mode=False,
                            bypass_reactions=True,
                        )
                    except (ValueError, KeyError, PermissionError):
                        hz_res = None
                    if hz_res is not None and hz_res.status != "manual_roll_required":
                        self._append_events(hz_res.events, hz_res.state)
                        if hz_res.roll_result is not None:
                            tier_lbl = (
                                hz_res.roll_result.tier_label
                                or hz_res.roll_result.tier_id
                                or "resolved"
                            )
                            prefix_lines.append(
                                f"Hazard ({hz_act.label}): {hz_res.roll_result.breakdown} "
                                f"-> {tier_lbl}"
                            )
                            flavor = self._narrate_action_result(
                                hz_act.action_id, hz_res.roll_result.tier_id
                            )
                            if flavor:
                                prefix_lines.append(flavor)

        progress_notes = self._evaluate_world_progress()
        lines = [*prefix_lines, *self._render_room_lines(), *progress_notes]
        return self._make_turn_result(raw=raw, category="movement", lines=lines)

    def _handle_sheet(
        self,
        raw: str,
        args: tuple[str, ...],
        seat_id: str,
    ) -> MudTurnResult:
        if args and args[0].lower() == "set" and len(args) >= 4:
            sub = args[1].lower()
            key = args[2]
            val_str = args[3]
            reason = " ".join(args[4:]) if len(args) > 4 else "cli_sheet_override"
            if sub == "prop":
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    property_overrides={key: _parse_scalar(val_str)},
                    actor_seat_id=seat_id,
                    reason=reason,
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE applied: {key} = {val_str} ({reason}).",),
                )
            if sub == "pool":
                try:
                    pool_int = int(val_str)
                except ValueError:
                    return self._make_turn_result(
                        raw=raw,
                        category="meta",
                        lines=(f"Pool value must be an integer, got '{val_str}'.",),
                        error="Invalid pool value",
                    )
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    pool_overrides={key: pool_int},
                    actor_seat_id=seat_id,
                    reason=reason,
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE applied: pool {key} = {pool_int} ({reason}).",),
                )

        if args and args[0].lower() in {"cond", "condition"} and len(args) >= 3:
            op = args[1].lower()
            cid = args[2]
            if op == "add":
                dur: int | None = None
                if len(args) >= 4:
                    try:
                        dur = int(args[3])
                    except ValueError:
                        dur = None
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    add_conditions={cid: dur},
                    actor_seat_id=seat_id,
                    reason="cli_sheet_condition_add",
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE added condition '{cid}'.",),
                )
            if op in {"remove", "rm", "clear"}:
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    remove_conditions=(cid,),
                    actor_seat_id=seat_id,
                    reason="cli_sheet_condition_remove",
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE removed condition '{cid}'.",),
                )

        if args and args[0].lower() == "tag" and len(args) >= 3:
            op = args[1].lower()
            tag_val = args[2]
            if op == "add":
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    add_tags=(tag_val,),
                    actor_seat_id=seat_id,
                    reason="cli_sheet_tag_add",
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE added tag '{tag_val}'.",),
                )
            if op in {"remove", "rm"}:
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=self.active_entity_id,
                    remove_tags=(tag_val,),
                    actor_seat_id=seat_id,
                    reason="cli_sheet_tag_remove",
                )
                self._append_events((evt,), next_state)
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"SHEET_OVERRIDE removed tag '{tag_val}'.",),
                )

        target_eid = (
            self._resolve_entity_token(args[0]) if args else self.active_entity_id
        ) or self.active_entity_id
        ent = self.state.entities[target_eid]
        view = compute_entity_view(self.ruleset, ent)
        props_fmt = ", ".join(f"{k}={v}" for k, v in sorted(view.properties.items())) or "none"
        pools_fmt = (
            ", ".join(
                f"{k}={v}/{view.pool_maxes.get(k, '?')}" for k, v in sorted(view.pools.items())
            )
            or "none"
        )
        conds_fmt = ", ".join(view.conditions) or "none"
        tags_fmt = ", ".join(view.tags) or "none"
        presets_fmt = ", ".join(sorted(ent.disguise_presets)) or "none"
        lines = [
            f"Sheet: {ent.name} ({ent.entity_id}) [ruleset={self.ruleset.manifest.package_id}]",
            f"Properties: {props_fmt}",
            f"Pools: {pools_fmt}",
            f"Conditions: {conds_fmt}",
            f"Tags: {tags_fmt}",
            f"Active form: {view.active_form_id or 'base'}",
            f"Active disguise: {view.active_disguise_alias or 'none'} "
            f"(presented={view.presented_name or ent.name})",
            f"Disguise presets: {presets_fmt}",
        ]
        return self._make_turn_result(raw=raw, category="meta", lines=lines)

    def _pick_action(self, requested: str) -> ActionBlock | None:
        if requested in self.ruleset.actions:
            return self.ruleset.actions[requested]
        req_low = requested.lower()
        for _aid, act in sorted(self.ruleset.actions.items()):
            if act.label.lower() == req_low or req_low in {t.lower() for t in act.tags}:
                return act
        return None

    def _run_vm_action(
        self,
        raw: str,
        action_token: str,
        args: tuple[str, ...],
        *,
        force_auto_roll: bool = False,
        manual_roll_total: int | None = None,
    ) -> MudTurnResult:
        act = self._pick_action(action_token)
        if act is None:
            avail = ", ".join(sorted(self.ruleset.actions)) or "none"
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Unknown action '{action_token}'. Available actions: {avail}",),
                error=f"Unknown action '{action_token}'",
            )

        unlocked, lock_msg = self._is_action_unlocked(act.action_id)
        if not unlocked:
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(lock_msg or f"Action '{act.action_id}' is currently locked.",),
                error="Action is locked.",
            )

        target_id: str | None = None
        if args:
            target_id = self._resolve_entity_token(args[0])
        if act.requires_target and target_id is None:
            room_id = self._current_room().room_id
            for eid in sorted(self.state.entities):
                if (
                    eid != self.active_entity_id
                    and not _is_internal_entity(eid)
                    and self.entity_rooms.get(eid) == room_id
                ):
                    target_id = eid
                    break
            if target_id is None:
                target_id = _default_observer_for_room(
                    self.state, self._current_room(), self.entity_rooms, self.active_entity_id
                )

        if (
            target_id is not None
            and target_id in self.defeated_npcs
            and act.requires_target
            and act.resolution_id is not None
        ):
            tgt_name = self.state.entities[target_id].name
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"{tgt_name} is already defeated.",),
            )

        if (
            target_id is not None
            and target_id in self._npc_specs
            and target_id not in self.defeated_npcs
            and act.requires_target
            and act.resolution_id is not None
        ):
            npc_spec = self._npc_specs[target_id]
            req_cond = npc_spec.vulnerable_only_if_actor_condition
            if (
                req_cond is not None
                and req_cond not in self.state.entities[self.active_entity_id].conditions
            ):
                rebound_msg = (
                    npc_spec.invulnerable_narrative
                    or f"{npc_spec.name} is shielded unless '{req_cond}' is active!"
                )
                lines = [rebound_msg, *self._execute_npc_counter_attack(target_id)]
                return self._make_turn_result(raw=raw, category="vm_action", lines=lines)

        use_manual = (
            False
            if (force_auto_roll or manual_roll_total is not None)
            else (self.manual_roll_mode or self.disable_player_facing_rolls)
        )
        pc_before = dict(self.state.entities[self.active_entity_id].pools)
        tgt_before = (
            dict(self.state.entities[target_id].pools)
            if target_id is not None and target_id in self.state.entities
            else None
        )
        try:
            res = execute_action(
                self.ruleset,
                self.state,
                self.active_entity_id,
                act.action_id,
                target_id=target_id,
                manual_roll_mode=use_manual,
                manual_roll_total=manual_roll_total,
                bypass_reactions=not self.interactive_reactions_enabled,
            )
        except (ValueError, KeyError, PermissionError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Cannot execute '{act.action_id}': {exc}",),
                error=str(exc),
            )

        if res.status == "pending_reaction" and res.pending_window is not None:
            win = res.pending_window
            pc_respondents = [
                pr.target_id
                for pr in win.prompts
                if (
                    self.state.entities.get(pr.target_id) is not None
                    and self.state.entities[pr.target_id].is_player_controlled
                )
            ]
            if not pc_respondents:
                auto_declines = tuple((pr.target_id, None) for pr in win.prompts)
                res = resolve_pending_reaction(
                    self.ruleset,
                    res.state,
                    responses=auto_declines,
                )
            else:
                self._append_events(res.events, res.state)
                self.pending_reaction_context = {
                    "action_id": act.action_id,
                    "target_id": target_id,
                    "pc_before": pc_before,
                    "tgt_before": tgt_before,
                }
                choices = ", ".join(
                    sorted({rid for pr in win.prompts for rid in pr.eligible_reaction_ids})
                )
                return self._make_turn_result(
                    raw=raw,
                    category="vm_action",
                    lines=(
                        f"Reaction window opened before '{act.label}' ({act.action_id}).",
                        f"Eligible reactions: {choices or 'none'}. "
                        "Use `react <reaction_id|decline|timeout>`.",
                    ),
                )

        if res.status == "manual_roll_required":
            if self.disable_player_facing_rolls:
                return self._make_turn_result(
                    raw=raw,
                    category="vm_action",
                    lines=(
                        f"Player-facing roll bypassed for '{act.label}' ({act.action_id}); "
                        "apply outcomes directly via character sheet overrides.",
                    ),
                )
            mech = self.ruleset.resolutions.get(act.resolution_id or "")
            formula_desc = mech.randomizer.formula if mech is not None else act.resolution_id
            mod_desc = mech.modifier_formula if mech is not None else "0"
            tgt_desc = mech.target_formula if mech is not None else "none"
            self.pending_manual_action = {
                "actor_id": self.active_entity_id,
                "action_id": act.action_id,
                "target_id": target_id,
                "resolution_id": act.resolution_id,
                "formula": formula_desc or "dice",
                "modifier_formula": mod_desc,
                "target_formula": tgt_desc,
            }
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(
                    f"Manual roll required for '{act.label}' ({act.action_id}): "
                    f"roll {formula_desc} mod({mod_desc}) vs target({tgt_desc}).",
                    "Apply physical result via `sheet set ...` or run `manual-roll resolve`.",
                ),
            )

        self.pending_manual_action = None
        self._append_events(res.events, res.state)
        lines = [f"Executed '{act.label}' ({act.action_id})"]
        if res.roll_result is not None:
            tier_txt = res.roll_result.tier_label or res.roll_result.tier_id or "resolved"
            lines.append(f"Roll: {res.roll_result.breakdown} -> {tier_txt}")
            flavor = self._narrate_action_result(act.action_id, res.roll_result.tier_id)
            if flavor:
                lines.append(flavor)
        else:
            flavor = self._narrate_action_result(act.action_id, None)
            if flavor:
                lines.append(flavor)

        if target_id is not None and tgt_before is not None and target_id != self.active_entity_id:
            tgt_delta = self._format_pool_changes(target_id, tgt_before)
            if tgt_delta:
                lines.append(tgt_delta)
        pc_delta = self._format_pool_changes(self.active_entity_id, pc_before)
        if pc_delta:
            lines.append(pc_delta)

        lines.extend(self._evaluate_world_progress())

        if target_id is not None:
            lines.extend(self._execute_npc_counter_attack(target_id))

        if self.state.clocks:
            clocks_str = ", ".join(f"{k}={v}" for k, v in sorted(self.state.clocks.items()))
            lines.append(f"Clocks: {clocks_str}")
        return self._make_turn_result(raw=raw, category="vm_action", lines=lines)

    def _handle_briefing(self, raw: str) -> MudTurnResult:
        header = f"=== {self.adventure.title} ==="
        lines = [header]
        if self.adventure.subtitle:
            lines.append(self.adventure.subtitle)
        lines.extend(self.adventure.opening_briefing)
        stage = self._active_quest_stage()
        if stage is not None:
            lines.append(f"Current Objective: {stage.title} — {stage.objective}")
        return self._make_turn_result(raw=raw, category="meta", lines=lines)

    def _handle_quest(self, raw: str) -> MudTurnResult:
        lines: list[str] = [
            f"Journal — {self.adventure.title} [status={self.adventure_outcome.upper()}]"
        ]
        active = self._active_quest_stage()
        for idx, stage in enumerate(self.adventure.quest_stages, start=1):
            if stage.stage_id in self.completed_stages:
                marker = "[DONE]"
            elif active is not None and stage.stage_id == active.stage_id:
                marker = "[ACTIVE]"
            else:
                marker = "[PENDING]"
            lines.append(f"  {idx}. {marker} {stage.title}: {stage.objective}")
        if active is not None:
            lines.append(f"Hint: {active.hint}")
        if self.state.clocks:
            clks = ", ".join(f"{k}={v}" for k, v in sorted(self.state.clocks.items()))
            lines.append(f"Clocks: {clks}")
        return self._make_turn_result(raw=raw, category="meta", lines=lines)

    def _handle_hint(self, raw: str) -> MudTurnResult:
        stage = self._active_quest_stage()
        if stage is None:
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=(f"All objectives completed for {self.adventure.title}!",),
            )
        return self._make_turn_result(
            raw=raw,
            category="meta",
            lines=(f"[{stage.title}] Hint: {stage.hint}",),
        )

    def _handle_dialogue(
        self,
        raw: str,
        target_token: str | None,
        topic_query: str,
    ) -> MudTurnResult:
        room = self._current_room()
        in_room = [
            eid
            for eid in sorted(self.state.entities)
            if eid != self.active_entity_id
            and not _is_internal_entity(eid)
            and self.entity_rooms.get(eid) == room.room_id
        ]
        target_id: str | None = None
        if target_token:
            resolved = self._resolve_entity_token(target_token)
            if resolved is not None and self.entity_rooms.get(resolved) == room.room_id:
                target_id = resolved
            elif resolved is not None:
                return self._make_turn_result(
                    raw=raw,
                    category="communication",
                    lines=(f"{self.state.entities[resolved].name} is not in {room.name}.",),
                    error="NPC not in room",
                )
        elif len(in_room) == 1:
            target_id = in_room[0]

        if target_id is None:
            return self._make_turn_result(
                raw=raw,
                category="communication",
                lines=("Nobody matching that name is here to speak with.",),
                error="Unknown NPC",
            )

        npc_spec = self._npc_specs.get(target_id)
        ent = self.state.entities[target_id]
        if npc_spec is None:
            return self._make_turn_result(
                raw=raw,
                category="communication",
                lines=(f"{ent.name} listens silently.",),
            )
        if target_id in self.defeated_npcs:
            msg = npc_spec.defeated_description or f"{ent.name} cannot respond."
            return self._make_turn_result(raw=raw, category="communication", lines=(msg,))

        def _topic_unlocked(tp: object) -> bool:
            req_flag = getattr(tp, "required_flag", None)
            if req_flag and req_flag not in self.story_flags:
                return False
            req_clues = getattr(tp, "required_clue_ids", ())
            if any(
                cid not in self.discovered_clues and cid not in self.story_flags
                for cid in req_clues
            ):
                return False
            req_items = getattr(tp, "required_item_ids", ())
            return all(self._pc_has_item(iid) for iid in req_items)

        query = topic_query.strip().lower()
        if not query:
            lines = [f"{ent.name}: {npc_spec.greeting}"]
            avail_topics = [tp.topic_id for tp in npc_spec.topics if _topic_unlocked(tp)]
            if avail_topics:
                lines.append(f"Topics: {', '.join(avail_topics)} (ask {target_id} about <topic>)")
            return self._make_turn_result(raw=raw, category="communication", lines=lines)

        matched_topic = None
        for tp in npc_spec.topics:
            if tp.topic_id.lower() == query or any(kw.lower() == query for kw in tp.keywords):
                matched_topic = tp
                break
        if matched_topic is None:
            for tp in npc_spec.topics:
                if query in tp.topic_id.lower() or any(
                    kw.lower() in query or query in kw.lower() for kw in tp.keywords
                ):
                    matched_topic = tp
                    break
        if matched_topic is None:
            avail_topics = ", ".join(tp.topic_id for tp in npc_spec.topics) or "none"
            return self._make_turn_result(
                raw=raw,
                category="communication",
                lines=(f"{ent.name} shakes their head. Try asking about: {avail_topics}.",),
            )
        if not _topic_unlocked(matched_topic):
            return self._make_turn_result(
                raw=raw,
                category="communication",
                lines=(f"{ent.name} hesitates—something else is still missing first.",),
            )

        lines = [f"{ent.name}: {matched_topic.response}"]
        self.last_talked_topic = (target_id, matched_topic.topic_id)
        if matched_topic.grants_flag:
            self.story_flags.add(matched_topic.grants_flag)
        if matched_topic.gives_item_id:
            gift_id = matched_topic.gives_item_id
            if not self._pc_has_item(gift_id):
                owner = self._find_item_inventory_owner(gift_id)
                if owner is not None and self._transfer_inventory_item(
                    owner, self.active_entity_id, gift_id
                ):
                    spec = self._item_specs.get(gift_id)
                    gift_name = spec.name if spec else gift_id
                    lines.append(f"Received item: {gift_name} ({gift_id}).")
        lines.extend(self._evaluate_world_progress())
        return self._make_turn_result(raw=raw, category="communication", lines=lines)

    def _interact_prop(self, raw: str, prop: RoomPropSpec) -> MudTurnResult:
        room = self._current_room()
        if prop.one_time and prop.prop_id in self.searched_props:
            return self._make_turn_result(
                raw=raw,
                category="observation",
                lines=(f"You have already resolved {prop.name}.",),
            )
        if prop.required_item_id and not self._pc_has_item(prop.required_item_id):
            msg = (
                prop.missing_requirement_text
                or prop.failure_text
                or f"Requires item '{prop.required_item_id}'."
            )
            return self._make_turn_result(raw=raw, category="observation", lines=(msg,))
        if prop.required_flag and prop.required_flag not in self.story_flags:
            msg = (
                prop.missing_requirement_text
                or prop.failure_text
                or f"Requires condition '{prop.required_flag}'."
            )
            return self._make_turn_result(raw=raw, category="observation", lines=(msg,))

        lines: list[str] = []
        succeeded = True
        if prop.check_action_id:
            act = self.ruleset.actions.get(prop.check_action_id)
            if act is None:
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"Missing ruleset action '{prop.check_action_id}'.",),
                    error=f"Unknown action '{prop.check_action_id}'",
                )
            tgt = (
                _default_observer_for_room(
                    self.state, room, self.entity_rooms, self.active_entity_id
                )
                if act.requires_target
                else None
            )
            pc_before = dict(self.state.entities[self.active_entity_id].pools)
            try:
                res = execute_action(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    act.action_id,
                    target_id=tgt,
                    manual_roll_mode=False,
                    bypass_reactions=True,
                )
            except (ValueError, KeyError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"Cannot inspect {prop.name} right now ({act.label}): {exc}",),
                    error=str(exc),
                )
            self._append_events(res.events, res.state)
            tier_id: str | None = None
            if res.roll_result is not None:
                tier_id = res.roll_result.tier_id
                tier_lbl = res.roll_result.tier_label or tier_id or "resolved"
                lines.append(
                    f"Check ({act.label} on {prop.name}): {res.roll_result.breakdown} -> {tier_lbl}"
                )
                flavor = self._narrate_action_result(act.action_id, tier_id)
                if flavor:
                    lines.append(flavor)
            pc_delta = self._format_pool_changes(self.active_entity_id, pc_before)
            if pc_delta:
                lines.append(pc_delta)
            if prop.success_tier_ids:
                succeeded = tier_id in prop.success_tier_ids
            else:
                matched_tier = None
                if (
                    act.resolution_id
                    and act.resolution_id in self.ruleset.resolutions
                    and tier_id is not None
                ):
                    matched_tier = next(
                        (
                            t
                            for t in self.ruleset.resolutions[act.resolution_id].tiers
                            if t.tier_id == tier_id
                        ),
                        None,
                    )
                if matched_tier is not None and matched_tier.outcome_kind is not None:
                    succeeded = matched_tier.outcome_kind != "failure"
                else:
                    succeeded = tier_id != "failure"

        if succeeded:
            self.last_interacted_prop_id = prop.prop_id
            msg = prop.success_text or prop.search_text or prop.examine_text
            if msg:
                lines.append(msg)
            if prop.grants_flag:
                self.story_flags.add(prop.grants_flag)
            if prop.reveals_item_id:
                reveal_line = self._reveal_item_in_room(prop.reveals_item_id, room.room_id)
                if reveal_line:
                    lines.append(reveal_line)
            if prop.one_time:
                self.searched_props.add(prop.prop_id)
        elif prop.failure_text:
            lines.append(prop.failure_text)

        lines.extend(self._evaluate_world_progress())
        if self.state.clocks:
            clks = ", ".join(f"{k}={v}" for k, v in sorted(self.state.clocks.items()))
            lines.append(f"Clocks: {clks}")
        return self._make_turn_result(raw=raw, category="observation", lines=lines)

    def _handle_take(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        room = self._current_room()
        cleaned = [a for a in args if a.lower() not in {"up", "the", "a", "an"}]
        items_here = sorted(
            iid for iid, rm_id in self.item_locations.items() if rm_id == room.room_id
        )
        if not items_here:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"There are no loose items to take in {room.name}.",),
            )
        if not cleaned or cleaned[0].lower() == "all":
            taken: list[str] = []
            for iid in items_here:
                owner = self._find_item_inventory_owner(iid)
                if owner is not None and self._transfer_inventory_item(
                    owner, self.active_entity_id, iid
                ):
                    self.item_locations.pop(iid, None)
                    spec = self._item_specs.get(iid)
                    taken.append(f"Picked up {spec.name if spec else iid} ({iid}).")
            taken.extend(self._evaluate_world_progress())
            return self._make_turn_result(raw=raw, category="inventory", lines=taken)

        tok = " ".join(cleaned)
        matched = self._find_item_in_map(tok, items_here)
        if matched is None:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"No item '{tok}' found here.",),
                error=f"Unknown item '{tok}'",
            )
        owner = self._find_item_inventory_owner(matched)
        if owner is None or not self._transfer_inventory_item(
            owner, self.active_entity_id, matched
        ):
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"Could not take '{matched}'.",),
                error="Item transfer failed",
            )
        self.item_locations.pop(matched, None)
        spec = self._item_specs.get(matched)
        lines = [f"Picked up {spec.name if spec else matched} ({matched})."]
        lines.extend(self._evaluate_world_progress())
        return self._make_turn_result(raw=raw, category="inventory", lines=lines)

    def _handle_drop(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None or not inv.items or not args:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=("Usage: drop <item_id>",),
                error="Missing item",
            )
        tok = " ".join(args)
        matched = self._find_item_in_map(tok, inv.items)
        if matched is None:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"You are not carrying '{tok}'.",),
                error=f"Unknown item '{tok}'",
            )
        was_equipped = matched in inv.attachments.values() or matched in inv.worn_items
        if not self._transfer_inventory_item(self.active_entity_id, "__scene_stash__", matched):
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"Could not drop '{matched}'.",),
                error="Item transfer failed",
            )
        if was_equipped:
            updated_inv = self.state.entity_inventories.get(self.active_entity_id)
            if updated_inv is not None:
                self._emit_inventory_equipped(updated_inv)
        room = self._current_room()
        self.item_locations[matched] = room.room_id
        spec = self._item_specs.get(matched)
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(f"Dropped {spec.name if spec else matched} ({matched}) in {room.name}.",),
        )

    def _emit_inventory_equipped(self, next_inv: InventoryGraphState) -> None:
        evt = VmEvent(
            event_id=f"evt_{self.state.event_seq + 1:06d}",
            event_type="INVENTORY_EQUIPPED",
            actor_id=self.active_entity_id,
            payload={
                "entity_id": self.active_entity_id,
                "inventory": next_inv.model_dump(mode="json"),
            },
        )
        next_state = apply_event(self.ruleset, self.state, evt)
        self._append_events((evt,), next_state)

    def _handle_equip(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None or not inv.items or not args:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=("Usage: equip <item_id> [slot]",),
                error="Missing item",
            )
        slot_aliases = (
            self.ruleset.inventory_config.slot_aliases
            if self.ruleset.inventory_config is not None
            else {}
        )
        known_slots = {
            *inv.attachment_nodes,
            *inv.body_locations,
            *inv.layer_order,
            *slot_aliases.keys(),
        }
        requested_slot: str | None = None
        if len(args) >= 2 and args[-1] in known_slots:
            raw_slot = args[-1]
            alias_target = slot_aliases.get(raw_slot)
            if isinstance(alias_target, tuple) and alias_target:
                requested_slot = alias_target[0]
            elif isinstance(alias_target, str) and alias_target:
                requested_slot = alias_target
            else:
                requested_slot = raw_slot
            tok = " ".join(args[:-1])
        else:
            tok = " ".join(args)
        matched = self._find_item_in_map(tok, inv.items)
        if matched is None:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"You are not carrying '{tok}'.",),
                error=f"Unknown item '{tok}'",
            )
        node = inv.items[matched]
        try:
            if node.wearable is not None and (
                requested_slot is None or requested_slot not in inv.attachment_nodes
            ):
                next_inv = wear_item(inv, matched)
                target_label = (
                    node.wearable.covered_locations[0]
                    if node.wearable.covered_locations
                    else node.wearable.layer_id
                )
            else:
                slot = requested_slot or (
                    node.attachable_nodes[0]
                    if node.attachable_nodes
                    else (inv.attachment_nodes[0] if inv.attachment_nodes else None)
                )
                if slot is None:
                    return self._make_turn_result(
                        raw=raw,
                        category="inventory",
                        lines=(f"No attachment slot available for {node.name}.",),
                        error="No attachment slot available",
                    )
                next_inv = equip_to_node(inv, matched, slot)
                target_label = slot
        except (KeyError, ValueError, PermissionError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(str(exc),),
                error=str(exc),
            )
        self._emit_inventory_equipped(next_inv)
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(f"Equipped {node.name} ({matched}) -> {target_label}.",),
        )

    def _handle_unequip(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None or not args:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=("Usage: unequip <item_id_or_slot>",),
                error="Missing item or slot",
            )
        tok = " ".join(args)
        if tok in inv.attachments:
            detached_id = inv.attachments[tok]
            next_inv = unequip_node(inv, tok)
            self._emit_inventory_equipped(next_inv)
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"Unequipped {detached_id} from {tok}.",),
            )
        matched = self._find_item_in_map(tok, inv.items)
        if matched is None:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"No equipped item or slot matches '{tok}'.",),
                error=f"Unknown item or slot '{tok}'",
            )
        next_inv = inv
        removed_from: list[str] = []
        for slot, iid in list(inv.attachments.items()):
            if iid == matched:
                next_inv = unequip_node(next_inv, slot)
                removed_from.append(slot)
        if matched in next_inv.worn_items:
            next_inv = remove_worn_item(next_inv, matched)
            removed_from.append("worn")
        if not removed_from:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"{inv.items[matched].name} ({matched}) is not currently equipped.",),
                error="Item not equipped",
            )
        self._emit_inventory_equipped(next_inv)
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(
                f"Unequipped {inv.items[matched].name} ({matched}) from {', '.join(removed_from)}.",
            ),
        )

    def _handle_wear(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None or not inv.items or not args:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=("Usage: wear <item_id>",),
                error="Missing item",
            )
        tok = " ".join(args)
        matched = self._find_item_in_map(tok, inv.items)
        if matched is None:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"You are not carrying '{tok}'.",),
                error=f"Unknown item '{tok}'",
            )
        try:
            next_inv = wear_item(inv, matched)
        except (KeyError, ValueError, PermissionError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(str(exc),),
                error=str(exc),
            )
        self._emit_inventory_equipped(next_inv)
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(f"You put on {inv.items[matched].name} ({matched}).",),
        )

    def _handle_doff(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None or not inv.items or not args:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=("Usage: doff <item_id>",),
                error="Missing item",
            )
        tok = " ".join(args)
        matched = self._find_item_in_map(tok, inv.items)
        if matched is None or matched not in inv.worn_items:
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"You are not wearing '{tok}'.",),
                error=f"Not wearing '{tok}'",
            )
        next_inv = remove_worn_item(inv, matched)
        self._emit_inventory_equipped(next_inv)
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(f"You remove {inv.items[matched].name} ({matched}).",),
        )

    def _handle_gear(self, raw: str) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None:
            return self._make_turn_result(
                raw=raw, category="inventory", lines=("No inventory found.",)
            )
        lines: list[str] = ["Equipped Gear:"]
        for slot in inv.attachment_nodes:
            iid = inv.attachments.get(slot)
            if iid and iid in inv.items:
                item = inv.items[iid]
                stats_str = ", ".join(f"{k}={v}" for k, v in sorted(item.item_stats.items()))
                suffix = f" [{stats_str}]" if stats_str else ""
                lines.append(f"  {slot}: {item.name} ({iid}){suffix}")
            else:
                lines.append(f"  {slot}: <empty>")
        if inv.worn_items:
            lines.append("Worn Apparel / Armor:")
            for iid in inv.worn_items:
                item = inv.items.get(iid)
                if item is None:
                    continue
                layer = item.wearable.layer_id if item.wearable else "worn"
                mit = item.wearable.mitigation_value if item.wearable else 0
                lines.append(f"  {layer}: {item.name} ({iid}) [mitigation={mit}]")
        return self._make_turn_result(raw=raw, category="inventory", lines=lines)

    def _use_item(self, raw: str, item_id: str, seat_id: str) -> MudTurnResult:
        spec = self._item_specs.get(item_id)
        pc_ent = self.state.entities[self.active_entity_id]
        view = compute_entity_view(self.ruleset, pc_ent)
        if spec is None or (
            not spec.use_pool_deltas
            and not spec.use_remove_conditions
            and spec.use_grants_flag is None
            and not spec.use_text
        ):
            inv = self.state.entity_inventories.get(self.active_entity_id)
            item_name = inv.items[item_id].name if inv and item_id in inv.items else item_id
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"You ready {item_name}; no direct consumable effect is bound to it.",),
            )

        pool_overrides: dict[str, int] = {}
        for pid, delta in spec.use_pool_deltas.items():
            if pid not in pc_ent.pools and pid not in self.ruleset.resource_pools:
                continue
            cur_val = pc_ent.pools.get(pid, 0)
            pdef = self.ruleset.resource_pools.get(pid)
            min_v = int(pdef.min_value) if (pdef is not None and pdef.min_value is not None) else 0
            raw_max = view.pool_maxes.get(pid)
            max_v = raw_max if raw_max is not None else cur_val + max(0, delta)
            pool_overrides[pid] = max(min_v, min(max_v, cur_val + delta))
        remove_conds = tuple(cid for cid in spec.use_remove_conditions if cid in pc_ent.conditions)
        if pool_overrides or remove_conds:
            next_state, evt = apply_sheet_override(
                self.ruleset,
                self.state,
                entity_id=self.active_entity_id,
                pool_overrides=pool_overrides,
                remove_conditions=remove_conds,
                actor_seat_id=seat_id,
                reason=f"use_item:{item_id}",
            )
            self._append_events((evt,), next_state)
        if spec.use_grants_flag:
            self.story_flags.add(spec.use_grants_flag)
        if spec.consumable:
            self._transfer_inventory_item(self.active_entity_id, "__consumed__", item_id)

        lines: list[str] = [spec.use_text or f"Used {spec.name}."]
        if pool_overrides:
            updates_fmt = ", ".join(f"{k}={v}" for k, v in sorted(pool_overrides.items()))
            lines.append(f"Pools updated: {updates_fmt}")
        if remove_conds:
            lines.append(f"Cleared conditions: {', '.join(remove_conds)}")
        lines.extend(self._evaluate_world_progress())
        return self._make_turn_result(raw=raw, category="inventory", lines=lines)

    def _handle_unlock(self, raw: str, args: Sequence[str]) -> MudTurnResult:
        room = self._current_room()
        if not room.exit_gates:
            return self._make_turn_result(
                raw=raw,
                category="movement",
                lines=(f"There are no locked exits in {room.name}.",),
            )
        target_dirs = (
            [_DIR_ALIASES.get(args[0].lower(), args[0].lower())]
            if args
            else sorted(room.exit_gates)
        )
        lines: list[str] = []
        for direction in target_dirs:
            gate = room.exit_gates.get(direction)
            if gate is None:
                lines.append(f"No lock on exit '{direction}'.")
            elif self._is_gate_unlocked(gate):
                lines.append(f"[{direction}] {gate.unlock_description}")
            else:
                lines.append(f"[{direction}] {gate.locked_description}")
        return self._make_turn_result(raw=raw, category="movement", lines=lines)

    def _handle_rest(self, raw: str, seat_id: str, args: Sequence[str] = ()) -> MudTurnResult:
        room = self._current_room()
        for eid in sorted(self.state.entities):
            if eid == self.active_entity_id or _is_internal_entity(eid):
                continue
            if self.entity_rooms.get(eid) != room.room_id or eid in self.defeated_npcs:
                continue
            npc_spec = self._npc_specs.get(eid)
            if npc_spec is not None and npc_spec.role in {"hostile", "boss"}:
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(f"You cannot rest safely while {npc_spec.name} threatens {room.name}!",),
                    error="Cannot rest near active threat",
                )

        tier_map = self.ruleset.flow_config.recovery_tiers
        tiers = tuple(tier_map.values())
        selected_tier = None
        if tiers:
            if args:
                req = "_".join(a.lower() for a in args)
                selected_tier = tier_map.get(req)
                if selected_tier is None:
                    for t in tiers:
                        if t.tier_id.lower() == req or t.label.lower() == " ".join(args).lower():
                            selected_tier = t
                            break
                if selected_tier is None:
                    for t in tiers:
                        if req in t.tier_id.lower() or args[0].lower() in t.label.lower():
                            selected_tier = t
                            break
                if selected_tier is None:
                    avail = ", ".join(f"{t.tier_id} ({t.label})" for t in tiers)
                    return self._make_turn_result(
                        raw=raw,
                        category="time_control",
                        lines=(f"Unknown rest tier '{' '.join(args)}'. Available: {avail}",),
                        error="Unknown rest tier",
                    )
            else:
                selected_tier = next((t for t in tiers if t.is_default), tiers[0])

        duration_seconds = selected_tier.duration_seconds if selected_tier is not None else 300
        ts_res = advance_world_time(
            self.ruleset,
            self.state,
            duration_seconds,
            actor_seat_id=seat_id,
            reason=f"mud_rest:{selected_tier.tier_id}" if selected_tier is not None else "mud_rest",
        )
        self._append_events(ts_res.events, ts_res.state)

        party_rest_ids = [
            eid
            for eid, ent in sorted(self.state.entities.items())
            if not _is_internal_entity(eid)
            and (
                eid == self.active_entity_id
                or ent.is_player_controlled
                or (
                    eid in self._npc_specs
                    and self._npc_specs[eid].role == "companion"
                    and self.entity_rooms.get(eid) == room.room_id
                )
            )
        ]
        pool_updates: dict[str, int] = {}
        clearable_conds: tuple[str, ...] = ()
        should_clear_conds = (
            selected_tier.clears_non_persistent_conditions if selected_tier is not None else True
        )
        for rest_eid in party_rest_ids:
            rest_ent = self.state.entities[rest_eid]
            view = compute_entity_view(self.ruleset, rest_ent)
            ent_pool_updates: dict[str, int] = {}
            for pid, pdef in sorted(self.ruleset.resource_pools.items()):
                if selected_tier is not None:
                    if pdef.reset_on not in selected_tier.resets_pools_matching:
                        continue
                elif pdef.reset_on == "manual":
                    continue
                cur_val = rest_ent.pools.get(pid, 0)
                if (
                    isinstance(pdef.default_current, int)
                    and not isinstance(pdef.default_current, bool)
                    and pdef.default_current == 0
                ):
                    if cur_val > 0:
                        ent_pool_updates[pid] = 0
                else:
                    raw_max = view.pool_maxes.get(pid)
                    max_val = raw_max if raw_max is not None else cur_val
                    if cur_val < max_val:
                        ent_pool_updates[pid] = max_val
            clearable_conds: tuple[str, ...] = ()
            if should_clear_conds:
                clearable_conds = tuple(
                    sorted(
                        cid
                        for cid in rest_ent.conditions
                        if not (
                            (cdef := self.ruleset.conditions.get(cid)) is not None
                            and cdef.persistent_flag
                        )
                    )
                )
            if ent_pool_updates or clearable_conds:
                next_state, evt = apply_sheet_override(
                    self.ruleset,
                    self.state,
                    entity_id=rest_eid,
                    pool_overrides=ent_pool_updates,
                    remove_conditions=clearable_conds,
                    actor_seat_id=seat_id,
                    reason="mud_rest_recovery",
                )
                self._append_events((evt,), next_state)
            if rest_eid == self.active_entity_id:
                pool_updates = ent_pool_updates

        tier_desc = f" [{selected_tier.label}]" if selected_tier is not None else ""
        lines: list[str] = [
            f"You rest safely{tier_desc} in {room.name} (+{duration_seconds}s). "
            f"WorldTime={self.state.elapsed_world_seconds}s."
        ]
        if pool_updates:
            pools_fmt = ", ".join(f"{k}={v}" for k, v in sorted(pool_updates.items()))
            lines.append(f"Recovered pools: {pools_fmt}")
        if clearable_conds:
            lines.append(f"Cleared conditions: {', '.join(clearable_conds)}")
        actor_after = self.state.entities.get(self.active_entity_id)
        if (
            selected_tier is not None
            and selected_tier.allows_capability_preparation
            and actor_after is not None
            and "prepares_capabilities" in actor_after.tags
        ):
            lines.append(
                "You may adjust your prepared capabilities using `prepare <action_id ...>`."
            )
        lines.extend(self._evaluate_world_progress())
        return self._make_turn_result(raw=raw, category="time_control", lines=lines)

    def _handle_prepare_cmd(self, raw: str, tokens: list[str], seat_id: str) -> MudTurnResult:
        actor = self.state.entities[self.active_entity_id]
        preparable_ids = sorted(aid for aid, act in self.ruleset.actions.items() if act.preparable)
        if not preparable_ids:
            return self._make_turn_result(
                raw=raw,
                category="system",
                lines=("This ruleset has no preparable capabilities.",),
            )
        sub_args = [tok.strip() for tok in tokens[1:] if tok.strip()]
        if not sub_args or sub_args[0].lower() in {"list", "status"}:
            limit_note = ""
            if self.ruleset.flow_config.preparation_limit_formula is not None:
                from app.ruleset_vm import evaluate_formula

                view = compute_entity_view(self.ruleset, actor)
                raw_lim = evaluate_formula(
                    self.ruleset.flow_config.preparation_limit_formula,
                    {"@self": view.to_eval_context()},
                )
                if isinstance(raw_lim, (int, float)) and not isinstance(raw_lim, bool):
                    limit_note = f" (limit {max(1, int(raw_lim))})"
            cur_list = ", ".join(actor.prepared_actions) if actor.prepared_actions else "none"
            avail_list = ", ".join(preparable_ids)
            return self._make_turn_result(
                raw=raw,
                category="observation",
                lines=(
                    f"Prepared{limit_note}: {cur_list}",
                    f"Preparable: {avail_list}",
                    "Usage: prepare <action_id> [action_id ...]",
                ),
            )
        try:
            res = prepare_capabilities(
                self.ruleset,
                self.state,
                self.active_entity_id,
                sub_args,
                actor_seat_id=seat_id,
            )
        except (KeyError, ValueError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="error",
                lines=(str(exc),),
                error=str(exc),
            )
        self._append_events(res.events, res.state)
        prepared_now = res.state.entities[self.active_entity_id].prepared_actions
        label = ", ".join(prepared_now) if prepared_now else "none"
        return self._make_turn_result(
            raw=raw,
            category="action",
            lines=(f"Prepared capabilities updated: {label}",),
        )

    def _handle_manual_roll_cmd(self, raw: str, tokens: list[str]) -> MudTurnResult:
        sub = tokens[1].lower() if len(tokens) > 1 else "status"
        if sub in {"on", "enable", "true"}:
            self.manual_roll_mode = True
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("Manual-roll mode enabled: resolution actions pause for tabletop dice.",),
            )
        if sub in {"off", "disable", "false"}:
            self.manual_roll_mode = False
            self.pending_manual_action = None
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("Manual-roll mode disabled: deterministic VM RNG active.",),
            )
        if sub == "resolve":
            if self.pending_manual_action is None:
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=("No pending manual-roll action.",),
                )
            act_id = str(self.pending_manual_action["action_id"])
            tgt = self.pending_manual_action.get("target_id")
            args = (str(tgt),) if isinstance(tgt, str) and tgt else ()
            return self._run_vm_action(raw, act_id, args, force_auto_roll=True)
        if sub == "submit":
            if self.pending_manual_action is None:
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=("No pending manual-roll action.",),
                )
            total_val: int | None = None
            if len(tokens) >= 3:
                try:
                    total_val = int(tokens[2])
                except ValueError:
                    return self._make_turn_result(
                        raw=raw,
                        category="meta",
                        lines=(f"Expected integer roll total, got '{tokens[2]}'.",),
                        error="Invalid roll total",
                    )
            return self.submit_manual_roll_total(total_val, raw=raw)
        if sub == "cancel":
            self.pending_manual_action = None
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("Cleared pending manual-roll prompt.",),
            )
        state_lbl = "ON" if self.manual_roll_mode else "OFF"
        return self._make_turn_result(
            raw=raw,
            category="meta",
            lines=(f"Manual-roll mode: {state_lbl}",),
        )

    def submit_manual_roll_total(
        self,
        total: int | None = None,
        *,
        raw: str = "manual-roll submit",
    ) -> MudTurnResult:
        """Resolve a paused manual-roll prompt using submitted tabletop dice context."""
        if self.pending_manual_action is None:
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("No pending manual-roll action.",),
            )
        act_id = str(self.pending_manual_action["action_id"])
        tgt = self.pending_manual_action.get("target_id")
        args = (str(tgt),) if isinstance(tgt, str) and tgt else ()
        res = self._run_vm_action(
            raw,
            act_id,
            args,
            force_auto_roll=(total is None),
            manual_roll_total=total,
        )
        if total is not None and not res.error:
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Manual roll submitted (tabletop total={total}).", *res.output_lines),
            )
        return res

    def resolve_reaction(
        self,
        raw: str,
        choice: str,
        *,
        seat_id: str | None = None,
        actor_entity_id: str | None = None,
    ) -> MudTurnResult:
        """Resolve the currently open reaction window via reaction id, decline, or timeout."""
        _ = seat_id
        respondent_eid = actor_entity_id or self.active_entity_id
        window = self.state.pending_reaction
        if window is None:
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=("No active reaction window pending.",),
            )
        ctx = self.pending_reaction_context or {}
        act_id = str(ctx.get("action_id", window.pending_action_id))
        act = self.ruleset.actions.get(act_id)
        act_label = act.label if act is not None else act_id
        raw_tgt = ctx.get("target_id")
        target_id = str(raw_tgt) if isinstance(raw_tgt, str) and raw_tgt else None
        raw_pc_before = ctx.get("pc_before")
        pc_before = (
            {str(k): int(v) for k, v in raw_pc_before.items()}
            if isinstance(raw_pc_before, Mapping)
            else dict(self.state.entities[self.active_entity_id].pools)
        )
        raw_tgt_before = ctx.get("tgt_before")
        tgt_before = (
            {str(k): int(v) for k, v in raw_tgt_before.items()}
            if isinstance(raw_tgt_before, Mapping)
            else None
        )

        norm_choice = choice.strip()
        timed_out = norm_choice.lower() == "timeout"
        responses: tuple[tuple[str, str | None], ...] = ()
        if not timed_out:
            resp_id = (
                None if norm_choice.lower() in {"decline", "pass", "none", ""} else norm_choice
            )
            responses = ((respondent_eid, resp_id),)

        try:
            res = resolve_pending_reaction(
                self.ruleset,
                self.state,
                responses=responses,
                timed_out=timed_out,
            )
        except (ValueError, KeyError, PermissionError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Reaction failed: {exc}",),
                error=str(exc),
            )

        self._append_events(res.events, res.state)
        if res.status == "pending_reaction":
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(
                    f"Reaction recorded ({norm_choice or 'decline'}) for {respondent_eid}; "
                    "waiting on remaining respondent(s).",
                ),
            )
        self.pending_reaction_context = None
        if res.status == "manual_roll_required":
            mech = self.ruleset.resolutions.get(act.resolution_id or "") if act else None
            formula_desc = (
                mech.randomizer.formula
                if mech is not None
                else (act.resolution_id if act else act_id)
            )
            mod_desc = mech.modifier_formula if mech is not None else "0"
            tgt_desc = mech.target_formula if mech is not None else "none"
            self.pending_manual_action = {
                "actor_id": window.actor_id,
                "action_id": act_id,
                "target_id": target_id,
                "resolution_id": act.resolution_id if act else None,
                "formula": formula_desc or "dice",
                "modifier_formula": mod_desc,
                "target_formula": tgt_desc,
            }
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(
                    f"Reaction resolved ({norm_choice or 'decline'}); manual roll required "
                    f"for '{act_label}' ({act_id}): roll {formula_desc}.",
                ),
            )
        lines = [f"Reaction resolved ({norm_choice or 'decline'}) -> '{act_label}' ({act_id})"]
        if res.roll_result is not None:
            tier_txt = res.roll_result.tier_label or res.roll_result.tier_id or "resolved"
            lines.append(f"Roll: {res.roll_result.breakdown} -> {tier_txt}")
            flavor = self._narrate_action_result(act_id, res.roll_result.tier_id)
            if flavor:
                lines.append(flavor)
        if target_id is not None and tgt_before is not None and target_id != self.active_entity_id:
            tgt_delta = self._format_pool_changes(target_id, tgt_before)
            if tgt_delta:
                lines.append(tgt_delta)
        pc_delta = self._format_pool_changes(self.active_entity_id, pc_before)
        if pc_delta:
            lines.append(pc_delta)
        lines.extend(self._evaluate_world_progress())
        if target_id is not None:
            lines.extend(self._execute_npc_counter_attack(target_id))
        return self._make_turn_result(raw=raw, category="vm_action", lines=lines)

    def _handle_reactions_cmd(self, raw: str, tokens: list[str]) -> MudTurnResult:
        sub = tokens[1].lower() if len(tokens) > 1 else "status"
        if sub in {"on", "enable", "true"}:
            self.interactive_reactions_enabled = True
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("Interactive reaction windows enabled.",),
            )
        if sub in {"off", "disable", "false"}:
            self.interactive_reactions_enabled = False
            if self.state.pending_reaction is not None:
                return self.resolve_reaction(raw, "decline")
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=("Interactive reaction windows disabled (auto-bypassed).",),
            )
        lbl = "ON" if self.interactive_reactions_enabled else "OFF"
        return self._make_turn_result(
            raw=raw,
            category="meta",
            lines=(f"Interactive reaction windows: {lbl}",),
        )

    def _handle_outfit_cmd(self, raw: str, tokens: list[str]) -> MudTurnResult:
        inv = self.state.entity_inventories.get(self.active_entity_id)
        if inv is None:
            return self._make_turn_result(
                raw=raw, category="inventory", lines=("No inventory found.",)
            )
        sub = tokens[1].lower() if len(tokens) > 1 else "list"
        if sub == "list":
            presets = sorted(inv.outfit_presets.values(), key=lambda p: p.preset_id)
            desc = ", ".join(f"{p.preset_id} ({p.label})" for p in presets) or "none saved"
            return self._make_turn_result(
                raw=raw, category="inventory", lines=(f"Outfit presets: {desc}",)
            )
        if sub == "save" and len(tokens) >= 3:
            preset_id = tokens[2]
            label = " ".join(tokens[3:]) or preset_id
            next_inv = save_outfit_preset(inv, preset_id, label)
            self._emit_inventory_equipped(next_inv)
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"Saved outfit preset '{preset_id}' ({label}).",),
            )
        if sub in {"wear", "apply"} and len(tokens) >= 3:
            preset_id = tokens[2]
            try:
                next_inv, cost = apply_outfit_preset(
                    inv,
                    preset_id,
                    in_structured_combat=(self.state.flow.mode == "round_initiative"),
                )
            except (KeyError, ValueError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw, category="inventory", lines=(str(exc),), error=str(exc)
                )
            self._emit_inventory_equipped(next_inv)
            return self._make_turn_result(
                raw=raw,
                category="inventory",
                lines=(f"Applied outfit preset '{preset_id}' (action cost={cost}).",),
            )
        return self._make_turn_result(
            raw=raw,
            category="inventory",
            lines=(
                "Usage: outfit list | outfit save <preset_id> [label] | outfit wear <preset_id>",
            ),
        )

    def _handle_form_cmd(self, raw: str, tokens: list[str], seat_id: str) -> MudTurnResult:
        sub = tokens[1].lower() if len(tokens) > 1 else "list"
        if sub == "list":
            avail = list_available_forms(self.ruleset, self.state.entities[self.active_entity_id])
            if not avail and self.ruleset.forms:
                avail = tuple(self.ruleset.forms[k] for k in sorted(self.ruleset.forms))
            cur = self.state.entities[self.active_entity_id].active_form
            cur_id = cur.form_id if cur is not None else "base"
            names = ", ".join(f"{f.form_id} ({f.label})" for f in avail) or "none declared"
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Active form: {cur_id}", f"Available forms: {names}"),
            )
        if sub == "shift" and len(tokens) >= 3:
            fid = tokens[2]
            try:
                res = shift_into_form(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    fid,
                    actor_seat_id=seat_id,
                )
            except (KeyError, ValueError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="vm_action",
                    lines=(f"Form shift failed: {exc}",),
                    error=str(exc),
                )
            self._append_events(res.events, res.state)
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Shifted into form '{fid}'.",),
            )
        if sub == "revert":
            try:
                res = revert_form(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    actor_seat_id=seat_id,
                )
            except (KeyError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="vm_action",
                    lines=(f"Form revert failed: {exc}",),
                    error=str(exc),
                )
            self._append_events(res.events, res.state)
            return self._make_turn_result(
                raw=raw,
                category="vm_action",
                lines=(f"Reverted from form '{res.previous_form_id or 'none'}'.",),
            )
        return self._make_turn_result(
            raw=raw,
            category="vm_action",
            lines=("Usage: form list | form shift <form_id> | form revert",),
        )

    def _handle_covert(
        self,
        raw: str,
        verb: str,
        args: tuple[str, ...],
        seat_id: str,
        seat_role: SeatRole = "player",
    ) -> MudTurnResult:
        is_gm_approved = seat_role in {"host", "gm", "co_gm"}
        if verb == "hide":
            if not is_pillar_active(self.ruleset, "stealth"):
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("Stealth pillar is dormant in the active ruleset.",),
                )
            obs_id = (
                self._resolve_entity_token(args[0]) if args else None
            ) or _default_observer_for_room(
                self.state, self._current_room(), self.entity_rooms, self.active_entity_id
            )
            if obs_id is None:
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("No observers present to hide from.",),
                )
            try:
                res = set_awareness_level(
                    self.ruleset,
                    self.state,
                    obs_id,
                    self.active_entity_id,
                    "unaware",
                    actor_seat_id=seat_id,
                    gm_approved=is_gm_approved,
                )
            except (KeyError, ValueError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Hide failed: {exc}",),
                    error=str(exc),
                )
            self._append_events(res.events, res.state)
            return self._make_turn_result(
                raw=raw,
                category="covert",
                lines=(f"Stealth updated: {obs_id} awareness of you is '{res.awareness_level}'.",),
            )

        if verb == "sneak":
            if not is_pillar_active(self.ruleset, "stealth"):
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("Stealth pillar is dormant in the active ruleset.",),
                )
            if args:
                move_res = self._handle_movement(raw, "go", (args[0],))
                if move_res.error:
                    return move_res
                lines = list(move_res.output_lines)
            else:
                lines = []
            obs_id = _default_observer_for_room(
                self.state, self._current_room(), self.entity_rooms, self.active_entity_id
            )
            if obs_id is not None:
                try:
                    res = set_awareness_level(
                        self.ruleset,
                        self.state,
                        obs_id,
                        self.active_entity_id,
                        "unaware",
                        actor_seat_id=seat_id,
                        gm_approved=is_gm_approved,
                    )
                except (KeyError, ValueError, PermissionError) as exc:
                    return self._make_turn_result(
                        raw=raw,
                        category="covert",
                        lines=(f"Sneak failed: {exc}",),
                        error=str(exc),
                    )
                self._append_events(res.events, res.state)
                lines.insert(
                    0,
                    f"Moved quietly ({obs_id} awareness={res.awareness_level}).",
                )
            return self._make_turn_result(raw=raw, category="covert", lines=lines or ["Sneaking."])

        if verb in {"steal", "plant"}:
            if not is_pillar_active(self.ruleset, "theft"):
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("Theft pillar is dormant in the active ruleset.",),
                )
            cleaned = [a for a in args if a.lower() not in {"from", "on", "to"}]
            if len(cleaned) < 2:
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Usage: {verb} <item_id> <target_entity>",),
                    error="Missing arguments",
                )
            item_id = cleaned[0]
            target_eid = self._resolve_entity_token(cleaned[1])
            if target_eid is None:
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Unknown entity '{cleaned[1]}'.",),
                    error=f"Unknown entity '{cleaned[1]}'",
                )
            src = target_eid if verb == "steal" else self.active_entity_id
            dst = self.active_entity_id if verb == "steal" else target_eid
            prov = "stolen" if verb == "steal" else "planted"
            try:
                res = transfer_scene_item(
                    self.ruleset,
                    self.state,
                    src,
                    dst,
                    item_id,
                    provenance_state=prov,
                    actor_seat_id=seat_id,
                    gm_approved=is_gm_approved,
                )
            except (KeyError, ValueError, PermissionError) as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"{verb.title()} failed: {exc}",),
                    error=str(exc),
                )
            self._append_events(res.events, res.state)
            progress_notes = self._evaluate_world_progress()
            return self._make_turn_result(
                raw=raw,
                category="covert",
                lines=(
                    f"Transferred '{item_id}' ({prov}) {src} -> {dst}.",
                    *progress_notes,
                ),
            )

        if verb == "disguise":
            if not is_pillar_active(self.ruleset, "disguise"):
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("Disguise pillar is dormant in the active ruleset.",),
                )
            sub = args[0].lower() if args else "list"
            if sub == "list":
                presets = list_disguise_presets(self.state, self.active_entity_id)
                desc = ", ".join(f"{p.preset_id} ({p.presented_name})" for p in presets) or "none"
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Saved disguise slots: {desc}",),
                )
            if sub == "save" and len(args) >= 4:
                preset_id = args[1]
                alias_id = args[2]
                dur: int | None = None
                name_parts: list[str] = []
                idx = 3
                while idx < len(args):
                    if args[idx] == "--duration" and idx + 1 < len(args):
                        try:
                            dur = max(1, int(args[idx + 1]))
                        except ValueError:
                            return self._make_turn_result(
                                raw=raw,
                                category="covert",
                                lines=(f"Invalid disguise duration '{args[idx + 1]}'.",),
                                error="Invalid duration",
                            )
                        idx += 2
                        continue
                    name_parts.append(args[idx])
                    idx += 1
                presented_name = " ".join(name_parts) or alias_id
                preset = DisguisePreset(
                    preset_id=preset_id,
                    label=presented_name,
                    alias_id=alias_id,
                    presented_name=presented_name,
                    don_duration_seconds=dur,
                )
                res = save_disguise_preset(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    preset,
                    actor_seat_id=seat_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Saved disguise slot '{preset_id}' as '{presented_name}'.",),
                )
            if sub == "don" and len(args) >= 2:
                preset_id = args[1]
                now_flag = "--now" in args
                try:
                    res = don_disguise_preset(
                        self.ruleset,
                        self.state,
                        self.active_entity_id,
                        preset_id,
                        actor_seat_id=seat_id,
                        immediate=now_flag,
                        propose_time_skip=not now_flag,
                        required_voter_seat_ids=(seat_id,),
                        room_id=self._current_room().room_id,
                    )
                except (KeyError, ValueError, PermissionError) as exc:
                    return self._make_turn_result(
                        raw=raw,
                        category="covert",
                        lines=(f"Disguise don failed: {exc}",),
                        error=str(exc),
                    )
                self._append_events(res.events, res.state)
                if res.active_disguise is not None:
                    return self._make_turn_result(
                        raw=raw,
                        category="covert",
                        lines=(
                            f"Donned disguise '{preset_id}' "
                            f"(presented={res.active_disguise.presented_name}).",
                        ),
                    )
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(
                        f"Started timed disguise prep for '{preset_id}' with time-skip proposal.",
                    ),
                )
            if sub == "apply" and len(args) >= 3:
                alias_id = args[1]
                presented = " ".join(args[2:])
                res = apply_disguise(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    alias_id,
                    presented,
                    actor_seat_id=seat_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=(f"Equipped disguise '{presented}' ({alias_id}).",),
                )
            if sub in {"remove", "blow", "clear", "off"}:
                res = blow_disguise(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    actor_seat_id=seat_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="covert",
                    lines=("Cleared active disguise overlay.",),
                )
            return self._make_turn_result(
                raw=raw,
                category="covert",
                lines=(
                    "Usage: disguise list | save <slot> <alias> <name> [--duration <s>] "
                    "| don <slot> [--now] | apply <alias> <name> | remove",
                ),
            )

        return self._make_turn_result(
            raw=raw, category="covert", lines=("Unsupported covert cmd.",)
        )

    def _handle_time_control(
        self,
        raw: str,
        verb: str,
        args: tuple[str, ...],
        seat_id: str,
        seat_role: SeatRole,
    ) -> MudTurnResult:
        if verb == "wait":
            secs = 60
            if args:
                try:
                    secs = int(args[0])
                except ValueError:
                    return self._make_turn_result(
                        raw=raw,
                        category="time_control",
                        lines=(f"Expected integer seconds for wait, got '{args[0]}'.",),
                        error="Invalid wait seconds",
                    )
            res = advance_world_time(
                self.ruleset,
                self.state,
                secs,
                actor_seat_id=seat_id,
                reason="cli_wait",
            )
            self._append_events(res.events, res.state)
            completed_names = ", ".join(a.label for a in res.completed_activities)
            msg = f"World time +{secs}s (total {self.state.elapsed_world_seconds}s)."
            lines = [msg]
            if completed_names:
                lines.append(f"Completed timed activities: {completed_names}")
            return self._make_turn_result(raw=raw, category="time_control", lines=lines)

        sub = args[0].lower() if args else "status"
        try:
            if sub == "status":
                prop = self.state.pending_time_skip
                lines = [f"World clock: {self.state.elapsed_world_seconds}s"]
                if prop is not None:
                    lines.append(
                        f"Pending time skip '{prop.label}' ({prop.duration_seconds}s, "
                        f"status={prop.status}, votes={dict(prop.votes)})"
                    )
                else:
                    lines.append("Pending time skip: none")
                if self.state.active_timed_activities:
                    tasks = ", ".join(
                        f"{act.activity_id}({act.remaining_seconds}s:{act.status})"
                        for act in self.state.active_timed_activities.values()
                    )
                    lines.append(f"Active timed tasks: {tasks}")
                return self._make_turn_result(raw=raw, category="time_control", lines=lines)

            if sub == "propose" and len(args) >= 2:
                dur = int(args[1])
                lbl = " ".join(args[2:]) or f"Time skip ({dur}s)"
                res = propose_time_skip(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    lbl,
                    dur,
                    proposer_seat_id=seat_id,
                    required_voter_seat_ids=(seat_id,),
                    auto_commit_if_solo=False,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(f"Proposed time skip '{lbl}' ({dur}s). Vote with `timeskip vote`.",),
                )

            if sub == "vote" and len(args) >= 2:
                choice_raw = args[1].lower()
                if choice_raw not in {"approve", "hold_act_first", "keep_exploring"}:
                    raise ValueError("Vote must be approve, hold_act_first, or keep_exploring.")
                voter = seat_id
                res = vote_on_time_skip(
                    self.ruleset,
                    self.state,
                    voter,
                    cast(TimeSkipVoteChoice, choice_raw),
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(
                        f"Vote '{choice_raw}' recorded for '{voter}'. "
                        f"World clock={self.state.elapsed_world_seconds}s",
                    ),
                )

            if sub == "schedule" and len(args) >= 2:
                lbl = " ".join(args[1:])
                res = schedule_concurrent_activity(
                    self.ruleset,
                    self.state,
                    self.active_entity_id,
                    lbl,
                    actor_seat_id=seat_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(f"Scheduled concurrent activity: '{lbl}'.",),
                )

            if sub == "gm" and len(args) >= 2:
                dur = int(args[1])
                lbl = " ".join(args[2:]) or "GM Time Skip"
                res = gm_trigger_time_skip(
                    self.ruleset,
                    self.state,
                    dur,
                    label=lbl,
                    gm_seat_id=seat_id,
                    seat_role=seat_role,
                    proposer_entity_id=self.active_entity_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(
                        f"GM triggered time skip '{lbl}' (+{dur}s). "
                        f"World clock={self.state.elapsed_world_seconds}s",
                    ),
                )

            if sub == "interrupt" and len(args) >= 2:
                if seat_role not in {"host", "gm", "co_gm"}:
                    raise PermissionError("Only Host/GM/Co-GM can interrupt a time skip.")
                elapsed = int(args[1])
                reason = " ".join(args[2:]) or "interrupted"
                res = interrupt_time_skip(
                    self.ruleset,
                    self.state,
                    elapsed,
                    reason=reason,
                    actor_seat_id=seat_id,
                )
                self._append_events(res.events, res.state)
                return self._make_turn_result(
                    raw=raw,
                    category="time_control",
                    lines=(
                        f"Time skip interrupted after {elapsed}s ({reason}). "
                        f"World clock={self.state.elapsed_world_seconds}s",
                    ),
                )
        except (ValueError, PermissionError) as exc:
            return self._make_turn_result(
                raw=raw,
                category="time_control",
                lines=(f"Time-skip error: {exc}",),
                error=str(exc),
            )

        return self._make_turn_result(
            raw=raw,
            category="time_control",
            lines=(
                "Usage: timeskip status | propose <s> [lbl] | "
                "vote <approve|hold_act_first|keep_exploring> | schedule <lbl> | "
                "gm <s> | interrupt <elapsed_s> [reason]",
            ),
        )

    def _handle_flow_cmd(self, raw: str, tokens: list[str]) -> MudTurnResult:
        sub = tokens[1].lower() if len(tokens) > 1 else "status"
        tick_notes: list[str] = []
        if sub == "start":
            ctxs = {
                eid: compute_entity_view(self.ruleset, ent).to_eval_context()
                for eid, ent in sorted(self.state.entities.items())
                if not _is_internal_entity(eid)
            }
            rng = DeterministicRngStream(
                seed=f"{self.campaign.scene_seed}:init:{self.state.event_seq}",
                stream_name="initiative",
            )
            next_flow = start_round_initiative(self.ruleset, ctxs, rng)
        elif sub in {"next", "advance"}:
            next_flow = advance_turn(self.state.flow)
            tick_notes = self._tick_turn_durations(actor_seat_id=self.active_seat_id)
        elif sub == "delay":
            target = tokens[2] if len(tokens) >= 3 else self.active_entity_id
            next_flow = delay_turn(self.state.flow, target)
        elif tokens[0].lower() == "spotlight" and len(tokens) >= 2:
            participants = tuple(
                eid for eid in sorted(self.state.entities) if not _is_internal_entity(eid)
            )
            next_flow = handoff_spotlight(self.state.flow, tokens[1], participants)
        else:
            f = self.state.flow
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=(
                    f"Flow mode={f.mode}, round={f.round_number}, active={f.active_entity_id}, "
                    f"order={list(f.turn_order)}",
                ),
            )

        evt = VmEvent(
            event_id=self._next_event_id(),
            event_type="FLOW_UPDATED",
            actor_id=self.active_entity_id,
            payload={"flow": next_flow.model_dump(mode="json")},
        )
        next_state = self._apply_new_event(evt)
        _ = next_state
        f = self.state.flow
        return self._make_turn_result(
            raw=raw,
            category="meta",
            lines=(
                f"Flow updated: mode={f.mode}, round={f.round_number}, active={f.active_entity_id}",
                *tick_notes,
            ),
        )

    def execute_command(
        self,
        raw_line: str,
        *,
        seat_id: str | None = None,
        seat_role: SeatRole | None = None,
    ) -> MudTurnResult:
        """Parse and deterministically execute one Terminal MUD command."""
        raw = raw_line.strip()
        self.last_interacted_prop_id = None
        self.last_talked_topic = None
        eff_seat = seat_id or self.active_seat_id
        eff_role: SeatRole = seat_role or self.active_seat_role
        if not raw:
            return self._make_turn_result(
                raw=raw_line,
                category="meta",
                lines=("Type 'help' for commands or 'look' to inspect the room.",),
            )

        tokens = raw.split()
        cmd_word = tokens[0].lower().lstrip("/")
        if not cmd_word and len(tokens) == 1:
            return self._make_turn_result(
                raw=raw_line,
                category="meta",
                lines=("Type 'help' for commands or 'look' to inspect the room.",),
            )

        # Handle CLI-specific extension verbs directly before general MUD routing
        if cmd_word in {"manual-roll", "manual_roll"}:
            return self._handle_manual_roll_cmd(raw, tokens)
        if cmd_word in {"reactions", "reaction"}:
            return self._handle_reactions_cmd(raw, tokens)
        if cmd_word == "react":
            choice = tokens[1] if len(tokens) > 1 else "decline"
            return self.resolve_reaction(raw, choice, seat_id=eff_seat)
        if cmd_word == "outfit":
            return self._handle_outfit_cmd(raw, tokens)
        if cmd_word == "form":
            return self._handle_form_cmd(raw, tokens, eff_seat)
        if cmd_word in {"turn", "spotlight"}:
            return self._handle_flow_cmd(raw, tokens)
        if cmd_word == "actions":
            act_parts: list[str] = []
            for aid, act in sorted(self.ruleset.actions.items()):
                unlocked, _ = self._is_action_unlocked(aid)
                if not unlocked:
                    req = self.adventure.action_unlock_requirements[aid]
                    hint = req.unlock_hint or "requires discovery"
                    act_parts.append(f"{aid} ({act.label}) [LOCKED: {hint}]")
                else:
                    act_parts.append(f"{aid} ({act.label})")
            acts = ", ".join(act_parts)
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=(f"Ruleset actions: {acts or 'none'}",),
            )
        if cmd_word == "clocks":
            clks = ", ".join(f"{k}={v}" for k, v in sorted(self.state.clocks.items())) or "none"
            return self._make_turn_result(
                raw=raw, category="meta", lines=(f"Scene clocks: {clks}",)
            )
        if cmd_word == "time":
            return self._handle_time_control(raw, "timeskip", ("status",), eff_seat, eff_role)

        if cmd_word in {"briefing", "intro"}:
            return self._handle_briefing(raw)
        if cmd_word in {"quest", "journal"}:
            return self._handle_quest(raw)
        if cmd_word == "hint":
            return self._handle_hint(raw)
        if cmd_word in {"talk", "speak"}:
            rem = list(tokens[1:])
            if rem and rem[0].lower() in {"to", "with"}:
                rem = rem[1:]
            tgt_tok: str | None = None
            topic_str = ""
            if rem:
                lower_rem = [w.lower() for w in rem]
                if "about" in lower_rem:
                    idx = lower_rem.index("about")
                    tgt_tok = " ".join(rem[:idx]).strip() or None
                    topic_str = " ".join(rem[idx + 1 :]).strip()
                else:
                    tgt_tok = rem[0]
                    topic_str = " ".join(rem[1:]).strip()
            return self._handle_dialogue(raw, tgt_tok, topic_str)
        if cmd_word in {"take", "get", "grab", "loot", "pick"}:
            return self._handle_take(raw, tokens[1:])
        if cmd_word == "drop":
            return self._handle_drop(raw, tokens[1:])
        if cmd_word in {"equip", "wield", "ready"}:
            return self._handle_equip(raw, tokens[1:])
        if cmd_word in {"unequip", "stow"}:
            return self._handle_unequip(raw, tokens[1:])
        if cmd_word in {"wear", "don"}:
            return self._handle_wear(raw, tokens[1:])
        if cmd_word in {"doff", "remove"}:
            return self._handle_doff(raw, tokens[1:])
        if cmd_word in {"gear", "loadout", "equipment"}:
            return self._handle_gear(raw)
        if cmd_word == "unlock":
            return self._handle_unlock(raw, tokens[1:])
        if cmd_word in {"rest", "recover", "camp"}:
            return self._handle_rest(raw, eff_seat, tokens[1:])
        if cmd_word == "prepare":
            return self._handle_prepare_cmd(raw, tokens, eff_seat)
        if cmd_word in {"search", "investigate", "open"}:
            room = self._current_room()
            rem_tok = " ".join(
                w for w in tokens[1:] if w.lower() not in {"the", "a", "an", "for", "at"}
            ).strip()
            if rem_tok:
                prop = self._find_prop_in_room(rem_tok, room)
                if prop is not None:
                    return self._interact_prop(raw, prop)
            else:
                unsearched = [
                    p for p in room.props if not (p.one_time and p.prop_id in self.searched_props)
                ]
                if len(unsearched) == 1:
                    return self._interact_prop(raw, unsearched[0])
                lines: list[str] = []
                for p in unsearched:
                    if p.check_action_id is None:
                        res_p = self._interact_prop(raw, p)
                        lines.extend(res_p.output_lines)
                if lines:
                    return self._make_turn_result(raw=raw, category="observation", lines=lines)
            if cmd_word in {"investigate", "open"}:
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"Nothing matching '{rem_tok or cmd_word}' to interact with here.",),
                )
        if cmd_word in {"examine", "inspect", "read", "study"} and len(tokens) >= 2:
            room = self._current_room()
            rem_tok = " ".join(tokens[1:]).strip()
            prop = self._find_prop_in_room(rem_tok, room)
            if prop is not None:
                extra = (
                    f"Use `search {prop.prop_id}` to attempt check '{prop.check_action_id}'."
                    if prop.check_action_id
                    else f"Use `search {prop.prop_id}` to search carefully."
                )
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"{prop.name} ({prop.prop_id}): {prop.examine_text}", extra),
                )
            pc_inv = self.state.entity_inventories.get(self.active_entity_id)
            room_items = [
                iid for iid, rm_id in self.item_locations.items() if rm_id == room.room_id
            ]
            cand_items = set(room_items)
            if pc_inv is not None:
                cand_items.update(pc_inv.items)
            matched_item = self._find_item_in_map(rem_tok, cand_items)
            if matched_item is not None and matched_item in self._item_specs:
                spec = self._item_specs[matched_item]
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"{spec.name} ({spec.item_id}): {spec.description}",),
                )
        if self.adventure_outcome == "defeat" and cmd_word not in {
            "look",
            "l",
            "sheet",
            "stats",
            "status",
            "journal",
            "help",
            "?",
            "inventory",
            "inv",
            "i",
            "quest",
            "quests",
            "rewind",
            "checkpoint",
            "checkpoints",
            "history",
        }:
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=(
                    "The adventure has ended in defeat. "
                    "Use `rewind <seq>` or restart the campaign.",
                ),
                error="adventure_defeated",
            )

        if cmd_word == "use" and len(tokens) >= 2:
            pc_inv = self.state.entity_inventories.get(self.active_entity_id)
            full_tok = " ".join(tokens[1:])
            tok = tokens[1]
            if pc_inv is not None:
                inv_match = self._find_item_in_map(full_tok, pc_inv.items)
                if inv_match is None:
                    inv_match = self._find_item_in_map(tok, pc_inv.items)
                if (
                    inv_match is not None
                    and full_tok not in self.ruleset.actions
                    and tok not in self.ruleset.actions
                ):
                    return self._use_item(raw, inv_match, eff_seat)
            room = self._current_room()
            prop = self._find_prop_in_room(" ".join(tokens[1:]), room)
            if prop is None:
                prop = self._find_prop_in_room(tok, room)
            if prop is not None and tok not in self.ruleset.actions:
                return self._interact_prop(raw, prop)

        parsed = parse_mud_command(
            raw,
            action_verbs=tuple(sorted(self.ruleset.actions)),
        )

        if parsed.category == "movement":
            return self._handle_movement(raw, parsed.verb, parsed.args)

        if parsed.category == "observation":
            if parsed.verb in {"look", "l"} and not parsed.target_token:
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=self._render_room_lines(),
                )
            if parsed.verb in {"search"}:
                room = self._current_room()
                notices = len(self.state.pending_missing_notices)
                props_txt = (
                    ", ".join(f"{p.name} ({p.prop_id})" for p in room.props)
                    if room.props
                    else (", ".join(room.prop_notes) or "no hidden latches")
                )
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(
                        f"Searched {room.name}: {props_txt}.",
                        f"Pending covert notices: {notices}.",
                    ),
                )
            tgt = self._resolve_entity_token(parsed.target_token or "")
            if tgt is None:
                return self._make_turn_result(
                    raw=raw,
                    category="observation",
                    lines=(f"You inspect '{parsed.target_token}' carefully.",),
                )
            perceived = resolve_perceived_identity(
                self.ruleset,
                self.state,
                tgt,
                observer_id=self.active_entity_id,
            )
            obs_lines = [
                f"{perceived.perceived_name} ({tgt}) — tags={list(perceived.presented_tags)}"
            ]
            npc_spec = self._npc_specs.get(tgt)
            if npc_spec is not None:
                desc = (
                    npc_spec.defeated_description
                    if tgt in self.defeated_npcs and npc_spec.defeated_description
                    else npc_spec.description
                )
                obs_lines.append(desc)
            return self._make_turn_result(
                raw=raw,
                category="observation",
                lines=obs_lines,
            )

        if parsed.category == "inventory":
            inv = self.state.entity_inventories.get(self.active_entity_id)
            if inv is None or not inv.items:
                return self._make_turn_result(
                    raw=raw,
                    category="inventory",
                    lines=("Inventory is empty.",),
                )
            item_lines = [
                f"- {item.name} ({item.item_id}) [prov={item.provenance_state}, "
                f"access={item.slot_accessibility}]"
                for item in sorted(inv.items.values(), key=lambda it: it.item_id)
            ]
            return self._make_turn_result(raw=raw, category="inventory", lines=item_lines)

        if parsed.category == "covert":
            return self._handle_covert(raw, parsed.verb, parsed.args, eff_seat, eff_role)

        if parsed.category == "time_control":
            return self._handle_time_control(raw, parsed.verb, parsed.args, eff_seat, eff_role)

        if parsed.category == "vm_action" or parsed.category == "custom_command":
            action_tok = parsed.args[0] if parsed.verb == "use" and parsed.args else parsed.verb
            rem_args = parsed.args[1:] if (parsed.verb == "use" and parsed.args) else parsed.args
            return self._run_vm_action(raw, action_tok, rem_args)

        if parsed.category == "roll":
            self._manual_roll_counter += 1
            rng = DeterministicRngStream(
                seed=f"{self.campaign.scene_seed}:cli_roll:{self._manual_roll_counter}",
                stream_name="cli_dice",
            )
            if parsed.verb == "flip":
                cnt = parsed.args[0] if parsed.args else "1"
                spec = RandomizerSpec(kind="coin_flip", pool_size_formula=cnt)
            else:
                formula = parsed.args[0] if parsed.args else "1d6"
                spec = RandomizerSpec(kind="dice_formula", formula=formula)
            try:
                roll_res, _ = resolve_randomizer(spec, rng, {})
            except ValueError as exc:
                return self._make_turn_result(
                    raw=raw,
                    category="roll",
                    lines=(f"Roll error: {exc}",),
                    error=str(exc),
                )
            return self._make_turn_result(
                raw=raw,
                category="roll",
                lines=(f"Rolled: {roll_res.breakdown}",),
            )

        if parsed.category == "meta":
            if parsed.verb in {"help", "?"}:
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(
                        "Exploration: briefing, quest, hint, look, examine <obj>, search [prop], "
                        "talk/ask <npc> [about <topic>], take/drop <item>, unlock [dir], rest",
                        "Ruleset & World: n/s/e/w/u/d, actions, use <item|prop|action> [target], "
                        "sheet [set prop|pool <id> <val>], clocks, inv, roll <expr>",
                        "Covert & Flow: hide|sneak|steal|plant|disguise, form, turn|spotlight, "
                        "timeskip|wait, manual-roll, say|whisper|shout|act, quit",
                    ),
                )
            if parsed.verb == "sheet":
                return self._handle_sheet(raw, parsed.args, eff_seat)
            if parsed.verb in {"status", "who"}:
                ent = self.state.entities[self.active_entity_id]
                rm = self._current_room()
                return self._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(
                        f"Campaign={self.campaign.campaign_id} "
                        f"Adventure={self.adventure.module_id} "
                        f"Ruleset={self.ruleset.manifest.package_id} "
                        f"Room={rm.room_id} [Z{rm.floor_index}] "
                        f"WorldTime={self.state.elapsed_world_seconds}s Seq={self.state.event_seq} "
                        f"Actor={ent.name} Outcome={self.adventure_outcome}",
                    ),
                )
            return self._make_turn_result(
                raw=raw,
                category="meta",
                lines=(f"{parsed.verb}: active in Phase 2.5 preview.",),
            )

        if parsed.category == "communication":
            if parsed.verb == "ask":
                return self._handle_dialogue(
                    raw,
                    parsed.target_token,
                    parsed.args[0] if parsed.args else "",
                )
            actor = self.state.entities[self.active_entity_id]
            clean = parsed.speech.clean_text if parsed.speech is not None else raw
            if parsed.verb == "shout":
                res = resolve_shout_propagation(
                    actor.name,
                    clean,
                    self._current_room().room_id,
                    self._room_topology_edges(),
                )
                lines = [res.room_text]
                for rm_id, bleed in sorted(res.adjacent_bleed.items()):
                    lines.append(f"[{rm_id}] {bleed}")
                return self._make_turn_result(raw=raw, category="communication", lines=lines)
            if parsed.verb == "whisper":
                target_id = (
                    self._resolve_entity_token(parsed.target_token or "")
                    or _default_observer_for_room(
                        self.state, self._current_room(), self.entity_rooms, self.active_entity_id
                    )
                    or self.active_entity_id
                )
                tgt_name = self.state.entities[target_id].name
                deliveries = resolve_whisper_eavesdrop(
                    self.active_entity_id,
                    actor.name,
                    target_id,
                    tgt_name,
                    clean,
                    listeners=(),
                )
                return self._make_turn_result(
                    raw=raw,
                    category="communication",
                    lines=tuple(d.rendered_text for d in deliveries[:1])
                    or (f"{actor.name} whispers quietly to {tgt_name}.",),
                )
            return self._make_turn_result(
                raw=raw,
                category="communication",
                lines=(f'{actor.name} ({parsed.verb}): "{clean}"',),
            )

        if parsed.category == "emote":
            actor = self.state.entities[self.active_entity_id]
            beats = parsed.pose_beats
            if not beats:
                beats, _, _ = parse_mixed_pose(raw)
            rendered = render_mixed_pose(
                self.active_entity_id,
                actor.name,
                beats,
                entity_names={eid: e.name for eid, e in self.state.entities.items()},
            )
            return self._make_turn_result(raw=raw, category="emote", lines=(rendered.to_room,))

        if parsed.category == "social_emote" and parsed.verb in BUILTIN_EMOTES:
            actor = self.state.entities[self.active_entity_id]
            spec = BUILTIN_EMOTES[parsed.verb]
            tgt_id = (
                self._resolve_entity_token(parsed.target_token or "")
                if parsed.target_token
                else None
            )
            tgt_name = self.state.entities[tgt_id].name if tgt_id is not None else None
            perspectives = render_emote(
                spec,
                actor.name,
                target_name=tgt_name,
                adverb=parsed.adverb,
                speech=parsed.speech.clean_text if parsed.speech is not None else None,
            )
            return self._make_turn_result(
                raw=raw,
                category="social_emote",
                lines=(perspectives.to_room,),
            )

        # Fallback: record non-mutating narrative action cleanly (Zero-AI mode)
        return self._make_turn_result(
            raw=raw,
            category="narrative_fallback",
            lines=(
                f"[Deterministic Director] Noted narrative input: '{raw}'. "
                "Use 'actions' or 'help' for ruleset actions.",
            ),
        )

    def create_checkpoint(self, label: str = "manual") -> CheckpointSummary:
        """Record an immutable replayable checkpoint at the current event_seq."""
        cp = CheckpointSummary(
            checkpoint_id=f"cp_{len(self.checkpoints) + 1:04d}",
            campaign_id=self.campaign.campaign_id,
            event_seq=self.state.event_seq,
            state_hash=state_hash(self.state),
            label=label,
        )
        self.checkpoints.append(cp)
        return cp

    def rewind_to_event(self, target_event_seq: int) -> CheckpointSummary:
        """Rewind authoritative state cleanly by replaying initial_state[:target_event_seq]."""
        if target_event_seq < 0 or target_event_seq > len(self.event_log):
            raise ValueError(
                f"target_event_seq must be in [0, {len(self.event_log)}], got {target_event_seq}."
            )
        kept = self.event_log[:target_event_seq]
        rewound_state = replay_events(self.ruleset, self.initial_state, kept)
        self.event_log = kept
        self.state = rewound_state
        self.pending_manual_action = None
        self.pending_reaction_context = None
        self.matched_ending = None
        if target_event_seq == 0:
            self.entity_rooms = dict(self._initial_entity_rooms)
            self.item_locations = dict(self._initial_item_locations)
            self.story_flags.clear()
            self.searched_props.clear()
            self.defeated_npcs.clear()
            self.completed_stages.clear()
            self.triggered_hazards.clear()
            self.visited_rooms = {
                self.entity_rooms.get(self.active_entity_id, self.adventure.start_room_id)
            }
            self.revealed_items = set(self._initial_item_locations)
        else:
            # Re-derive defeated NPCs (pool & clock) and completed stages on partial rewind
            still_defeated: set[str] = set()
            for npc_id in list(self.defeated_npcs):
                npc_spec = self._npc_specs.get(npc_id)
                ent = self.state.entities.get(npc_id)
                if npc_spec is None:
                    continue
                dp = npc_spec.defeat_pool_id
                if ent is not None and dp and dp in ent.pools and ent.pools[dp] <= 0:
                    still_defeated.add(npc_id)
                    continue
                if (
                    npc_spec.defeat_clock_key is not None
                    and npc_spec.defeat_clock_threshold > 0
                    and self.state.clocks.get(npc_spec.defeat_clock_key, 0)
                    >= npc_spec.defeat_clock_threshold
                ):
                    still_defeated.add(npc_id)
            self.defeated_npcs = still_defeated
            for eid in list(self.entity_rooms):
                if eid not in self.state.entities and eid not in self._initial_entity_rooms:
                    self.entity_rooms.pop(eid, None)
            for eid, init_room in self._initial_entity_rooms.items():
                if eid in self.state.entities and eid not in self.entity_rooms:
                    self.entity_rooms[eid] = init_room
            carried_ids: set[str] = set()
            for inv in self.state.entity_inventories.values():
                carried_ids.update(inv.items.keys())
            for item_id, init_room in self._initial_item_locations.items():
                if item_id in carried_ids:
                    self.item_locations.pop(item_id, None)
                elif item_id not in self.item_locations:
                    self.item_locations[item_id] = init_room
            self.completed_stages = {
                st.stage_id for st in self.adventure.quest_stages if self._is_stage_complete(st)
            }
        self.adventure_outcome = "active"
        self._evaluate_world_progress()
        return self.create_checkpoint(label=f"rewind_seq_{target_event_seq}")

    def verify_replay_hash(self) -> bool:
        """Verify event-log replay hash equals live SceneState hash."""
        replayed = replay_events(self.ruleset, self.initial_state, self.event_log)
        return state_hash(replayed) == state_hash(self.state)

    def to_snapshot_dict(self) -> dict[str, object]:
        """Serialize complete session state & event log to JSON-compatible dict."""
        return {
            "campaign": self.campaign.model_dump(mode="json"),
            "initial_state": self.initial_state.model_dump(mode="json"),
            "state": self.state.model_dump(mode="json"),
            "event_log": [e.model_dump(mode="json") for e in self.event_log],
            "entity_rooms": dict(self.entity_rooms),
            "checkpoints": [cp.model_dump(mode="json") for cp in self.checkpoints],
            "active_entity_id": self.active_entity_id,
            "active_seat_id": self.active_seat_id,
            "active_seat_role": self.active_seat_role,
            "manual_roll_mode": self.manual_roll_mode,
            "disable_player_facing_rolls": self.disable_player_facing_rolls,
            "interactive_reactions_enabled": self.interactive_reactions_enabled,
            "pending_reaction_context": self.pending_reaction_context,
            "pending_manual_action": self.pending_manual_action,
            "adventure_state": {
                "story_flags": sorted(self.story_flags),
                "visited_rooms": sorted(self.visited_rooms),
                "revealed_items": sorted(self.revealed_items),
                "item_locations": dict(self.item_locations),
                "searched_props": sorted(self.searched_props),
                "defeated_npcs": sorted(self.defeated_npcs),
                "completed_stages": sorted(self.completed_stages),
                "triggered_hazards": sorted(self.triggered_hazards),
                "adventure_outcome": self.adventure_outcome,
                "matched_ending": self.matched_ending,
            },
        }

    @classmethod
    def from_snapshot_dict(
        cls,
        payload: Mapping[str, object],
        ruleset: RulesetSchema,
        *,
        adventure: AdventureModuleSpec | None = None,
        ruleset_path: Path | None = None,
        sample_rulesets_dir: Path | None = None,
    ) -> MudSessionEngine:
        """Restore a MudSessionEngine from a persisted JSON snapshot."""
        campaign = CampaignMetadata.model_validate(payload["campaign"])
        initial_state = SceneState.model_validate(payload["initial_state"])
        state = SceneState.model_validate(payload["state"])
        raw_events = cast(Sequence[object], payload.get("event_log", ()))
        events = [VmEvent.model_validate(e) for e in raw_events]
        raw_rooms = cast(Mapping[str, object], payload.get("entity_rooms", {}))
        entity_rooms = {str(k): str(v) for k, v in raw_rooms.items()}
        raw_cps = cast(Sequence[object], payload.get("checkpoints", ()))
        checkpoints = [CheckpointSummary.model_validate(c) for c in raw_cps]
        adv_raw = payload.get("adventure_state")
        adv_map: Mapping[str, object] = (
            cast(Mapping[str, object], adv_raw) if isinstance(adv_raw, Mapping) else {}
        )
        raw_item_locs = adv_map.get("item_locations")
        item_locs = (
            {str(k): str(v) for k, v in cast(Mapping[str, object], raw_item_locs).items()}
            if isinstance(raw_item_locs, Mapping)
            else None
        )
        raw_outcome = str(adv_map.get("adventure_outcome", "active"))
        outcome: Literal["active", "victory", "defeat"] = (
            cast(Literal["active", "victory", "defeat"], raw_outcome)
            if raw_outcome in {"active", "victory", "defeat"}
            else "active"
        )
        return cls(
            campaign,
            ruleset,
            adventure=adventure,
            ruleset_path=ruleset_path,
            sample_rulesets_dir=sample_rulesets_dir,
            initial_state=initial_state,
            state=state,
            event_log=events,
            entity_rooms=entity_rooms,
            checkpoints=checkpoints,
            active_entity_id=str(payload.get("active_entity_id", "pc_lead")),
            active_seat_id=str(payload.get("active_seat_id", "seat_host")),
            active_seat_role=cast(SeatRole, payload.get("active_seat_role", "gm")),
            manual_roll_mode=bool(payload.get("manual_roll_mode", False)),
            disable_player_facing_rolls=bool(payload.get("disable_player_facing_rolls", False)),
            interactive_reactions_enabled=bool(payload.get("interactive_reactions_enabled", False)),
            story_flags=_coerce_str_set(adv_map.get("story_flags")),
            visited_rooms=_coerce_str_set(adv_map.get("visited_rooms")),
            revealed_items=_coerce_str_set(adv_map.get("revealed_items")),
            item_locations=item_locs,
            searched_props=_coerce_str_set(adv_map.get("searched_props")),
            defeated_npcs=_coerce_str_set(adv_map.get("defeated_npcs")),
            completed_stages=_coerce_str_set(adv_map.get("completed_stages")),
            triggered_hazards=_coerce_str_set(adv_map.get("triggered_hazards")),
            adventure_outcome=outcome,
            matched_ending=(
                cast(Mapping[str, object], adv_map["matched_ending"])
                if isinstance(adv_map.get("matched_ending"), Mapping)
                else None
            ),
            pending_reaction_context=(
                cast(Mapping[str, object], payload["pending_reaction_context"])
                if isinstance(payload.get("pending_reaction_context"), Mapping)
                else None
            ),
            pending_manual_action=(
                cast(Mapping[str, object], payload["pending_manual_action"])
                if isinstance(payload.get("pending_manual_action"), Mapping)
                else None
            ),
        )
