"""Zero-AI regression tests for PR 8M authorable quests, clues, fronts & auto-advance."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from app.agents import (
    ClueSourceSpec,
    EpisodeBlueprint,
    FrontThreatSpec,
    MysteryClueMatrix,
    MysteryRevelationSpec,
    QuestGraph,
    QuestObjectiveSpec,
    QuestStageSpec,
    SceneBeatCard,
    lint_quest_graphs,
)
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    DialogueTopicSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.runtime_world_and_lifecycle_ops import advance_living_world_for_elapsed_time
from app.cli.session_director_ops import sync_adventure_quest_stages
from app.cli.session_runtime import SessionRuntime
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer.contracts import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
)

pytestmark = pytest.mark.zero_ai


def _make_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8m_rs",
            package_type="ruleset",
            name="Test PR 8M Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=2
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(pool_id="hp", label="HP", default_current=10, max_formula="10"),
        },
        resolutions={
            "always_fail": ResolutionMechanicBlock(
                mech_id="always_fail",
                label="Always Fail",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d6"),
                target_formula="99",
                tiers=(
                    OutcomeTier(
                        tier_id="miss",
                        label="Miss",
                        condition="true",
                        outcome_kind="failure",
                    ),
                ),
            ),
        },
        actions={
            "pick_lock": ActionBlock(
                action_id="pick_lock",
                label="Pick Lock",
                category="action",
                resolution_id="always_fail",
            ),
        },
    )


def _make_authored_adventure() -> AdventureModuleSpec:
    qg = QuestGraph(
        quest_id="quest_branch_main",
        title="The Clockwork Conspiracy",
        tier="main_arc",
        current_stage_id="act_1",
        stages={
            "act_1": QuestStageSpec(
                stage_id="act_1",
                title="Gather the First Lead",
                player_summary="Find evidence or breach the vault.",
                objectives=(
                    QuestObjectiveSpec(
                        objective_id="obj_clue_path",
                        description="Uncover the conspiracy revelation.",
                        trigger_kind="rp_milestone",
                        trigger_target="rev_flag_unlocked",
                        branch_next_stage_id="act_2_stealth",
                    ),
                    QuestObjectiveSpec(
                        objective_id="obj_alt_path",
                        description="Slip into the annex quietly.",
                        trigger_kind="room",
                        trigger_target="annex",
                        branch_next_stage_id="act_2_direct",
                    ),
                ),
                fail_forward_stage_id="act_2_alarm",
                fail_forward_on_failed_action_id="pick_lock",
                fail_forward_on_clock_id="alert_clock",
                fail_forward_clock_threshold=3,
            ),
            "act_2_stealth": QuestStageSpec(
                stage_id="act_2_stealth",
                title="Follow the Paper Trail",
                player_summary="Confront the archivist with the ledger secret.",
                is_terminal_success=True,
            ),
            "act_2_direct": QuestStageSpec(
                stage_id="act_2_direct",
                title="Confront in the Annex",
                player_summary="Act before the trail cools.",
                is_terminal_success=True,
            ),
            "act_2_alarm": QuestStageSpec(
                stage_id="act_2_alarm",
                title="Escape the Lockdown",
                player_summary="The alarm tripped — improvise!",
                is_terminal_failure=True,
            ),
        },
    )
    clue_matrix = MysteryClueMatrix(
        matrix_id="cm_p8m",
        title="Conspiracy Matrix",
        revelations={
            "rev_ledger": MysteryRevelationSpec(
                revelation_id="rev_ledger",
                title="The Forged Charter",
                secret_summary="The harbor seal was duplicated.",
                grants_flag="rev_flag_unlocked",
                clue_sources=(
                    ClueSourceSpec(
                        source_id="clue_desk",
                        kind="room_prop",
                        label="Scratched Desk",
                        target_id="desk",
                        grants_flag="saw_desk_clue",
                    ),
                    ClueSourceSpec(
                        source_id="clue_key",
                        kind="item",
                        label="Wax Stamp",
                        target_id="wax_stamp",
                    ),
                    ClueSourceSpec(
                        source_id="clue_ho",
                        kind="handout",
                        label="Stamped Manifest",
                        target_id="ho_manifest",
                    ),
                    ClueSourceSpec(
                        source_id="clue_rumor",
                        kind="rumor",
                        label="Whispered Dock Rumor",
                        target_id="npc_clerk:rumor_seal",
                    ),
                ),
            ),
            "rev_hidden": MysteryRevelationSpec(
                revelation_id="rev_hidden",
                title="Undiscovered Secret",
                secret_summary="TOP SECRET SPOILER",
                clue_sources=(
                    ClueSourceSpec(
                        source_id="clue_never_found",
                        kind="room_prop",
                        label="Hidden Vault Lever",
                        target_id="vault_lever",
                    ),
                ),
            ),
        },
    )
    front = FrontThreatSpec(
        front_id="front_lockdown",
        title="Guild Lockdown",
        impending_doom="All exits seal shut.",
        grim_portents=("Bell tolls once.", "Watch doubles.", "Gates lock."),
        clock_id="alert_clock",
        segments=4,
        current_value=0,
        advance_interval_seconds=600,
        advance_on_failed_roll=True,
        advance_on_scene_change=True,
        advance_every_n_turns=2,
        advance_on_flags=("saw_desk_clue",),
        doom_grants_flag="lockdown_complete",
    )
    ep = EpisodeBlueprint(
        episode_id="ep_01",
        title="Pilot: Brass & Wax",
        target_turns=10,
        scene_playlist=("sc_foyer", "sc_annex"),
        scene_cards=(
            SceneBeatCard(
                scene_id="sc_foyer",
                title="Foyer",
                room_id="foyer",
                audio_mood="exploration",
            ),
            SceneBeatCard(
                scene_id="sc_annex",
                title="Annex",
                room_id="annex",
                audio_mood="tension",
            ),
        ),
    )
    return AdventureModuleSpec(
        module_id="adv_p8m",
        title="Clockwork Conspiracy",
        ruleset_id="test_p8m_rs",
        start_room_id="foyer",
        rooms=(
            RoomNodeSpec(
                room_id="foyer",
                name="Foyer",
                description="A timber foyer.",
                exits={"east": "annex"},
                props=(
                    RoomPropSpec(
                        prop_id="desk",
                        name="Oak Desk",
                        short_description="A carved desk.",
                        examine_text="Deep grooves line the rim.",
                        search_text="You find wax shavings.",
                    ),
                ),
            ),
            RoomNodeSpec(
                room_id="annex",
                name="Annex",
                description="A quiet back annex.",
                exits={"west": "foyer"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_clerk",
                name="Clerk Orin",
                role="neutral",
                room_id="foyer",
                description="Sorts damp ledgers.",
                greeting="Yes?",
                topics=(
                    DialogueTopicSpec(
                        topic_id="rumor_seal",
                        keywords=("seal", "rumor"),
                        response="They say the stamp vanished last night.",
                        is_rumor=True,
                    ),
                    DialogueTopicSpec(
                        topic_id="secret_vault",
                        keywords=("vault",),
                        response="Fine, the seal is kept beneath the floorboards.",
                        required_clue_ids=("clue_desk",),
                    ),
                ),
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="wax_stamp",
                name="Wax Stamp",
                room_id="foyer",
                description="A heavy brass stamp.",
            ),
        ),
        handouts=(
            {
                "handout_id": "ho_manifest",
                "title": "Stamped Manifest",
                "kind": "document",
                "markdown_body": "Three crates bore a forged seal.",
                "visibility_mode": "gm_only",
            },
        ),
        quest_graphs=(qg.model_dump(mode="json"),),
        clue_matrix=clue_matrix.model_dump(mode="json"),
        fronts=(front.model_dump(mode="json"),),
        episodes=(ep.model_dump(mode="json"),),
        campaign_structure_mode="episodic_series",
        act_titles=("Act I: Wax", "Act II: Iron"),
    )


def _open_rt(camp_dir: Path, adv: AdventureModuleSpec) -> SessionRuntime:
    rs = _make_ruleset()
    meta = CampaignMetadata(
        campaign_id="camp_p8m",
        name="PR 8M Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path="",
        scene_seed="seed_p8m",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    return SessionRuntime(eng, campaign_dir=camp_dir)


def test_authored_clues_dialogue_gating_branch_quest_and_persistence(tmp_path: Path) -> None:
    camp_dir = tmp_path / "camp_p8m_main"
    adv = _make_authored_adventure()
    rt = _open_rt(camp_dir, adv)
    try:
        assert "quest_branch_main" in rt.quests
        assert rt.campaign_plan.structure_mode == "episodic_series"
        assert "front_lockdown" in rt.campaign_plan.front_threats
        assert "alert_clock" in rt.engine.state.clocks

        # Authored branching QuestGraph is never overwritten by legacy sync
        sync_adventure_quest_stages(rt)
        assert rt.quests["quest_branch_main"].current_stage_id == "act_1"

        # Dialogue topic gated by required_clue_ids is locked initially
        locked = rt.execute_mud_command("ask npc_clerk about secret_vault")
        assert "missing first" in "\n".join(locked.output_lines).lower()

        # Player-safe snapshot hides undiscovered clues & unrevealed secrets
        p_seat = MultiplayerSeatRecord(
            seat_id="seat_p1",
            display_name="Player",
            seat_role="player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
            room_id="foyer",
        )
        snap_before = rt.build_snapshot(seat=p_seat, policy=TablePolicyConfig())
        clues_before = cast(
            dict[str, object], cast(dict[str, object], snap_before["quests"])["discovered_clues"]
        )
        assert clues_before["discovered_clues"] == []
        assert "TOP SECRET SPOILER" not in str(snap_before)

        # Prop search discovers clue_desk, unlocks rev_ledger, grants flags, branches quest
        searched = rt.execute_mud_command("search desk")
        out_txt = "\n".join(searched.output_lines)
        assert "[CLUE DISCOVERED] Scratched Desk" in out_txt
        assert "[REVELATION UNLOCKED] The Forged Charter" in out_txt
        assert "saw_desk_clue" in rt.engine.story_flags
        assert "rev_flag_unlocked" in rt.engine.story_flags
        assert rt.quests["quest_branch_main"].current_stage_id == "act_2_stealth"

        # Required clue now unlocks gated dialogue topic
        unlocked = rt.execute_mud_command("ask npc_clerk about secret_vault")
        assert "floorboards" in "\n".join(unlocked.output_lines).lower()

        # Take item discovers item clue
        took = rt.execute_mud_command("take wax_stamp")
        assert "[CLUE DISCOVERED] Wax Stamp" in "\n".join(took.output_lines)

        # Handout reveal discovers handout clue
        ho_res = rt.handle_handout_action(
            "reveal_handout",
            {"handout_id": "ho_manifest"},
            seat_id="seat_host",
            is_gm_view=True,
        )
        assert "[CLUE DISCOVERED] Stamped Manifest" in str(ho_res.get("clue_notes"))

        # Rumor topic via typed talk discovers rumor clue
        talk_res = rt.execute_mud_command("ask npc_clerk about rumor_seal")
        assert "[CLUE DISCOVERED] Whispered Dock Rumor" in "\n".join(talk_res.output_lines)

        # Player-safe snapshot now shows discovered clues & revealed revelation, still no secret
        snap_after = rt.build_snapshot(seat=p_seat, policy=TablePolicyConfig())
        clues_after = cast(
            dict[str, object], cast(dict[str, object], snap_after["quests"])["discovered_clues"]
        )
        disc_ids = {
            str(c["source_id"])
            for c in cast(list[dict[str, object]], clues_after["discovered_clues"])
        }
        assert {"clue_desk", "clue_key", "clue_ho", "clue_rumor"} <= disc_ids
        assert "clue_never_found" not in disc_ids
        assert "TOP SECRET SPOILER" not in str(clues_after)

        # Persist & reload verifies full round-trip
        rt._save_runtime_state()
    finally:
        rt.close()

    reloaded = _open_rt(camp_dir, adv)
    try:
        assert reloaded.quests["quest_branch_main"].current_stage_id == "act_2_stealth"
        assert {
            "clue_desk",
            "clue_key",
            "clue_ho",
            "clue_rumor",
        } <= reloaded.engine.discovered_clues
        assert reloaded.campaign_plan.structure_mode == "episodic_series"
        assert reloaded.campaign_plan.front_threats["front_lockdown"].current_value >= 1
    finally:
        reloaded.close()


def test_fronts_episode_auto_advance_and_fail_forward_quest(tmp_path: Path) -> None:
    adv = _make_authored_adventure()
    rt = _open_rt(tmp_path / "camp_p8m_fronts", adv)
    try:
        # Failed VM roll advances front + triggers fail-forward branch on pick_lock
        res_fail = rt.execute_mud_command("pick_lock")
        fail_txt = "\n".join(res_fail.output_lines)
        assert "[GRIM PORTENT] Guild Lockdown" in fail_txt
        assert rt.campaign_plan.front_threats["front_lockdown"].current_value == 1
        assert rt.engine.state.clocks["alert_clock"] == 1
        assert rt.quests["quest_branch_main"].current_stage_id == "act_2_alarm"
        assert rt.quests["quest_branch_main"].status == "failed"

        # Scene change advances front & episode beat + completed_scenes
        res_move = rt.execute_mud_command("go east")
        assert res_move.current_room_id == "annex"
        ep = rt.campaign_plan.episodes["ep_01"]
        assert "sc_annex" in ep.completed_scenes
        assert ep.turns_elapsed >= 2
        assert rt.campaign_plan.front_threats["front_lockdown"].current_value >= 2

        # Elapsed time resolves front & grants doom flag
        notes = advance_living_world_for_elapsed_time(
            rt,
            previous_elapsed_seconds=0,
            new_elapsed_seconds=600,
            trigger_reason="timeskip",
        )
        assert any("[IMPENDING DOOM]" in n for n in notes)
        assert rt.campaign_plan.front_threats["front_lockdown"].resolved is True
        assert "lockdown_complete" in rt.engine.story_flags
    finally:
        rt.close()


def test_quest_graph_linter_and_legacy_fallback(tmp_path: Path) -> None:
    broken = {
        "q_bad": QuestGraph(
            quest_id="q_bad",
            title="Broken Quest",
            current_stage_id="s1",
            stages={
                "s1": QuestStageSpec(
                    stage_id="s1",
                    title="Start",
                    next_stage_id="missing_stage",
                    objectives=(
                        QuestObjectiveSpec(
                            objective_id="o1",
                            description="Go somewhere",
                            trigger_kind="room",
                            trigger_target="nowhere",
                            branch_next_stage_id="missing_branch",
                            target_poi_node_id="unknown_poi",
                        ),
                    ),
                )
            },
        )
    }
    issues = lint_quest_graphs(broken, known_node_ids=("foyer",))
    codes = {i.code for i in issues}
    assert "QUEST-BROKEN-EDGE" in codes
    assert "QUEST-UNKNOWN-POI" in codes

    # Legacy adventure with no authored quest_graphs/clue_matrix/fronts/episodes still works
    legacy = AdventureModuleSpec(
        module_id="adv_legacy",
        title="Legacy Run",
        ruleset_id="test_p8m_rs",
        start_room_id="r1",
        rooms=(
            RoomNodeSpec(
                room_id="r1",
                name="Room One",
                description="Plain room.",
            ),
        ),
    )
    rt = _open_rt(tmp_path / "camp_p8m_legacy", legacy)
    try:
        assert "ep_01" in rt.campaign_plan.episodes
        assert "rev_main" in rt.clue_matrix.revelations
    finally:
        rt.close()
