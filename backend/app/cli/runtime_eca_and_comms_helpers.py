"""Layer-4 runtime helpers for ECA custom command execution, safety taxonomy & private comms."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from app.agents import DeedFact
from app.cli.runtime_world_and_lifecycle_ops import sync_event_store
from app.mud_parser import (
    CommandActorContext,
    CustomCommandExecutionResult,
    CustomMudCommandBlock,
    OutcomeBranch,
    RoomTopologyEdge,
    WhisperEavesdropListener,
    execute_custom_command,
    resolve_shout_propagation,
    resolve_whisper_eavesdrop,
)
from app.ruleset_vm import (
    DeterministicRngStream,
    ItemNode,
    SeatRole,
    VmEvent,
    add_item,
    apply_sheet_override,
    compute_entity_view,
    evaluate_formula,
    is_pillar_active,
    notify_stealth_noise,
    remove_item,
    resolve_randomizer,
)
from app.safety import BUILTIN_TRIGGER_TAXONOMY, SafetyBoundaryKind, TriggerBoundaryEntry
from app.storage import ChronicleLogEntry
from app.storage.event_store import utc_now_iso
from app.world_gen import WorldOverlayEngine, tick_faction_clock

if TYPE_CHECKING:
    from app.cli.session_runtime import SessionRuntime


def match_builtin_taxonomy(
    trig_id: str,
    label: str,
    kind: SafetyBoundaryKind,
    keywords: tuple[str, ...],
) -> TriggerBoundaryEntry:
    """Resolve user boundary label/id against BUILTIN_TRIGGER_TAXONOMY to preserve entity tags."""
    needle = trig_id.strip().lower()
    lbl_low = label.strip().lower()
    kw_set = {k.strip().lower() for k in keywords if k.strip()} | ({lbl_low} if lbl_low else set())

    matched: TriggerBoundaryEntry | None = BUILTIN_TRIGGER_TAXONOMY.get(needle)
    if matched is None:
        for entry in BUILTIN_TRIGGER_TAXONOMY.values():
            entry_terms = (
                {entry.trigger_id.lower(), entry.label.lower()}
                | {k.lower() for k in entry.keywords}
                | {t.lower() for t in entry.entity_tags}
            )
            if needle in entry_terms or (kw_set & entry_terms):
                matched = entry
                break
    if matched is None:
        return TriggerBoundaryEntry(
            trigger_id=trig_id,
            label=label,
            boundary=kind,
            keywords=keywords or (label,),
            custom=True,
        )
    merged_kws = tuple(dict.fromkeys([*matched.keywords, *(keywords or ())]))
    return matched.model_copy(
        update={
            "boundary": kind,
            "keywords": merged_kws,
            "label": label or matched.label,
        }
    )


def apply_custom_command_turn(
    rt: SessionRuntime,
    verb: str,
    exp_tokens: list[str],
    *,
    seat_id: str,
    seat_role: SeatRole,
    target_accepted: bool | None = None,
    explicit_target_id: str | None = None,
) -> tuple[CustomCommandExecutionResult, list[str]]:
    """Run 4-step custom command ECA pipeline and commit costs + mechanical effects as VmEvents."""
    eid = rt.engine.active_entity_id
    ent = rt.engine.state.entities[eid]
    view = compute_entity_view(rt.engine.ruleset, ent)
    cur_rm = rt.engine.entity_rooms.get(eid, rt.engine.adventure.start_room_id)
    actor_ctx = CommandActorContext(
        actor_id=eid,
        actor_name=view.presented_name or ent.name,
        is_host=(seat_role == "host" or seat_id == "seat_host"),
        is_gm=(seat_role in {"host", "gm", "co_gm"}),
        room_id=cur_rm,
        in_combat=(rt.engine.state.flow.mode == "round_initiative"),
        tags=ent.tags,
        conditions=view.conditions,
        pools=dict(view.pools),
        properties={
            k: v for k, v in view.properties.items() if isinstance(v, (int, float, bool, str))
        },
    )
    tgt_id: str | None = explicit_target_id
    tgt_name: str | None = None
    if tgt_id is None and len(exp_tokens) > 1:
        tgt_id = rt.engine._resolve_entity_token(exp_tokens[1])
    if tgt_id is not None and tgt_id in rt.engine.state.entities:
        tgt_name = rt.engine.state.entities[tgt_id].name

    def _skill_resolver(
        cmd_blk: CustomMudCommandBlock,
        act: CommandActorContext,
        _target: str | None,
    ) -> OutcomeBranch:
        rng = DeterministicRngStream(
            seed=f"{rt.engine.campaign.scene_seed}:custom:{cmd_blk.command_id}:{rt.engine.state.event_seq}",
            stream_name="custom_cmd",
        )
        mech_id = cmd_blk.pipeline.resolution_step.resolution_id or next(
            iter(rt.engine.ruleset.resolutions), ""
        )
        mech = rt.engine.ruleset.resolutions.get(mech_id)
        if mech is None:
            return "success"
        eval_ctx = {"@self": view.to_eval_context()}
        if tgt_id is not None and tgt_id in rt.engine.state.entities:
            tgt_view = compute_entity_view(rt.engine.ruleset, rt.engine.state.entities[tgt_id])
            eval_ctx["@target"] = tgt_view.to_eval_context()
        mod_num: float | int = 0
        if mech.modifier_formula and mech.modifier_formula.strip():
            eval_mod = evaluate_formula(mech.modifier_formula, eval_ctx)
            if isinstance(eval_mod, (int, float)) and not isinstance(eval_mod, bool):
                mod_num = eval_mod
        target_num: float | int | None = None
        if mech.target_formula and mech.target_formula.strip():
            eval_dc = evaluate_formula(mech.target_formula, eval_ctx)
            if isinstance(eval_dc, (int, float)) and not isinstance(eval_dc, bool):
                target_num = eval_dc
        r_res, updated_decks = resolve_randomizer(
            mech.randomizer,
            rng,
            eval_ctx,
            deck_specs=rt.engine.ruleset.decks,
            deck_states=rt.engine.state.decks,
            modifier_value=mod_num,
            target_value=target_num,
            tiers=mech.tiers,
        )
        for deck_id in sorted(updated_decks):
            if rt.engine.state.decks.get(deck_id) != updated_decks[deck_id]:
                rt.engine._apply_new_event(
                    VmEvent(
                        event_id=rt.engine._next_event_id(),
                        event_type="DECK_UPDATED",
                        actor_id=seat_id,
                        payload={
                            "deck_id": deck_id,
                            "deck_state": updated_decks[deck_id].model_dump(mode="json"),
                        },
                    )
                )
        if r_res.tier_id:
            matched_tier = next(
                (t for t in mech.tiers if t.tier_id == r_res.tier_id),
                None,
            )
            if matched_tier is not None:
                if matched_tier.outcome_kind == "success":
                    return "success"
                if matched_tier.outcome_kind == "partial":
                    return "partial"
                if matched_tier.outcome_kind == "failure":
                    return "failure"
        tier_id = (r_res.tier_id or "").lower()
        tier_label = (r_res.tier_label or "").lower()
        if tier_id or tier_label:
            token = f"{tier_id} {tier_label}"
            if any(k in token for k in ("partial", "mixed", "weak", "complication", "cost")):
                return "partial"
            if any(k in token for k in ("crit", "strong", "success", "hit", "full", "triumph")):
                return "success"
            if any(k in token for k in ("fail", "miss", "fumble", "blunder")):
                return "failure"
        if mech.randomizer.kind == "dice_pool":
            hit_count = r_res.hits if r_res.hits is not None else 0
            needed = int(target_num) if target_num is not None else 1
            if hit_count >= needed:
                return "success"
            if hit_count > 0:
                return "partial"
            return "failure"
        if target_num is not None:
            raw_val = float(r_res.total)
            if mech.randomizer.kind == "card_draw":
                return "success" if raw_val >= float(target_num) else "failure"
            is_roll_under = any("<=" in t.condition or "<" in t.condition for t in mech.tiers)
            if is_roll_under:
                if raw_val <= float(target_num):
                    return "success"
                if raw_val <= float(target_num) + 3:
                    return "partial"
                return "failure"
            if raw_val >= float(target_num):
                return "success"
            if raw_val >= float(target_num) - 3:
                return "partial"
            return "failure"
        raw_total = float(r_res.total)
        if mech.randomizer.kind == "dice_formula" and "2d6" in mech.randomizer.formula.lower():
            if raw_total >= 10:
                return "success"
            if raw_total >= 7:
                return "partial"
            return "failure"
        return "success" if raw_total > 0 else "failure"

    exec_res = execute_custom_command(
        rt.command_registry,
        verb,
        actor_ctx,
        target_id=tgt_id,
        target_name=tgt_name,
        skill_check_resolver=_skill_resolver,
        target_accepted=target_accepted,
    )
    out_lines: list[str] = []
    if exec_res.blocked_reason:
        out_lines.append(exec_res.blocked_reason)
    if exec_res.pending_confirmation is not None:
        conf_target_id = exec_res.pending_confirmation.target_id
        conf_seat_id = seat_id
        for cand_sid, cand_seat in rt.lobby.seats.items():
            if conf_target_id and conf_target_id in cand_seat.controlled_entity_ids:
                conf_seat_id = cand_sid
                break
        rt._pending_custom_confirmations[conf_seat_id] = (
            verb,
            conf_target_id,
            seat_id,
        )
        out_lines.append(
            f"{exec_res.pending_confirmation.prompt_text} (Reply `confirm` or `cancel` to resolve.)"
        )
        return exec_res, out_lines

    pool_deltas: dict[str, int] = {}
    for pool_id, cost_amt in exec_res.costs_deducted.items():
        cur_p = rt.engine.state.entities[eid].pools.get(pool_id, 0)
        pool_deltas[pool_id] = max(0, cur_p - cost_amt)
    if pool_deltas:
        _, cost_ev = apply_sheet_override(
            rt.engine.ruleset,
            rt.engine.state,
            entity_id=eid,
            pool_overrides=pool_deltas,
            actor_seat_id=seat_id,
            reason=f"custom_cmd_cost:{verb}",
        )
        rt.engine._apply_new_event(
            cost_ev.model_copy(update={"event_id": rt.engine._next_event_id()})
        )

    for eff in exec_res.effects:
        out_lines.extend(
            apply_single_eca_effect(
                rt,
                eff,
                verb=verb,
                eid=eid,
                tgt_id=tgt_id,
                seat_id=seat_id,
            )
        )

    if exec_res.channeling_task is not None:
        rt.active_channeling_tasks[eid] = exec_res.channeling_task
        out_lines.append(
            f"Channeling '{verb}' ({exec_res.channeling_task.remaining_turns} turn(s) remaining)."
        )

    sync_event_store(rt)
    return exec_res, out_lines


def apply_single_eca_effect(
    rt: SessionRuntime,
    eff: object,
    *,
    verb: str,
    eid: str,
    tgt_id: str | None = None,
    seat_id: str = "seat_host",
) -> list[str]:
    """Apply a single EmittedCommandEffect against the live runtime state."""
    from app.mud_parser.custom_commands import EmittedCommandEffect

    if not isinstance(eff, EmittedCommandEffect):
        return []
    out_lines: list[str] = []
    for _eff in (eff,):
        scope_eid = tgt_id if eff.target_scope == "target" and tgt_id else eid
        if scope_eid not in rt.engine.state.entities:
            scope_eid = eid
        scope_ent = rt.engine.state.entities[scope_eid]
        cur_rm = rt.engine.entity_rooms.get(scope_eid, rt.engine.adventure.start_room_id)

        if eff.kind == "modify_pool" and eff.target_key:
            delta = int(eff.value) if isinstance(eff.value, (int, float)) else 0
            cur_v = scope_ent.pools.get(eff.target_key, 0)
            _, pv_ev = apply_sheet_override(
                rt.engine.ruleset,
                rt.engine.state,
                entity_id=scope_eid,
                pool_overrides={eff.target_key: max(0, cur_v + delta)},
                actor_seat_id=seat_id,
                reason=f"custom_cmd:{verb}",
            )
            rt.engine._apply_new_event(
                pv_ev.model_copy(update={"event_id": rt.engine._next_event_id()})
            )
        elif eff.kind == "set_property" and eff.target_key and eff.value is not None:
            if isinstance(eff.value, (int, float, bool, str)):
                _, pr_ev = apply_sheet_override(
                    rt.engine.ruleset,
                    rt.engine.state,
                    entity_id=scope_eid,
                    property_overrides={eff.target_key: eff.value},
                    actor_seat_id=seat_id,
                    reason=f"custom_cmd:{verb}",
                )
                rt.engine._apply_new_event(
                    pr_ev.model_copy(update={"event_id": rt.engine._next_event_id()})
                )
        elif eff.kind == "add_condition" and eff.target_key:
            dur = int(eff.value) if isinstance(eff.value, (int, float)) else None
            rt.engine._apply_new_event(
                VmEvent(
                    event_id=rt.engine._next_event_id(),
                    event_type="CONDITION_CHANGED",
                    actor_id=seat_id,
                    payload={
                        "entity_id": scope_eid,
                        "op": "add",
                        "condition_id": eff.target_key,
                        "duration_turns": dur,
                    },
                )
            )
        elif eff.kind == "remove_condition" and eff.target_key:
            rt.engine._apply_new_event(
                VmEvent(
                    event_id=rt.engine._next_event_id(),
                    event_type="CONDITION_CHANGED",
                    actor_id=seat_id,
                    payload={
                        "entity_id": scope_eid,
                        "op": "remove",
                        "condition_id": eff.target_key,
                    },
                )
            )
        elif eff.kind in {"add_item", "remove_item"} and eff.target_key:
            inv_now = rt.engine.state.entity_inventories.get(scope_eid)
            if inv_now is not None:
                try:
                    if eff.kind == "add_item":
                        qty = int(eff.value) if isinstance(eff.value, (int, float)) else 1
                        new_item_id = f"{eff.target_key}_{rt.engine.state.event_seq + 1}"
                        next_inv = add_item(
                            inv_now,
                            ItemNode(
                                item_id=new_item_id,
                                template_id=eff.target_key,
                                name=eff.target_key.replace("_", " ").title(),
                                quantity=max(1, qty),
                            ),
                        )
                    else:
                        rm_id = eff.target_key
                        if rm_id not in inv_now.items:
                            matched = next(
                                (
                                    iid
                                    for iid, node in inv_now.items.items()
                                    if node.template_id == eff.target_key
                                ),
                                None,
                            )
                            if matched is not None:
                                rm_id = matched
                        next_inv = remove_item(inv_now, rm_id)
                    rt.engine._apply_new_event(
                        VmEvent(
                            event_id=rt.engine._next_event_id(),
                            event_type="INVENTORY_EQUIPPED",
                            actor_id=seat_id,
                            payload={
                                "entity_id": scope_eid,
                                "inventory": next_inv.model_dump(mode="json"),
                            },
                        )
                    )
                except (KeyError, ValueError):
                    pass
        elif eff.kind == "advance_clock" and eff.target_key:
            world_now = rt.world_overlay.materialize_world()
            if eff.target_key in world_now.faction_clocks:
                delta = int(eff.value) if isinstance(eff.value, (int, float)) else 1
                c_res = tick_faction_clock(
                    world_now,
                    rt.world_overlay.overlay,
                    eff.target_key,
                    delta=delta,
                    trigger_reason=f"custom_cmd:{verb}",
                    ruleset=rt.engine.ruleset,
                    scene_state=rt.engine.state,
                    actor_seat_id=seat_id,
                )
                rt.world_overlay = WorldOverlayEngine(
                    rt.world_overlay.base_template,
                    c_res.overlay,
                    campaign_id=rt.engine.campaign.campaign_id,
                )
                for vm_evt in c_res.vm_events:
                    rt.engine._apply_new_event(
                        vm_evt.model_copy(update={"event_id": rt.engine._next_event_id()})
                    )
        elif eff.kind == "teleport" and eff.target_key in rt.engine.rooms:
            rt.engine.entity_rooms[scope_eid] = eff.target_key
            if scope_eid == rt.engine.active_entity_id:
                rt.engine.visited_rooms.add(eff.target_key)
            rt._sync_room_maps_with_engine()
        elif eff.kind == "open_handout" and eff.target_key:
            with contextlib.suppress(KeyError):
                rt.handout_store.set_visibility(
                    eff.target_key,
                    "all_party",
                    actor_seat_id=seat_id,
                )
        elif eff.kind == "record_deed" and eff.target_key:
            rt.deed_ledger.record_deed(
                DeedFact(
                    deed_id=f"deed_custom_{rt.engine.state.event_seq}_{eff.target_key}",
                    campaign_id=rt.engine.campaign.campaign_id,
                    session_id="default",
                    scene_id=cur_rm,
                    event_seq=rt.engine.state.event_seq,
                    actor_id=scope_eid,
                    location_id=cur_rm,
                    tags=("custom_command", verb),
                    summary=str(eff.value or eff.actor_text or eff.target_key),
                    created_at_iso=utc_now_iso(seq=rt.engine.state.event_seq + 1),
                )
            )

        if eff.actor_text:
            out_lines.append(eff.actor_text)
        elif eff.room_text:
            out_lines.append(eff.room_text)

    return out_lines


def resolve_private_whisper_turn(
    rt: SessionRuntime,
    speech_body: str,
    *,
    sender_seat_id: str,
    actor_eid: str,
    actor_name: str,
    cur_room_id: str,
) -> tuple[str, tuple[str, ...]]:
    """Resolve whisper delivery + eavesdropper visibility without leaking plaintext to room."""
    tokens = speech_body.split(None, 1)
    tgt_id: str | None = None
    msg_text = speech_body
    if tokens:
        cand_id = rt.engine._resolve_entity_token(tokens[0].lstrip("@"))
        if cand_id is not None and cand_id != actor_eid and cand_id in rt.engine.state.entities:
            tgt_id = cand_id
            msg_text = tokens[1].strip() if len(tokens) > 1 else "..."
    if tgt_id is None:
        for cand_eid, r_id in rt.engine.entity_rooms.items():
            if r_id == cur_room_id and cand_eid != actor_eid and not cand_eid.startswith("__"):
                tgt_id = cand_eid
                break
    if tgt_id is None:
        tgt_id = actor_eid
    tgt_name = rt.engine.state.entities[tgt_id].name

    listeners: list[WhisperEavesdropListener] = []
    gm_ids: list[str] = []
    for cand_eid, r_id in sorted(rt.engine.entity_rooms.items()):
        if r_id != cur_room_id or cand_eid.startswith("__"):
            continue
        c_ent = rt.engine.state.entities.get(cand_eid)
        if c_ent is None:
            continue
        listeners.append(WhisperEavesdropListener(entity_id=cand_eid, name=c_ent.name))

    host_seat = rt.lobby.seats.get("seat_host")
    host_is_gm_view = (
        host_seat is None
        or host_seat.seat_role in {"host", "gm", "co_gm"}
        or (host_seat.seat_role == "host_player" and host_seat.spoiler_peek_enabled)
    )
    if host_is_gm_view:
        gm_ids.append("seat_host")
    deliveries = resolve_whisper_eavesdrop(
        actor_eid,
        actor_name,
        tgt_id,
        tgt_name,
        msg_text or "...",
        listeners,
        gm_ids=gm_ids,
    )
    authorized_seats: set[str] = {sender_seat_id}
    if host_is_gm_view:
        authorized_seats.add("seat_host")
    for seat in rt.lobby.seats.values():
        if seat.seat_role in {"host", "gm", "co_gm"} or (
            seat.seat_role == "host_player" and seat.spoiler_peek_enabled
        ):
            authorized_seats.add(seat.seat_id)
        for d in deliveries:
            if d.leaked_speech is not None and d.recipient_id in seat.controlled_entity_ids:
                authorized_seats.add(seat.seat_id)

    rendered = f'{actor_name} whispers to {tgt_name}: "{msg_text or "..."}"'
    return rendered, tuple(sorted(authorized_seats))


def resolve_shout_turn(
    rt: SessionRuntime,
    speech_body: str,
    *,
    actor_eid: str,
    actor_name: str,
    cur_room_id: str,
    seat_id: str,
) -> tuple[str, ...]:
    """Propagate shout to connected exits and break active covert stealth if needed."""
    edges: list[RoomTopologyEdge] = []
    for src_rm_id, rm in rt.engine.rooms.items():
        for dir_lbl, dest_id in rm.exits.items():
            if dest_id in rt.engine.rooms:
                edges.append(
                    RoomTopologyEdge(
                        from_room_id=src_rm_id,
                        from_room_name=rm.name,
                        to_room_id=dest_id,
                        direction_label=dir_lbl,
                    )
                )
    prop = resolve_shout_propagation(actor_name, speech_body or "...", cur_room_id, edges)
    lines: list[str] = [prop.room_text]
    active_sid = (
        rt.active_session_record.session_id if rt.active_session_record is not None else "default"
    )
    active_bid = rt.event_store.get_pins().active_branch_id
    for adj_id, bleed_txt in sorted(prop.adjacent_bleed.items()):
        lines.append(f"[{adj_id}] {bleed_txt}")
        rt._log_counter += 1
        rt.chronicle_store.append_log(
            ChronicleLogEntry(
                log_id=f"log_{rt._log_counter:06d}_{rt.engine.state.event_seq}",
                campaign_id=rt.engine.campaign.campaign_id,
                session_id=active_sid,
                branch_id=active_bid,
                event_seq=rt.engine.state.event_seq,
                channel="comms_whispers",
                speaker_name=actor_name,
                room_id=adj_id,
                text=bleed_txt,
                created_at_iso=utc_now_iso(seq=rt._log_counter),
            )
        )
        if adj_id in rt.split_party_engine.rooms:
            rt.split_party_engine.rooms[adj_id].room_log.append(bleed_txt)

    ent = rt.engine.state.entities.get(actor_eid)
    if ent is not None and is_pillar_active(rt.engine.ruleset, "stealth"):
        noise_res = notify_stealth_noise(
            rt.engine.ruleset,
            rt.engine.state,
            actor_eid,
            source="shout",
            detail=speech_body,
        )
        if noise_res.events:
            rt._commit_vm_events(noise_res.events, next_state=noise_res.state)
            lines.append(f"{actor_name}'s shout echoes loudly, alerting nearby listeners!")
    return tuple(lines)
