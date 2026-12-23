"""Comprehensive Zero-AI tests for PR 4 (Phase 4 §1.3 & §1.12 live wiring, G4.1-G4.11)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from app.agents import (
    CustomTableRegistry,
    LlmProviderConfig,
    LlmRequest,
    MultiProviderHttpTransport,
)
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    DialogueTopicSpec,
    QuestStageSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_runtime import SessionRuntime
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    ConditionBlock,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
)

pytestmark = pytest.mark.zero_ai


class _FakeHttpResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.getvalue()

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _build_phase4_test_runtime(tmp_path: Path) -> SessionRuntime:
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_id="test_phase4_rs",
            package_type="ruleset",
            name="Agnostic Phase 4 Test Ruleset",
            version="0.1.0",
        ),
        properties={
            "brawn": PropertyBlock(
                prop_id="brawn", label="Brawn", value_kind="int", default_value=12
            ),
            "finesse": PropertyBlock(
                prop_id="finesse", label="Finesse", value_kind="int", default_value=14
            ),
            "tier": PropertyBlock(prop_id="tier", label="Tier", value_kind="int", default_value=1),
        },
        resource_pools={
            "vitality": ResourcePoolBlock(
                pool_id="vitality", label="Vitality", default_current=20, max_formula="20"
            ),
        },
        resolutions={
            "finesse_check": ResolutionMechanicBlock(
                mech_id="finesse_check",
                label="Finesse Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="2",
                target_formula="10",
            )
        },
        conditions={
            "off_balance": ConditionBlock(
                condition_id="off_balance",
                label="Off Balance",
            )
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Measured Strike",
                category="action",
                requires_target=True,
                resolution_id="finesse_check",
                tags=("strike", "attack"),
            ),
            "leap": ActionBlock(
                action_id="leap",
                label="Vault Obstacle",
                category="action",
                requires_target=False,
                resolution_id="finesse_check",
                tags=("leap", "athletic"),
            ),
            "parley": ActionBlock(
                action_id="parley",
                label="Silver Tongue",
                category="action",
                requires_target=True,
                resolution_id="finesse_check",
                tags=("persuade", "social"),
            ),
        },
    )
    adv = AdventureModuleSpec(
        module_id="adv_phase4_test",
        title="Sunken Cloister",
        subtitle="Phase 4 Live Test Scenario",
        ruleset_id="test_phase4_rs",
        start_room_id="cloister_gate",
        rooms=(
            RoomNodeSpec(
                room_id="cloister_gate",
                name="Cloister Gate",
                description="Mossy colonnade above a locked cistern.",
                exits={"north": "cistern_hall"},
                props=(
                    RoomPropSpec(
                        prop_id="brass_dial",
                        name="Brass Dial",
                        short_description="Engraved calendar wheel.",
                        examine_text="Teeth align cleanly with the northern vault ring.",
                        grants_flag="dial_checked",
                    ),
                ),
            ),
            RoomNodeSpec(
                room_id="cistern_hall",
                name="Cistern Hall",
                description="Echoing water chamber.",
                exits={"south": "cloister_gate"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_keeper",
                name="Caretaker Orin",
                room_id="cloister_gate",
                role="neutral",
                description="Keeps the cistern registry.",
                greeting="Mind the damp steps.",
                topics=(
                    DialogueTopicSpec(
                        topic_id="registry",
                        keywords=("registry", "ledger"),
                        response="The gate dial aligns with the tide mark.",
                        grants_flag="heard_registry",
                    ),
                ),
            ),
            AdventureNpcSpec(
                entity_id="npc_warden",
                name="Iron Sentinel",
                room_id="cloister_gate",
                role="hostile",
                description="Ancient bronze construct.",
                greeting="Halt.",
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="gate_key",
                name="Gate Key",
                description="Heavy bronze key.",
                room_id="cloister_gate",
            ),
        ),
        quest_stages=(
            QuestStageSpec(
                stage_id="stage_1",
                title="Question Caretaker",
                objective="Ask Caretaker Orin about the registry.",
                hint="Use talk or ask on Caretaker Orin.",
                complete_if_flags=("heard_registry",),
            ),
            QuestStageSpec(
                stage_id="stage_2",
                title="Reach Cistern",
                objective="Enter the Cistern Hall.",
                hint="Head north from Cloister Gate.",
                complete_if_visited_rooms=("cistern_hall",),
            ),
        ),
    )

    campaign = CampaignMetadata(
        campaign_id="camp_p4",
        name="Phase 4 Test Campaign",
        ruleset_id="test_phase4_rs",
        ruleset_hash=ruleset.content_hash(),
        scene_seed="p4_seed",
    )
    engine = MudSessionEngine(campaign, ruleset, adventure=adv)
    return SessionRuntime(engine, tmp_path / "camp_dir")


def _seats() -> tuple[MultiplayerSeatRecord, MultiplayerSeatRecord, MultiplayerSeatRecord]:
    host = MultiplayerSeatRecord(seat_id="seat_host", display_name="Host GM", seat_role="host")
    player = MultiplayerSeatRecord(
        seat_id="seat_p1",
        display_name="Player One",
        seat_role="player",
        controlled_entity_ids=("pc_lead",),
    )
    spectator = MultiplayerSeatRecord(
        seat_id="seat_spec", display_name="Spectator", seat_role="spectator"
    )
    return host, player, spectator


def test_g4_1_ai_provider_queue_circuit_and_oracle_odds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify AI provider hot-swap, LLM queue resolve-now, circuit status & near_certain odds."""
    rt = _build_phase4_test_runtime(tmp_path)
    host, _, _ = _seats()
    policy = TablePolicyConfig()
    try:
        snap = rt.build_snapshot(seat=host, policy=policy)
        director = snap["director"]
        assert isinstance(director, dict)
        assert director["gm_preset_id"] == "rules_as_written"
        assert director["provider_config"]["tier"] == "tier_a_none"

        oracle_res = rt.handle_director_action(
            "fate_oracle",
            {"question": "Will the gate hold?", "odds": "near_certain", "chaos_factor": 6},
            seat_id="seat_host",
            seat_role="host",
        )
        assert oracle_res["odds"] == "near_certain"

        queued = rt.handle_director_action(
            "enqueue_llm_job",
            {"label": "Narrate Vault Entry", "prompt_text": "Describe the arch."},
            seat_id="seat_host",
            seat_role="host",
        )
        assert queued["pending_count"] == 1
        snap_queued = rt.build_snapshot(seat=host, policy=policy)
        assert len(snap_queued["director"]["pending_llm_jobs"]) == 1  # type: ignore[index]

        resolved = rt.handle_director_action(
            "resolve_llm_now",
            {"job_id": queued["job_id"]},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert resolved["resolved"] is True
        assert resolved["pending_count"] == 0

        monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11439")
        monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
        swapped_b = rt.handle_director_action(
            "set_ai_provider",
            {"provider": "ollama"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert swapped_b["provider_config"]["tier"] == "tier_b_local"  # type: ignore[index]
        assert swapped_b["provider_config"]["model"] == "llama3.2:3b"  # type: ignore[index]

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123")
        swapped_c = rt.handle_director_action(
            "set_ai_provider",
            {"provider": "openai"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert swapped_c["provider_config"]["tier"] == "tier_c_cloud"  # type: ignore[index]
        assert swapped_c["has_api_key"] is True

        reset_res = rt.handle_director_action(
            "reset_ai_circuit", {}, seat_id="seat_host", seat_role="host"
        )
        assert reset_res["ai_status"]["circuit_state"] == "closed"  # type: ignore[index]
    finally:
        rt.close()


def test_g4_2_cogm_matrix_whisper_queue_dialogue_and_oracle(tmp_path: Path) -> None:
    """Verify 5-domain Co-GM Matrix, Whisper approval queue, DialogueBroker & Rules Oracle."""
    rt = _build_phase4_test_runtime(tmp_path)
    host, _, _ = _seats()
    policy = TablePolicyConfig()
    try:
        for dom in (
            "scene_description",
            "npc_dialogue",
            "combat_tactics",
            "rules_oracle",
            "world_generation",
        ):
            res = rt.handle_director_action(
                "cogm_run_domain",
                {"domain": dom, "npc_id": "npc_keeper", "question": "registry"},
                seat_id="seat_host",
                seat_role="host",
            )
            assert res["domain"] == dom

        rt.handle_director_action(
            "cogm_set_mode",
            {"domain": "scene_description", "mode": "suggest_whisper"},
            seat_id="seat_host",
            seat_role="host",
        )
        rt.handle_director_action(
            "cogm_run_domain",
            {"domain": "scene_description"},
            seat_id="seat_host",
            seat_role="host",
        )
        snap = rt.build_snapshot(seat=host, policy=policy)
        whispers = snap["director"]["pending_whispers"]  # type: ignore[index]
        assert len(whispers) == 1
        wid = whispers[0]["whisper_id"]

        resolved = rt.handle_director_action(
            "cogm_resolve_whisper",
            {"whisper_id": wid, "decision": "approve"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert resolved["whisper"]["status"] == "approved"  # type: ignore[index]

        talk_res = rt.handle_director_action(
            "dialogue_talk_chip",
            {"npc_id": "npc_keeper", "entry_id": "npc_keeper_registry"},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert "gate dial" in str(talk_res["reply_text"]).lower()

        contest = rt.handle_director_action(
            "dialogue_social_contest",
            {"npc_id": "npc_keeper", "social_action": "persuade"},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert contest["matched_via"] == "social_contest"

        oracle_cite = rt.handle_director_action(
            "rules_oracle_query",
            {"question": "Measured Strike"},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert len(oracle_cite["citations"]) >= 1  # type: ignore[arg-type]
    finally:
        rt.close()


def test_g4_3_freeform_ai_gm_and_improvised_stunt_cards(tmp_path: Path) -> None:
    """Verify `/stunt`, freeform AI/deterministic routing & 4 Improvised Stunt outcomes."""
    rt = _build_phase4_test_runtime(tmp_path)
    host, _, _ = _seats()
    policy = TablePolicyConfig()
    try:
        stunt_turn = rt.execute_mud_command("/stunt vault over the crumbling parapet")
        assert stunt_turn.category == "meta"
        assert "Improvised Stunt Card" in stunt_turn.output_lines[0]

        snap = rt.build_snapshot(seat=host, policy=policy)
        prompts = snap["director"]["pending_roll_prompts"]  # type: ignore[index]
        assert len(prompts) == 1
        pid = prompts[0]["prompt_id"]

        for idx, kind in enumerate(
            (
                "create_advantage",
                "inflict_condition",
                "improvised_damage_push",
                "traverse_obstacle",
            )
        ):
            res = rt.handle_director_action(
                "stunt_resolve",
                {
                    "prompt_id": pid if idx == 0 else "",
                    "text": "sweep the bronze legs",
                    "outcome_kind": kind,
                },
                seat_id="seat_p1",
                seat_role="player",
            )
            assert res["applied_summary"]

        freeform = rt.execute_mud_command("slide beneath the swinging lantern")
        assert freeform.category == "narrative_fallback"
        snap_after = rt.build_snapshot(seat=host, policy=policy)
        assert len(cast(list[object], snap_after["director"]["pending_roll_prompts"])) >= 1  # type: ignore[index]
    finally:
        rt.close()


def test_g4_4_gm_presets_mercy_hints_and_blunder_precheck(tmp_path: Path) -> None:
    """Verify all 4 GM difficulty presets, RAW defaults, 3-stage hint ladder & blunder modal."""
    rt = _build_phase4_test_runtime(tmp_path)
    try:
        for preset in (
            "rules_as_written",
            "balanced_tabletop",
            "story_first_merciful",
            "tactical_challenge",
        ):
            res = rt.handle_director_action(
                "set_gm_preset",
                {"preset_id": preset},
                seat_id="seat_host",
                seat_role="host",
            )
            assert res["gm_preset_id"] == preset
            if preset in {"rules_as_written", "tactical_challenge"}:
                assert res["difficulty_config"]["fudge_rolls"] is False  # type: ignore[index]
                assert res["difficulty_config"]["anti_tpk_override"] is False  # type: ignore[index]

        mercy_scale = rt.handle_director_action(
            "evaluate_mercy",
            {"evaluator": "encounter_scaling", "base_threat_tier": 4, "party_tier": 1},
            seat_id="seat_host",
            seat_role="host",
        )
        assert cast(int, mercy_scale["effective_threat_tier"]) >= 1

        mercy_tpk_raw = rt.handle_director_action(
            "evaluate_mercy",
            {"evaluator": "anti_tpk", "incapacitated_ratio": 1.0},
            seat_id="seat_host",
            seat_role="host",
        )
        assert mercy_tpk_raw["intervened"] is False

        rt.handle_director_action(
            "set_gm_preset",
            {
                "preset_id": "story_first_merciful",
                "anti_tpk_override": True,
                "anti_tpk_policy": "fail_forward_capture",
            },
            seat_id="seat_host",
            seat_role="host",
        )
        mercy_tpk = rt.handle_director_action(
            "evaluate_mercy",
            {"evaluator": "anti_tpk", "incapacitated_ratio": 1.0},
            seat_id="seat_host",
            seat_role="host",
        )
        assert mercy_tpk["intervened"] is True

        for expected_stage in (1, 2, 3):
            h_res = rt.handle_director_action(
                "request_hint", {}, seat_id="seat_p1", seat_role="player"
            )
            assert h_res["hint_stage"] == expected_stage

        # Trigger Are-You-Sure blunder check when actor pool is critical & diegetic_nudges enabled
        rt.handle_director_action(
            "set_gm_preset",
            {"preset_id": "forgiving_narrative", "blunder_warning_enabled": True},
            seat_id="seat_host",
            seat_role="host",
        )
        lead = rt.engine.state.entities[rt.engine.active_entity_id]
        damaged = lead.model_copy(update={"pools": {"vitality": 2}})
        entities = dict(rt.engine.state.entities)
        entities[rt.engine.active_entity_id] = damaged
        rt.engine.state = rt.engine.state.model_copy(update={"entities": entities})

        blocked = rt.execute_mud_command("attack npc_warden")
        assert "[Are You Sure?]" in blocked.output_lines[0]
        assert rt.pending_blunder_warning is not None

        confirmed = rt.handle_director_action(
            "confirm_blunder",
            {"proceed": True},
            seat_id="seat_host",
            seat_role="host",
        )
        assert confirmed["proceeded"] is True
        assert rt.pending_blunder_warning is None
    finally:
        rt.close()


def test_g4_5_dialogue_gates_outcomes_and_custom_tables(tmp_path: Path) -> None:
    """Verify NpcKnowledgeEntry unlock gates, guarded tier & CustomTableRegistry persistence."""
    rt = _build_phase4_test_runtime(tmp_path)
    try:
        added = rt.handle_studio_action(
            "dialogue_add_topic",
            {
                "npc_id": "npc_keeper",
                "topic_label": "Vault Cipher",
                "default_response": "Read the second dial backwards.",
                "min_disposition_tier": "guarded",
                "required_clue_ids": ["clue_prop_cloister_gate_brass_dial"],
                "reveal_clue_ids": ["clue_npc_npc_keeper_registry"],
                "trust_delta": 5,
            },
            seat_role="host",
        )
        entry_id = str(added["entry"]["entry_id"])  # type: ignore[index]

        locked = rt.handle_director_action(
            "dialogue_talk_chip",
            {"npc_id": "npc_keeper", "entry_id": entry_id},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert "holds back" in str(locked["reply_text"]).lower()

        rt.handle_director_action(
            "clue_discover",
            {"revelation_id": "rev_main", "source_id": "clue_prop_cloister_gate_brass_dial"},
            seat_id="seat_host",
            seat_role="host",
        )
        unlocked = rt.handle_director_action(
            "dialogue_talk_chip",
            {"npc_id": "npc_keeper", "entry_id": entry_id},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert "second dial backwards" in str(unlocked["reply_text"]).lower()

        created = rt.handle_director_action(
            "custom_table_upsert",
            {
                "table_id": "harbor_omens",
                "title": "Harbor Omens",
                "kind": "rumor",
                "entries": [
                    {"entry_id": "h1", "text": "Lanterns extinguish at midnight.", "weight": 3},
                    {"entry_id": "h2", "text": "Bell tolls beneath the fog.", "weight": 1},
                ],
            },
            seat_id="seat_host",
            seat_role="host",
        )
        assert created["table_id"] == "harbor_omens"

        rolled = rt.handle_director_action(
            "custom_table_roll",
            {"table_id": "harbor_omens", "seed": "deterministic_1"},
            seat_id="seat_p1",
            seat_role="player",
        )
        assert rolled["table_id"] == "harbor_omens"

        for fmt in ("csv", "markdown", "yaml"):
            exp = rt.handle_director_action(
                "custom_table_export",
                {"table_id": "harbor_omens", "format": fmt},
                seat_id="seat_host",
                seat_role="host",
            )
            imp = rt.handle_director_action(
                "custom_table_import",
                {
                    "table_id": f"reimported_{fmt}",
                    "title": f"Reimported {fmt}",
                    "format": fmt,
                    "content": exp["content"],
                },
                seat_id="seat_host",
                seat_role="host",
            )
            expected_id = "harbor_omens" if fmt == "yaml" else f"reimported_{fmt}"
            assert imp["table_id"] == expected_id

        reloaded = CustomTableRegistry(storage_path=rt.campaign_dir / "custom_tables.json")
        ids = {t.table_id for t in reloaded.list_tables()}
        assert "harbor_omens" in ids
        assert "reimported_csv" in ids
    finally:
        rt.close()


def test_g4_6_to_g4_8_quests_clues_episodes_fronts_and_abandonment(tmp_path: Path) -> None:
    """Verify QuestGraph FoW, emergent crystallization, 3-clue linter, episodes & abandonment."""
    rt = _build_phase4_test_runtime(tmp_path)
    host, player, _ = _seats()
    policy = TablePolicyConfig()
    try:
        player_snap = rt.build_snapshot(seat=player, policy=policy)
        p_quests = player_snap["quests"]["quest_graphs"]  # type: ignore[index]
        assert len(p_quests) == 1
        assert "stages" not in p_quests[0]

        host_snap = rt.build_snapshot(seat=host, policy=policy)
        h_quests = host_snap["quests"]["quest_graphs"]  # type: ignore[index]
        assert "stages" in h_quests[0]

        proposed = rt.handle_director_action(
            "crystallize_quest",
            {
                "quest_id": "q_bell",
                "title": "Recover Sunken Bell",
                "hook_text": "Locate the bell.",
                "accept": False,
            },
            seat_id="seat_p1",
            seat_role="player",
        )
        assert proposed["accepted"] is False

        accepted = rt.handle_director_action(
            "accept_quest_proposal",
            {"quest_id": "q_bell"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert accepted["accepted"] is True

        poi = rt.handle_director_action(
            "spawn_quest_poi",
            {"quest_id": "q_bell", "label": "Bell Marker"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert poi["pin"]["label"] == "Bell Marker"  # type: ignore[index]

        rt.handle_director_action(
            "clue_add_source",
            {"source_id": "clue_new", "kind": "rumor", "label": "Whispered Cipher"},
            seat_id="seat_host",
            seat_role="host",
        )
        lint_res = rt.handle_director_action(
            "run_linter", {}, seat_id="seat_host", seat_role="host"
        )
        assert "clue_issues" in lint_res

        beat = rt.handle_director_action(
            "episode_advance_beat",
            {"episode_id": "ep_01", "force_next_beat": True},
            seat_id="seat_host",
            seat_role="host",
        )
        assert beat["current_beat"] != "cold_open"

        front = rt.handle_director_action(
            "front_upsert",
            {"front_id": "f_flood", "title": "Rising Waters", "segments": 4},
            seat_id="seat_host",
            seat_role="host",
        )
        assert front["front_id"] == "f_flood"
        front_adv = rt.handle_director_action(
            "front_advance",
            {"front_id": "f_flood", "steps": 2},
            seat_id="seat_host",
            seat_role="host",
        )
        assert front_adv["current_value"] == 2

        vote_prop = rt.handle_director_action(
            "quest_abandon_propose",
            {
                "quest_id": "q_bell",
                "required_voters": ["seat_p1", "seat_p2"],
                "companion_stake_tier": "high",
            },
            seat_id="seat_p1",
            seat_role="player",
        )
        assert vote_prop["status"] == "voting"
        voted = rt.handle_director_action(
            "quest_abandon_vote",
            {"quest_id": "q_bell", "choice": "abandon", "required_voters": ["seat_p1", "seat_p2"]},
            seat_id="seat_p2",
            seat_role="player",
        )
        assert voted["status"] == "pending_confrontation"
        confr = rt.handle_director_action(
            "quest_abandon_confrontation",
            {"quest_id": "q_bell", "winner": "player"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert confr["status"] == "abandoned"
    finally:
        rt.close()


def test_g4_9_to_g4_11_tier_c_transports_deeds_prompts_and_rbac(tmp_path: Path) -> None:
    """Verify Tier C transports, deed curation, prompt overrides & strict seat RBAC."""
    transport = MultiProviderHttpTransport()
    req = LlmRequest(task_id="test_call", prompt_text="Describe room.")

    with patch("urllib.request.urlopen") as mock_open:
        mock_open.return_value = _FakeHttpResponse(
            {"choices": [{"message": {"content": '{"narration": "OpenAI OK"}'}}]}
        )
        oa = transport.complete(
            LlmProviderConfig(
                tier="tier_c_cloud",
                provider="openai",
                model="gpt-4o-mini",
                base_url="https://api.openai.com/v1",
                api_key="sk-test",
            ),
            req,
        )
        assert "OpenAI OK" in oa

        mock_open.return_value = _FakeHttpResponse(
            {"content": [{"text": '{"narration": "Anthropic OK"}'}]}
        )
        an = transport.complete(
            LlmProviderConfig(
                tier="tier_c_cloud",
                provider="anthropic",
                model="claude-3-5-haiku-latest",
                base_url="https://api.anthropic.com/v1",
                api_key="ak-test",
            ),
            req,
        )
        assert "Anthropic OK" in an

        mock_open.return_value = _FakeHttpResponse(
            {"candidates": [{"content": {"parts": [{"text": '{"narration": "Gemini OK"}'}]}}]}
        )
        gm = transport.complete(
            LlmProviderConfig(
                tier="tier_c_cloud",
                provider="gemini",
                model="gemini-2.0-flash",
                base_url="https://generativelanguage.googleapis.com/v1beta",
                api_key="gk-test",
            ),
            req,
        )
        assert "Gemini OK" in gm

    rt = _build_phase4_test_runtime(tmp_path)
    try:
        rt.execute_mud_command("go north")
        deeds = rt.handle_director_action("query_deeds", {}, seat_id="seat_p1", seat_role="player")
        assert len(deeds["deeds"]) >= 1  # type: ignore[arg-type]
        did = str(deeds["deeds"][0]["deed_id"])  # type: ignore[index]

        pinned = rt.handle_director_action(
            "deed_pin", {"deed_id": did, "pinned": True}, seat_id="seat_host", seat_role="host"
        )
        assert pinned["pinned"] is True
        edited = rt.handle_director_action(
            "deed_edit",
            {"deed_id": did, "summary": "Party crossed cleanly into Cistern Hall."},
            seat_id="seat_host",
            seat_role="host",
        )
        assert "Cistern Hall" in str(edited["summary"])
        rollup = rt.handle_director_action("deed_rollup", {}, seat_id="seat_host", seat_role="host")
        assert rollup["hot_swap_context"]

        prompts = rt.handle_director_action(
            "prompt_list", {}, seat_id="seat_host", seat_role="host"
        )
        first_tpl = prompts["prompts"][0]  # type: ignore[index]
        pid = str(first_tpl["prompt_id"])
        override_md = (
            f"---\nid: {pid}\nversion: 1.1.0\nrequired_variables: []\n---\nCustom override body.\n"
        )
        saved = rt.handle_director_action(
            "prompt_save_override",
            {"prompt_id": pid, "template_text": override_md},
            seat_id="seat_host",
            seat_role="host",
        )
        assert saved["diff"] is not None
        assert (rt.campaign_dir / "prompts").is_dir()

        reset = rt.handle_director_action(
            "prompt_reset_override", {"prompt_id": pid}, seat_id="seat_host", seat_role="host"
        )
        assert reset["reset"] is True

        # Seat RBAC guards
        with pytest.raises(PermissionError):
            rt.handle_director_action(
                "request_hint", {}, seat_id="seat_spec", seat_role="spectator"
            )
        for gm_action, payload in (
            ("set_gm_preset", {"preset_id": "tactical_grit"}),
            ("cogm_set_mode", {"domain": "scene_description", "mode": "off"}),
            ("set_ai_provider", {"provider": "ollama"}),
            ("deed_delete", {"deed_id": did}),
            ("prompt_save_override", {"prompt_id": pid, "template_text": override_md}),
        ):
            with pytest.raises(PermissionError):
                rt.handle_director_action(gm_action, payload, seat_id="seat_p1", seat_role="player")
    finally:
        rt.close()
