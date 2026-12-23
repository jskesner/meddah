"""Modular Phase 2.5 & Phase 3 runtime helpers for WAL, lifecycle, usage & living world."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, cast

from app.agents import compile_session_recap
from app.cli.models import RoomNodeSpec
from app.cli.world_studio_helpers import (
    build_settlement_nodes_and_edges,
    estimate_encounter_threat,
    serialize_world_studio_state,
)
from app.ruleset_vm import EntityState, ScalarValue
from app.ruleset_vm.vm import VmEvent
from app.storage import (
    BudgetConfig,
    CampaignPins,
    ChronicleLogEntry,
    PriceTableEntry,
    ProviderCategory,
    SessionRecord,
    SessionReportBundle,
)
from app.storage.event_store import utc_now_iso
from app.world_gen import (
    ActorTraversalContext,
    AmbientEntrySpec,
    AmbientTickContext,
    FactionClockSpec,
    SettingOntologyBlock,
    WorldEdge,
    WorldNode,
    WorldOverlayEngine,
    WorldScale,
    WorldTemplate,
    advance_campaign_chronology,
    advance_faction_clocks_for_elapsed_time,
    evaluate_chronology,
    evaluate_cross_floor_perception,
    evaluate_traversal,
    expand_stub_node,
    place_entity_on_floor,
    tick_faction_clock,
    traverse_vertical_connector,
)

if TYPE_CHECKING:
    from app.cli.session_runtime import SessionRuntime


def init_event_store_and_recovery(rt: SessionRuntime) -> None:
    """Initialize or verify WAL SQLite event store and detect interrupted sessions."""
    pins = CampaignPins(
        campaign_id=rt.engine.campaign.campaign_id,
        name=rt.engine.campaign.name,
        ruleset_id=rt.engine.ruleset.manifest.package_id,
        ruleset_hash=rt.engine.ruleset.content_hash(),
        world_id=rt.engine.adventure.module_id,
        scene_seed=rt.engine.campaign.scene_seed,
    )
    existing_ready = (
        rt.event_store.pins_path.is_file()
        and rt.event_store.db_path.is_file()
        and rt.event_store.get_pins().ruleset_hash == pins.ruleset_hash
    )
    if existing_ready:
        try:
            rt.recovery_report = rt.event_store.verify_and_repair_projection(rt.engine.ruleset)
            wal_events = rt.event_store.list_events()
            if len(rt.engine.event_log) > len(wal_events):
                tail = rt.engine.event_log[len(wal_events) :]
                rt.event_store.append_events(rt.engine.ruleset, tail)
            rt._synced_event_count = len(rt.event_store.list_events())
        except Exception:
            rt.event_store.initialize_campaign(pins, rt.engine.ruleset, rt.engine.initial_state)
            if rt.engine.event_log:
                rt.event_store.append_events(rt.engine.ruleset, rt.engine.event_log)
            rt._synced_event_count = len(rt.engine.event_log)
            rt.recovery_report = rt.event_store.verify_and_repair_projection(rt.engine.ruleset)
    else:
        rt.event_store.initialize_campaign(pins, rt.engine.ruleset, rt.engine.initial_state)
        if rt.engine.event_log:
            rt.event_store.append_events(rt.engine.ruleset, rt.engine.event_log)
        rt._synced_event_count = len(rt.engine.event_log)
        rt.recovery_report = rt.event_store.verify_and_repair_projection(rt.engine.ruleset)

    rt.interrupted_sessions = list(rt.lifecycle_manager.detect_interrupted_sessions(rt.event_store))


def sync_event_store(rt: SessionRuntime) -> int:
    """Append any unpersisted VM events from `engine.event_log` to SQLite WAL."""
    total = len(rt.engine.event_log)
    if total <= rt._synced_event_count:
        return 0
    pending = rt.engine.event_log[rt._synced_event_count :]
    rt.event_store.append_events(rt.engine.ruleset, pending)
    rt._synced_event_count = total
    return len(pending)


def load_or_init_budget(rt: SessionRuntime) -> BudgetConfig:
    """Load persisted campaign BudgetConfig or create default config."""
    path = rt.campaign_dir / "budget.json"
    if path.is_file():
        return BudgetConfig.model_validate_json(path.read_text(encoding="utf-8"))
    cfg = BudgetConfig()
    path.write_text(cfg.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return cfg


def get_usage_summary_payload(
    rt: SessionRuntime, session_id: str | None = None
) -> dict[str, object]:
    """Return aggregated UsageSummary, editable price table, and BudgetConfig."""
    summary = rt.usage_ledger.summarize(session_id=session_id)
    return {
        "summary": summary.model_dump(mode="json"),
        "budget": rt.budget_config.model_dump(mode="json"),
        "price_table": [p.model_dump(mode="json") for p in rt.usage_ledger.list_price_table()],
    }


def set_usage_budget(rt: SessionRuntime, params: Mapping[str, object]) -> dict[str, object]:
    """Update and persist BudgetConfig caps and overrun policy."""
    cur = rt.budget_config
    updates: dict[str, object] = {}
    for key in ("campaign_cap_usd", "session_cap_usd", "daily_cap_usd"):
        if key in params:
            raw = params[key]
            updates[key] = float(str(raw)) if raw is not None and str(raw) != "" else None
    if "confirm_threshold_usd" in params and params["confirm_threshold_usd"] is not None:
        updates["confirm_threshold_usd"] = max(0.0, float(str(params["confirm_threshold_usd"])))
    if "overrun_policy" in params:
        pol = str(params["overrun_policy"])
        if pol in {"ask_each_time", "pause_and_fallback", "warn_and_continue"}:
            updates["overrun_policy"] = pol
    if isinstance(params.get("category_caps_usd"), Mapping):
        caps = cast(Mapping[str, object], params["category_caps_usd"])
        updates["category_caps_usd"] = {
            str(k): float(str(v))
            for k, v in caps.items()
            if k in {"llm", "image", "tts"} and v is not None
        }
    rt.budget_config = cur.model_copy(update=updates)
    rt.llm_router.set_budget_config(rt.budget_config)
    (rt.campaign_dir / "budget.json").write_text(
        rt.budget_config.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return get_usage_summary_payload(rt)


def set_usage_price(rt: SessionRuntime, params: Mapping[str, object]) -> dict[str, object]:
    """Add or update an editable provider/model unit price entry in UsageLedgerStore."""
    provider = str(params.get("provider", "custom")).strip() or "custom"
    model = str(params.get("model", "default")).strip() or "default"
    cat_raw = str(params.get("category", "llm"))
    category: ProviderCategory = (
        cast(ProviderCategory, cat_raw) if cat_raw in {"llm", "image", "tts"} else "llm"
    )
    entry = PriceTableEntry(
        provider=provider,
        model=model,
        category=category,
        input_usd_per_1m_tokens=max(0.0, float(str(params.get("input_usd_per_1m_tokens", 0.0)))),
        output_usd_per_1m_tokens=max(0.0, float(str(params.get("output_usd_per_1m_tokens", 0.0)))),
        cached_usd_per_1m_tokens=max(0.0, float(str(params.get("cached_usd_per_1m_tokens", 0.0)))),
        per_image_usd=max(0.0, float(str(params.get("per_image_usd", 0.0)))),
        usd_per_1k_chars=max(0.0, float(str(params.get("usd_per_1k_chars", 0.0)))),
        is_local=bool(params.get("is_local", False)),
    )
    rt.usage_ledger.set_price_entry(entry)
    return get_usage_summary_payload(rt)


def build_sanitized_diagnostics_bundle(
    rt: SessionRuntime,
    *,
    server_mode: str,
) -> dict[str, object]:
    """Return a sanitized support diagnostics bundle with zero tokens or API keys."""
    summary = rt.usage_ledger.summarize()
    return {
        "protocol_version": "1.0",
        "server_mode": server_mode,
        "ai_provider": rt.ai_provider,
        "campaign_id": rt.engine.campaign.campaign_id,
        "ruleset_id": rt.engine.ruleset.manifest.package_id,
        "ruleset_hash": rt.engine.ruleset.content_hash(),
        "event_count": len(rt.engine.event_log),
        "event_seq": rt.engine.state.event_seq,
        "active_branch_id": rt.event_store.get_pins().active_branch_id,
        "recovery_report": (
            rt.recovery_report.model_dump(mode="json") if rt.recovery_report else None
        ),
        "interrupted_session_count": len(rt.interrupted_sessions),
        "usage_summary": summary.model_dump(mode="json"),
        "lobby_seat_count": len(rt.lobby.seats),
        "pending_waiting_room_count": sum(
            1 for r in rt.lobby.waiting_room.values() if r.status == "pending"
        ),
        "gpu_inventory": rt.gpu_inventory.model_dump(mode="json"),
    }


def begin_lifecycle_session(rt: SessionRuntime) -> SessionRecord:
    """Start an active SessionRecord & set SQLite crash-detection marker."""
    sync_event_store(rt)
    if rt.active_session_record is not None and rt.active_session_record.phase == "active":
        return rt.active_session_record
    rec = rt.lifecycle_manager.start_session(rt.event_store, rt.engine.ruleset)
    rt.active_session_record = rec
    return rec


def wrap_up_lifecycle_session(rt: SessionRuntime) -> dict[str, object]:
    """Transition active session to `wrapping_up` and compile deterministic session recap."""
    rt._flush_module_boundary("next_scene_rest_or_session")
    sync_event_store(rt)
    if rt.active_session_record is None:
        rt.active_session_record = begin_lifecycle_session(rt)
    rec = rt.lifecycle_manager.begin_wrap_up(
        rt.event_store,
        rt.engine.ruleset,
        rt.active_session_record.session_id,
    )
    rt.active_session_record = rec
    deeds = rt.deed_ledger.query_deeds(campaign_id=rt.engine.campaign.campaign_id, limit=12)
    summaries = rt.deed_ledger.list_summaries(rt.engine.campaign.campaign_id)
    active_quests = [qg.title for qg in rt.quests.values() if qg.status in {"active", "available"}]
    recap = compile_session_recap(
        deeds,
        summaries,
        active_quest_titles=active_quests,
        episode_title=f"{rt.engine.campaign.name} — Session Recap",
    )
    rt.last_wrap_up_recap = recap
    return {
        "session_record": rec.model_dump(mode="json"),
        "recap": recap,
    }


def end_lifecycle_session(rt: SessionRuntime, *, backup_dir: Path) -> dict[str, object]:
    """End active session cleanly, clear crash flag, and compile End-of-Session reports."""
    sync_event_store(rt)
    if rt.active_session_record is None:
        rt.active_session_record = begin_lifecycle_session(rt)
    rec, bundle = rt.lifecycle_manager.end_session(
        rt.event_store,
        rt.engine.ruleset,
        rt.active_session_record.session_id,
        backup_dir=backup_dir,
        chronicle_store=rt.chronicle_store,
        handout_store=rt.handout_store,
        tier_a_only=(rt.ai_provider == "none"),
        export_pdf=True,
    )
    rt.active_session_record = rec
    return {
        "session_record": rec.model_dump(mode="json"),
        "report_bundle": bundle.model_dump(mode="json"),
    }


def list_session_reports(rt: SessionRuntime) -> dict[str, object]:
    """List persisted End-of-Session report bundles under `<campaign_dir>/reports/`."""
    bundles: list[dict[str, object]] = []
    if rt.lifecycle_manager.reports_dir.is_dir():
        for path in sorted(rt.lifecycle_manager.reports_dir.glob("*_bundle.json")):
            bundle = SessionReportBundle.model_validate_json(path.read_text(encoding="utf-8"))
            bundles.append(bundle.model_dump(mode="json"))
    sessions = [s.model_dump(mode="json") for s in rt.lifecycle_manager.list_sessions()]
    return {
        "sessions": sessions,
        "interrupted_sessions": [s.model_dump(mode="json") for s in rt.interrupted_sessions],
        "reports": bundles,
        "last_wrap_up_recap": rt.last_wrap_up_recap,
    }


def list_timeline_state(rt: SessionRuntime) -> dict[str, object]:
    """Return active branch, all branches, WAL checkpoints & recovery status."""
    pins = rt.event_store.get_pins()
    return {
        "active_branch_id": pins.active_branch_id,
        "branches": [b.model_dump(mode="json") for b in rt.event_store.list_branches()],
        "checkpoints": [cp.model_dump(mode="json") for cp in rt.event_store.list_checkpoints()],
        "recovery_report": (
            rt.recovery_report.model_dump(mode="json") if rt.recovery_report else None
        ),
        "event_count": len(rt.event_store.list_events()),
    }


def fork_timeline_branch(
    rt: SessionRuntime,
    *,
    branch_id: str,
    label: str,
    fork_event_seq: int | None = None,
) -> dict[str, object]:
    """Fork a parallel 'What-If' timeline branch from the active SQLite WAL history."""
    sync_event_store(rt)
    branch = rt.event_store.fork_timeline(
        rt.engine.ruleset,
        branch_id,
        label,
        fork_event_seq=fork_event_seq,
    )
    return {
        "branch": branch.model_dump(mode="json"),
        **list_timeline_state(rt),
    }


def switch_timeline_branch(rt: SessionRuntime, branch_id: str) -> dict[str, object]:
    """Switch active timeline branch cleanly and synchronize MudSessionEngine state."""
    from app.cli.session_director_ops import sync_adventure_quest_stages

    sync_event_store(rt)
    pins = rt.event_store.switch_branch(branch_id)
    next_state = rt.event_store.load_state(rt.engine.ruleset, branch_id=pins.active_branch_id)
    events = rt.event_store.list_events(branch_id=pins.active_branch_id)
    rt.engine.state = next_state
    rt.engine.event_log = list(events)
    rt.engine.pending_reaction_context = None
    rt.engine.pending_manual_action = None
    rt.engine.matched_ending = None
    rt.engine.adventure_outcome = "active"
    still_defeated: set[str] = set()
    for npc_id, npc_spec in rt.engine._npc_specs.items():
        ent = next_state.entities.get(npc_id)
        dp = npc_spec.defeat_pool_id
        if (ent is not None and dp and dp in ent.pools and ent.pools[dp] <= 0) or (
            npc_spec.defeat_clock_key is not None
            and npc_spec.defeat_clock_threshold > 0
            and next_state.clocks.get(npc_spec.defeat_clock_key, 0)
            >= npc_spec.defeat_clock_threshold
        ):
            still_defeated.add(npc_id)
    rt.engine.defeated_npcs = still_defeated
    rt.engine.completed_stages = {
        st.stage_id for st in rt.engine.adventure.quest_stages if rt.engine._is_stage_complete(st)
    }
    rt.engine._evaluate_world_progress()
    sync_adventure_quest_stages(rt)
    rt._synced_event_count = len(events)
    rt._sync_room_maps_with_engine()
    return {
        "switched_branch_id": pins.active_branch_id,
        **list_timeline_state(rt),
    }


def verify_crash_recovery(rt: SessionRuntime) -> dict[str, object]:
    """Run deterministic WAL replay verification and repair any stale projection."""
    sync_event_store(rt)
    report = rt.event_store.verify_and_repair_projection(rt.engine.ruleset)
    rt.recovery_report = report
    return {"recovery_report": report.model_dump(mode="json")}


def _append_chronicle_note(rt: SessionRuntime, text: str) -> None:
    if not text.strip():
        return
    rt._log_counter += 1
    room_id = rt.engine.entity_rooms.get(
        rt.engine.active_entity_id,
        rt.engine.adventure.start_room_id,
    )
    active_sid = (
        rt.active_session_record.session_id if rt.active_session_record is not None else "default"
    )
    active_bid = rt.event_store.get_pins().active_branch_id
    filtered_text = rt.safety_pipeline.filter_narrative_output(
        text,
        prefer_substitution=True,
    ).output_text
    rt.chronicle_store.append_log(
        ChronicleLogEntry(
            log_id=f"log_{rt._log_counter:06d}_{rt.engine.state.event_seq}",
            campaign_id=rt.engine.campaign.campaign_id,
            session_id=active_sid,
            branch_id=active_bid,
            event_seq=rt.engine.state.event_seq,
            channel="ooc_system",
            speaker_name="World",
            room_id=room_id,
            text=filtered_text,
            created_at_iso=utc_now_iso(seq=rt._log_counter),
        )
    )


def advance_living_world_for_elapsed_time(
    rt: SessionRuntime,
    *,
    previous_elapsed_seconds: int,
    new_elapsed_seconds: int,
    trigger_reason: str = "elapsed_time",
) -> list[str]:
    """Advance campaign chronology and scheduled faction clocks across elapsed time."""
    if new_elapsed_seconds <= previous_elapsed_seconds:
        return []
    notes: list[str] = []
    world_now = rt.world_overlay.materialize_world()
    delta = new_elapsed_seconds - previous_elapsed_seconds
    chron_res = advance_campaign_chronology(
        rt.engine.ruleset,
        rt.engine.state.model_copy(update={"elapsed_world_seconds": previous_elapsed_seconds}),
        world_now,
        delta,
    )
    if chron_res.season_changed:
        notes.append(f"Season shifted to {chron_res.after.season_name}.")
    if chron_res.weather_changed:
        notes.append(f"Weather turned {chron_res.after.weather_state}.")
    if chron_res.eclipse_started:
        notes.append("An orbital eclipse darkened the sky.")
    if chron_res.festival_started:
        notes.append(f"Festival began: {', '.join(chron_res.festival_started)}.")
    if chron_res.vm_events:
        for evt in chron_res.vm_events:
            if evt.event_type == "WORLD_TIME_ADVANCED":
                continue
            rt.engine._apply_new_event(
                evt.model_copy(update={"event_id": rt.engine._next_event_id()})
            )

    fc_res = advance_faction_clocks_for_elapsed_time(
        world_now,
        rt.world_overlay.overlay,
        previous_elapsed_seconds=previous_elapsed_seconds,
        new_elapsed_seconds=new_elapsed_seconds,
        ruleset=rt.engine.ruleset,
        scene_state=rt.engine.state,
    )
    if fc_res.overlay.overlay_version != rt.world_overlay.overlay.overlay_version:
        rt.world_overlay = WorldOverlayEngine(
            rt.world_overlay.base_template,
            fc_res.overlay,
            campaign_id=rt.engine.campaign.campaign_id,
        )
    for vm_evt in fc_res.vm_events:
        rt.engine._apply_new_event(
            vm_evt.model_copy(update={"event_id": rt.engine._next_event_id()})
        )
    for adv_evt in fc_res.events:
        if adv_evt.completed_now:
            summary = adv_evt.summary or f"Clock '{adv_evt.clock_id}' completed."
            notes.append(summary)
        else:
            notes.append(
                f"Clock '{adv_evt.clock_id}' ticked "
                f"({adv_evt.new_value}/{adv_evt.segments}, {trigger_reason})."
            )

    from app.cli.session_director_ops import advance_fronts_for_event

    notes.extend(advance_fronts_for_event(rt, elapsed_delta=delta))

    if notes:
        summary_line = " | ".join(notes)
        rt.last_chronology_note = summary_line
        _append_chronicle_note(rt, summary_line)
    sync_event_store(rt)
    return notes


def _register_world_node_into_engine(
    rt: SessionRuntime, node: WorldNode, *, floor_idx: int
) -> None:
    if node.node_id not in rt.engine.rooms:
        rt._node_floors[node.node_id] = floor_idx
        rt.engine.rooms[node.node_id] = RoomNodeSpec(
            room_id=node.node_id,
            name=node.name,
            floor_index=floor_idx,
            description=node.description or f"Location: {node.name}",
            exits={},
            npc_ids=node.npc_ids,
            prop_notes=node.props,
            exposure_type=node.exposure_type,
        )
    else:
        rm = rt.engine.rooms[node.node_id]
        rt.engine.rooms[node.node_id] = rm.model_copy(
            update={
                "description": node.description or rm.description,
                "prop_notes": node.props or rm.prop_notes,
            }
        )


def _sync_world_edges_into_rooms(
    rt: SessionRuntime, world_now_edges: Mapping[str, WorldEdge]
) -> None:
    for edge in world_now_edges.values():
        src = rt.engine.rooms.get(edge.from_node_id)
        if (
            src is not None
            and edge.to_node_id in rt.engine.rooms
            and edge.direction_label not in src.exits
        ):
            rt.engine.rooms[edge.from_node_id] = src.model_copy(
                update={"exits": {**src.exits, edge.direction_label: edge.to_node_id}}
            )


def check_edge_traversal_before_move(
    rt: SessionRuntime,
    raw_command: str,
) -> str | None:
    """Validate WorldEdge lock/traversal requirements when issuing movement commands."""
    tokens = raw_command.strip().split()
    if not tokens:
        return None
    verb = tokens[0].lower().lstrip("/")
    dir_aliases = {
        "n",
        "north",
        "s",
        "south",
        "e",
        "east",
        "w",
        "west",
        "u",
        "up",
        "d",
        "down",
        "ne",
        "northeast",
        "nw",
        "northwest",
        "se",
        "southeast",
        "sw",
        "southwest",
        "in",
        "out",
    }
    raw_target = ""
    if verb in dir_aliases:
        raw_target = verb
    elif verb in {"go", "move", "walk", "enter"} and len(tokens) >= 2:
        raw_target = " ".join(tokens[1:])
    if not raw_target:
        return None

    cur_room = rt.engine._current_room()
    direction, dest_id = rt.engine.resolve_exit_direction(raw_target)
    if not dest_id:
        return None

    world_now = rt.world_overlay.materialize_world()
    matching_edge = next(
        (
            e
            for e in world_now.edges.values()
            if e.from_node_id == cur_room.room_id and e.to_node_id == dest_id
        ),
        None,
    )
    if matching_edge is None or (
        matching_edge.provenance == "base_template"
        and matching_edge.traversal_requirement is None
        and not matching_edge.cyclical_gate_tag
    ):
        return None

    eid = rt.engine.active_entity_id
    ent = rt.engine.state.entities[eid]
    inv = rt.engine.state.entity_inventories.get(eid)
    held_items = tuple(sorted(inv.items)) if inv is not None else ()
    ctx = ActorTraversalContext(actor_tags=ent.tags, item_ids=held_items)
    decision = evaluate_traversal(world_now, matching_edge.edge_id, ctx)
    if not decision.allowed:
        return "; ".join(decision.blocked_reasons) or f"Exit '{direction}' is blocked."
    return None


def apply_world_room_transition(
    rt: SessionRuntime,
    prev_room_id: str,
    new_room_id: str,
    *,
    prev_floor: int,
    new_floor: int,
) -> list[str]:
    """Expand destination CoW stub nodes & evaluate multi-floor perception on movement."""
    notes: list[str] = []
    if new_room_id == prev_room_id:
        return notes

    world_now = rt.world_overlay.materialize_world()
    dest_node = world_now.nodes.get(new_room_id)
    if dest_node is not None and dest_node.is_stub:
        chron = evaluate_chronology(world_now, rt.engine.state.elapsed_world_seconds)
        jit = expand_stub_node(
            rt.world_overlay.base_template,
            rt.world_overlay.overlay,
            new_room_id,
            seed=rt.engine.campaign.scene_seed,
            season_id=chron.season_id,
            time_band=chron.time_band,
        )
        rt.world_overlay = WorldOverlayEngine(
            rt.world_overlay.base_template,
            jit.overlay,
            campaign_id=rt.engine.campaign.campaign_id,
        )
        _register_world_node_into_engine(rt, jit.expanded_node, floor_idx=new_floor)
        for child in jit.child_nodes:
            _register_world_node_into_engine(rt, child, floor_idx=new_floor)
        _sync_world_edges_into_rooms(rt, rt.world_overlay.materialize_world().edges)
        if jit.expanded_node.description:
            notes.append(f"[World JIT Expanded] {jit.expanded_node.description}")

    if prev_floor != new_floor:
        eid = rt.engine.active_entity_id
        if prev_floor in rt.dungeon_graph.floors and new_floor in rt.dungeon_graph.floors:
            rt.dungeon_graph = place_entity_on_floor(
                rt.dungeon_graph, eid, prev_floor, prev_room_id, 1, 2
            )
            conn = next(
                (
                    c
                    for c in rt.dungeon_graph.connectors.values()
                    if (c.from_room_id == prev_room_id and c.to_room_id == new_room_id)
                    or (
                        c.bidirectional
                        and c.to_room_id == prev_room_id
                        and c.from_room_id == new_room_id
                    )
                ),
                None,
            )
            if conn is not None:
                inv = rt.engine.state.entity_inventories.get(eid)
                held = tuple(sorted(inv.items)) if inv is not None else ()
                trav = traverse_vertical_connector(
                    rt.dungeon_graph, eid, conn.connector_id, held_keys=held
                )
                if trav.allowed:
                    rt.dungeon_graph = trav.graph
                    other_id = next(
                        (
                            oid
                            for oid, orm in rt.engine.entity_rooms.items()
                            if oid != eid and not oid.startswith("__") and orm == prev_room_id
                        ),
                        None,
                    )
                    if other_id is not None:
                        rt.dungeon_graph = place_entity_on_floor(
                            rt.dungeon_graph, other_id, prev_floor, prev_room_id, 2, 2
                        )
                        perc = evaluate_cross_floor_perception(rt.dungeon_graph, eid, other_id)
                        if perc.has_los or perc.has_audio:
                            notes.append(
                                f"From Floor Z{new_floor}, you still sense {other_id} "
                                f"({abs(perc.vertical_delta_ft)}ft vertical separation)."
                            )
    return notes


def build_ambient_world_pools(
    rt: SessionRuntime,
    world_now: WorldTemplate,
    room_id: str,
) -> dict[str, tuple[AmbientEntrySpec, ...]]:
    """Build AmbientTickerEngine world_pools keyed by room.node_id and '__global__'."""
    pools: dict[str, list[AmbientEntrySpec]] = {
        k: list(v) for k, v in world_now.ambient_pools.items()
    }
    node = world_now.nodes.get(room_id)
    room = rt.engine.rooms.get(room_id)
    room_bucket = pools.setdefault(room_id, [])
    if room is not None and room.ambient_entry_text:
        room_bucket.append(
            AmbientEntrySpec(
                entry_id=f"amb_{room_id}_entry",
                pool="room_micro",
                text=room.ambient_entry_text,
            )
        )
    if room is not None:
        for idx, cue in enumerate(room.ambient_cues):
            if cue.strip():
                room_bucket.append(
                    AmbientEntrySpec(
                        entry_id=f"amb_{room_id}_cue_{idx}",
                        pool="room_micro",
                        text=cue.strip(),
                    )
                )
    if not room_bucket and node is not None:
        room_bucket.append(
            AmbientEntrySpec(
                entry_id=f"amb_{room_id}",
                pool="room_micro",
                text=f"Quiet ambient motion stirs across {node.name}.",
            )
        )
    pools.setdefault("__global__", [])
    return {k: tuple(v) for k, v in pools.items()}


def maybe_tick_ambient_on_turn(rt: SessionRuntime, room_id: str) -> None:
    """Run non-blocking AmbientTickerEngine check after a completed turn."""
    world_now = rt.world_overlay.materialize_world()
    node = world_now.nodes.get(room_id)
    if node is None:
        return
    chron = evaluate_chronology(world_now, rt.engine.state.elapsed_world_seconds)
    world_pools = build_ambient_world_pools(rt, world_now, room_id)
    tick_res = rt.ambient_ticker.tick(
        AmbientTickContext(
            room=node,
            chronology=chron,
            seconds_since_user_typing=10.0,
        ),
        world_pools=world_pools,
    )
    if tick_res.emitted and tick_res.rendered_text:
        rt.last_ambient_cue = tick_res.rendered_text


def dispatch_world_studio_action(
    rt: SessionRuntime,
    action: str,
    params: Mapping[str, object],
) -> dict[str, object] | None:
    """Handle G3.5 World, Town, Faction & Encounter Studio operations."""
    if action == "world_get_state":
        return serialize_world_studio_state(
            rt.world_overlay,
            rt.dungeon_graph,
            is_gm_view=True,
            faction_dispositions=rt.faction_dispositions,
        )

    if action == "world_add_seed_pin":
        nid = str(
            params.get("node_id") or f"stub_{len(rt.world_overlay.materialize_world().nodes) + 1}"
        ).strip()
        name = str(params.get("name") or nid).strip()
        hook = str(params.get("stub_hook") or f"Unexplored region beyond {name}").strip()
        parent_id = str(params.get("parent_node_id") or rt.engine.adventure.start_room_id).strip()
        scale_val = max(0, min(4, int(str(params.get("scale", 4)))))
        scale = cast(WorldScale, scale_val)
        z_stratum = str(params.get("world_z_stratum") or "z0_surface").strip()
        direction = str(params.get("direction_label") or nid).strip() or nid
        floor_idx = int(str(params.get("floor_index", 0)))

        stub = WorldNode(
            node_id=nid,
            name=name,
            scale=scale,
            parent_node_id=parent_id or None,
            world_z_stratum=z_stratum,
            is_stub=True,
            stub_hook=hook,
            provenance="gm_edit",
        )
        rt.world_overlay.upsert_node(stub)
        _register_world_node_into_engine(rt, stub, floor_idx=floor_idx)
        world_now = rt.world_overlay.materialize_world()
        if parent_id in world_now.nodes:
            rt.world_overlay.upsert_edge(
                WorldEdge(
                    edge_id=f"edge_{parent_id}_to_{nid}",
                    from_node_id=parent_id,
                    to_node_id=nid,
                    direction_label=direction,
                    provenance="gm_edit",
                )
            )
            rt.world_overlay.upsert_edge(
                WorldEdge(
                    edge_id=f"edge_{nid}_to_{parent_id}",
                    from_node_id=nid,
                    to_node_id=parent_id,
                    direction_label="back",
                    provenance="gm_edit",
                )
            )
            _sync_world_edges_into_rooms(rt, rt.world_overlay.materialize_world().edges)
        return {
            "stub_node": stub.model_dump(mode="json"),
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            ),
        }

    if action == "world_expand_stub":
        nid = str(params["node_id"]).strip()
        world_now = rt.world_overlay.materialize_world()
        chron = evaluate_chronology(world_now, rt.engine.state.elapsed_world_seconds)
        jit = expand_stub_node(
            rt.world_overlay.base_template,
            rt.world_overlay.overlay,
            nid,
            seed=rt.engine.campaign.scene_seed,
            season_id=chron.season_id,
            time_band=chron.time_band,
        )
        rt.world_overlay = WorldOverlayEngine(
            rt.world_overlay.base_template,
            jit.overlay,
            campaign_id=rt.engine.campaign.campaign_id,
        )
        floor_idx = rt._node_floors.get(nid, 0)
        _register_world_node_into_engine(rt, jit.expanded_node, floor_idx=floor_idx)
        for child in jit.child_nodes:
            _register_world_node_into_engine(rt, child, floor_idx=floor_idx)
        _sync_world_edges_into_rooms(rt, rt.world_overlay.materialize_world().edges)
        return {
            "expanded_node": jit.expanded_node.model_dump(mode="json"),
            "child_count": len(jit.child_nodes),
            "already_expanded": jit.already_expanded,
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            ),
        }

    if action == "world_update_ontology_and_edge":
        nid = str(params.get("node_id") or rt.engine.adventure.start_room_id).strip()
        node = rt.world_overlay.resolve_node(nid)
        if node is None:
            raise KeyError(f"Unknown world node '{nid}'.")
        era_profile = str(
            params.get("era_and_genre_profile") or params.get("tech_tier") or "generic"
        )
        anach_raw = params.get("forbidden_anachronisms")
        anach = (
            tuple(str(x).strip() for x in anach_raw if str(x).strip())
            if isinstance(anach_raw, Sequence) and not isinstance(anach_raw, (str, bytes))
            else ()
        )
        ontology = SettingOntologyBlock(
            era_and_genre_profile=era_profile,
            forbidden_anachronisms=anach,
        )
        z_stratum = str(params.get("world_z_stratum") or node.world_z_stratum)
        scale_val = max(0, min(4, int(str(params.get("scale", node.scale)))))
        updated_node = node.model_copy(
            update={
                "scale": cast(WorldScale, scale_val),
                "world_z_stratum": z_stratum,
                "ontology_override": ontology,
                "provenance": "gm_edit",
            }
        )
        rt.world_overlay.upsert_node(updated_node)

        edge_id = str(params.get("edge_id") or "").strip()
        if edge_id:
            edge = rt.world_overlay.resolve_edge(edge_id)
            if edge is not None:
                locked = bool(params.get("locked", edge.locked))
                key_item = str(params.get("key_item_id") or "").strip() or None
                rt.world_overlay.upsert_edge(
                    edge.model_copy(
                        update={"locked": locked, "key_item_id": key_item, "provenance": "gm_edit"}
                    )
                )
        return {
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            )
        }

    if action == "world_stamp_settlement":
        parent_id = str(params.get("parent_node_id") or rt.engine.adventure.start_room_id).strip()
        sname = str(params.get("settlement_name") or "Crossroads Haven").strip()
        raw_dists = params.get("districts")
        raw_venues = params.get("establishments")
        districts = (
            [str(x) for x in raw_dists]
            if isinstance(raw_dists, Sequence) and not isinstance(raw_dists, (str, bytes))
            else [
                s.strip() for s in str(raw_dists or "Market Ward, Harbor").split(",") if s.strip()
            ]
        )
        venues = (
            [str(x) for x in raw_venues]
            if isinstance(raw_venues, Sequence) and not isinstance(raw_venues, (str, bytes))
            else [
                s.strip()
                for s in str(raw_venues or "Wayfarer Guildhall, Supply Depot").split(",")
                if s.strip()
            ]
        )
        nodes, edges = build_settlement_nodes_and_edges(parent_id, sname, districts, venues)
        for nd in nodes:
            rt.world_overlay.upsert_node(nd)
            _register_world_node_into_engine(rt, nd, floor_idx=0)
        for ed in edges:
            rt.world_overlay.upsert_edge(ed)
        _sync_world_edges_into_rooms(rt, rt.world_overlay.materialize_world().edges)
        return {
            "created_nodes": len(nodes),
            "created_edges": len(edges),
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            ),
        }

    if action == "world_upsert_faction_clock":
        cid = str(
            params.get("clock_id") or f"clock_{len(rt.world_template.faction_clocks) + 1}"
        ).strip()
        fid = str(params.get("faction_id") or "faction_alpha").strip()
        label = str(params.get("label") or cid).strip()
        segments = max(1, int(str(params.get("segments", 6))))
        tick_sec = max(0, int(str(params.get("tick_interval_seconds", 3600))))
        gm_only = bool(params.get("gm_only", False))
        spec = FactionClockSpec(
            clock_id=cid,
            faction_id=fid,
            label=label,
            segments=segments,
            initial_value=int(str(params.get("initial_value", 0))),
            tick_interval_seconds=tick_sec,
            gm_only=gm_only,
            completion_summary=str(params.get("completion_summary") or f"{label} completed."),
        )
        clocks = dict(rt.world_template.faction_clocks)
        clocks[cid] = spec
        rt.world_template = rt.world_template.model_copy(update={"faction_clocks": clocks})
        rt.world_overlay = WorldOverlayEngine(
            rt.world_template,
            rt.world_overlay.overlay,
            campaign_id=rt.engine.campaign.campaign_id,
        )
        disp_target = str(params.get("target_faction_id") or "").strip()
        disp_val = str(params.get("disposition") or "").strip()
        if disp_target and disp_val:
            row = dict(rt.faction_dispositions.get(fid, {}))
            row[disp_target] = disp_val
            rt.faction_dispositions[fid] = row
        return {
            "clock": spec.model_dump(mode="json"),
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            ),
        }

    if action == "world_tick_faction_clock":
        cid = str(params["clock_id"]).strip()
        delta = int(str(params.get("delta", 1)))
        res = tick_faction_clock(
            rt.world_overlay.materialize_world(),
            rt.world_overlay.overlay,
            cid,
            delta=delta,
            trigger_reason="gm_studio",
            ruleset=rt.engine.ruleset,
            scene_state=rt.engine.state,
        )
        rt.world_overlay = WorldOverlayEngine(
            rt.world_overlay.base_template,
            res.overlay,
            campaign_id=rt.engine.campaign.campaign_id,
        )
        for vm_evt in res.vm_events:
            rt.engine._apply_new_event(
                vm_evt.model_copy(update={"event_id": rt.engine._next_event_id()})
            )
        sync_event_store(rt)
        return {
            "events": [e.model_dump(mode="json") for e in res.events],
            "world_state": serialize_world_studio_state(
                rt.world_overlay,
                rt.dungeon_graph,
                is_gm_view=True,
                faction_dispositions=rt.faction_dispositions,
            ),
        }

    if action == "world_estimate_and_deploy_encounter":
        raw_adv = params.get("adversaries")
        adv_list: list[Mapping[str, object]] = (
            [cast(Mapping[str, object], a) for a in raw_adv if isinstance(a, Mapping)]
            if isinstance(raw_adv, Sequence) and not isinstance(raw_adv, (str, bytes))
            else [
                {
                    "name": str(params.get("adversary_name") or "Raider Unit"),
                    "count": int(str(params.get("count", 2))),
                    "threat_rating": float(str(params.get("threat_rating", 1.0))),
                    "pool_value": int(str(params.get("pool_value", 10))),
                }
            ]
        )
        party_ents = [
            e
            for eid, e in rt.engine.state.entities.items()
            if e.is_player_controlled and not eid.startswith("__")
        ] or [rt.engine.state.entities[rt.engine.active_entity_id]]
        threat = estimate_encounter_threat(rt.engine.ruleset, party_ents, adv_list)
        deployed_ids: list[str] = []
        if bool(params.get("deploy", False)):
            cur_rm = rt.engine.entity_rooms.get(
                rt.engine.active_entity_id, rt.engine.adventure.start_room_id
            )
            prim_pool = str(threat["primary_pool"])
            for idx, adv in enumerate(adv_list, start=1):
                cnt = max(1, int(str(adv.get("count", 1))))
                pool_val = max(1, int(str(adv.get("pool_value", 10))))
                base_name = str(adv.get("name") or f"Adversary {idx}").strip()
                base_props: dict[str, ScalarValue] = {
                    pid: prop.default_value
                    for pid, prop in rt.engine.ruleset.properties.items()
                    if prop.formula is None
                }
                for unit in range(1, cnt + 1):
                    eid = f"enc_{len(rt.engine.state.entities) + 1}_{unit}"
                    while eid in rt.engine.state.entities:
                        eid = f"{eid}_x"
                    new_ent = EntityState(
                        entity_id=eid,
                        name=f"{base_name} #{unit}" if cnt > 1 else base_name,
                        is_player_controlled=False,
                        tags=("adversary", "encounter"),
                        base_properties=base_props,
                        pools={prim_pool: pool_val},
                    )
                    rt.engine._apply_new_event(
                        VmEvent(
                            event_id=rt.engine._next_event_id(),
                            event_type="ENTITY_SPAWNED",
                            actor_id="gm",
                            payload={"entity": new_ent.model_dump(mode="json")},
                        )
                    )
                    rt.engine.entity_rooms[eid] = cur_rm
                    deployed_ids.append(eid)
            sync_event_store(rt)
            rt._sync_room_maps_with_engine()
        return {
            "threat": threat,
            "deployed_entity_ids": deployed_ids,
        }

    return None


__all__ = [
    "advance_living_world_for_elapsed_time",
    "apply_world_room_transition",
    "begin_lifecycle_session",
    "check_edge_traversal_before_move",
    "dispatch_world_studio_action",
    "end_lifecycle_session",
    "fork_timeline_branch",
    "get_usage_summary_payload",
    "init_event_store_and_recovery",
    "list_session_reports",
    "list_timeline_state",
    "load_or_init_budget",
    "maybe_tick_ambient_on_turn",
    "set_usage_budget",
    "switch_timeline_branch",
    "sync_event_store",
    "verify_crash_recovery",
    "wrap_up_lifecycle_session",
]
