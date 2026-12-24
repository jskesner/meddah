"""Quest State-Graph, Emergent POI Spawner, 3-Clue Matrix & Episodic Storyboard (§1.12)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.world_gen.contracts import (
    CampaignWorldOverlay,
    WorldEdge,
    WorldNode,
    WorldTemplate,
)
from app.world_gen.cow_overlay import WorldOverlayEngine

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="quests",
    spec_section="1.12",
    label="Quest State-Graph, 3-Clue Matrix & Episodic Campaign Storyboard",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("quests", "quest", "clues", "abandon"),
        ui_panels=("QuestJournalDrawer", "CampaignStoryboard", "ClueMatrixInspector"),
        event_hooks=(
            "on_quest_started",
            "on_quest_stage_advanced",
            "on_quest_completed",
            "on_quest_abandoned",
        ),
        schema_blocks=(
            "QuestGraph",
            "MysteryClueMatrix",
            "EpisodeBlueprint",
            "CampaignArcPlan",
        ),
    ),
    scope="campaign",
    ai_dependency="none",
)

QuestTier = Literal["main_arc", "major_quest", "side_quest", "rumor_lead"]
QuestStatus = Literal["active", "completed", "abandoned", "failed"]
CampaignStructureMode = Literal["serialized_acts", "episodic_series", "open_sandbox_west_marches"]
EpisodeBeat = Literal[
    "cold_open",
    "briefing_prep",
    "midpoint_twist",
    "climax_showdown",
    "epilogue_bridge",
]
TriggerKind = Literal["kill", "item", "room", "clock", "rp_milestone"]
ClueSourceKind = Literal["npc_dialogue", "room_prop", "handout", "item", "rumor"]
CompanionStakeTier = Literal["none", "low", "medium", "high"]
AbandonmentStatus = Literal["voting", "pending_confrontation", "abandoned", "kept_vetoed"]

_BEAT_ORDER: tuple[EpisodeBeat, ...] = (
    "cold_open",
    "briefing_prep",
    "midpoint_twist",
    "climax_showdown",
    "epilogue_bridge",
)


class QuestObjectiveSpec(BaseModel):
    """Single deterministic or narrative milestone inside a quest stage."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    objective_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    trigger_kind: TriggerKind
    trigger_target: str = Field(min_length=1)
    completed: bool = False
    optional: bool = False
    target_poi_node_id: str | None = None
    branch_next_stage_id: str | None = None


class QuestStageSpec(BaseModel):
    """Branching stage node in a hierarchical QuestGraph."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stage_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    player_summary: str = ""
    hidden_gm_notes: str = ""
    objectives: tuple[QuestObjectiveSpec, ...] = ()
    next_stage_id: str | None = None
    fail_forward_stage_id: str | None = None
    fail_forward_on_clock_id: str | None = None
    fail_forward_clock_threshold: int = Field(default=0, ge=0)
    fail_forward_on_failed_action_id: str | None = None
    is_terminal_success: bool = False
    is_terminal_failure: bool = False


class QuestGraph(BaseModel):
    """Branching, Fog-of-War-safe quest state machine linked to world POIs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    quest_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    tier: QuestTier = "side_quest"
    status: QuestStatus = "active"
    giver_npc_id: str | None = None
    current_stage_id: str = Field(min_length=1)
    stages: dict[str, QuestStageSpec] = Field(default_factory=dict)
    completed_stage_ids: tuple[str, ...] = ()
    stakeholder_entity_ids: tuple[str, ...] = ()
    stakeholder_faction_ids: tuple[str, ...] = ()
    linked_poi_node_ids: tuple[str, ...] = ()
    reward_items: tuple[str, ...] = ()
    reward_currency: int = Field(default=0, ge=0)
    locked_by_gm: bool = False


class ClueSourceSpec(BaseModel):
    """One redundant discovery path leading to a MysteryRevelationSpec."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_id: str = Field(min_length=1)
    kind: ClueSourceKind
    label: str = Field(min_length=1)
    location_id: str | None = None
    target_id: str | None = None
    grants_flag: str | None = None
    discovered: bool = False


class MysteryRevelationSpec(BaseModel):
    """Investigative secret guarded by >=3 redundant clue sources."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    revelation_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    secret_summary: str = ""
    clue_sources: tuple[ClueSourceSpec, ...] = ()
    grants_flag: str | None = None
    revealed: bool = False


