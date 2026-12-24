"""Phase 4 Director, Co-GM, Mercy, Dialogue, Custom Tables & Quest helpers for SessionRuntime."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Literal, cast

import yaml

from app.agents import (
    FALLBACK_STATUS_BADGE,
    AbandonmentProposal,
    AiFallbackRouter,
    AiGmOrchestrator,
    CampaignArcPlan,
    ClueSourceKind,
    ClueSourceSpec,
    CoGmAutomationMode,
    CoGmDomain,
    ContextSectionInput,
    CustomTableKind,
    CustomTableSpec,
    EpisodeBlueprint,
    FrontThreatSpec,
    GmDifficultyConfig,
    GmStylePresetId,
    LlmProviderConfig,
    LlmProviderName,
    LlmRequest,
    LlmRouter,
    MysteryClueMatrix,
    MysteryRevelationSpec,
    OracleOdds,
    PromptTemplateSpec,
    QuestGraph,
    QuestObjectiveSpec,
    QuestStageSpec,
    SceneBeatCard,
    WeightedTableEntry,
    advance_episode_beat,
    advance_episode_for_scene,
    advance_front_threat,
    build_gm_preset_config,
    discover_clue_source,
    evaluate_anti_tpk,
    evaluate_behind_screen_roll,
    evaluate_blunder_and_hints,
    evaluate_encounter_scaling,
    evaluate_quest_trigger,
    finalize_quest_abandonment,
    gm_override_abandonment,
    match_freeform_intent,
    player_safe_clue_summary,
    player_safe_quest_view,
    propose_emergent_quest,
    propose_quest_abandonment,
    resolve_companion_confrontation,
    resolve_improvised_stunt,
    vote_quest_abandonment,
)
from app.agents.contracts import (
    DeedFact,
    DialogueOutcomeSpec,
    DialogueSocialAction,
    StuntOutcomeKind,
)
from app.agents.deterministic_dialogue_broker import disposition_tier_for_score
from app.agents.gm_difficulty_and_mercy_director import (
    AntiTpkPolicy,
    EncounterScalingMode,
    EnemyRuthlessness,
    HintPolicy,
    RollFudgingPolicy,
)
from app.agents.quest_director import (
    CampaignStructureMode,
    CompanionStakeTier,
    TriggerKind,
)
from app.cli.models import (
    HeadlessSeatRole,
    MudTurnResult,
    RoomNodeSpec,
    resolve_headless_secret,
)
from app.cli.starter_adventure import _to_item_node
from app.ingestion.compendium_index import CompendiumEntry, SourceCitation
from app.media.contracts import AudioMoodTag
from app.ruleset_vm.covert_ops import is_target_visible_to_observer, resolve_perceived_identity
from app.ruleset_vm.inventory_graph import ItemNode, add_item
from app.ruleset_vm.rng import DeterministicRngStream
from app.ruleset_vm.vm import VmEvent, compute_entity_view, state_hash
from app.storage import ChronicleLogEntry
from app.storage.event_store import utc_now_iso
from app.vtt import MapAnnotation
from app.world_gen.chronology import evaluate_chronology
from app.world_gen.contracts import CampaignWorldOverlay, ChronologySnapshot
from app.world_gen.cow_overlay import WorldOverlayEngine

if TYPE_CHECKING:
    from app.cli.session_runtime import SessionRuntime


def int_val(raw: object, default: int = 0) -> int:
    """Parse int from untyped RPC params safely."""
    if isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)
    if isinstance(raw, str):
        try:
            return int(raw.strip())
        except ValueError:
            return default
    return default


def float_val(raw: object, default: float = 0.0) -> float:
    """Parse float from untyped RPC params safely."""
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.strip())
        except ValueError:
            return default
    return default


def build_configured_llm_router(
    rt: SessionRuntime,
    *,
    ai_provider: str,
    model_override: str | None = None,
    endpoint_override: str | None = None,
    api_key_override: str | None = None,
    tier_override: str | None = None,
) -> LlmRouter:
    """Construct LlmRouter configured cleanly from env/secrets & optional hot-swap overrides."""
    prov: LlmProviderName = (
        cast(LlmProviderName, ai_provider)
        if ai_provider in {"ollama", "openai", "anthropic", "gemini"}
        else "none"
    )
    if tier_override in {"tier_a_none", "tier_b_local", "tier_c_cloud"}:
        tier = cast(Literal["tier_a_none", "tier_b_local", "tier_c_cloud"], tier_override)
    elif prov == "none":
        tier = "tier_a_none"
    elif prov == "ollama":
        tier = "tier_b_local"
    else:
        tier = "tier_c_cloud"

    ollama_url = (
        resolve_headless_secret("OLLAMA_BASE_URL", config_dir=rt.config_dir)
        or "http://127.0.0.1:11434"
    )
    ollama_model = (
        resolve_headless_secret("OLLAMA_MODEL", config_dir=rt.config_dir) or "llama3.1:8b"
    )
    model = model_override or "deterministic-zero-ai"
    base_url = endpoint_override or "http://127.0.0.1:11434"
    api_key = api_key_override or ""

    if prov == "ollama":
        model = model_override or ollama_model
        base_url = endpoint_override or ollama_url
    elif prov == "openai":
        model = model_override or "gpt-4o-mini"
        base_url = endpoint_override or "https://api.openai.com/v1"
        api_key = api_key_override or (
            resolve_headless_secret("OPENAI_API_KEY", config_dir=rt.config_dir) or ""
        )
    elif prov == "anthropic":
        model = model_override or "claude-3-5-haiku-latest"
        base_url = endpoint_override or "https://api.anthropic.com/v1"
        api_key = api_key_override or (
            resolve_headless_secret("ANTHROPIC_API_KEY", config_dir=rt.config_dir) or ""
        )
    elif prov == "gemini":
        model = model_override or "gemini-2.0-flash"
        base_url = endpoint_override or "https://generativelanguage.googleapis.com/v1beta"
        api_key = api_key_override or (
            resolve_headless_secret("GEMINI_API_KEY", config_dir=rt.config_dir) or ""
        )

    return LlmRouter(
        LlmProviderConfig(
            tier=tier,
            provider=prov,
            model=model,
            base_url=base_url,
            api_key=api_key,
        ),
        usage_ledger=rt.usage_ledger,
        budget_config=rt.budget_config,
    )


def seed_phase4_quest_and_plan_state(rt: SessionRuntime) -> None:
    """Seed QuestGraph, MysteryClueMatrix & CampaignArcPlan from loaded adventure data."""
    adv = rt.engine.adventure
    stages_map: dict[str, QuestStageSpec] = {}
    stage_list = list(adv.quest_stages)
    for idx, st in enumerate(stage_list):
        next_sid = stage_list[idx + 1].stage_id if idx + 1 < len(stage_list) else None
        trig_kind: TriggerKind = "room"
        trig_target = adv.start_room_id
        poi_node: str | None = (
            st.complete_if_visited_rooms[0] if st.complete_if_visited_rooms else None
        )
        if st.complete_if_flags:
            trig_kind = "rp_milestone"
            trig_target = st.complete_if_flags[0]
        elif st.complete_if_visited_rooms:
            trig_kind = "room"
            trig_target = st.complete_if_visited_rooms[0]
        elif st.complete_if_items:
            trig_kind = "item"
            trig_target = st.complete_if_items[0]
        elif st.complete_if_defeated_npcs:
            trig_kind = "kill"
            trig_target = st.complete_if_defeated_npcs[0]
        elif st.complete_if_clocks:
            trig_kind = "clock"
            trig_target = next(iter(st.complete_if_clocks))

        stages_map[st.stage_id] = QuestStageSpec(
            stage_id=st.stage_id,
            title=st.title,
            player_summary=st.objective,
            hidden_gm_notes=st.hint,
            next_stage_id=next_sid,
            is_terminal_success=(idx == len(stage_list) - 1),
            objectives=(
                QuestObjectiveSpec(
                    objective_id=f"obj_{st.stage_id}",
                    description=st.objective or st.title,
                    trigger_kind=trig_kind,
                    trigger_target=trig_target,
                    target_poi_node_id=poi_node,
                    completed=(st.stage_id in rt.engine.completed_stages),
                ),
            ),
        )

    main_qid = f"quest_{adv.module_id}_main"
    if adv.quest_graphs:
        for raw_qg in adv.quest_graphs:
            qg = QuestGraph.model_validate(raw_qg)
            rt.quests[qg.quest_id] = qg
        main_candidate = next(
            (q.quest_id for q in rt.quests.values() if q.tier == "main_arc"),
            next(iter(rt.quests), None),
        )
        rt.tracked_quest_id = main_candidate
    elif stages_map:
        first_pending = next(
            (s.stage_id for s in stage_list if s.stage_id not in rt.engine.completed_stages),
            stage_list[-1].stage_id,
        )
        all_done = all(s.stage_id in rt.engine.completed_stages for s in stage_list)
        rt.quests[main_qid] = QuestGraph(
            quest_id=main_qid,
            title=adv.title,
            tier="main_arc",
            status="completed" if all_done else "active",
            current_stage_id=first_pending,
            completed_stage_ids=tuple(sorted(rt.engine.completed_stages)),
            linked_poi_node_ids=tuple(
                sorted({rid for s in stage_list for rid in s.complete_if_visited_rooms if rid})
            ),
            stages=stages_map,
            locked_by_gm=True,
        )
        rt.tracked_quest_id = main_qid

    if adv.clue_matrix is not None:
        rt.clue_matrix = MysteryClueMatrix.model_validate(adv.clue_matrix)
        for rev in rt.clue_matrix.revelations.values():
            for src in rev.clue_sources:
                if src.discovered:
                    rt.engine.discovered_clues.add(src.source_id)
    else:
        prop_clues = [
            ClueSourceSpec(
                source_id=f"clue_prop_{rm.room_id}_{p.prop_id}",
                kind="room_prop",
                label=f"{p.name} ({rm.name})",
                target_id=p.prop_id,
            )
            for rm in rt.engine.rooms.values()
            for p in rm.props
        ]
        npc_clues = [
            ClueSourceSpec(
                source_id=f"clue_npc_{npc.entity_id}_{tp.topic_id}",
                kind="rumor" if tp.is_rumor else "npc_dialogue",
                label=f"{npc.name}: {tp.topic_id}",
                target_id=f"{npc.entity_id}:{tp.topic_id}",
            )
            for npc in adv.npcs
            for tp in npc.topics
        ]
        sources = tuple((prop_clues + npc_clues)[:8])
        rt.clue_matrix = MysteryClueMatrix(
            matrix_id=f"clues_{adv.module_id}",
            title=adv.title,
            revelations={
                "rev_main": MysteryRevelationSpec(
                    revelation_id="rev_main",
                    title=adv.title,
                    clue_sources=sources,
                )
            },
        )

    if adv.episodes:
        episodes: dict[str, EpisodeBlueprint] = {}
        for raw_ep in adv.episodes:
            ep_obj = EpisodeBlueprint.model_validate(raw_ep)
            episodes[ep_obj.episode_id] = ep_obj
    else:
        scene_cards = tuple(
            SceneBeatCard(
                scene_id=f"scene_{idx + 1}",
                title=st.title,
                room_id=(
                    st.complete_if_visited_rooms[0]
                    if st.complete_if_visited_rooms
                    else adv.start_room_id
                ),
                summary=st.objective,
            )
            for idx, st in enumerate(stage_list)
        )
        ep = EpisodeBlueprint(
            episode_id="ep_01",
            title=f"{adv.title} — Episode 1",
            scene_playlist=tuple(c.scene_id for c in scene_cards),
            scene_cards=scene_cards,
        )
        episodes = {"ep_01": ep}

    if adv.fronts:
        fronts: dict[str, FrontThreatSpec] = {}
        existing_clocks = dict(rt.engine.state.clocks)
        for raw_fr in adv.fronts:
            fr_obj = FrontThreatSpec.model_validate(raw_fr)
            if fr_obj.clock_id in existing_clocks:
                cur_clk = min(fr_obj.segments, max(0, existing_clocks[fr_obj.clock_id]))
                fr_obj = fr_obj.model_copy(
                    update={"current_value": cur_clk, "resolved": cur_clk >= fr_obj.segments}
                )
            else:
                existing_clocks[fr_obj.clock_id] = fr_obj.current_value
                rt.engine._apply_new_event(
                    VmEvent(
                        event_id=rt.engine._next_event_id(),
                        event_type="CLOCK_ADVANCED",
                        actor_id=f"front:{fr_obj.front_id}",
                        payload={
                            "clock_id": fr_obj.clock_id,
                            "new_value": fr_obj.current_value,
                        },
                    )
                )
            fronts[fr_obj.front_id] = fr_obj
    else:
        fronts = {
            f"front_{cid}": FrontThreatSpec(
                front_id=f"front_{cid}",
                title=cid.replace("_", " ").title(),
                impending_doom=f"Clock '{cid}' reaches critical escalation.",
                clock_id=cid,
                segments=6,
                current_value=min(6, max(0, val)),
                resolved=(val >= 6),
            )
            for cid, val in sorted(rt.engine.state.clocks.items())
        }
    rt.campaign_plan = CampaignArcPlan(
        plan_id=f"plan_{adv.module_id}",
        title=adv.title,
        structure_mode=adv.campaign_structure_mode,
        act_titles=adv.act_titles or tuple(s.title for s in stage_list),
        front_threats=fronts,
        episodes=episodes,
    )


def maybe_precheck_blunder(
    rt: SessionRuntime,
    raw_command: str,
    *,
    seat_id: str,
) -> MudTurnResult | None:
    """Pause lethal reckless commands if difficulty config enables diegetic nudges."""
    if rt.difficulty_config.hint_policy != "diegetic_nudges":
        return None
    stripped = raw_command.strip()
    lower = stripped.lower()
    if lower.startswith(("confirm_blunder", "hint", "look", "quest", "sheet", "help", "?")):
        return None

    risky_verbs = ("attack", "strike", "charge", "dive", "leap", "provoke", "ambush")
    has_risky_verb = any(lower.startswith(v) or f" {v} " in lower for v in risky_verbs)
    lead = rt.engine.state.entities.get(rt.engine.active_entity_id)
    critical_pool = False
    if lead is not None:
        view = compute_entity_view(rt.engine.ruleset, lead)
        for pid, val in view.pools.items():
            pmax = view.pool_maxes.get(pid)
            if pmax is not None and pmax > 0 and (float(val) / float(pmax)) <= 0.30:
                critical_pool = True
                break
    room_id = rt.engine.entity_rooms.get(
        rt.engine.active_entity_id, rt.engine.adventure.start_room_id
    )
    cur_room = rt.engine.rooms.get(room_id)
    hazard_tags = ("lethal_hazard",) if (has_risky_verb and critical_pool) else ()
    if not has_risky_verb and not hazard_tags:
        return None

    target_tier = 4 if (cur_room and cur_room.entry_hazard_action_id) or critical_pool else 2
    dec = evaluate_blunder_and_hints(
        rt.difficulty_config,
        target_threat_tier=target_tier,
        party_tier=1,
        hazard_tags=hazard_tags,
    )
    if not dec.trigger_are_you_sure_warning:
        return None

    rt.pending_blunder_warnings[seat_id] = {
        "warning_id": f"blunder_{rt.engine.state.event_seq + 1}",
        "command_raw": stripped,
        "seat_id": seat_id,
        "warning_message": dec.warning_message,
        "suggested_safer_action": (
            "Take cover, inspect the room, or recover depleted resources first."
        ),
    }
    return MudTurnResult(
        command_raw=stripped,
        category="meta",
        current_room_id=room_id,
        state_hash=state_hash(rt.engine.state),
        event_seq=rt.engine.state.event_seq,
        elapsed_world_seconds=rt.engine.state.elapsed_world_seconds,
        output_lines=(
            f"[Are You Sure?] {dec.warning_message}",
            "Confirm with 'confirm_blunder' or use the UI prompt to proceed anyway.",
        ),
        adventure_outcome=rt.engine.adventure_outcome,
    )


def handle_pre_engine_command(
    rt: SessionRuntime,
    raw_command: str,
    *,
    seat_id: str,
    seat_role: HeadlessSeatRole,
) -> MudTurnResult | None:
    """Handle `/stunt`, `hint`, `confirm_blunder`, and `quest abandon` cleanly."""
    stripped = raw_command.strip()
    lower = stripped.lower()
    room_id = rt.engine.entity_rooms.get(
        rt.engine.active_entity_id, rt.engine.adventure.start_room_id
    )

    if lower.startswith("confirm_blunder"):
        pending = rt.pending_blunder_warnings.pop(seat_id, None)
        if pending is None:
            no_op_res = MudTurnResult(
                command_raw=stripped,
                category="meta",
                current_room_id=room_id,
                state_hash=state_hash(rt.engine.state),
                event_seq=rt.engine.state.event_seq,
                elapsed_world_seconds=rt.engine.state.elapsed_world_seconds,
                output_lines=("No pending blunder confirmation.",),
                adventure_outcome=rt.engine.adventure_outcome,
            )
            return rt.record_mud_turn(no_op_res, seat_id=seat_id)
        orig = str(pending["command_raw"])
        return rt.execute_mud_command(
            orig,
            seat_id=seat_id,
            seat_role=seat_role,
            skip_blunder_check=True,
        )

    if lower.startswith(("/stunt", "stunt ")):
        stunt_text = stripped[6:].strip() if lower.startswith("/stunt") else stripped[5:].strip()
        stunt_text = stunt_text or "improvise a daring tactical maneuver"
        rt._stunt_counter += 1
        actor = rt.engine.state.entities[rt.engine.active_entity_id]
        others = [
            eid
            for eid, rmid in sorted(rt.engine.entity_rooms.items())
            if eid != rt.engine.active_entity_id
            and not eid.startswith("__")
            and rmid == room_id
            and eid in rt.engine.state.entities
        ]
        proposal = match_freeform_intent(
            rt.engine.ruleset,
            actor,
            stunt_text,
            target_entity_id=others[0] if others else None,
            prompt_seq=rt._stunt_counter,
        )
        rt.pending_roll_prompts[proposal.prompt_id] = proposal
        safe_summary = rt.safety_pipeline.filter_narrative_output(
            proposal.action_summary,
            prefer_substitution=True,
        ).output_text
        safe_stakes = rt.safety_pipeline.filter_narrative_output(
            proposal.stakes_summary,
            prefer_substitution=True,
        ).output_text
        stunt_res = MudTurnResult(
            command_raw=stripped,
            category="meta",
            current_room_id=room_id,
            state_hash=state_hash(rt.engine.state),
            event_seq=rt.engine.state.event_seq,
            elapsed_world_seconds=rt.engine.state.elapsed_world_seconds,
            output_lines=(
                f"[Improvised Stunt Card: {proposal.prompt_id}] {safe_summary}",
                f"Stakes: {safe_stakes} (DC {proposal.difficulty_target})",
                (
                    "Outcomes: improvised_damage_push | inflict_condition | "
                    "create_advantage | traverse_obstacle"
                ),
            ),
            adventure_outcome=rt.engine.adventure_outcome,
        )
        return rt.record_mud_turn(stunt_res, seat_id=seat_id)

    if lower in {"hint", "/hint"}:
        res = rt.engine.execute_command("hint", seat_id=seat_id, seat_role=seat_role)
        rt.hint_stage = min(3, rt.hint_stage + 1)
        active_st = rt.engine._active_quest_stage()
        ladder = (
            (
                active_st.hint
                if active_st and active_st.hint
                else "Inspect exits, props, and NPC topics."
            ),
            (
                f"Tactical Clue: Look closely around '{room_id}' or question locals for "
                "hidden unlocks."
            ),
            (
                f"Explicit Reveal: {active_st.objective}"
                if active_st
                else "Explicit Reveal: Complete remaining objectives."
            ),
        )
        dec = evaluate_blunder_and_hints(
            rt.difficulty_config,
            target_threat_tier=2,
            party_tier=1,
            hint_ladder=ladder,
            requested_stage=rt.hint_stage,
        )
        extra_line = (
            f"[Hint Stage {dec.hint_stage_revealed}/3] {dec.hint_text}"
            if dec.hint_text
            else f"[Hint Stage {rt.hint_stage}/3] {ladder[rt.hint_stage - 1]}"
        )
        enriched = res.model_copy(update={"output_lines": (*res.output_lines, extra_line)})
        return rt.record_mud_turn(enriched, seat_id=seat_id)

    if lower.startswith("quest abandon"):
        parts = stripped.split()
        qid = parts[2] if len(parts) >= 3 else (rt.tracked_quest_id or next(iter(rt.quests), ""))
        if qid and qid in rt.quests:
            prop = propose_quest_abandonment(rt.quests[qid], proposer_seat_id=seat_id)
            rt.pending_abandonments[qid] = prop
            if prop.status == "abandoned":
                rt.quests[qid] = finalize_quest_abandonment(rt.quests[qid], prop)
            abandon_res = MudTurnResult(
                command_raw=stripped,
                category="meta",
                current_room_id=room_id,
                state_hash=state_hash(rt.engine.state),
                event_seq=rt.engine.state.event_seq,
                elapsed_world_seconds=rt.engine.state.elapsed_world_seconds,
                output_lines=(
                    f"Quest '{rt.quests[qid].title}' abandonment status: {prop.status}.",
                ),
                adventure_outcome=rt.engine.adventure_outcome,
            )
            return rt.record_mud_turn(abandon_res, seat_id=seat_id)

    return None


def discover_clues_matching(
    rt: SessionRuntime,
    *,
    kind: ClueSourceKind | None = None,
    target_ids: Sequence[str] = (),
    source_ids: Sequence[str] = (),
) -> list[str]:
    """Discover matching ClueSourceSpecs, sync flags/quests, and return player-facing notes."""
    src_set = {s for s in source_ids if s}
    tgt_set = {t for t in target_ids if t}
    if not src_set and not tgt_set:
        return []
    notes: list[str] = []
    for rid in list(rt.clue_matrix.revelations):
        rev = rt.clue_matrix.revelations.get(rid)
        if rev is None:
            continue
        was_revealed = rev.revealed
        matched_sources: list[tuple[str, str, str | None]] = []
        for src in rev.clue_sources:
            if src.discovered:
                continue
            direct_hit = src.source_id in src_set
            kind_ok = kind is None or src.kind == kind
            tgt_hit = kind_ok and (
                (src.target_id is not None and src.target_id in tgt_set) or src.source_id in tgt_set
            )
            if direct_hit or tgt_hit:
                matched_sources.append((src.source_id, src.label, src.grants_flag))
        if not matched_sources:
            continue
        for sid, label, grants_flag in matched_sources:
            rt.clue_matrix = discover_clue_source(rt.clue_matrix, rid, sid)
            rt.engine.discovered_clues.add(sid)
            notes.append(f"[CLUE DISCOVERED] {label}")
            if grants_flag:
                rt.engine.story_flags.add(grants_flag)
                _advance_quests_for_trigger(rt, "rp_milestone", grants_flag)
        updated_rev = rt.clue_matrix.revelations.get(rid)
        if updated_rev is not None and updated_rev.revealed and not was_revealed:
            summary = f": {updated_rev.secret_summary}" if updated_rev.secret_summary else ""
            notes.append(f"[REVELATION UNLOCKED] {updated_rev.title}{summary}")
            if updated_rev.grants_flag:
                rt.engine.story_flags.add(updated_rev.grants_flag)
                _advance_quests_for_trigger(rt, "rp_milestone", updated_rev.grants_flag)
    return notes


def advance_fronts_for_event(
    rt: SessionRuntime,
    *,
    elapsed_delta: int = 0,
    failed_roll: bool = False,
    scene_changed: bool = False,
    turn_increment: int = 0,
) -> list[str]:
    """Auto-advance Doomsday Fronts on elapsed time, failed rolls, scene changes, turns & flags."""
    if not rt.campaign_plan.front_threats:
        return []
    notes: list[str] = []
    fronts = dict(rt.campaign_plan.front_threats)
    plan_changed = False
    for fid in sorted(fronts):
        front = fronts[fid]
        if front.resolved:
            continue
        old_val = front.current_value
        state_clk = rt.engine.state.clocks.get(front.clock_id, old_val)
        if state_clk > old_val:
            synced = min(front.segments, state_clk)
            front = front.model_copy(
                update={"current_value": synced, "resolved": synced >= front.segments}
            )
            fronts[fid] = front
            plan_changed = True
            old_val = synced
            if front.resolved:
                notes.append(f"[IMPENDING DOOM] {front.title}: {front.impending_doom}")
                if front.doom_grants_flag:
                    rt.engine.story_flags.add(front.doom_grants_flag)
                    _advance_quests_for_trigger(rt, "rp_milestone", front.doom_grants_flag)
                continue

        steps = 0
        acc_sec = front.accumulated_seconds
        turns_acc = front.turns_since_advance
        trig_flags = list(front.triggered_flags)
        meta_changed = False

        if front.advance_interval_seconds > 0 and elapsed_delta > 0:
            acc_sec += elapsed_delta
            ticks = acc_sec // front.advance_interval_seconds
            acc_sec %= front.advance_interval_seconds
            steps += ticks
            meta_changed = True
        if front.advance_on_failed_roll and failed_roll:
            steps += 1
        if front.advance_on_scene_change and scene_changed:
            steps += 1
        if front.advance_every_n_turns > 0 and turn_increment > 0:
            turns_acc += turn_increment
            ticks = turns_acc // front.advance_every_n_turns
            turns_acc %= front.advance_every_n_turns
            steps += ticks
            meta_changed = True
        for req_flag in front.advance_on_flags:
            if req_flag in rt.engine.story_flags and req_flag not in trig_flags:
                trig_flags.append(req_flag)
                steps += 1
                meta_changed = True

        if steps > 0:
            advanced = advance_front_threat(front, steps=steps).model_copy(
                update={
                    "accumulated_seconds": acc_sec,
                    "turns_since_advance": turns_acc,
                    "triggered_flags": tuple(trig_flags),
                }
            )
            fronts[fid] = advanced
            plan_changed = True
            rt.engine._apply_new_event(
                VmEvent(
                    event_id=rt.engine._next_event_id(),
                    event_type="CLOCK_ADVANCED",
                    actor_id=f"front:{fid}",
                    payload={"clock_id": advanced.clock_id, "new_value": advanced.current_value},
                )
            )
            _advance_quests_for_trigger(rt, "clock", advanced.clock_id)
            for idx in range(old_val, advanced.current_value):
                if idx < len(advanced.grim_portents):
                    notes.append(f"[GRIM PORTENT] {advanced.title}: {advanced.grim_portents[idx]}")
            if advanced.resolved:
                notes.append(f"[IMPENDING DOOM] {advanced.title}: {advanced.impending_doom}")
                if advanced.doom_grants_flag:
                    rt.engine.story_flags.add(advanced.doom_grants_flag)
                    _advance_quests_for_trigger(rt, "rp_milestone", advanced.doom_grants_flag)
        elif meta_changed:
            fronts[fid] = front.model_copy(
                update={
                    "accumulated_seconds": acc_sec,
                    "turns_since_advance": turns_acc,
                    "triggered_flags": tuple(trig_flags),
                }
            )
            plan_changed = True

    if plan_changed:
        rt.campaign_plan = rt.campaign_plan.model_copy(update={"front_threats": fronts})
    return notes


def advance_active_episode_for_turn(
    rt: SessionRuntime,
    *,
    room_id: str,
    scene_changed: bool,
    turn_increment: int,
) -> list[str]:
    """Increment active EpisodeBlueprint turns and advance beats/mood on scene transitions."""
    if not rt.campaign_plan.episodes:
        return []
    ep_id = (
        "ep_01" if "ep_01" in rt.campaign_plan.episodes else next(iter(rt.campaign_plan.episodes))
    )
    ep = rt.campaign_plan.episodes[ep_id]
    updated = ep
    if turn_increment > 0:
        updated = advance_episode_beat(updated, turns_delta=turn_increment)
    if scene_changed:
        updated = advance_episode_for_scene(updated, room_id)
        card = next((c for c in updated.scene_cards if c.room_id == room_id), None)
        valid_moods = {
            "exploration",
            "tavern",
            "stealth_tension",
            "combat_skirmish",
            "combat_boss",
            "victory_stinger",
            "camp_rest",
            "mystery",
            "silence",
        }
        if card is not None and card.audio_mood in valid_moods:
            rt.last_audio_cue = rt.audio_director.transition_mood(
                cast(AudioMoodTag, card.audio_mood)
            )
    if updated == ep:
        return []
    eps = dict(rt.campaign_plan.episodes)
    eps[ep_id] = updated
    rt.campaign_plan = rt.campaign_plan.model_copy(update={"episodes": eps})
    notes: list[str] = []
    if updated.current_beat != ep.current_beat:
        notes.append(f"[EPISODE BEAT] {updated.title}: {updated.current_beat}")
    return notes


def _is_failed_action_event(rt: SessionRuntime, ev: VmEvent) -> str | None:
    if ev.event_type != "ACTION_EXECUTED":
        return None
    action_id = str(ev.payload.get("action_id") or "")
    tier_id = str(ev.payload.get("tier_id") or "").strip().lower()
    if not tier_id:
        return None
    act = rt.engine.ruleset.actions.get(action_id)
    if act is not None and act.resolution_id and act.resolution_id in rt.engine.ruleset.resolutions:
        for tier in rt.engine.ruleset.resolutions[act.resolution_id].tiers:
            if tier.tier_id.lower() == tier_id and tier.outcome_kind is not None:
                return action_id if tier.outcome_kind == "failure" else None
    if tier_id in {"failure", "fail", "miss", "crit_fail", "critical_failure"}:
        return action_id
    return None


def post_process_turn(
    rt: SessionRuntime,
    turn: MudTurnResult,
    *,
    seat_id: str,
    new_events: Sequence[VmEvent] = (),
) -> MudTurnResult:
    """Wire freeform AI GM orchestrator, DialogueBroker outcomes, Quest triggers & Scene digests."""
    cmd_lower = turn.command_raw.strip().lower()
    room_id = turn.current_room_id
    extra_notes: list[str] = []

    if cmd_lower.startswith(("talk ", "ask ", "speak ")) and turn.error is None:
        extra_notes.extend(
            _sync_npc_dialogue_turn(rt, turn.command_raw, room_id=room_id, seat_id=seat_id)
        )

    if turn.category == "narrative_fallback":
        turn = _route_freeform_through_orchestrator(rt, turn, seat_id=seat_id)

    scene_changed = room_id != rt.last_deed_room_id
    if scene_changed:
        prior_events = tuple(rt.engine.event_log[-10:])
        rt.deed_ledger.record_scene_digest_from_events(
            rt.engine.campaign.campaign_id,
            "default",
            rt.last_deed_room_id,
            prior_events,
        )
        rt.last_deed_room_id = room_id
        _advance_quests_for_trigger(rt, "room", room_id)

    failed_action_ids: set[str] = set()
    for ev in new_events:
        failed_aid = _is_failed_action_event(rt, ev)
        if failed_aid is not None:
            failed_action_ids.add(failed_aid)
        if ev.event_type == "CLOCK_ADVANCED":
            cid = str(ev.payload.get("clock_id", ""))
            if cid:
                _advance_quests_for_trigger(rt, "clock", cid)
        elif ev.event_type in {"ENTITY_DEFEATED", "ENTITY_INCAPACITATED"}:
            tid = str(ev.payload.get("target_id") or ev.payload.get("entity_id") or "")
            if tid:
                _advance_quests_for_trigger(rt, "kill", tid)
        elif ev.event_type == "ITEM_ADDED" or ev.event_type == "ITEM_TRANSFERRED":
            iid = str(ev.payload.get("item_id", ""))
            if iid:
                _advance_quests_for_trigger(rt, "item", iid)
        elif ev.event_type == "INVENTORY_EQUIPPED":
            inv_raw = ev.payload.get("inventory")
            if isinstance(inv_raw, Mapping) and isinstance(inv_raw.get("items"), Mapping):
                for raw_iid, raw_node in cast(Mapping[str, object], inv_raw["items"]).items():
                    _advance_quests_for_trigger(rt, "item", str(raw_iid))
                    if isinstance(raw_node, Mapping) and raw_node.get("template_id"):
                        tpl_id = str(raw_node["template_id"])
                        if tpl_id != str(raw_iid):
                            _advance_quests_for_trigger(rt, "item", tpl_id)

    if rt.engine.last_interacted_prop_id:
        prop_id = rt.engine.last_interacted_prop_id
        cur_rm = rt.engine.rooms.get(room_id)
        prop_spec = (
            next((p for p in cur_rm.props if p.prop_id == prop_id), None)
            if cur_rm is not None
            else None
        )
        src_ids = (prop_spec.reveals_clue_id,) if prop_spec and prop_spec.reveals_clue_id else ()
        extra_notes.extend(
            discover_clues_matching(
                rt,
                kind="room_prop",
                target_ids=(prop_id, f"clue_prop_{room_id}_{prop_id}"),
                source_ids=src_ids,
            )
        )

    if rt.engine.last_talked_topic is not None:
        t_npc_id, t_topic_id = rt.engine.last_talked_topic
        npc_spec = rt.engine._npc_specs.get(t_npc_id)
        tp_spec = (
            next((tp for tp in npc_spec.topics if tp.topic_id == t_topic_id), None)
            if npc_spec is not None
            else None
        )
        tp_targets = (
            f"{t_npc_id}:{t_topic_id}",
            f"{t_npc_id}_{t_topic_id}",
            f"clue_npc_{t_npc_id}_{t_topic_id}",
            t_topic_id,
        )
        tp_sources = (tp_spec.reveals_clue_id,) if tp_spec and tp_spec.reveals_clue_id else ()
        if tp_spec is not None and tp_spec.is_rumor:
            extra_notes.extend(
                discover_clues_matching(
                    rt, kind="rumor", target_ids=tp_targets, source_ids=tp_sources
                )
            )
            extra_notes.extend(
                discover_clues_matching(
                    rt, kind="npc_dialogue", target_ids=tp_targets, source_ids=tp_sources
                )
            )
        else:
            extra_notes.extend(
                discover_clues_matching(
                    rt, kind="npc_dialogue", target_ids=tp_targets, source_ids=tp_sources
                )
            )

    for npc_id in sorted(rt.engine.defeated_npcs):
        _advance_quests_for_trigger(rt, "kill", npc_id)
    for held_id in _held_item_ids(rt):
        _advance_quests_for_trigger(rt, "item", held_id)
        pc_inv = rt.engine.state.entity_inventories.get(rt.engine.active_entity_id)
        tpl_id = pc_inv.items[held_id].template_id if pc_inv and held_id in pc_inv.items else ""
        if tpl_id and tpl_id != held_id:
            _advance_quests_for_trigger(rt, "item", tpl_id)
        item_spec = rt.engine._item_specs.get(tpl_id or held_id) or rt.engine._item_specs.get(
            held_id
        )
        extra_notes.extend(
            discover_clues_matching(
                rt,
                kind="item",
                target_ids=(held_id, tpl_id) if tpl_id else (held_id,),
                source_ids=(
                    (item_spec.reveals_clue_id,) if item_spec and item_spec.reveals_clue_id else ()
                ),
            )
        )

    for q_flag in sorted(rt.engine.story_flags):
        _advance_quests_for_trigger(rt, "rp_milestone", q_flag)

    turn_inc = 0 if (turn.category == "meta" or turn.error is not None) else 1
    extra_notes.extend(
        advance_fronts_for_event(
            rt,
            failed_roll=bool(failed_action_ids),
            scene_changed=scene_changed,
            turn_increment=turn_inc,
        )
    )
    extra_notes.extend(
        advance_active_episode_for_turn(
            rt,
            room_id=room_id,
            scene_changed=scene_changed,
            turn_increment=turn_inc,
        )
    )

    for qid, quest in list(rt.quests.items()):
        if quest.status != "active":
            continue
        cur_stage = quest.stages.get(quest.current_stage_id)
        if cur_stage is None or not cur_stage.fail_forward_stage_id:
            continue
        clock_hit = cur_stage.fail_forward_on_clock_id is not None and rt.engine.state.clocks.get(
            cur_stage.fail_forward_on_clock_id, 0
        ) >= max(1, cur_stage.fail_forward_clock_threshold)
        action_hit = (
            cur_stage.fail_forward_on_failed_action_id is not None
            and cur_stage.fail_forward_on_failed_action_id in failed_action_ids
        )
        if clock_hit or action_hit:
            updated_q, changed = evaluate_quest_trigger(
                quest,
                "clock",
                cur_stage.fail_forward_on_clock_id
                or cur_stage.fail_forward_on_failed_action_id
                or "",
                fail_forward=True,
            )
            if changed:
                rt.quests[qid] = updated_q
                dest_st = updated_q.stages.get(updated_q.current_stage_id)
                if dest_st is not None:
                    extra_notes.append(f"[QUEST SHIFT] {updated_q.title}: {dest_st.title}")

    sync_adventure_quest_stages(rt)
    if rt.engine.adventure_outcome == "victory" or (
        len(rt.engine.completed_stages) > rt._last_completed_stage_count
    ):
        rt.hint_stage = 0
    rt._last_completed_stage_count = len(rt.engine.completed_stages)

    if new_events:
        party_ids = [
            eid
            for eid, ent in rt.engine.state.entities.items()
            if not eid.startswith("__")
            and (ent.is_player_controlled or eid == rt.engine.active_entity_id)
        ]
        if party_ids:
            downed = sum(
                1
                for eid in party_ids
                if any(
                    "incap" in c.lower() or "dead" in c.lower() or "defeat" in c.lower()
                    for c in rt.engine.state.entities[eid].conditions
                )
            )
            tpk_dec = evaluate_anti_tpk(
                rt.difficulty_config,
                incapacitated_ratio=float(downed) / float(len(party_ids)),
            )
            if tpk_dec.intervened:
                rt.last_mercy_decision = tpk_dec.model_dump(mode="json")

    if extra_notes:
        return turn.model_copy(update={"output_lines": (*turn.output_lines, *extra_notes)})
    return turn


def _discover_clues_for_dialogue_reply(
    rt: SessionRuntime,
    npc_id: str,
    matched_entry_id: str | None,
) -> list[str]:
    if not matched_entry_id:
        return []
    prof = rt.dialogue_broker.get_profile(npc_id)
    entry = next((e for e in prof.knowledge_entries if e.entry_id == matched_entry_id), None)
    topic_label = entry.topic_label if entry is not None else ""
    targets = (
        f"{npc_id}:{topic_label}" if topic_label else "",
        matched_entry_id,
        f"clue_npc_{npc_id}_{topic_label}" if topic_label else "",
        topic_label,
    )
    notes: list[str] = []
    if entry is not None and entry.is_rumor:
        notes.extend(discover_clues_matching(rt, kind="rumor", target_ids=targets))
    notes.extend(discover_clues_matching(rt, kind="npc_dialogue", target_ids=targets))
    return notes


def _sync_npc_dialogue_turn(
    rt: SessionRuntime,
    raw_cmd: str,
    *,
    room_id: str,
    seat_id: str,
) -> list[str]:
    """Mirror typed `talk`/`ask`/`speak` commands into DialogueBroker & Co-GM Whisper queue."""
    in_room_npcs = [
        npc
        for npc in rt.engine.adventure.npcs
        if rt.engine.entity_rooms.get(npc.entity_id) == room_id
    ]
    if not in_room_npcs:
        return []
    lower = raw_cmd.strip().lower()
    target_npc_id = in_room_npcs[0].entity_id
    for npc in in_room_npcs:
        if npc.entity_id.lower() in lower or npc.name.lower() in lower:
            target_npc_id = npc.entity_id
            break
    question = lower.split("about", 1)[1].strip() if "about" in lower else lower
    dir_resp = rt.gm_director.handle_dialogue(
        rt.dialogue_broker,
        target_npc_id,
        question,
        discovered_clues=_discovered_clue_ids(rt),
        held_items=_held_item_ids(rt),
        deed_tags=_current_deed_tags(rt),
    )
    notes: list[str] = []
    if dir_resp.dialogue_reply is not None:
        if dir_resp.mode == "suggest_whisper":
            _queue_whisper(
                rt,
                domain="npc_dialogue",
                seat_id=seat_id,
                summary=f"NPC dialogue suggestion for {target_npc_id}",
                narration_preview=dir_resp.narrative_text,
                deferred_npc_id=target_npc_id,
                deferred_outcome=dir_resp.dialogue_reply.outcome.model_dump(mode="json"),
            )
        elif dir_resp.mode == "auto_execute":
            apply_dialogue_outcome(rt, dir_resp.dialogue_reply.outcome, npc_id=target_npc_id)
            notes.extend(
                _discover_clues_for_dialogue_reply(
                    rt, target_npc_id, dir_resp.dialogue_reply.matched_entry_id
                )
            )
    return notes


def _route_freeform_through_orchestrator(
    rt: SessionRuntime,
    turn: MudTurnResult,
    *,
    seat_id: str,
) -> MudTurnResult:
    """Route unrecognized freeform input through AiGmOrchestrator + RollPromptProposal."""
    world_now = rt.world_overlay.materialize_world()
    node = world_now.nodes.get(turn.current_room_id)
    chron = evaluate_chronology(world_now, rt.engine.state.elapsed_world_seconds)
    recent_deeds = tuple(
        d.summary
        for d in rt.deed_ledger.query_deeds(campaign_id=rt.engine.campaign.campaign_id, limit=5)
    )
    active_st = rt.engine._active_quest_stage()
    room_action_ids = sorted(rt.engine.ruleset.actions)[:24]
    room_entity_ids = [
        eid
        for eid, rmid in sorted(rt.engine.entity_rooms.items())
        if rmid == turn.current_room_id and not eid.startswith("__")
    ]
    rules_slice_text = (
        f"Available actions: {', '.join(room_action_ids)}. "
        f"Entities in room: {', '.join(room_entity_ids)}."
    )
    ctx = ContextSectionInput(
        scene_text=node.description if node else turn.current_room_id,
        chronology_stamp=(
            f"{chron.season_name} · Day {chron.day_of_month} "
            f"{chron.hour:02d}:{chron.minute:02d} ({chron.time_band})"
        ),
        setting_stamp=rt.engine.ruleset.manifest.name,
        rules_slice=rules_slice_text,
        canonical_facts=recent_deeds,
        deed_summaries=recent_deeds,
        active_quest_summary=active_st.title if active_st else "",
    )
    rt.fallback_router.advance_tick()
    queued_id: str | None = None
    if rt.llm_router.config.tier != "tier_a_none":
        rt.llm_queue.enqueue(
            turn.current_room_id,
            LlmRequest(
                task_id="gm_turn",
                prompt_id="tool_proposal",
                prompt_text=turn.command_raw,
            ),
        )
        acquired = rt.llm_queue.acquire_next()
        if acquired is not None:
            queued_id = acquired.job_id
    try:
        ai_res = rt.ai_orchestrator.run_gm_turn(
            rt.engine.ruleset,
            rt.engine.state,
            actor_id=rt.engine.active_entity_id,
            player_input=turn.command_raw,
            context_sections=ctx,
            scene_node=node,
            chronology=chron,
            session_id=rt.engine.campaign.campaign_id,
            safety_directive=rt.safety_pipeline.system_prompt_directive(),
        )
    finally:
        if queued_id is not None:
            rt.llm_queue.complete_in_flight(queued_id)
    if not ai_res.used_deterministic_fallback:
        rt.engine._append_events(ai_res.vm_events, ai_res.scene_state)

    for prompt in ai_res.roll_prompts:
        rt._stunt_counter += 1
        uid = (
            prompt.prompt_id
            if prompt.prompt_id not in rt.pending_roll_prompts
            else f"prompt_{rt.engine.state.event_seq + rt._stunt_counter:05d}"
        )
        rt.pending_roll_prompts[uid] = prompt.model_copy(update={"prompt_id": uid})
    if not ai_res.roll_prompts:
        rt._stunt_counter += 1
        prop = match_freeform_intent(
            rt.engine.ruleset,
            rt.engine.state.entities[rt.engine.active_entity_id],
            turn.command_raw,
            prompt_seq=rt.engine.state.event_seq + rt._stunt_counter,
        )
        rt.pending_roll_prompts[prop.prompt_id] = prop

    cogm_mode = rt.gm_director.get_domain_mode("scene_description")
    if cogm_mode == "off":
        return turn.model_copy(update={"event_seq": rt.engine.state.event_seq})
    if cogm_mode == "suggest_whisper":
        _queue_whisper(
            rt,
            domain="scene_description",
            seat_id=seat_id,
            summary=f"Scene narration draft for '{turn.command_raw}'",
            narration_preview=ai_res.narration,
        )
        lines = list(turn.output_lines)
        if ai_res.status_badge:
            lines.append(ai_res.status_badge)
        lines.append("[Co-GM narration draft queued for GM approval.]")
        return turn.model_copy(
            update={
                "output_lines": tuple(lines),
                "event_seq": rt.engine.state.event_seq,
            }
        )

    lines = list(turn.output_lines)
    if ai_res.status_badge:
        lines.append(ai_res.status_badge)
    if ai_res.narration:
        lines.append(ai_res.narration)
    return turn.model_copy(
        update={
            "output_lines": tuple(lines),
            "event_seq": rt.engine.state.event_seq,
        }
    )


def _queue_whisper(
    rt: SessionRuntime,
    *,
    domain: CoGmDomain,
    seat_id: str,
    summary: str,
    narration_preview: str,
    suggested_action: str = "",
    deferred_npc_id: str | None = None,
    deferred_outcome: Mapping[str, object] | None = None,
    deferred_overlay: Mapping[str, object] | None = None,
) -> dict[str, object]:
    wid = f"whsp_{len(rt.pending_whispers) + 1:04d}"
    item: dict[str, object] = {
        "whisper_id": wid,
        "domain": domain,
        "seat_id": seat_id,
        "summary": summary,
        "narration_preview": narration_preview,
        "suggested_action": suggested_action,
        "status": "pending",
    }
    if deferred_npc_id:
        item["deferred_npc_id"] = deferred_npc_id
    if deferred_outcome is not None:
        item["deferred_outcome"] = dict(deferred_outcome)
    if deferred_overlay is not None:
        item["deferred_overlay"] = dict(deferred_overlay)
    rt.pending_whispers.append(item)
    return item


def _discovered_clue_ids(rt: SessionRuntime) -> tuple[str, ...]:
    found: list[str] = []
    for rev in rt.clue_matrix.revelations.values():
        for src in rev.clue_sources:
            if src.discovered:
                found.append(src.source_id)
    return tuple(found)


def _held_item_ids(rt: SessionRuntime, *, entity_id: str | None = None) -> tuple[str, ...]:
    eid = entity_id or rt.engine.active_entity_id
    inv = rt.engine.state.entity_inventories.get(eid)
    return tuple(sorted(inv.items)) if inv else ()


def _sync_overlay_rooms_to_engine(rt: SessionRuntime) -> None:
    mat = rt.world_overlay.materialize_world()
    exits_by_node: dict[str, dict[str, str]] = {}
    for edge in mat.edges.values():
        exits_by_node.setdefault(edge.from_node_id, {})[edge.direction_label] = edge.to_node_id
    for nid, node in mat.nodes.items():
        if nid not in rt.engine.rooms:
            rt.engine.rooms[nid] = RoomNodeSpec(
                room_id=nid,
                name=node.name,
                description=node.description or node.name,
                exits=exits_by_node.get(nid, {}),
                exposure_type=node.exposure_type or "outdoor",
                z_stratum=node.world_z_stratum or "z0_surface",
            )
        else:
            existing_rm = rt.engine.rooms[nid]
            merged_exits = {**existing_rm.exits, **exits_by_node.get(nid, {})}
            if merged_exits != existing_rm.exits:
                rt.engine.rooms[nid] = existing_rm.model_copy(update={"exits": merged_exits})
    rt.dungeon_graph = rt._build_dungeon_graph()
    rt._sync_room_maps_with_engine()


def sync_adventure_quest_stages(rt: SessionRuntime) -> None:
    """Keep SessionRuntime main QuestGraph synced with MudSessionEngine.completed_stages."""
    if rt.engine.adventure.quest_graphs:
        return
    main_qid = f"quest_{rt.engine.adventure.module_id}_main"
    quest = rt.quests.get(main_qid)
    if quest is None:
        return
    done_set = set(rt.engine.completed_stages)
    updated_stages: dict[str, QuestStageSpec] = {}
    for sid, st in quest.stages.items():
        stage_done = sid in done_set
        new_objs = tuple(obj.model_copy(update={"completed": stage_done}) for obj in st.objectives)
        updated_stages[sid] = st.model_copy(update={"objectives": new_objs})
    stage_order = [
        s.stage_id for s in rt.engine.adventure.quest_stages if s.stage_id in updated_stages
    ]
    if not stage_order:
        stage_order = list(updated_stages.keys())
    next_current = next(
        (sid for sid in stage_order if sid not in done_set),
        stage_order[-1] if stage_order else quest.current_stage_id,
    )
    all_done = bool(stage_order) and all(sid in done_set for sid in stage_order)
    rt.quests[main_qid] = quest.model_copy(
        update={
            "stages": updated_stages,
            "completed_stage_ids": tuple(sorted(done_set)),
            "current_stage_id": next_current,
            "status": "completed" if all_done else "active",
        }
    )


def _record_dialogue_chronicle(
    rt: SessionRuntime,
    *,
    npc_id: str,
    speaker_name: str,
    text: str,
    seat_id: str,
    actor_entity_id: str,
) -> None:
    if not text.strip():
        return
    rt._log_counter += 1
    room_id = rt.engine.entity_rooms.get(actor_entity_id, rt.engine.adventure.start_room_id)
    active_sid = (
        rt.active_session_record.session_id if rt.active_session_record is not None else "default"
    )
    active_bid = rt.event_store.get_pins().active_branch_id
    rt.chronicle_store.append_log(
        ChronicleLogEntry(
            log_id=f"log_{rt._log_counter:06d}_{rt.engine.state.event_seq}",
            campaign_id=rt.engine.campaign.campaign_id,
            session_id=active_sid,
            branch_id=active_bid,
            event_seq=rt.engine.state.event_seq,
            channel="ic_narrative",
            speaker_name=speaker_name,
            room_id=room_id,
            text=text,
            created_at_iso=utc_now_iso(seq=rt._log_counter),
        )
    )
    if room_id in rt.split_party_engine.rooms:
        rt.split_party_engine.rooms[room_id].room_log.append(f"{speaker_name}: {text}")
    _ = (npc_id, seat_id)


def _current_deed_tags(rt: SessionRuntime) -> tuple[str, ...]:
    tags: set[str] = set(rt.engine.story_flags)
    for deed in rt.deed_ledger.query_deeds(limit=200):
        tags.update(deed.tags)
    return tuple(sorted(tags))


def apply_dialogue_outcome(
    rt: SessionRuntime,
    outcome: object,
    *,
    npc_id: str | None = None,
    actor_entity_id: str | None = None,
) -> None:
    """Apply DialogueOutcomeSpec side effects (clues, items, clocks, deeds) to live runtime."""
    if not isinstance(outcome, DialogueOutcomeSpec):
        return
    mutated = False
    if outcome.reveal_clue_ids:
        discover_clues_matching(rt, source_ids=outcome.reveal_clue_ids)
    if outcome.advance_clock_id and outcome.advance_clock_delta:
        cur_val = rt.engine.state.clocks.get(outcome.advance_clock_id, 0)
        next_val = max(0, cur_val + outcome.advance_clock_delta)
        rt.engine._apply_new_event(
            VmEvent(
                event_id=rt.engine._next_event_id(),
                event_type="CLOCK_ADVANCED",
                actor_id="dialogue",
                payload={
                    "clock_id": outcome.advance_clock_id,
                    "new_value": next_val,
                },
            )
        )
        mutated = True
        _advance_quests_for_trigger(rt, "clock", outcome.advance_clock_id)
    pc_id = actor_entity_id or rt.engine.active_entity_id
    for gid in outcome.grant_item_ids:
        pc_inv = rt.engine.state.entity_inventories.get(pc_id)
        if pc_inv is not None and gid not in pc_inv.items:
            removed_src_id: str | None = None
            transferred_node: ItemNode | None = None
            for cand_src in (npc_id, "__scene_stash__"):
                if not cand_src:
                    continue
                src_inv = rt.engine.state.entity_inventories.get(cand_src)
                if src_inv is not None and gid in src_inv.items:
                    transferred_node = src_inv.items[gid].model_copy(
                        update={"owner_entity_id": pc_id}
                    )
                    removed_src_id = cand_src
                    break
            spec = rt.engine._item_specs.get(gid)
            node = (
                transferred_node
                if transferred_node is not None
                else (
                    _to_item_node(spec, owner_entity_id=pc_id)
                    if spec is not None
                    else ItemNode(
                        item_id=gid,
                        template_id=gid,
                        name=gid.replace("_", " ").title(),
                        owner_entity_id=pc_id,
                    )
                )
            )
            try:
                next_inv = add_item(pc_inv, node)
                if removed_src_id is not None:
                    src_inv = rt.engine.state.entity_inventories[removed_src_id]
                    new_src_items = {k: v for k, v in src_inv.items.items() if k != gid}
                    new_src_parents = {
                        k: v for k, v in src_inv.parent_container.items() if k != gid
                    }
                    rt.engine._apply_new_event(
                        VmEvent(
                            event_id=rt.engine._next_event_id(),
                            event_type="INVENTORY_EQUIPPED",
                            actor_id=npc_id or "dialogue",
                            payload={
                                "entity_id": removed_src_id,
                                "inventory": src_inv.model_copy(
                                    update={
                                        "items": new_src_items,
                                        "parent_container": new_src_parents,
                                    }
                                ).model_dump(mode="json"),
                            },
                        )
                    )
                rt.engine._apply_new_event(
                    VmEvent(
                        event_id=rt.engine._next_event_id(),
                        event_type="INVENTORY_EQUIPPED",
                        actor_id=npc_id or "dialogue",
                        payload={
                            "entity_id": pc_id,
                            "inventory": next_inv.model_dump(mode="json"),
                        },
                    )
                )
                rt.engine.item_locations.pop(gid, None)
                mutated = True
            except (ValueError, KeyError):
                pass
        _advance_quests_for_trigger(rt, "item", gid)
    if outcome.emit_deed_tag:
        rt.engine.story_flags.add(outcome.emit_deed_tag)
        rt.deed_ledger.record_deed(
            DeedFact(
                deed_id=f"deed_dlg_{rt.engine.state.event_seq}_{outcome.emit_deed_tag}",
                campaign_id=rt.engine.campaign.campaign_id,
                session_id=(
                    rt.active_session_record.session_id
                    if rt.active_session_record is not None
                    else "default"
                ),
                scene_id=rt.engine.entity_rooms.get(pc_id, rt.engine.adventure.start_room_id),
                event_seq=rt.engine.state.event_seq,
                actor_id=pc_id,
                location_id=rt.engine.entity_rooms.get(pc_id, rt.engine.adventure.start_room_id),
                tags=(outcome.emit_deed_tag,),
                summary=f"Dialogue outcome emitted '{outcome.emit_deed_tag}'",
                created_at_iso=utc_now_iso(seq=rt.engine.state.event_seq + 1),
            )
        )
        _advance_quests_for_trigger(rt, "rp_milestone", outcome.emit_deed_tag)
        mutated = True
    if outcome.unlock_merchant_tier:
        rt.engine.story_flags.add(f"merchant_tier:{npc_id or 'npc'}:{outcome.unlock_merchant_tier}")
        mutated = True
    if mutated:
        rt.engine._evaluate_world_progress()
        sync_adventure_quest_stages(rt)
        rt.sync_event_store()


def _advance_quests_for_trigger(
    rt: SessionRuntime,
    trigger_kind: TriggerKind,
    trigger_target: str,
) -> None:
    for qid, quest in list(rt.quests.items()):
        updated, changed = evaluate_quest_trigger(quest, trigger_kind, trigger_target)
        if changed:
            rt.quests[qid] = updated
            if updated.status == "completed":
                rt.hint_stage = 0


def _serialize_ai_status(rt: SessionRuntime) -> dict[str, object]:
    st = rt.fallback_router.get_status()
    return {
        **st.model_dump(mode="json"),
        "circuit_state": st.state,
        "status_badge": FALLBACK_STATUS_BADGE if st.state == "open" else "",
    }


def build_phase4_snapshot_sections(
    rt: SessionRuntime,
    *,
    is_gm_view: bool,
    seat_id: str,
    viewer_entity_id: str | None = None,
) -> dict[str, object]:
    """Build Phase 4 snapshot slices (`director`, `dialogue`, enriched `quests`)."""
    fb_status = _serialize_ai_status(rt)
    domains: dict[str, CoGmAutomationMode] = {
        dom: rt.gm_director.get_domain_mode(dom)
        for dom in (
            "scene_description",
            "npc_dialogue",
            "combat_tactics",
            "rules_oracle",
            "world_generation",
        )
    }

    viewer_eid = viewer_entity_id or rt.engine.active_entity_id
    pending_prompts = [
        p.model_dump(mode="json")
        for p in rt.pending_roll_prompts.values()
        if is_gm_view or p.actor_id == viewer_eid
    ]
    pending_jobs = [
        {
            "job_id": j.job_id,
            "prompt_id": j.request.prompt_id or j.request.task_id,
            "label": j.request.task_id,
            "scene_id": j.scene_id,
            "coalesced_count": j.coalesced_count,
            "status": j.status,
        }
        for j in rt.llm_queue.pending_jobs()
    ]

    cur_room_id = rt.engine.entity_rooms.get(viewer_eid, rt.engine.adventure.start_room_id)
    clues = _discovered_clue_ids(rt)
    held = _held_item_ids(rt, entity_id=viewer_eid)
    deed_tags = _current_deed_tags(rt)
    dialogue_npcs: list[dict[str, object]] = []
    for npc in rt.engine.adventure.npcs:
        if rt.engine.entity_rooms.get(npc.entity_id) != cur_room_id:
            continue
        if (
            not is_gm_view
            and viewer_eid in rt.engine.state.entities
            and npc.entity_id in rt.engine.state.entities
            and not is_target_visible_to_observer(
                rt.engine.ruleset, rt.engine.state, viewer_eid, npc.entity_id
            )
        ):
            continue
        prof = rt.dialogue_broker.get_profile(npc.entity_id)
        display_name = prof.name
        if not is_gm_view and npc.entity_id in rt.engine.state.entities:
            display_name = resolve_perceived_identity(
                rt.engine.ruleset,
                rt.engine.state,
                npc.entity_id,
                observer_id=viewer_eid if viewer_eid in rt.engine.state.entities else None,
            ).perceived_name
        tier = disposition_tier_for_score(prof.trust, prof.respect, prof.fear)
        chips = rt.dialogue_broker.list_topic_chips(
            npc.entity_id,
            discovered_clues=clues,
            held_items=held,
            deed_tags=deed_tags,
        )
        npc_entry: dict[str, object] = {
            "npc_id": prof.npc_id,
            "name": display_name,
            "disposition_tier": tier,
            "chips": [c.model_dump(mode="json") for c in chips],
        }
        if is_gm_view:
            npc_entry["trust"] = prof.trust
            npc_entry["respect"] = prof.respect
            npc_entry["fear"] = prof.fear
        dialogue_npcs.append(npc_entry)

    quest_views = [
        (q.model_dump(mode="json") if is_gm_view else player_safe_quest_view(q))
        for q in rt.quests.values()
    ]

    director_payload: dict[str, object] = {
        "ai_status": fb_status,
        "provider_config": rt.llm_router.config.model_dump(mode="json", exclude={"api_key"}),
        "has_api_key": bool(rt.llm_router.config.api_key),
        "ollama_base_url": rt.ollama_base_url,
        "ollama_model": rt.ollama_model,
        "pending_llm_jobs": pending_jobs,
        "cogm_domains": domains,
        "pending_whispers": [w for w in rt.pending_whispers if w.get("status") == "pending"]
        if is_gm_view
        else [],
        "pending_roll_prompts": pending_prompts,
        "pending_blunder_warning": rt.pending_blunder_warnings.get(seat_id),
        "gm_preset_id": rt.gm_preset_id,
        "difficulty_config": rt.difficulty_config.model_dump(mode="json"),
        "blunder_warning_enabled": rt.difficulty_config.hint_policy == "diegetic_nudges",
        "last_mercy_decision": rt.last_mercy_decision,
        "hint_stage": rt.hint_stage,
        "custom_tables": [
            {
                "table_id": t.table_id,
                "title": t.title,
                "kind": t.kind,
                "entry_count": len(t.entries),
                "entries": [e.model_dump(mode="json") for e in t.entries] if is_gm_view else [],
            }
            for t in rt.custom_tables.list_tables()
        ],
        "prompt_templates": [
            {
                "prompt_id": t.prompt_id,
                "version": t.version,
                "output_schema_name": t.output_schema_name,
                "max_tokens": t.max_tokens,
                "has_override": bool(rt.prompt_library.diff_user_override(t.prompt_id)),
            }
            for t in rt.prompt_library.list_templates()
        ]
        if is_gm_view
        else [],
        "clue_matrix": rt.clue_matrix.model_dump(mode="json") if is_gm_view else None,
        "campaign_plan": rt.campaign_plan.model_dump(mode="json") if is_gm_view else None,
        "seat_id": seat_id,
    }

    return {
        "director": director_payload,
        "dialogue": {"npcs": dialogue_npcs},
        "quest_graphs": quest_views,
        "tracked_quest_id": rt.tracked_quest_id,
        "pending_quest_proposals": list(rt.pending_quest_proposals.values()),
        "pending_abandonments": [
            p.model_dump(mode="json") for p in rt.pending_abandonments.values()
        ],
        "discovered_clues": player_safe_clue_summary(rt.clue_matrix),
    }


def normalize_oracle_odds(raw: str) -> OracleOdds:
    """Normalize UI or legacy odds tokens into valid `OracleOdds` literals."""
    mapping: dict[str, OracleOdds] = {
        "impossible": "impossible",
        "very_unlikely": "unlikely",
        "unlikely": "unlikely",
        "fifty_fifty": "fifty_fifty",
        "likely": "likely",
        "very_likely": "very_likely",
        "near_certain": "near_certain",
        "certain": "near_certain",
    }
    return mapping.get(raw.strip().lower(), "fifty_fifty")


def dispatch_phase4_director_action(
    rt: SessionRuntime,
    action: str,
    params: Mapping[str, object],
    *,
    seat_id: str,
    seat_role: HeadlessSeatRole,
) -> dict[str, object] | None:
    """Handle all Phase 4 Director / Co-GM / Mercy / Quest / Table / Prompt actions.

    Returns None when `action` belongs to an earlier phase handler in `SessionRuntime`.
    """
    player_actions = {
        "stunt_propose",
        "stunt_resolve",
        "stunt_dismiss",
        "dialogue_talk_chip",
        "dialogue_ask_freeform",
        "dialogue_social_contest",
        "rules_oracle_query",
        "request_hint",
        "confirm_blunder",
        "track_quest",
        "propose_emergent_quest",
        "crystallize_quest",
        "quest_abandon_propose",
        "quest_abandon_vote",
        "resolve_llm_now",
        "custom_table_list",
        "custom_table_roll",
    }
    gm_only_actions = {
        "set_ai_provider",
        "reset_ai_circuit",
        "enqueue_llm_job",
        "cogm_set_mode",
        "cogm_run_domain",
        "cogm_resolve_whisper",
        "set_gm_preset",
        "evaluate_mercy",
        "custom_table_upsert",
        "custom_table_delete",
        "custom_table_export",
        "custom_table_import",
        "accept_quest_proposal",
        "dismiss_quest_proposal",
        "spawn_quest_poi",
        "quest_abandon_gm_override",
        "quest_abandon_confrontation",
        "clue_upsert_revelation",
        "clue_add_source",
        "clue_discover",
        "quest_graph_upsert",
        "episode_upsert",
        "episode_advance_beat",
        "front_upsert",
        "front_advance",
        "deed_pin",
        "deed_edit",
        "deed_delete",
        "deed_rollup",
        "prompt_list",
        "prompt_get",
        "prompt_save_override",
        "prompt_diff_override",
        "prompt_reset_override",
        "set_campaign_paradigm",
    }
    host_operational_actions = {
        "set_ai_provider",
        "reset_ai_circuit",
        "enqueue_llm_job",
        "cogm_set_mode",
        "set_gm_preset",
        "set_campaign_paradigm",
    }
    if action not in player_actions and action not in gm_only_actions:
        return None
    if seat_role == "spectator":
        raise PermissionError("Spectator seats are read-only.")
    if action in host_operational_actions:
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(
                f"Director action '{action}' requires Host/GM/Co-GM/Host-Player permission."
            )
    elif action in gm_only_actions and seat_role not in {"host", "gm", "co_gm"}:
        raise PermissionError(f"Director action '{action}' requires Host/GM/Co-GM permission.")

    if action == "stunt_propose":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        rt._stunt_counter += 1
        actor_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
        actor = rt.engine.state.entities[actor_eid]
        tgt = str(params["target_entity_id"]) if params.get("target_entity_id") else None
        dc = max(1, int_val(params.get("obstacle_dc"), 12))
        prop = match_freeform_intent(
            rt.engine.ruleset,
            actor,
            str(params.get("text", "improvise a maneuver")),
            target_entity_id=tgt,
            obstacle_dc=dc,
            prompt_seq=rt._stunt_counter,
        )
        rt.pending_roll_prompts[prop.prompt_id] = prop
        return {"prompt": prop.model_dump(mode="json")}

    if action == "stunt_resolve":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        prompt_id = str(params.get("prompt_id") or "").strip()
        prop = rt.pending_roll_prompts.get(prompt_id)
        if prop is not None:
            if seat_role not in {"host", "gm", "co_gm"}:
                caller_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
                if prop.actor_id != caller_eid:
                    raise PermissionError(
                        f"Seat '{seat_id}' cannot resolve another entity's stunt prompt."
                    )
            rt.pending_roll_prompts.pop(prompt_id, None)
        if prop is None:
            rt._stunt_counter += 1
            actor_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
            actor = rt.engine.state.entities[actor_eid]
            prop = match_freeform_intent(
                rt.engine.ruleset,
                actor,
                str(params.get("text", "leap over the fallen pillar")),
                prompt_seq=rt._stunt_counter,
            )
        stunt_raw = str(params.get("outcome_kind", "create_advantage"))
        valid_stunts = {
            "improvised_damage_push",
            "inflict_condition",
            "create_advantage",
            "traverse_obstacle",
        }
        stunt_kind: StuntOutcomeKind = (
            cast(StuntOutcomeKind, stunt_raw) if stunt_raw in valid_stunts else "create_advantage"
        )
        cond_id = str(params["condition_id"]) if params.get("condition_id") else None
        stunt_res = resolve_improvised_stunt(
            rt.engine.ruleset,
            rt.engine.state,
            prop,
            chosen_outcome=stunt_kind,
            condition_id=cond_id,
            actor_seat_id=seat_id,
        )
        rt.engine._append_events(stunt_res.events, stunt_res.scene_state)
        rt.engine._evaluate_world_progress()
        sync_adventure_quest_stages(rt)
        rt.sync_event_store()
        _record_dialogue_chronicle(
            rt,
            npc_id=prop.actor_id,
            speaker_name="Narrator",
            text=f"[Stunt: {stunt_res.roll_breakdown}] {stunt_res.applied_summary}",
            seat_id=seat_id,
            actor_entity_id=prop.actor_id,
        )
        return {
            "prompt_id": prop.prompt_id,
            "success": stunt_res.success,
            "roll_total": stunt_res.roll_total,
            "roll_breakdown": stunt_res.roll_breakdown,
            "applied_summary": stunt_res.applied_summary,
        }

    if action == "stunt_dismiss":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        pid = str(params.get("prompt_id", ""))
        existing = rt.pending_roll_prompts.get(pid)
        if existing is not None and seat_role not in {"host", "gm", "co_gm"}:
            caller_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
            if existing.actor_id != caller_eid:
                raise PermissionError(
                    f"Seat '{seat_id}' cannot dismiss another entity's stunt prompt."
                )
        removed = rt.pending_roll_prompts.pop(pid, None)
        return {"dismissed": removed is not None, "prompt_id": pid}

    if action == "dialogue_talk_chip":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        npc_id = str(params["npc_id"])
        entry_id = str(params["entry_id"])
        actor_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
        reply = rt.dialogue_broker.select_topic_chip(
            npc_id,
            entry_id,
            discovered_clues=_discovered_clue_ids(rt),
            held_items=_held_item_ids(rt, entity_id=actor_eid),
            deed_tags=_current_deed_tags(rt),
        )
        apply_dialogue_outcome(rt, reply.outcome, npc_id=npc_id, actor_entity_id=actor_eid)
        clue_notes = _discover_clues_for_dialogue_reply(rt, npc_id, reply.matched_entry_id)
        out = reply.model_dump(mode="json")
        if clue_notes:
            out["clue_notes"] = clue_notes
        for txt_key in ("reply_text", "response_text", "text"):
            if isinstance(out.get(txt_key), str):
                out[txt_key] = rt.safety_pipeline.filter_narrative_output(
                    str(out[txt_key]), prefer_substitution=True
                ).output_text
        _record_dialogue_chronicle(
            rt,
            npc_id=npc_id,
            speaker_name=reply.npc_name,
            text=str(out.get("reply_text") or ""),
            seat_id=seat_id,
            actor_entity_id=actor_eid,
        )
        return out

    if action == "dialogue_ask_freeform":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        npc_id = str(params["npc_id"])
        question = str(params.get("question", ""))
        actor_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
        reply = rt.dialogue_broker.ask_freeform(
            npc_id,
            question,
            discovered_clues=_discovered_clue_ids(rt),
            held_items=_held_item_ids(rt, entity_id=actor_eid),
            deed_tags=_current_deed_tags(rt),
        )
        apply_dialogue_outcome(rt, reply.outcome, npc_id=npc_id, actor_entity_id=actor_eid)
        clue_notes = _discover_clues_for_dialogue_reply(rt, npc_id, reply.matched_entry_id)
        out = reply.model_dump(mode="json")
        if clue_notes:
            out["clue_notes"] = clue_notes
        for txt_key in ("reply_text", "response_text", "text"):
            if isinstance(out.get(txt_key), str):
                out[txt_key] = rt.safety_pipeline.filter_narrative_output(
                    str(out[txt_key]), prefer_substitution=True
                ).output_text
        _record_dialogue_chronicle(
            rt,
            npc_id=npc_id,
            speaker_name=reply.npc_name,
            text=str(out.get("reply_text") or ""),
            seat_id=seat_id,
            actor_entity_id=actor_eid,
        )
        return out

    if action == "dialogue_social_contest":
        from app.cli.runtime_multiplayer_and_media_ops import resolve_seat_actor_entity_id

        npc_id = str(params["npc_id"])
        act_raw = str(params.get("social_action", "persuade"))
        social_act: DialogueSocialAction = (
            cast(DialogueSocialAction, act_raw)
            if act_raw in {"persuade", "intimidate", "deceive", "bribe"}
            else "persuade"
        )
        clock_id = str(params["clock_id"]) if params.get("clock_id") else None
        actor_eid = resolve_seat_actor_entity_id(rt, seat_id, seat_role)
        reply, new_state, evts = rt.dialogue_broker.attempt_social_contest(
            npc_id,
            social_act,
            ruleset=rt.engine.ruleset,
            state=rt.engine.state,
            actor_id=actor_eid,
            clock_id=clock_id,
        )
        rt.engine._append_events(evts, new_state)
        apply_dialogue_outcome(rt, reply.outcome, npc_id=npc_id, actor_entity_id=actor_eid)
        clue_notes = _discover_clues_for_dialogue_reply(rt, npc_id, reply.matched_entry_id)
        out = {**reply.model_dump(mode="json"), "emitted_events": len(evts)}
        if clue_notes:
            out["clue_notes"] = clue_notes
        for txt_key in ("reply_text", "response_text", "text"):
            if isinstance(out.get(txt_key), str):
                out[txt_key] = rt.safety_pipeline.filter_narrative_output(
                    str(out[txt_key]), prefer_substitution=True
                ).output_text
        _record_dialogue_chronicle(
            rt,
            npc_id=npc_id,
            speaker_name=reply.npc_name,
            text=str(out.get("reply_text") or ""),
            seat_id=seat_id,
            actor_entity_id=actor_eid,
        )
        return out

    if action == "rules_oracle_query":
        query = str(params.get("question") or params.get("query") or "").strip() or "action"
        if rt.compendium_index.count() == 0:
            for aid, act in list(rt.engine.ruleset.actions.items())[:8]:
                rt.compendium_index.upsert_entry(
                    CompendiumEntry(
                        entry_id=f"rule_act_{aid}",
                        category="action",
                        title=act.label,
                        body=f"Ruleset action '{aid}' ({act.category}).",
                        tags=("action", act.category),
                        citation=SourceCitation(
                            source_name=rt.engine.ruleset.manifest.name,
                            source_kind="rpgrules",
                        ),
                        content_hash=f"act_{aid}",
                    )
                )
        resp = rt.gm_director.query_rules_oracle(rt.compendium_index, query)
        return resp.model_dump(mode="json")

    if action == "request_hint":
        rt.hint_stage = min(3, rt.hint_stage + 1)
        st = rt.engine._active_quest_stage()
        ladder = (
            st.hint if st and st.hint else "Inspect nearby exits, props, or NPC dialogue.",
            f"Tactical Clue: Look in {rt.engine.entity_rooms.get(rt.engine.active_entity_id, '')}.",
            st.objective if st else "Complete the active objective.",
        )
        dec = evaluate_blunder_and_hints(
            rt.difficulty_config,
            target_threat_tier=2,
            party_tier=1,
            hint_ladder=ladder,
            requested_stage=rt.hint_stage,
        )
        text = dec.hint_text or ladder[rt.hint_stage - 1]
        return {"hint_stage": rt.hint_stage, "hint_text": text}

    if action == "confirm_blunder":
        proceed = bool(params.get("proceed", True))
        pending = rt.pending_blunder_warnings.pop(seat_id, None)
        if proceed and pending is not None:
            res = rt.execute_mud_command(
                str(pending["command_raw"]),
                seat_id=seat_id,
                seat_role=seat_role,
                skip_blunder_check=True,
            )
            return {"proceeded": True, "turn": res.model_dump(mode="json")}
        return {"proceeded": False}

    if action == "track_quest":
        qid = str(params.get("quest_id") or "").strip()
        if qid and qid in rt.quests:
            rt.tracked_quest_id = qid
        return {"tracked_quest_id": rt.tracked_quest_id}

    if action in {"propose_emergent_quest", "crystallize_quest"}:
        world_now = rt.world_overlay.materialize_world()
        cur_rm = rt.engine.entity_rooms.get(
            rt.engine.active_entity_id, rt.engine.adventure.start_room_id
        )
        idx = len(rt.quests) + len(rt.pending_quest_proposals) + 1
        qid = str(params.get("quest_id") or f"quest_emergent_{idx}")
        hook = str(params.get("hook_text") or "Investigate a newly whispered lead.")
        title = str(params.get("title") or f"Lead #{idx}: {hook[:32]}")
        poi_id = str(params.get("target_poi_id") or f"poi_emergent_{idx}")
        poi_name = str(params.get("target_poi_name") or f"Uncharted Site {idx}")
        quest_obj, next_ov = propose_emergent_quest(
            hook,
            quest_id=qid,
            title=title,
            giver_npc_id=str(params["giver_npc_id"]) if params.get("giver_npc_id") else None,
            target_poi_id=poi_id,
            target_poi_name=poi_name,
            anchor_node_id=cur_rm,
            world=world_now,
            overlay=rt.world_overlay.overlay,
        )
        auto_accept = seat_role in {"host", "gm", "co_gm", "host_player"} and bool(
            params.get("accept", True)
        )
        if auto_accept:
            rt.quests[quest_obj.quest_id] = quest_obj
            rt.world_overlay = WorldOverlayEngine(
                rt.world_overlay.base_template,
                next_ov,
                campaign_id=rt.engine.campaign.campaign_id,
            )
            _sync_overlay_rooms_to_engine(rt)
            rt.tracked_quest_id = quest_obj.quest_id
            return {"accepted": True, "quest": quest_obj.model_dump(mode="json")}
        proposal_payload: dict[str, object] = {
            "proposal_id": f"qp_{qid}",
            "quest": quest_obj.model_dump(mode="json"),
            "overlay": next_ov.model_dump(mode="json"),
        }
        rt.pending_quest_proposals[qid] = proposal_payload
        return {"accepted": False, "proposal": proposal_payload}

    if action == "accept_quest_proposal":
        qid = str(params["quest_id"])
        prop_raw = rt.pending_quest_proposals.pop(qid, None)
        if prop_raw is None:
            raise KeyError(f"Unknown quest proposal '{qid}'.")
        q_obj = QuestGraph.model_validate(prop_raw["quest"])
        rt.quests[q_obj.quest_id] = q_obj
        if prop_raw.get("overlay") is not None:
            next_ov = CampaignWorldOverlay.model_validate(prop_raw["overlay"])
            rt.world_overlay = WorldOverlayEngine(
                rt.world_overlay.base_template,
                next_ov,
                campaign_id=rt.engine.campaign.campaign_id,
            )
            _sync_overlay_rooms_to_engine(rt)
        rt.tracked_quest_id = q_obj.quest_id
        return {"accepted": True, "quest": q_obj.model_dump(mode="json")}

    if action == "dismiss_quest_proposal":
        qid = str(params["quest_id"])
        removed = rt.pending_quest_proposals.pop(qid, None)
        return {"dismissed": removed is not None}

    if action == "spawn_quest_poi":
        qid = str(params.get("quest_id") or rt.tracked_quest_id or "")
        room_id = str(
            params.get("room_id")
            or rt.engine.entity_rooms.get(
                rt.engine.active_entity_id, rt.engine.adventure.start_room_id
            )
        )
        label = str(
            params.get("label") or (rt.quests[qid].title if qid in rt.quests else "Quest POI")
        )
        scene_map = rt._room_maps.get(room_id) or rt._build_room_map(room_id)
        rt._pin_counter += 1
        pin = MapAnnotation(
            annotation_id=f"quest_poi_{rt._pin_counter}",
            author_seat_id=seat_id,
            kind="sticky_pin",
            x=float_val(params.get("x"), 3.0),
            y=float_val(params.get("y"), 3.0),
            label=label,
            gm_only=False,
        )
        rt._room_maps[room_id] = scene_map.model_copy(
            update={"annotations": (*scene_map.annotations, pin)}
        )
        return {"pin": pin.model_dump(mode="json"), "room_id": room_id}

    if action == "quest_abandon_propose":
        qid = str(params["quest_id"])
        if qid not in rt.quests:
            raise KeyError(f"Unknown quest '{qid}'.")
        raw_voters = params.get("required_voters")
        voters = (
            tuple(str(v) for v in raw_voters)
            if isinstance(raw_voters, Sequence) and not isinstance(raw_voters, (str, bytes))
            else tuple(
                sorted(
                    {
                        sid
                        for sid, srec in rt.lobby.seats.items()
                        if srec.connected
                        and not srec.kicked
                        and not srec.banned
                        and srec.seat_role != "spectator"
                    }
                    | {seat_id}
                )
            )
        )
        stake_raw = str(params.get("companion_stake_tier", "none"))
        stake: CompanionStakeTier = (
            cast(CompanionStakeTier, stake_raw)
            if stake_raw in {"none", "low", "medium", "high"}
            else "none"
        )
        prop = propose_quest_abandonment(
            rt.quests[qid],
            seat_id,
            required_voters=voters,
            companion_stake_tier=stake,
        )
        rt.pending_abandonments[qid] = prop
        if prop.status == "abandoned":
            rt.quests[qid] = finalize_quest_abandonment(rt.quests[qid], prop)
        return prop.model_dump(mode="json")

    if action == "quest_abandon_vote":
        qid = str(params["quest_id"])
        prop = rt.pending_abandonments.get(qid)
        if prop is None:
            raise KeyError(f"No active abandonment vote for '{qid}'.")
        choice_raw = str(params.get("choice", "abandon"))
        choice: Literal["abandon", "keep"] = "keep" if choice_raw == "keep" else "abandon"
        raw_voters = params.get("required_voters")
        voters = (
            tuple(str(v) for v in raw_voters)
            if isinstance(raw_voters, Sequence) and not isinstance(raw_voters, (str, bytes))
            else (
                prop.required_voters
                if prop.required_voters
                else tuple({*prop.votes.keys(), seat_id})
            )
        )
        updated = vote_quest_abandonment(prop, seat_id, choice, required_voters=voters)
        rt.pending_abandonments[qid] = updated
        if updated.status == "abandoned":
            rt.quests[qid] = finalize_quest_abandonment(rt.quests[qid], updated)
        return updated.model_dump(mode="json")

    if action == "quest_abandon_gm_override":
        qid = str(params["quest_id"])
        prop = rt.pending_abandonments.get(qid)
        if prop is None:
            prop = AbandonmentProposal(
                proposal_id=f"abd_{qid}",
                quest_id=qid,
                proposer_seat_id=seat_id,
            )
        updated = gm_override_abandonment(
            prop,
            gm_seat_id=seat_id,
            approve=bool(params.get("approve", False)),
        )
        rt.pending_abandonments[qid] = updated
        if updated.status == "abandoned" and qid in rt.quests:
            rt.quests[qid] = finalize_quest_abandonment(rt.quests[qid], updated)
        return updated.model_dump(mode="json")

    if action == "quest_abandon_confrontation":
        qid = str(params["quest_id"])
        prop = rt.pending_abandonments[qid]
        winner_raw = str(params.get("winner", "player"))
        winner: Literal["player", "companion"] = (
            "companion" if winner_raw == "companion" else "player"
        )
        updated = resolve_companion_confrontation(prop, winner=winner)
        rt.pending_abandonments[qid] = updated
        if updated.status == "abandoned" and qid in rt.quests:
            rt.quests[qid] = finalize_quest_abandonment(rt.quests[qid], updated)
        return updated.model_dump(mode="json")

    if action == "resolve_llm_now":
        job_id = str(params.get("job_id") or "").strip()
        if not job_id and rt.llm_queue.pending_jobs():
            job_id = rt.llm_queue.pending_jobs()[0].job_id
        if job_id:
            res_job = rt.llm_queue.resolve_deterministically_now(job_id)
            return {
                "resolved": True,
                "job_id": res_job.job_id,
                "label": res_job.request.task_id,
                "pending_count": len(rt.llm_queue.pending_jobs()),
            }
        return {"resolved": False, "pending_count": 0}

    if action == "enqueue_llm_job":
        room_id = rt.engine.entity_rooms.get(
            rt.engine.active_entity_id, rt.engine.adventure.start_room_id
        )
        job = rt.llm_queue.enqueue(
            room_id,
            LlmRequest(
                task_id=str(params.get("label") or "Async AI Turn"),
                prompt_id=str(params.get("prompt_id") or "tool_proposal"),
                prompt_text=str(params.get("prompt_text") or "Evaluate current scene."),
            ),
            priority=max(1, int_val(params.get("priority"), 1)),
            logical_ts_ms=max(0, int_val(params.get("logical_ts_ms"), 0)),
        )
        return {
            "job_id": job.job_id,
            "label": job.request.task_id,
            "pending_count": len(rt.llm_queue.pending_jobs()),
        }

    if action == "set_ai_provider":
        prov = str(params.get("provider", rt.ai_provider))
        tier = str(params.get("tier") or "")
        model = str(params["model"]) if params.get("model") else None
        endpoint = str(params["endpoint_url"]) if params.get("endpoint_url") else None
        api_key = str(params["api_key"]) if params.get("api_key") else None
        rt.ai_provider = prov
        if endpoint:
            rt.ollama_base_url = endpoint
        if prov == "ollama" and model:
            rt.ollama_model = model
        rt.llm_router = build_configured_llm_router(
            rt,
            ai_provider=prov,
            model_override=model,
            endpoint_override=endpoint,
            api_key_override=api_key,
            tier_override=tier or None,
        )
        rt.fallback_router = AiFallbackRouter(rt.llm_router)
        rt.ai_orchestrator = AiGmOrchestrator(
            rt.fallback_router,
            rt.gm_director,
            rt.prompt_library,
            difficulty_config=rt.difficulty_config,
        )
        return {
            "ai_status": _serialize_ai_status(rt),
            "provider_config": rt.llm_router.config.model_dump(mode="json", exclude={"api_key"}),
            "has_api_key": bool(rt.llm_router.config.api_key),
        }

    if action == "reset_ai_circuit":
        rt.fallback_router.reset_circuit()
        return {"ai_status": _serialize_ai_status(rt)}

    if action == "cogm_set_mode":
        dom_raw = str(params.get("domain", "scene_description"))
        valid_doms = {
            "scene_description",
            "npc_dialogue",
            "combat_tactics",
            "rules_oracle",
            "world_generation",
        }
        if dom_raw not in valid_doms:
            raise ValueError(f"Unknown Co-GM domain '{dom_raw}'.")
        mode_raw = str(params.get("mode", "auto_execute"))
        mode: CoGmAutomationMode = (
            cast(CoGmAutomationMode, mode_raw)
            if mode_raw in {"off", "suggest_whisper", "auto_execute"}
            else "auto_execute"
        )
        dom = cast(CoGmDomain, dom_raw)
        rt.gm_director.set_domain_mode(dom, mode)
        return {"domain": dom, "mode": mode}

    if action == "cogm_run_domain":
        return _run_cogm_domain(rt, params, seat_id=seat_id)

    if action == "cogm_resolve_whisper":
        wid = str(params["whisper_id"])
        decision = str(params.get("decision", "approve"))
        found = next((w for w in rt.pending_whispers if w.get("whisper_id") == wid), None)
        if found is None:
            raise KeyError(f"Unknown whisper '{wid}'.")
        found["status"] = "approved" if decision == "approve" else "dismissed"
        published_text = ""
        if decision == "approve":
            if isinstance(found.get("deferred_outcome"), Mapping):
                apply_dialogue_outcome(
                    rt,
                    DialogueOutcomeSpec.model_validate(found["deferred_outcome"]),
                    npc_id=(
                        str(found["deferred_npc_id"]) if found.get("deferred_npc_id") else None
                    ),
                )
            if isinstance(found.get("deferred_overlay"), Mapping):
                rt.world_overlay = WorldOverlayEngine(
                    rt.world_overlay.base_template,
                    CampaignWorldOverlay.model_validate(found["deferred_overlay"]),
                    campaign_id=rt.engine.campaign.campaign_id,
                )
                _sync_overlay_rooms_to_engine(rt)
            raw_preview = str(found.get("narration_preview") or "").strip()
            if raw_preview:
                published_text = rt.safety_pipeline.filter_narrative_output(
                    raw_preview,
                    prefer_substitution=True,
                ).output_text
                rt._log_counter += 1
                room_id = rt.engine.entity_rooms.get(
                    rt.engine.active_entity_id,
                    rt.engine.adventure.start_room_id,
                )
                active_sid = (
                    rt.active_session_record.session_id
                    if rt.active_session_record is not None
                    else "default"
                )
                active_bid = rt.event_store.get_pins().active_branch_id
                rt.chronicle_store.append_log(
                    ChronicleLogEntry(
                        log_id=f"log_{rt._log_counter:06d}_{rt.engine.state.event_seq}",
                        campaign_id=rt.engine.campaign.campaign_id,
                        session_id=active_sid,
                        branch_id=active_bid,
                        event_seq=rt.engine.state.event_seq,
                        channel="ic_narrative",
                        speaker_name="Narrator",
                        room_id=room_id,
                        text=published_text,
                        created_at_iso=utc_now_iso(seq=rt._log_counter),
                    )
                )
        return {"whisper": dict(found), "published_text": published_text}

    if action == "set_gm_preset":
        preset_raw = str(params.get("preset_id", "rules_as_written"))
        preset_aliases: dict[str, GmStylePresetId] = {
            "rules_as_written": "rules_as_written",
            "balanced_tabletop": "balanced_tabletop",
            "story_first_merciful": "story_first_merciful",
            "tactical_challenge": "tactical_challenge",
            "tactical_grit": "tactical_challenge",
            "forgiving_narrative": "balanced_tabletop",
            "curated_story_mode": "story_first_merciful",
        }
        preset: GmStylePresetId = preset_aliases.get(preset_raw, "rules_as_written")
        cfg = build_gm_preset_config(preset)
        updates: dict[str, object] = {}
        if "fudge_rolls" in params:
            fudge_on = bool(params["fudge_rolls"])
            updates["fudge_rolls"] = fudge_on
            if "roll_fudging_policy" not in params:
                updates["roll_fudging_policy"] = "merciful_gm_screen" if fudge_on else "open_raw"
        if "anti_tpk_override" in params:
            anti_tpk_on = bool(params["anti_tpk_override"])
            updates["anti_tpk_override"] = anti_tpk_on
            if "anti_tpk_policy" not in params:
                updates["anti_tpk_policy"] = (
                    "fail_forward_capture" if anti_tpk_on else "raw_no_intervention"
                )
        if "blunder_warning_enabled" in params:
            updates["hint_policy"] = (
                "diegetic_nudges" if bool(params["blunder_warning_enabled"]) else "raw_checks_only"
            )
        if "encounter_scaling" in params:
            updates["encounter_scaling"] = cast(
                EncounterScalingMode, str(params["encounter_scaling"])
            )
        if "roll_fudging_policy" in params:
            updates["roll_fudging_policy"] = cast(
                RollFudgingPolicy, str(params["roll_fudging_policy"])
            )
        if "anti_tpk_policy" in params:
            updates["anti_tpk_policy"] = cast(AntiTpkPolicy, str(params["anti_tpk_policy"]))
        if "hint_policy" in params:
            updates["hint_policy"] = cast(HintPolicy, str(params["hint_policy"]))
        if "enemy_ruthlessness" in params:
            updates["enemy_ruthlessness"] = cast(
                EnemyRuthlessness, str(params["enemy_ruthlessness"])
            )
        rt.gm_preset_id = preset
        rt.difficulty_config = cast(
            GmDifficultyConfig, cfg.model_copy(update=updates) if updates else cfg
        )
        rt.ai_orchestrator = AiGmOrchestrator(
            rt.fallback_router,
            rt.gm_director,
            rt.prompt_library,
            difficulty_config=rt.difficulty_config,
        )
        return {
            "gm_preset_id": rt.gm_preset_id,
            "difficulty_config": rt.difficulty_config.model_dump(mode="json"),
        }

    if action == "evaluate_mercy":
        mercy_eval = str(params.get("evaluator", "encounter_scaling"))
        if mercy_eval == "behind_screen_roll":
            dec = evaluate_behind_screen_roll(
                rt.difficulty_config,
                is_boss=bool(params.get("is_boss", False)),
                is_lethal_crit=bool(params.get("is_lethal_crit", False)),
                consecutive_party_failures=int_val(params.get("consecutive_party_failures"), 0),
                would_instant_kill=bool(params.get("would_instant_kill", False)),
                has_min_survivable_state=bool(params.get("has_min_survivable_state", True)),
            )
        elif mercy_eval == "anti_tpk":
            dec = evaluate_anti_tpk(
                rt.difficulty_config,
                incapacitated_ratio=float_val(params.get("incapacitated_ratio"), 0.0),
                enemies_intelligent=bool(params.get("enemies_intelligent", True)),
            )
        else:
            dec = evaluate_encounter_scaling(
                rt.difficulty_config,
                base_threat_tier=max(1, int_val(params.get("base_threat_tier"), 2)),
                party_tier=max(1, int_val(params.get("party_tier"), 1)),
            )
        payload = dec.model_dump(mode="json")
        rt.last_mercy_decision = payload
        return payload

    if action == "custom_table_list":
        return {"tables": [t.model_dump(mode="json") for t in rt.custom_tables.list_tables()]}

    if action == "custom_table_roll":
        tid = str(params["table_id"])
        rt._oracle_counter += 1
        seed = str(params.get("seed") or f"{rt.engine.campaign.scene_seed}_{rt._oracle_counter}")
        rng = DeterministicRngStream(seed=seed, stream_name="custom_table")
        res = rt.custom_tables.roll_table(tid, rng)
        return res.model_dump(mode="json")

    if action == "custom_table_upsert":
        tid = (
            str(params.get("table_id") or "").strip()
            or f"table_{len(rt.custom_tables.list_tables()) + 1}"
        )
        title = str(params.get("title") or tid)
        table_kind = _coerce_table_kind(str(params.get("kind", "rumor")))
        raw_entries = params.get("entries", ())
        entries: list[WeightedTableEntry] = []
        if isinstance(raw_entries, Sequence) and not isinstance(raw_entries, (str, bytes)):
            for idx, item in enumerate(raw_entries):
                if isinstance(item, Mapping):
                    entries.append(
                        WeightedTableEntry(
                            entry_id=str(item.get("entry_id") or f"{tid}_{idx + 1}"),
                            text=str(item.get("text") or "Entry"),
                            weight=max(1, int_val(item.get("weight"), 1)),
                        )
                    )
        if not entries:
            entries.append(WeightedTableEntry(entry_id=f"{tid}_1", text="Default entry", weight=1))
        spec = rt.custom_tables.upsert_table(
            CustomTableSpec(
                table_id=tid,
                title=title,
                kind=table_kind,
                entries=tuple(entries),
            )
        )
        return spec.model_dump(mode="json")

    if action == "custom_table_delete":
        tid = str(params["table_id"])
        return {"deleted": rt.custom_tables.delete_table(tid)}

    if action == "custom_table_export":
        tid = str(params["table_id"])
        fmt = str(params.get("format", "csv"))
        export_fmt: Literal["csv", "markdown", "yaml"] = (
            cast(Literal["csv", "markdown", "yaml"], fmt)
            if fmt in {"csv", "markdown", "yaml"}
            else "csv"
        )
        return {
            "table_id": tid,
            "format": export_fmt,
            "content": rt.custom_tables.export_table(tid, export_fmt),
        }

    if action == "custom_table_import":
        tid = str(params.get("table_id") or "imported_table")
        title = str(params.get("title") or tid)
        fmt = str(params.get("format", "csv"))
        import_fmt: Literal["csv", "markdown", "yaml"] = (
            cast(Literal["csv", "markdown", "yaml"], fmt)
            if fmt in {"csv", "markdown", "yaml"}
            else "csv"
        )
        table_kind = _coerce_table_kind(str(params.get("kind", "rumor")))
        spec = rt.custom_tables.import_table(
            str(params.get("content", "")),
            fmt=import_fmt,
            table_id=tid,
            title=title,
            kind=table_kind,
        )
        return spec.model_dump(mode="json")

    if action == "clue_upsert_revelation":
        rev_id = str(params.get("revelation_id") or "").strip()
        title = str(params.get("title") or rev_id).strip()
        if not rev_id:
            raise ValueError("clue_upsert_revelation requires non-empty 'revelation_id'.")
        revs = dict(rt.clue_matrix.revelations)
        existing = revs.get(rev_id)
        if existing is not None:
            revs[rev_id] = existing.model_copy(
                update={
                    "title": title,
                    "grants_flag": (
                        str(params["grants_flag"])
                        if params.get("grants_flag") is not None
                        else existing.grants_flag
                    ),
                }
            )
        else:
            revs[rev_id] = MysteryRevelationSpec(
                revelation_id=rev_id,
                title=title,
                grants_flag=str(params["grants_flag"]) if params.get("grants_flag") else None,
            )
        rt.clue_matrix = rt.clue_matrix.model_copy(update={"revelations": revs})
        return rt.clue_matrix.model_dump(mode="json")

    if action == "clue_add_source":
        rev_id = str(params.get("revelation_id") or "rev_main")
        kind_raw = str(params.get("kind", "room_prop"))
        clue_kind: ClueSourceKind = (
            cast(ClueSourceKind, kind_raw)
            if kind_raw in {"npc_dialogue", "room_prop", "handout", "item", "rumor"}
            else "room_prop"
        )
        src = ClueSourceSpec(
            source_id=str(params["source_id"]),
            kind=clue_kind,
            label=str(params.get("label", params["source_id"])),
            target_id=str(params["target_id"]) if params.get("target_id") else None,
            grants_flag=str(params["grants_flag"]) if params.get("grants_flag") else None,
        )
        revs = dict(rt.clue_matrix.revelations)
        existing = revs.get(rev_id) or MysteryRevelationSpec(revelation_id=rev_id, title=rev_id)
        revs[rev_id] = existing.model_copy(update={"clue_sources": (*existing.clue_sources, src)})
        rt.clue_matrix = rt.clue_matrix.model_copy(update={"revelations": revs})
        return rt.clue_matrix.model_dump(mode="json")

    if action == "quest_graph_upsert":
        raw_graph = params.get("quest_graph")
        if not isinstance(raw_graph, Mapping):
            raise ValueError("quest_graph_upsert requires a 'quest_graph' mapping.")
        qg = QuestGraph.model_validate(raw_graph)
        rt.quests[qg.quest_id] = qg
        return qg.model_dump(mode="json")

    if action == "clue_discover":
        rev_id = str(params.get("revelation_id") or "rev_main")
        src_id = str(params["source_id"])
        rt.clue_matrix = discover_clue_source(rt.clue_matrix, rev_id, src_id)
        rt.engine.discovered_clues.add(src_id)
        rev = rt.clue_matrix.revelations.get(rev_id)
        if rev is not None:
            for src in rev.clue_sources:
                if src.source_id == src_id and src.grants_flag:
                    rt.engine.story_flags.add(src.grants_flag)
                    _advance_quests_for_trigger(rt, "rp_milestone", src.grants_flag)
            if rev.revealed and rev.grants_flag:
                rt.engine.story_flags.add(rev.grants_flag)
                _advance_quests_for_trigger(rt, "rp_milestone", rev.grants_flag)
        return rt.clue_matrix.model_dump(mode="json")

    if action == "episode_upsert":
        ep_id = str(params.get("episode_id") or "ep_01")
        ep = EpisodeBlueprint(
            episode_id=ep_id,
            title=str(params.get("title") or ep_id),
            target_turns=max(5, int_val(params.get("target_turns"), 40)),
        )
        eps = dict(rt.campaign_plan.episodes)
        eps[ep_id] = ep
        mode_raw = str(params.get("structure_mode") or rt.campaign_plan.structure_mode)
        mode_map: dict[str, CampaignStructureMode] = {
            "serialized_acts": "serialized_acts",
            "serialized_epic": "serialized_acts",
            "episodic_series": "episodic_series",
            "tv_episodic": "episodic_series",
            "episodic": "episodic_series",
            "open_sandbox_west_marches": "open_sandbox_west_marches",
            "west_marches_sandbox": "open_sandbox_west_marches",
            "west_marches": "open_sandbox_west_marches",
        }
        struct_mode: CampaignStructureMode = mode_map.get(mode_raw, "serialized_acts")
        rt.campaign_plan = rt.campaign_plan.model_copy(
            update={"episodes": eps, "structure_mode": struct_mode}
        )
        return rt.campaign_plan.model_dump(mode="json")

    if action == "episode_advance_beat":
        ep_id = str(params.get("episode_id") or next(iter(rt.campaign_plan.episodes), "ep_01"))
        ep = rt.campaign_plan.episodes.get(ep_id)
        if ep is None:
            raise KeyError(f"Unknown episode '{ep_id}'.")
        updated = advance_episode_beat(
            ep,
            turns_delta=int_val(params.get("turns_delta"), 1),
            force_next_beat=bool(params.get("force_next_beat", False)),
        )
        eps = dict(rt.campaign_plan.episodes)
        eps[ep_id] = updated
        rt.campaign_plan = rt.campaign_plan.model_copy(update={"episodes": eps})
        return updated.model_dump(mode="json")

    if action == "front_upsert":
        fid = str(params.get("front_id") or f"front_{len(rt.campaign_plan.front_threats) + 1}")
        front = FrontThreatSpec(
            front_id=fid,
            title=str(params.get("title") or fid),
            impending_doom=str(params.get("impending_doom") or "Threat escalates."),
            clock_id=str(params.get("clock_id") or fid),
            segments=max(1, int_val(params.get("segments"), 6)),
        )
        fronts = dict(rt.campaign_plan.front_threats)
        fronts[fid] = front
        rt.campaign_plan = rt.campaign_plan.model_copy(update={"front_threats": fronts})
        return front.model_dump(mode="json")

    if action == "front_advance":
        fid = str(params["front_id"])
        front = rt.campaign_plan.front_threats.get(fid)
        if front is None:
            raise KeyError(f"Unknown front '{fid}'.")
        updated = advance_front_threat(front, steps=int_val(params.get("steps"), 1))
        fronts = dict(rt.campaign_plan.front_threats)
        fronts[fid] = updated
        rt.campaign_plan = rt.campaign_plan.model_copy(update={"front_threats": fronts})
        if updated.clock_id:
            rt.engine._apply_new_event(
                VmEvent(
                    event_id=rt.engine._next_event_id(),
                    event_type="CLOCK_ADVANCED",
                    actor_id=seat_id,
                    payload={"clock_id": updated.clock_id, "new_value": updated.current_value},
                )
            )
            rt.engine._evaluate_world_progress()
            sync_adventure_quest_stages(rt)
            rt.sync_event_store()
        return updated.model_dump(mode="json")

    if action == "deed_pin":
        did = str(params["deed_id"])
        deed = rt.deed_ledger.pin_deed(did, pinned=bool(params.get("pinned", True)))
        return deed.model_dump(mode="json")

    if action == "deed_edit":
        did = str(params["deed_id"])
        deed = rt.deed_ledger.edit_deed_summary(did, str(params["summary"]))
        return deed.model_dump(mode="json")

    if action == "deed_delete":
        did = str(params["deed_id"])
        return {"deleted": rt.deed_ledger.delete_deed(did), "deed_id": did}

    if action == "deed_rollup":
        rolled = rt.deed_ledger.roll_up_summaries(
            rt.engine.campaign.campaign_id,
            source_tier="scene",
            target_tier="session",
            scope_id=str(params.get("scope_id") or "default"),
        )
        hot_ctx = rt.deed_ledger.export_hot_swap_context(rt.engine.campaign.campaign_id)
        return {
            "rolled_up": rolled.model_dump(mode="json"),
            "hot_swap_context": hot_ctx,
        }

    if action == "prompt_list":
        return {
            "prompts": [
                {
                    "prompt_id": t.prompt_id,
                    "version": t.version,
                    "output_schema_name": t.output_schema_name,
                    "max_tokens": t.max_tokens,
                    "template_body": t.template_body,
                    "has_override": bool(rt.prompt_library.diff_user_override(t.prompt_id)),
                }
                for t in rt.prompt_library.list_templates()
            ]
        }

    if action == "prompt_get":
        pid = str(params["prompt_id"])
        tpl = rt.prompt_library.get_template(pid)
        raw_md = _format_prompt_markdown(tpl)
        return {
            **tpl.model_dump(mode="json"),
            "raw_markdown": raw_md,
            "diff": rt.prompt_library.diff_user_override(pid),
        }

    if action == "prompt_save_override":
        pid = str(params["prompt_id"])
        text = str(params.get("template_text") or params.get("template_body") or "")
        if not text.replace("\r\n", "\n").lstrip().startswith("---\n"):
            base_tpl = rt.prompt_library.get_template(pid)
            text = _format_prompt_markdown(base_tpl, body_override=text.strip())
        path = rt.prompt_library.save_user_override(pid, text)
        return {
            "prompt_id": pid,
            "path": str(path),
            "diff": rt.prompt_library.diff_user_override(pid),
        }

    if action == "prompt_diff_override":
        pid = str(params["prompt_id"])
        return {"prompt_id": pid, "diff": rt.prompt_library.diff_user_override(pid)}

    if action == "prompt_reset_override":
        pid = str(params["prompt_id"])
        return {"prompt_id": pid, "reset": rt.prompt_library.reset_user_override(pid)}

    if action == "set_campaign_paradigm":
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("Setting campaign paradigm requires Host/GM permission.")
        raw_p = str(params.get("paradigm") or params.get("structure_mode") or "serialized_acts")
        mapping: dict[str, CampaignStructureMode] = {
            "serialized_epic": "serialized_acts",
            "serialized_acts": "serialized_acts",
            "episodic": "episodic_series",
            "tv_episodic": "episodic_series",
            "episodic_series": "episodic_series",
            "west_marches": "open_sandbox_west_marches",
            "west_marches_sandbox": "open_sandbox_west_marches",
            "open_sandbox_west_marches": "open_sandbox_west_marches",
        }
        paradigm_mode: CampaignStructureMode = mapping.get(raw_p, "serialized_acts")
        title = str(params.get("title") or rt.campaign_plan.title)
        rt.campaign_plan = rt.campaign_plan.model_copy(
            update={"structure_mode": paradigm_mode, "title": title}
        )
        return {"campaign_plan": rt.campaign_plan.model_dump(mode="json")}

    return None


def _format_prompt_markdown(
    tpl: PromptTemplateSpec,
    *,
    body_override: str | None = None,
) -> str:
    meta: dict[str, object] = {
        "id": tpl.prompt_id,
        "version": tpl.version,
        "max_tokens": tpl.max_tokens,
        "output_schema_name": tpl.output_schema_name,
        "required_variables": list(tpl.required_variables),
    }
    if tpl.section_weights:
        meta["section_weights"] = dict(tpl.section_weights)
    if tpl.model_overrides:
        meta["model_overrides"] = dict(tpl.model_overrides)
    header = yaml.safe_dump(meta, sort_keys=False).strip()
    body = body_override if body_override is not None else tpl.template_body
    return f"---\n{header}\n---\n\n{body}\n"


def _coerce_table_kind(raw: str) -> CustomTableKind:
    valid = {"oracle_odds", "meaning_action", "meaning_theme", "rumor", "sensory_emote"}
    return cast(CustomTableKind, raw) if raw in valid else "rumor"


def _run_cogm_domain(
    rt: SessionRuntime,
    params: Mapping[str, object],
    *,
    seat_id: str,
) -> dict[str, object]:
    dom = str(params.get("domain", "scene_description"))
    cur_rm = rt.engine.entity_rooms.get(
        rt.engine.active_entity_id, rt.engine.adventure.start_room_id
    )
    world_now = rt.world_overlay.materialize_world()

    if dom == "scene_description":
        node = world_now.nodes[cur_rm]
        chron: ChronologySnapshot = evaluate_chronology(
            world_now, rt.engine.state.elapsed_world_seconds
        )
        observer_eid = rt.engine.active_entity_id
        visible_names = tuple(
            resolve_perceived_identity(
                rt.engine.ruleset,
                rt.engine.state,
                eid,
                observer_id=observer_eid if observer_eid in rt.engine.state.entities else None,
            ).perceived_name
            for eid, ent in rt.engine.state.entities.items()
            if not eid.startswith("_")
            and "internal" not in ent.tags
            and rt.engine.entity_rooms.get(eid) == cur_rm
            and (
                observer_eid not in rt.engine.state.entities
                or eid == observer_eid
                or is_target_visible_to_observer(
                    rt.engine.ruleset, rt.engine.state, observer_eid, eid
                )
            )
        )
        resp = rt.gm_director.narrate_scene(
            node,
            chron,
            visible_entities=visible_names,
        )
    elif dom == "npc_dialogue":
        npc_id = str(params.get("npc_id") or "")
        if not npc_id:
            in_rm = [
                n.entity_id
                for n in rt.engine.adventure.npcs
                if rt.engine.entity_rooms.get(n.entity_id) == cur_rm
            ]
            npc_id = (
                in_rm[0]
                if in_rm
                else (rt.engine.adventure.npcs[0].entity_id if rt.engine.adventure.npcs else "")
            )
        if not npc_id:
            return {
                "domain": dom,
                "error": "No NPCs defined in current adventure.",
                "suggestion": None,
            }
        resp = rt.gm_director.handle_dialogue(
            rt.dialogue_broker,
            npc_id,
            str(params.get("question") or ""),
            discovered_clues=_discovered_clue_ids(rt),
            held_items=_held_item_ids(rt),
        )
    elif dom == "combat_tactics":
        resp = rt.gm_director.recommend_tactical_turn(
            rt.engine.ruleset,
            rt.engine.state,
            rt.engine.active_entity_id,
        )
    elif dom == "rules_oracle":
        resp = rt.gm_director.query_rules_oracle(
            rt.compendium_index,
            str(params.get("question") or "action"),
        )
    elif dom == "world_generation":
        target_nid = str(params.get("node_id") or cur_rm)
        resp, next_ov = rt.gm_director.expand_world_stub(
            rt.world_overlay.base_template,
            rt.world_overlay.overlay,
            target_nid,
            seed=rt.engine.campaign.scene_seed,
        )
        if resp.executed:
            rt.world_overlay = WorldOverlayEngine(
                rt.world_overlay.base_template,
                next_ov,
                campaign_id=rt.engine.campaign.campaign_id,
            )
            mat = rt.world_overlay.materialize_world()
            exits_by_node: dict[str, dict[str, str]] = {}
            for edge in mat.edges.values():
                exits_by_node.setdefault(edge.from_node_id, {})[edge.direction_label] = (
                    edge.to_node_id
                )
            for nid, node in mat.nodes.items():
                if nid not in rt.engine.rooms:
                    rt.engine.rooms[nid] = RoomNodeSpec(
                        room_id=nid,
                        name=node.name,
                        description=node.description or node.name,
                        exits=exits_by_node.get(nid, {}),
                        exposure_type=node.exposure_type or "outdoor",
                        z_stratum=node.world_z_stratum or "z0_surface",
                    )
                else:
                    existing_rm = rt.engine.rooms[nid]
                    merged_exits = {**existing_rm.exits, **exits_by_node.get(nid, {})}
                    if merged_exits != existing_rm.exits:
                        rt.engine.rooms[nid] = existing_rm.model_copy(
                            update={"exits": merged_exits}
                        )
            rt.dungeon_graph = rt._build_dungeon_graph()
            rt._sync_room_maps_with_engine()
    else:
        raise ValueError(f"Unknown Co-GM domain '{dom}'.")

    if resp.mode == "suggest_whisper" and resp.narrative_text:
        _queue_whisper(
            rt,
            domain=resp.domain,
            seat_id=seat_id,
            summary=f"Co-GM {resp.domain} whisper",
            narration_preview=resp.narrative_text,
        )
    return resp.model_dump(mode="json")


__all__ = [
    "apply_dialogue_outcome",
    "build_configured_llm_router",
    "build_phase4_snapshot_sections",
    "dispatch_phase4_director_action",
    "float_val",
    "handle_pre_engine_command",
    "int_val",
    "maybe_precheck_blunder",
    "normalize_oracle_odds",
    "post_process_turn",
    "seed_phase4_quest_and_plan_state",
]
