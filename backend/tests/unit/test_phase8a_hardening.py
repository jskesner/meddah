"""Zero-AI unit tests for PR 8A MVP contract, safety, comms, dormancy & ECA hardening."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import cast

import pytest

from app.agents import QuestGraph
from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.server_daemon import MeddahHeadlessServer
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import LanguageBlock, ListenerLanguageProfile
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer import TablePolicyConfig
from app.ruleset_vm import (
    ActionBlock,
    ConditionBlock,
    CovertOpsConfigBlock,
    DisguisePillarConfig,
    FormBlock,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
)

pytestmark = pytest.mark.zero_ai

REPO_ROOT = Path(__file__).resolve().parents[3]
RULES_LIGHT_PATH = (
    REPO_ROOT / "sample_rulesets" / "conformance" / "rules_light_narrative" / "ruleset.json"
)


def _build_runtime(
    tmp_path: Path,
    *,
    ruleset: RulesetSchema | None = None,
    with_extra_seats: bool = False,
) -> SessionRuntime:
    if ruleset is None:
        ruleset = RulesetSchema(
            manifest=PackageManifest(
                package_id="test_p8a_rs",
                package_type="ruleset",
                name="Agnostic Phase 8A Ruleset",
                version="0.1.0",
            ),
            properties={
                "vigor": PropertyBlock(
                    prop_id="vigor", label="Vigor", value_kind="int", default_value=12
                ),
                "wits": PropertyBlock(
                    prop_id="wits", label="Wits", value_kind="int", default_value=14
                ),
            },
            resource_pools={
                "resolve": ResourcePoolBlock(
                    pool_id="resolve", label="Resolve", default_current=10, max_formula="10"
                ),
            },
            resolutions={
                "check_basic": ResolutionMechanicBlock(
                    mech_id="check_basic",
                    label="Basic Check",
                    randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                    modifier_formula="2",
                    target_formula="10",
                )
            },
            conditions={
                "blessed": ConditionBlock(
                    condition_id="blessed",
                    label="Blessed",
                )
            },
            actions={
                "strike": ActionBlock(
                    action_id="strike",
                    label="Strike",
                    category="action",
                    requires_target=False,
                    resolution_id="check_basic",
                    tags=("strike", "attack"),
                )
            },
            forms={
                "shadow_form": FormBlock(
                    form_id="shadow_form",
                    label="Shadow Form",
                    description="A shifted shadowy form.",
                )
            },
            covert_ops=CovertOpsConfigBlock(
                stealth=StealthPillarConfig(
                    hidden_condition_ids=("blessed",),
                ),
                disguise=DisguisePillarConfig(),
            ),
        )

    adv = AdventureModuleSpec(
        module_id="adv_p8a",
        ruleset_id=ruleset.manifest.package_id,
        title="Phase 8A Test Adventure",
        subtitle="PR 8A hardening fixture",
        start_room_id="entry_hall",
        rooms=(
            RoomNodeSpec(
                room_id="entry_hall",
                name="Entry Hall",
                description="A quiet stone hall with a spider etched on the lintel.",
                exits={"north": "inner_room"},
            ),
            RoomNodeSpec(
                room_id="inner_room",
                name="Inner Room",
                description="A vaulted inner chamber.",
                exits={"south": "entry_hall"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_companion",
                name="Sera",
                room_id="entry_hall",
                role="companion",
                description="Alert companion.",
                greeting="Stay sharp.",
            ),
        ),
    )
    campaign = CampaignMetadata(
        campaign_id="camp_p8a",
        name="Phase 8A Campaign",
        ruleset_id=ruleset.manifest.package_id,
        ruleset_hash=ruleset.content_hash(),
        scene_seed="p8a_seed",
    )
    engine = MudSessionEngine(campaign, ruleset, adventure=adv)
    rt = SessionRuntime(engine, tmp_path / "camp_dir")
    if with_extra_seats:
        host = MultiplayerSeatRecord(seat_id="seat_host", display_name="Host GM", seat_role="host")
        p1 = MultiplayerSeatRecord(
            seat_id="seat_p1",
            display_name="Player One",
            seat_role="player",
            controlled_entity_ids=("pc_lead",),
        )
        p2 = MultiplayerSeatRecord(
            seat_id="seat_p2",
            display_name="Player Two",
            seat_role="player",
            controlled_entity_ids=(),
        )
        rt.lobby.seats[host.seat_id] = host
        rt.lobby.seats[p1.seat_id] = p1
        rt.lobby.seats[p2.seat_id] = p2
    return rt


class _FakeStreamWriter:
    def __init__(self) -> None:
        self.frames: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.frames.append(data)

    async def drain(self) -> None:
        return None


def _decode_ws_text_frame(frame: bytes) -> dict[str, object]:
    payload_len = frame[1] & 0x7F
    offset = 2
    if payload_len == 126:
        payload_len = int.from_bytes(frame[2:4], "big")
        offset = 4
    elif payload_len == 127:
        payload_len = int.from_bytes(frame[2:10], "big")
        offset = 10
    raw = frame[offset : offset + payload_len].decode("utf-8")
    return cast(dict[str, object], json.loads(raw))


def test_c1_handouts_journals_canonical_schema_and_privacy(tmp_path: Path) -> None:
    """Handouts/journals accept canonical fields and isolate private/gm_only entries."""
    rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        ho = rt.handle_handout_action(
            "create_handout",
            {
                "handout_id": "ho_cipher",
                "title": "Cipher Note",
                "markdown_body": "Secret rune text.",
                "language_id": "ancient_script",
                "visibility_mode": "party",
            },
            seat_id="seat_host",
            is_gm_view=True,
        )
        ho_dict = cast(dict[str, object], ho["handout"])
        assert ho_dict["markdown_body"] == "Secret rune text."
        assert ho_dict["language_id"] == "ancient_script"
        assert ho_dict["visibility_mode"] == "all_party"

        rt.handle_handout_action(
            "add_journal",
            {
                "entry_id": "jr_priv_p1",
                "title": "P1 Secret",
                "markdown_body": "Only P1 sees this.",
                "tier": "private",
            },
            seat_id="seat_p1",
            is_gm_view=False,
        )
        rt.handle_handout_action(
            "add_journal",
            {
                "entry_id": "jr_gm",
                "title": "GM Prep",
                "body": "Hidden plot twist.",
                "visibility": "gm",
            },
            seat_id="seat_host",
            is_gm_view=True,
        )

        p1_list = cast(
            list[dict[str, object]],
            rt.handle_handout_action("list", {}, seat_id="seat_p1", is_gm_view=False)["journals"],
        )
        p2_list = cast(
            list[dict[str, object]],
            rt.handle_handout_action("list", {}, seat_id="seat_p2", is_gm_view=False)["journals"],
        )
        gm_list = cast(
            list[dict[str, object]],
            rt.handle_handout_action("list", {}, seat_id="seat_host", is_gm_view=True)["journals"],
        )
        assert {j["entry_id"] for j in p1_list} == {"jr_priv_p1"}
        assert {j["entry_id"] for j in p2_list} == set()
        assert "jr_gm" in {j["entry_id"] for j in gm_list}
        assert "jr_priv_p1" not in {j["entry_id"] for j in gm_list}
    finally:
        rt.close()


def test_c2_safety_taxonomy_live_filter_slash_commands_and_rewind(tmp_path: Path) -> None:
    """Safety filter rewrites live output, expands taxonomy, handles /xcard & rewinds stores."""
    rt = _build_runtime(tmp_path)
    try:
        contract = rt.handle_safety_action(
            "update_contract",
            {"lines": ["spiders"]},
            seat_id="seat_host",
            seat_role="host",
        )
        assert contract["merged_seat_count"] == 1
        assert any(e.trigger_id == "arachnophobia" for e in rt.safety_contract.lines)

        look_turn = rt.execute_mud_command("look", seat_id="seat_host", seat_role="host")
        joined = "\n".join(look_turn.output_lines).lower()
        assert "spider" not in joined

        rt.execute_mud_command("strike", seat_id="seat_host", seat_role="host")
        seq_before_xcard = rt.engine.state.event_seq
        assert seq_before_xcard > 0
        logs_before = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=100)
        assert len(logs_before) >= 2

        xcard_turn = rt.execute_mud_command("/xcard", seat_id="seat_host", seat_role="host")
        assert "paused" in " ".join(xcard_turn.output_lines).lower()
        assert rt.active_xcard_pause is not None

        veil_turn = rt.execute_mud_command("/veil gore", seat_id="seat_host", seat_role="host")
        assert "veil" in " ".join(veil_turn.output_lines).lower()

        resolved = rt.handle_safety_action(
            "resolve_xcard",
            {"rewind": True, "rewind_beats": 1},
            seat_id="seat_host",
            seat_role="host",
        )
        assert resolved["paused"] is False
        assert rt.engine.state.event_seq < seq_before_xcard
        logs_after = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=100)
        deeds_after = rt.deed_ledger.query_deeds(
            campaign_id=rt.engine.campaign.campaign_id, limit=100
        )
        assert all(log.event_seq <= rt.engine.state.event_seq for log in logs_after)
        assert all(deed.event_seq <= rt.engine.state.event_seq for deed in deeds_after)
    finally:
        rt.close()


def test_c3_whisper_privacy_shout_language_non_hijack_and_ws_filter(tmp_path: Path) -> None:
    """Whispers isolate seats, non-Common does not hijack commands & WS filters per listener."""
    rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        rt.languages["sylvan"] = LanguageBlock(
            language_id="sylvan",
            label="Sylvan",
        )
        rt.seat_language_profiles["seat_p1"] = ListenerLanguageProfile(
            seat_id="seat_p1",
            entity_id="pc_lead",
            fluent_languages=("common", "sylvan"),
        )
        rt.seat_language_profiles["seat_p2"] = ListenerLanguageProfile(
            seat_id="seat_p2",
            entity_id="pc_guest",
            fluent_languages=("common",),
        )

        # Non-Common language must NOT hijack built-in commands like `look`.
        look_res = rt.execute_mud_command(
            "look",
            seat_id="seat_p1",
            seat_role="player",
            language="sylvan",
        )
        assert look_res.category == "observation"
        assert "Entry Hall" in "\n".join(look_res.output_lines)

        # Whisper restricts visible_to_seats & snapshot visibility.
        w_res = rt.execute_mud_command(
            "whisper sera meet me north",
            seat_id="seat_p1",
            seat_role="player",
        )
        assert w_res.category == "communication"
        assert rt.last_turn_ws_meta is not None
        priv_seats = cast(list[str], rt.last_turn_ws_meta["private_recipient_seats"])
        assert "seat_p1" in priv_seats
        assert "seat_host" in priv_seats
        assert "seat_p2" not in priv_seats

        p2_snap = rt.build_snapshot(seat=rt.lobby.seats["seat_p2"], policy=TablePolicyConfig())
        p2_logs = cast(list[dict[str, object]], cast(dict[str, object], p2_snap["mud"])["logs"])
        assert all("meet me north" not in str(entry["text"]) for entry in p2_logs)

        # Shout propagates bleed to connected rooms.
        s_res = rt.execute_mud_command("shout watch out", seat_id="seat_p1", seat_role="player")
        assert any("inner_room" in line for line in s_res.output_lines)

        # WebSocket per-seat whisper gating & language filtering.
        say_res = rt.execute_mud_command(
            "say hello friends",
            seat_id="seat_p1",
            seat_role="player",
            language="sylvan",
        )
        assert rt.last_turn_ws_meta is not None
        lang_meta = dict(rt.last_turn_ws_meta)

        store = HeadlessLibraryStore(tmp_path / "lib")
        store._active_runtime = rt
        daemon = MeddahHeadlessServer(store)
        w_gm = _FakeStreamWriter()
        w_p1 = _FakeStreamWriter()
        w_p2 = _FakeStreamWriter()
        daemon._ws_clients[w_gm] = ("seat_host", "host")  # type: ignore[assignment]
        daemon._ws_clients[w_p1] = ("seat_p1", "player")  # type: ignore[assignment]
        daemon._ws_clients[w_p2] = ("seat_p2", "player")  # type: ignore[assignment]

        # Broadcast private whisper -> p2 gets 0 frames.
        asyncio.run(
            daemon._broadcast_ws_event(
                event_type="mud_turn",
                source_seat_id="seat_p1",
                room_id="entry_hall",
                payload={"result": w_res.model_dump(mode="json")},
                ws_meta={"private_recipient_seats": priv_seats},
            )
        )
        assert len(w_gm.frames) == 1
        assert len(w_p1.frames) == 1
        assert len(w_p2.frames) == 0

        # Broadcast sylvan speech -> p1 sees plaintext, p2 receives ciphered text.
        asyncio.run(
            daemon._broadcast_ws_event(
                event_type="mud_turn",
                source_seat_id="seat_p1",
                room_id="entry_hall",
                payload={"result": say_res.model_dump(mode="json")},
                ws_meta=lang_meta,
            )
        )
        p1_msg = _decode_ws_text_frame(w_p1.frames[-1])
        p2_msg = _decode_ws_text_frame(w_p2.frames[-1])
        p1_lines = cast(list[str], cast(dict[str, object], p1_msg["result"])["output_lines"])
        p2_lines = cast(list[str], cast(dict[str, object], p2_msg["result"])["output_lines"])
        assert "hello friends" in " ".join(p1_lines)
        assert "hello friends" not in " ".join(p2_lines)
    finally:
        rt.close()


def test_c4_chronicle_channel_classification(tmp_path: Path) -> None:
    """record_mud_turn assigns canonical ChronicleLogEntry channels."""
    rt = _build_runtime(tmp_path)
    try:
        rt.execute_mud_command("look", seat_id="seat_host", seat_role="host")
        rt.execute_mud_command("strike", seat_id="seat_host", seat_role="host")
        rt.execute_mud_command("say hail", seat_id="seat_host", seat_role="host")
        rt.execute_mud_command("ooc break time", seat_id="seat_host", seat_role="host")
        logs = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=20)
        channels = {entry.channel for entry in logs}
        assert {"ic_narrative", "combat_rolls", "comms_whispers", "ooc_system"} <= channels
    finally:
        rt.close()


def test_c5_director_presets_prompts_stakes_and_episode_modes(tmp_path: Path) -> None:
    """Director presets, policy promotions, medium stake, episode modes & prompt front-matter."""
    rt = _build_runtime(tmp_path)
    try:
        res = rt.handle_director_action(
            "set_gm_preset",
            {
                "preset_id": "balanced_tabletop",
                "fudge_rolls": True,
                "anti_tpk_override": True,
            },
            seat_id="seat_host",
            seat_role="host",
        )
        cfg = cast(dict[str, object], res["difficulty_config"])
        assert res["gm_preset_id"] == "balanced_tabletop"
        assert cfg["roll_fudging_policy"] == "merciful_gm_screen"
        assert cfg["anti_tpk_policy"] == "fail_forward_capture"

        rt.quests["q_main"] = QuestGraph(
            quest_id="q_main", title="Main Quest", current_stage_id="s1"
        )
        abandon = rt.handle_director_action(
            "quest_abandon_propose",
            {"quest_id": "q_main", "companion_stake_tier": "medium"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert abandon["companion_stake_tier"] == "medium"

        ep = rt.handle_director_action(
            "episode_upsert",
            {"episode_id": "ep_1", "title": "Ep 1", "structure_mode": "open_sandbox_west_marches"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert ep["structure_mode"] == "open_sandbox_west_marches"

        tpl_id = rt.prompt_library.list_templates()[0].prompt_id
        got = rt.handle_director_action(
            "prompt_get", {"prompt_id": tpl_id}, seat_id="seat_host", seat_role="host"
        )
        assert "raw_markdown" in got
        assert "---" in str(got["raw_markdown"])

        rt.handle_director_action(
            "prompt_save_override",
            {"prompt_id": tpl_id, "template_text": "Custom body line only."},
            seat_id="seat_host",
            seat_role="host",
        )
        listed = cast(
            list[dict[str, object]],
            rt.handle_director_action("prompt_list", {}, seat_id="seat_host", seat_role="host")[
                "prompts"
            ],
        )
        matched = next(t for t in listed if t["prompt_id"] == tpl_id)
        assert matched["has_override"] is True
    finally:
        rt.close()


def test_c6_event_sourced_mutations_and_roll_bypass_sync(tmp_path: Path) -> None:
    """Sheet/form/disguise/awareness/stunt/profile mutations emit VmEvents & sync roll bypass."""
    rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:

        def _seq() -> int:
            return len(rt.engine.event_log)

        s0 = _seq()
        rt.handle_sheet_action(
            "shift_form", {"form_id": "shadow_form"}, seat_id="seat_host", seat_role="host"
        )
        assert _seq() > s0

        s1 = _seq()
        rt.handle_sheet_action("revert_form", {}, seat_id="seat_host", seat_role="host")
        assert _seq() > s1

        s2 = _seq()
        rt.handle_sheet_action(
            "don_disguise",
            {"preset_id": "hooded_courier", "apparent_name": "Courier"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert _seq() > s2

        s3 = _seq()
        rt.handle_sheet_action("blow_disguise", {}, seat_id="seat_host", seat_role="host")
        assert _seq() > s3

        s4 = _seq()
        rt.handle_vtt_action(
            "set_awareness",
            {"observer_id": "npc_companion", "target_id": "pc_lead", "level": "suspected"},
            seat_id="seat_host",
            is_gm_view=True,
        )
        assert _seq() > s4

        s5 = _seq()
        rt.handle_director_action(
            "improvised_stunt",
            {"text": "vault the pillar"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert _seq() > s5

        s6 = _seq()
        rt.handle_module_action(
            "apply_profile",
            {"profile_id": "full_simulation"},
            seat_id="seat_host",
            seat_role="host",
        )
        assert _seq() > s6

        bypass = rt.handle_sheet_action(
            "toggle_roll_bypass", {}, seat_id="seat_host", seat_role="host"
        )
        assert bypass["disable_player_facing_rolls"] is True
        assert rt.engine.disable_player_facing_rolls is True
        assert rt.lobby.policy.disable_player_facing_rolls is True
        act_res = rt.engine.execute_command("strike", seat_id="seat_p1", seat_role="player")
        assert rt.engine.pending_manual_action is not None or act_res.output_lines
    finally:
        rt.close()


def test_m1_rules_light_dormancy_command_gating_and_auto_boundary_flush(tmp_path: Path) -> None:
    """rules_light_narrative marks numeric modules dormant; boundaries auto-flush cleanly."""
    rl_schema = RulesetSchema.model_validate_json(RULES_LIGHT_PATH.read_text(encoding="utf-8"))
    rt_light = _build_runtime(tmp_path / "light", ruleset=rl_schema)
    try:
        mods = {
            str(m["module_id"]): str(m["state"])
            for m in cast(
                list[dict[str, object]],
                rt_light.handle_module_action("list", {}, seat_id="seat_host", seat_role="host")[
                    "modules"
                ],
            )
        }
        assert mods["tactical_vtt"] == "dormant"
        assert mods["loot"] == "dormant"
        assert mods["rest_downtime"] == "dormant"
        assert mods["advancement_studio"] == "dormant"
        assert mods["character_builder"] == "dormant"
        assert mods["gm_director"] == "dormant"

        gated = rt_light.execute_mud_command("rest", seat_id="seat_host", seat_role="host")
        assert gated.error == "module_inactive:rest_downtime"
    finally:
        rt_light.close()

    rt = _build_runtime(tmp_path / "full")
    try:
        rt.handle_module_action(
            "toggle",
            {
                "module_id": "loot",
                "enabled": False,
                "boundary": "end_of_current_turn",
            },
            seat_id="seat_host",
            seat_role="host",
        )
        assert len(rt.module_registry.pending_overrides()) == 1
        rt.handle_vtt_action("advance_turn", {}, seat_id="seat_host", is_gm_view=True)
        assert len(rt.module_registry.pending_overrides()) == 0

        rt.handle_module_action(
            "toggle",
            {
                "module_id": "rest_downtime",
                "enabled": False,
                "boundary": "next_scene_rest_or_session",
            },
            seat_id="seat_host",
            seat_role="host",
        )
        assert len(rt.module_registry.pending_overrides()) == 1
        rt.wrap_up_lifecycle_session()
        assert len(rt.module_registry.pending_overrides()) == 0
    finally:
        rt.close()


def test_m7_custom_command_eca_execution_and_confirmation(tmp_path: Path) -> None:
    """register_custom_command wires ECA costs, property/condition effects & confirmation."""
    rt = _build_runtime(tmp_path)
    try:
        rt.handle_studio_action(
            "register_custom_command",
            {
                "verb": "rally",
                "description": "Spend Resolve to bless self.",
                "costs": [{"pool_id": "resolve", "amount": 2}],
                "effects": [
                    {
                        "kind": "add_condition",
                        "target_scope": "actor",
                        "target_key": "blessed",
                        "actor_text": "You feel renewed resolve.",
                    },
                    {
                        "kind": "set_property",
                        "target_scope": "actor",
                        "target_key": "vigor",
                        "value": 15,
                    },
                ],
                "requires_confirmation": True,
                "confirmation_prompt": "Spend 2 Resolve to rally?",
            },
            seat_role="gm",
        )
        prompt_turn = rt.execute_mud_command("rally", seat_id="seat_host", seat_role="host")
        assert "confirm" in " ".join(prompt_turn.output_lines).lower()
        assert rt.engine.state.entities["pc_lead"].pools["resolve"] == 10

        done_turn = rt.execute_mud_command("confirm", seat_id="seat_host", seat_role="host")
        assert "renewed resolve" in " ".join(done_turn.output_lines).lower()
        ent = rt.engine.state.entities["pc_lead"]
        assert ent.pools["resolve"] == 8
        assert ent.base_properties["vigor"] == 15
        assert "blessed" in ent.conditions
    finally:
        rt.close()