class MysteryClueMatrix(BaseModel):
    """Three-Clue Matrix preventing investigation deadlocks in Tier A Zero-AI mode."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    matrix_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    revelations: dict[str, MysteryRevelationSpec] = Field(default_factory=dict)


class ClueMatrixLintIssue(BaseModel):
    """Diagnostic reported when a mystery revelation has fewer than 3 clue sources."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    severity: Literal["warning", "error"]
    code: str
    revelation_id: str
    message: str


class FrontThreatSpec(BaseModel):
    """Doomsday threat clock & grim portents advancing between scenes or episodes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    front_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    impending_doom: str = Field(min_length=1)
    grim_portents: tuple[str, ...] = ()
    clock_id: str = Field(min_length=1)
    segments: int = Field(default=6, ge=1)
    current_value: int = Field(default=0, ge=0)
    resolved: bool = False
    advance_interval_seconds: int = Field(default=0, ge=0)
    accumulated_seconds: int = Field(default=0, ge=0)
    advance_on_failed_roll: bool = False
    advance_on_scene_change: bool = False
    advance_every_n_turns: int = Field(default=0, ge=0)
    turns_since_advance: int = Field(default=0, ge=0)
    advance_on_flags: tuple[str, ...] = ()
    triggered_flags: tuple[str, ...] = ()
    doom_grants_flag: str | None = None


class SceneBeatCard(BaseModel):
    """Structured scene beat card binding room/POI, NPCs, audio mood & handouts to an Episode."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    room_id: str | None = None
    npc_ids: tuple[str, ...] = ()
    audio_mood: str = "exploration"
    handout_ids: tuple[str, ...] = ()
    summary: str = ""


class EpisodeBlueprint(BaseModel):
    """Self-contained 5-beat TV-episodic session structure & scene playlist."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    episode_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    season_number: int = Field(default=1, ge=1)
    episode_number: int = Field(default=1, ge=1)
    current_beat: EpisodeBeat = "cold_open"
    turns_elapsed: int = Field(default=0, ge=0)
    target_turns: int = Field(default=40, ge=5)
    scene_playlist: tuple[str, ...] = ()
    scene_cards: tuple[SceneBeatCard, ...] = ()
    completed_scenes: tuple[str, ...] = ()


class CampaignArcPlan(BaseModel):
    """Top-level campaign planner supporting Serialized Acts, Episodic & West Marches."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    structure_mode: CampaignStructureMode = "serialized_acts"
    act_titles: tuple[str, ...] = ()
    front_threats: dict[str, FrontThreatSpec] = Field(default_factory=dict)
    episodes: dict[str, EpisodeBlueprint] = Field(default_factory=dict)


class AbandonmentProposal(BaseModel):
    """Multiplayer vote, GM veto & companion confrontation state for abandoning a quest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal_id: str = Field(min_length=1)
    quest_id: str = Field(min_length=1)
    proposer_seat_id: str = Field(min_length=1)
    status: AbandonmentStatus = "voting"
    votes: dict[str, Literal["abandon", "keep"]] = Field(default_factory=dict)
    required_voters: tuple[str, ...] = ()
    companion_stake_tier: CompanionStakeTier = "none"
    confrontation_winner: Literal["none", "player", "companion"] = "none"
    gm_override_by: str | None = None


def evaluate_quest_trigger(
    quest: QuestGraph,
    trigger_kind: TriggerKind,
    trigger_target: str,
    *,
    fail_forward: bool = False,
) -> tuple[QuestGraph, bool]:
    """Advance matching quest objectives & stage transitions deterministically."""
    if quest.status != "active":
        return quest, False
    stage = quest.stages.get(quest.current_stage_id)
    if stage is None:
        return quest, False

    if fail_forward and stage.fail_forward_stage_id:
        next_id = stage.fail_forward_stage_id
        completed_stages = (
            (*quest.completed_stage_ids, stage.stage_id)
            if stage.stage_id not in quest.completed_stage_ids
            else quest.completed_stage_ids
        )
        dest_stage = quest.stages.get(next_id)
        next_status: QuestStatus = quest.status
        if dest_stage is not None:
            if dest_stage.is_terminal_failure:
                next_status = "failed"
            elif dest_stage.is_terminal_success:
                next_status = "completed"
        updated = quest.model_copy(
            update={
                "current_stage_id": next_id,
                "completed_stage_ids": completed_stages,
                "status": next_status,
            }
        )
        return updated, True

    matched = False
    branch_target: str | None = None
    new_objs: list[QuestObjectiveSpec] = []
    for obj in stage.objectives:
        if (
            (not obj.completed)
            and obj.trigger_kind == trigger_kind
            and obj.trigger_target == trigger_target
        ):
            new_objs.append(obj.model_copy(update={"completed": True}))
            matched = True
            if branch_target is None and obj.branch_next_stage_id:
                branch_target = obj.branch_next_stage_id
        else:
            new_objs.append(obj)

    if not matched:
        return quest, False

    next_stage = stage.model_copy(update={"objectives": tuple(new_objs)})
    stages_map = dict(quest.stages)
    stages_map[stage.stage_id] = next_stage

    if branch_target and branch_target in stages_map:
        completed_stages = (
            (*quest.completed_stage_ids, stage.stage_id)
            if stage.stage_id not in quest.completed_stage_ids
            else quest.completed_stage_ids
        )
        dest_stage = stages_map[branch_target]
        dest_has_req = any(not o.completed and not o.optional for o in dest_stage.objectives)
        branch_status: QuestStatus = quest.status
        if dest_stage.is_terminal_failure and not dest_has_req:
            branch_status = "failed"
        elif dest_stage.is_terminal_success and not dest_has_req:
            branch_status = "completed"
        return (
            quest.model_copy(
                update={
                    "stages": stages_map,
                    "completed_stage_ids": completed_stages,
                    "current_stage_id": branch_target,
                    "status": branch_status,
                }
            ),
            True,
        )

    req_done = all(obj.completed or obj.optional for obj in next_stage.objectives)
    if not req_done:
        return quest.model_copy(update={"stages": stages_map}), True

    completed_stages = (*quest.completed_stage_ids, stage.stage_id)
    if next_stage.is_terminal_success:
        return (
            quest.model_copy(
                update={
                    "stages": stages_map,
                    "completed_stage_ids": completed_stages,
                    "status": "completed",
                }
            ),
            True,
        )
    if next_stage.is_terminal_failure:
        return (
            quest.model_copy(
                update={
                    "stages": stages_map,
                    "completed_stage_ids": completed_stages,
                    "status": "failed",
                }
            ),
            True,
        )
    if next_stage.next_stage_id and next_stage.next_stage_id in stages_map:
        return (
            quest.model_copy(
                update={
                    "stages": stages_map,
                    "completed_stage_ids": completed_stages,
                    "current_stage_id": next_stage.next_stage_id,
                }
            ),
            True,
        )
    return quest.model_copy(
        update={"stages": stages_map, "completed_stage_ids": completed_stages}
    ), True


def player_safe_quest_view(quest: QuestGraph) -> dict[str, object]:
    """Return Fog-of-War quest state stripping future stages and hidden_gm_notes."""
    cur = quest.stages.get(quest.current_stage_id)
    visible_past = [
        {
            "stage_id": sid,
            "title": quest.stages[sid].title,
            "summary": quest.stages[sid].player_summary,
        }
        for sid in quest.completed_stage_ids
        if sid in quest.stages
    ]
    current_view: dict[str, object] | None = None
    if cur is not None:
        current_view = {
            "stage_id": cur.stage_id,
            "title": cur.title,
            "summary": cur.player_summary,
            "objectives": [obj.model_dump(mode="json") for obj in cur.objectives],
        }
    return {
        "quest_id": quest.quest_id,
        "title": quest.title,
        "tier": quest.tier,
        "status": quest.status,
        "linked_poi_node_ids": list(quest.linked_poi_node_ids),
        "completed_stages": visible_past,
        "current_stage": current_view,
    }


def propose_emergent_quest(
    hook_text: str,
    *,
    quest_id: str,
    title: str,
    giver_npc_id: str | None,
    target_poi_id: str,
    target_poi_name: str,
    anchor_node_id: str,
    world: WorldTemplate,
    overlay: CampaignWorldOverlay,
) -> tuple[QuestGraph, CampaignWorldOverlay]:
    """Crystallize a rumor/RP commitment into a QuestGraph & spawn lazy POI stub in CoW overlay."""
    engine = WorldOverlayEngine(world, overlay, campaign_id=overlay.campaign_id)
    if engine.resolve_node(target_poi_id) is None:
        anchor = engine.resolve_node(anchor_node_id)
        engine.upsert_node(
            WorldNode(
                node_id=target_poi_id,
                name=target_poi_name,
                scale=4,
                parent_node_id=anchor.parent_node_id if anchor else None,
                world_z_stratum=anchor.world_z_stratum if anchor else "z0_surface",
                is_stub=True,
                stub_hook=hook_text,
                provenance="procedural_jit",
            )
        )
        if anchor is not None:
            engine.upsert_edge(
                WorldEdge(
                    edge_id=f"edge_{anchor_node_id}_to_{target_poi_id}",
                    from_node_id=anchor_node_id,
                    to_node_id=target_poi_id,
                    direction_label="trail",
                    provenance="procedural_jit",
                )
            )
            engine.upsert_edge(
                WorldEdge(
                    edge_id=f"edge_{target_poi_id}_to_{anchor_node_id}",
                    from_node_id=target_poi_id,
                    to_node_id=anchor_node_id,
                    direction_label="return",
                    provenance="procedural_jit",
                )
            )

    stage = QuestStageSpec(
        stage_id="stage_investigate",
        title=f"Investigate {target_poi_name}",
        player_summary=hook_text,
        objectives=(
            QuestObjectiveSpec(
                objective_id="obj_reach_poi",
                description=f"Travel to {target_poi_name} and uncover the truth.",
                trigger_kind="room",
                trigger_target=target_poi_id,
                target_poi_node_id=target_poi_id,
            ),
        ),
        is_terminal_success=True,
    )
    quest = QuestGraph(
        quest_id=quest_id,
        title=title,
        tier="side_quest",
        giver_npc_id=giver_npc_id,
        current_stage_id=stage.stage_id,
        stages={stage.stage_id: stage},
        stakeholder_entity_ids=(giver_npc_id,) if giver_npc_id else (),
        linked_poi_node_ids=(target_poi_id,),
    )
    return quest, engine.overlay


def discover_clue_source(
    matrix: MysteryClueMatrix,
    revelation_id: str,
    source_id: str,
) -> MysteryClueMatrix:
    """Mark a clue source discovered and unlock its parent MysteryRevelationSpec cleanly."""
    rev = matrix.revelations.get(revelation_id)
    if rev is None:
        raise KeyError(f"Unknown revelation '{revelation_id}'")
    found = False
    updated_sources: list[ClueSourceSpec] = []
    for src in rev.clue_sources:
        if src.source_id == source_id:
            updated_sources.append(src.model_copy(update={"discovered": True}))
            found = True
        else:
            updated_sources.append(src)
    if not found:
        raise KeyError(f"Unknown clue source '{source_id}' on revelation '{revelation_id}'")

    next_rev = rev.model_copy(update={"clue_sources": tuple(updated_sources), "revealed": True})
    revs = dict(matrix.revelations)
    revs[revelation_id] = next_rev
    return matrix.model_copy(update={"revelations": revs})


def player_safe_clue_summary(matrix: MysteryClueMatrix) -> dict[str, object]:
    """Return spoiler-safe discovered clues & revealed revelations only."""
    discovered_clues: list[dict[str, object]] = []
    revealed_revelations: list[dict[str, object]] = []
    for rev_id in sorted(matrix.revelations):
        rev = matrix.revelations[rev_id]
        found_in_rev = 0
        for src in rev.clue_sources:
            if src.discovered:
                found_in_rev += 1
                discovered_clues.append(
                    {
                        "source_id": src.source_id,
                        "kind": src.kind,
                        "label": src.label,
                        "location_id": src.location_id,
                        "revelation_id": rev.revelation_id,
                    }
                )
        if rev.revealed:
            revealed_revelations.append(
                {
                    "revelation_id": rev.revelation_id,
                    "title": rev.title,
                    "secret_summary": rev.secret_summary,
                    "discovered_count": found_in_rev,
                    "total_sources": len(rev.clue_sources),
                }
            )
    return {
        "matrix_id": matrix.matrix_id,
        "title": matrix.title,
        "discovered_clues": discovered_clues,
        "revealed_revelations": revealed_revelations,
    }


def lint_three_clue_matrix(matrix: MysteryClueMatrix) -> tuple[ClueMatrixLintIssue, ...]:
    """Verify every mystery revelation has >=3 clue sources (Zero-AI deadlock prevention)."""
    issues: list[ClueMatrixLintIssue] = []
    for rev_id in sorted(matrix.revelations):
        rev = matrix.revelations[rev_id]
        if len(rev.clue_sources) < 3:
            issues.append(
                ClueMatrixLintIssue(
                    severity="warning",
                    code="CLUE-BOTTLENECK",
                    revelation_id=rev_id,
                    message=(
                        f"Revelation '{rev.title}' has only {len(rev.clue_sources)}/3 clue sources."
                    ),
                )
            )
    return tuple(issues)


def lint_quest_graphs(
    quests: Mapping[str, QuestGraph],
    *,
    known_node_ids: Sequence[str] | None = None,
) -> tuple[ClueMatrixLintIssue, ...]:
    """Validate stage references, branch edges, and optional POI links on QuestGraphs."""
    known_set = set(known_node_ids) if known_node_ids is not None else None
    issues: list[ClueMatrixLintIssue] = []
    for qid in sorted(quests):
        quest = quests[qid]
        if quest.current_stage_id not in quest.stages:
            issues.append(
                ClueMatrixLintIssue(
                    severity="error",
                    code="QUEST-BROKEN-EDGE",
                    revelation_id=qid,
                    message=(
                        f"Quest '{quest.title}' current_stage_id '{quest.current_stage_id}' "
                        "is missing from stages."
                    ),
                )
            )
        for sid in sorted(quest.stages):
            stage = quest.stages[sid]
            for label, target in (
                ("next_stage_id", stage.next_stage_id),
                ("fail_forward_stage_id", stage.fail_forward_stage_id),
            ):
                if target is not None and target not in quest.stages:
                    issues.append(
                        ClueMatrixLintIssue(
                            severity="error",
                            code="QUEST-BROKEN-EDGE",
                            revelation_id=qid,
                            message=(
                                f"Quest '{quest.title}' stage '{sid}' {label} '{target}' "
                                "does not exist."
                            ),
                        )
                    )
            for obj in stage.objectives:
                if (
                    obj.branch_next_stage_id is not None
                    and obj.branch_next_stage_id not in quest.stages
                ):
                    issues.append(
                        ClueMatrixLintIssue(
                            severity="error",
                            code="QUEST-BROKEN-EDGE",
                            revelation_id=qid,
                            message=(
                                f"Quest '{quest.title}' stage '{sid}' objective "
                                f"'{obj.objective_id}' branch_next_stage_id "
                                f"'{obj.branch_next_stage_id}' does not exist."
                            ),
                        )
                    )
                if (
                    known_set is not None
                    and obj.target_poi_node_id is not None
                    and obj.target_poi_node_id not in known_set
                ):
                    issues.append(
                        ClueMatrixLintIssue(
                            severity="warning",
                            code="QUEST-UNKNOWN-POI",
                            revelation_id=qid,
                            message=(
                                f"Quest '{quest.title}' objective '{obj.objective_id}' "
                                f"references unknown POI '{obj.target_poi_node_id}'."
                            ),
                        )
                    )
    return tuple(issues)


def advance_episode_for_scene(episode: EpisodeBlueprint, room_id: str) -> EpisodeBlueprint:
    """Record a visited SceneBeatCard and advance episode beat along the scene playlist."""
    matched_card = next((c for c in episode.scene_cards if c.room_id == room_id), None)
    if matched_card is None:
        return episode
    completed = (
        episode.completed_scenes
        if matched_card.scene_id in episode.completed_scenes
        else (*episode.completed_scenes, matched_card.scene_id)
    )
    next_beat = episode.current_beat
    if matched_card.scene_id in episode.scene_playlist and len(episode.scene_playlist) > 1:
        idx = episode.scene_playlist.index(matched_card.scene_id)
        cur_idx = _BEAT_ORDER.index(episode.current_beat)
        target_idx = min(4, int((idx / max(1, len(episode.scene_playlist) - 1)) * 4))
        if target_idx > cur_idx:
            next_beat = _BEAT_ORDER[target_idx]
    return episode.model_copy(update={"completed_scenes": completed, "current_beat": next_beat})


def advance_episode_beat(
    episode: EpisodeBlueprint,
    *,
    turns_delta: int = 1,
    force_next_beat: bool = False,
) -> EpisodeBlueprint:
    """Step the 5-beat episodic pacing machine deterministically by turns or beat trigger."""
    next_turns = max(0, episode.turns_elapsed + turns_delta)
    cur_idx = _BEAT_ORDER.index(episode.current_beat)
    next_beat = episode.current_beat
    if force_next_beat and cur_idx + 1 < len(_BEAT_ORDER):
        next_beat = _BEAT_ORDER[cur_idx + 1]
    else:
        ratio = next_turns / float(max(1, episode.target_turns))
        target_idx = min(4, int(ratio * 5.0))
        if target_idx > cur_idx:
            next_beat = _BEAT_ORDER[target_idx]
    return episode.model_copy(update={"turns_elapsed": next_turns, "current_beat": next_beat})


def advance_front_threat(front: FrontThreatSpec, *, steps: int = 1) -> FrontThreatSpec:
    """Advance a Doomsday Front clock & mark resolved at completion."""
    next_val = max(0, min(front.segments, front.current_value + steps))
    return front.model_copy(
        update={
            "current_value": next_val,
            "resolved": next_val >= front.segments,
        }
    )


def propose_quest_abandonment(
    quest: QuestGraph,
    proposer_seat_id: str,
    *,
    required_voters: Sequence[str] = (),
    companion_stake_tier: CompanionStakeTier = "none",
) -> AbandonmentProposal:
    """Initiate solo or multiplayer quest abandonment respecting GM locks & stakes."""
    if quest.locked_by_gm:
        return AbandonmentProposal(
            proposal_id=f"abd_{quest.quest_id}",
            quest_id=quest.quest_id,
            proposer_seat_id=proposer_seat_id,
            status="kept_vetoed",
            companion_stake_tier=companion_stake_tier,
        )

    is_solo = not required_voters or tuple(required_voters) == (proposer_seat_id,)
    if is_solo:
        status: AbandonmentStatus = (
            "pending_confrontation" if companion_stake_tier == "high" else "abandoned"
        )
        return AbandonmentProposal(
            proposal_id=f"abd_{quest.quest_id}",
            quest_id=quest.quest_id,
            proposer_seat_id=proposer_seat_id,
            status=status,
            votes={proposer_seat_id: "abandon"},
            required_voters=tuple(required_voters) or (proposer_seat_id,),
            companion_stake_tier=companion_stake_tier,
        )

    return AbandonmentProposal(
        proposal_id=f"abd_{quest.quest_id}",
        quest_id=quest.quest_id,
        proposer_seat_id=proposer_seat_id,
        status="voting",
        votes={proposer_seat_id: "abandon"},
        required_voters=tuple(required_voters),
        companion_stake_tier=companion_stake_tier,
    )


def vote_quest_abandonment(
    proposal: AbandonmentProposal,
    seat_id: str,
    choice: Literal["abandon", "keep"],
    *,
    required_voters: Sequence[str],
) -> AbandonmentProposal:
    """Record a multiplayer party vote on quest abandonment."""
    if proposal.status != "voting":
        return proposal
    votes = dict(proposal.votes)
    votes[seat_id] = choice
    voters = tuple(required_voters)
    abandon_votes = sum(1 for v in voters if votes.get(v) == "abandon")
    keep_votes = sum(1 for v in voters if votes.get(v) == "keep")

    next_status: AbandonmentStatus = "voting"
    if keep_votes * 2 >= len(voters) and keep_votes > 0:
        next_status = "kept_vetoed"
    elif abandon_votes * 2 > len(voters):
        next_status = (
            "pending_confrontation" if proposal.companion_stake_tier == "high" else "abandoned"
        )
    return proposal.model_copy(update={"votes": votes, "status": next_status})


def gm_override_abandonment(
    proposal: AbandonmentProposal,
    *,
    gm_seat_id: str,
    approve: bool,
) -> AbandonmentProposal:
    """Allow Human GM to force approve or veto/keep an abandonment proposal immediately."""
    return proposal.model_copy(
        update={
            "status": "abandoned" if approve else "kept_vetoed",
            "gm_override_by": gm_seat_id,
        }
    )


def resolve_companion_confrontation(
    proposal: AbandonmentProposal,
    *,
    winner: Literal["player", "companion"],
) -> AbandonmentProposal:
    """Resolve a high-stake AI companion confrontation over quest abandonment."""
    return proposal.model_copy(
        update={
            "confrontation_winner": winner,
            "status": "abandoned" if winner == "player" else "kept_vetoed",
        }
    )


def finalize_quest_abandonment(
    quest: QuestGraph,
    proposal: AbandonmentProposal,
) -> QuestGraph:
    """Apply an approved AbandonmentProposal onto QuestGraph (preserving history)."""
    if proposal.status == "abandoned":
        return quest.model_copy(update={"status": "abandoned"})
    return quest
