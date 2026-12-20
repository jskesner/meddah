"""Zero-AI unit tests for PR 8E security, RBAC, safety, contracts & persistence hardening."""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import cast

import pytest

from app.agents.contracts import DialogueOutcomeSpec
from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.main import main as cli_main
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    ExitGateSpec,
    RoomNodeSpec,
    RoomPropSpec,
    resolve_headless_secret,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.secrets_store import HeadlessSecretsStore
from app.cli.server_daemon import (
    MeddahHeadlessServer,
    dispatch_rpc_method,
)
from app.cli.session_director_ops import (
    _route_freeform_through_orchestrator,
    apply_dialogue_outcome,
)
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import (
    CommandActionPipeline,
    CommandAuthorRole,
    CommandResolutionStep,
    CustomMudCommandBlock,
    LanguageBlock,
    ListenerLanguageProfile,
)
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    ActionBlock,
    ConditionBlock,
    CovertOpsConfigBlock,
    EntityState,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
    TheftPillarConfig,
    replay_events,
)
from app.storage import CampaignEventStore

pytestmark = pytest.mark.zero_ai


def _build_ruleset(*, with_covert: bool = False) -> RulesetSchema:
    covert = (
        CovertOpsConfigBlock(
            stealth=StealthPillarConfig(awareness_levels=("unaware", "suspicious", "detected")),
            theft=TheftPillarConfig(),
        )
        if with_covert
        else None
    )
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8e_rs",
            package_type="ruleset",
            name="Test PR 8E Ruleset",
            version="0.1.0",
        ),
        declared_primitives=(("combat", "stealth", "theft") if with_covert else ("combat",)),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=2
            ),
            "defense": PropertyBlock(
                prop_id="defense", label="Defense", value_kind="int", default_value=10
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(
                pool_id="hp",
                label="Health",
                default_current=20,
                max_formula="20",
            )
        },
        conditions={
            "shaken": ConditionBlock(condition_id="shaken", label="Shaken"),
        },
        resolutions={
            "check_over": ResolutionMechanicBlock(
                mech_id="check_over",
                label="Roll Over Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="@self.might",
                target_formula="10",
                tiers=(
                    OutcomeTier(
                        tier_id="hit",
                        label="Hit",
                        condition="total >= target",
                        outcome_kind="success",
                    ),
                    OutcomeTier(
                        tier_id="miss",
                        label="Miss",
                        condition="total < target",
                        outcome_kind="failure",
                    ),
                ),
            ),
            "check_under": ResolutionMechanicBlock(
                mech_id="check_under",
                label="Roll Under Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d100"),
                target_formula="95",
                tiers=(
                    OutcomeTier(
                        tier_id="pass",
                        label="Success",
                        condition="total <= target",
                        outcome_kind="success",
                    ),
                    OutcomeTier(
                        tier_id="fail",
                        label="Failure",
                        condition="total > target",
                        outcome_kind="failure",
                    ),
                ),
            ),
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                category="action",
                resolution_id="check_over",
            )
        },
        covert_ops=covert,
    )


def _build_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8e",
        ruleset_id="test_p8e_rs",
        title="PR 8E Verification Hall",
        start_room_id="room_a",
        rooms=(
            RoomNodeSpec(
                room_id="room_a",
                name="Hall A",
                description="A stone chamber with a flickering lantern.",
                exits={"east": "room_b"},
                exit_gates={
                    "east": ExitGateSpec(
                        required_flag="secret_latch_open",
                        locked_description="GM secret latch blocks east.",
                    )
                },
                entry_hazard_action_id="strike",
                entry_hazard_flag="trap_sprung",
                entry_hazard_text="Hidden dart trap!",
                props=(
                    RoomPropSpec(
                        prop_id="prop_chest",
                        name="Oak Chest",
                        short_description="A sturdy chest.",
                        examine_text="Banded with dull iron.",
                        search_text="You find a false bottom!",
                        check_action_id="strike",
                        success_text="Secret lever unlocked!",
                        failure_text="Needle pricks your hand.",
                        grants_flag="secret_latch_open",
                        reveals_item_id="item_secret_key",
                    ),
                ),
                ambient_entry_text="Dust motes drift lazily across Hall A.",
                npc_ids=("npc_spider",),
            ),
            RoomNodeSpec(
                room_id="room_b",
                name="Hall B",
                description="A quiet gallery beyond the gate.",
                exits={"west": "room_a"},
                ambient_entry_text="A distant bell echoes in Hall B.",
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_spider",
                name="Giant Spider",
                description="A giant cave spider.",
                greeting="It hisses from the shadows.",
                room_id="room_a",
            ),
        ),
    )


def _build_runtime(
    tmp_path: Path,
    *,
    with_covert: bool = False,
    with_extra_seats: bool = False,
) -> tuple[HeadlessLibraryStore, SessionRuntime]:
    store = HeadlessLibraryStore(tmp_path)
    rs = _build_ruleset(with_covert=with_covert)
    adv = _build_adventure()
    camp_id = "camp_p8e"
    cdir = tmp_path / "campaigns" / camp_id
    cdir.mkdir(parents=True, exist_ok=True)
    meta = CampaignMetadata(
        campaign_id=camp_id,
        name="PR 8E Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="p8e_seed",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv, actor_name="Lead PC")
    store._active_engine = eng
    store._persist_active_engine()
    rt = SessionRuntime(
        eng,
        cdir,
        ai_provider="none",
        lobby=store.lobby,
        config_dir=store.config_dir,
    )
    store._active_runtime = rt
    rt.begin_lifecycle_session()
    if with_extra_seats:
        store.lobby.register_seat(
            MultiplayerSeatRecord(
                seat_id="seat_p1",
                display_name="Player One",
                seat_role="player",
                controlled_entity_ids=("pc_lead",),
                room_id="room_a",
                connected=True,
            )
        )
        store.lobby.register_seat(
            MultiplayerSeatRecord(
                seat_id="seat_p2",
                display_name="Player Two",
                seat_role="player",
                controlled_entity_ids=("pc_two",),
                room_id="room_b",
                connected=True,
            )
        )
        store.lobby.register_seat(
            MultiplayerSeatRecord(
                seat_id="seat_spec",
                display_name="Watcher",
                seat_role="spectator",
                controlled_entity_ids=(),
                room_id="room_a",
                connected=True,
            )
        )
        eng.state = eng.state.model_copy(
            update={
                "entities": {
                    **eng.state.entities,
                    "pc_two": EntityState(
                        entity_id="pc_two",
                        name="Player Two PC",
                        is_player_controlled=True,
                        tags=("player_pc",),
                        base_properties={"might": 2, "defense": 10},
                        pools={"hp": 20},
                    ),
                }
            }
        )
        eng.entity_rooms["pc_two"] = "room_b"
    return store, rt


def test_handout_rbac_media_sanitization_cipher_and_ws_popup_redaction(tmp_path: Path) -> None:
    """Enforce spectator/non-GM RBAC, SVG sanitization, cipher gating & WS popup redaction."""
    store, rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        # Register non-Common cipher language.
        rt.languages["runic"] = LanguageBlock(
            language_id="runic",
            label="Old Runic",
            phonetic_syllables=("ka", "th", "or", "en"),
        )
        rt.seat_language_profiles["seat_p1"] = ListenerLanguageProfile(
            seat_id="seat_p1",
            entity_id="pc_lead",
            fluent_languages=("common",),
        )
        rt.seat_language_profiles["seat_p2"] = ListenerLanguageProfile(
            seat_id="seat_p2",
            entity_id="pc_two",
            fluent_languages=("common", "runic"),
        )

        # Spectator blocked from mutating handout.action.
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store,
                "handout.action",
                {"action": "create_handout", "handout_id": "ho_bad", "title": "Nope"},
                seat_id="seat_spec",
                seat_role="spectator",
            )
        # Player blocked from create_handout, reveal_handout, reveal_codex, gm_only journal.
        for bad_args in (
            {"action": "create_handout", "handout_id": "ho_bad", "title": "Nope"},
            {"action": "reveal_handout", "handout_id": "ho_svg"},
            {"action": "reveal_codex", "entry_id": "cx_1"},
            {"action": "add_journal", "tier": "gm_only", "title": "Sneaky"},
        ):
            with pytest.raises(PermissionError):
                dispatch_rpc_method(
                    store,
                    "handout.action",
                    bad_args,
                    seat_id="seat_p1",
                    seat_role="player",
                )

        # Dirty SVG must be scrubbed via import_handout_media; invalid bytes rejected.
        dirty_svg = (
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b"<script>alert(1)</script>"
            b'<rect onclick="evil()" width="10" height="10"/>'
            b"</svg>"
        )
        created = rt.handle_handout_action(
            "create_handout",
            {
                "handout_id": "ho_svg",
                "title": "Runic Tablet",
                "markdown_body": "Secret door under the altar.",
                "gm_notes": "GM ONLY TRAP DC 18",
                "language_id": "runic",
                "filename": "tablet.svg",
                "media_base64": base64.b64encode(dirty_svg).decode("ascii"),
                "visibility_mode": "gm_only",
            },
            seat_id="seat_host",
            is_gm_view=True,
        )
        ho_dict = cast(dict[str, object], created["handout"])
        assert ho_dict["media_mime"] == "image/svg+xml"
        media_out = rt.handle_handout_action(
            "get_handout_media", {"handout_id": "ho_svg"}, seat_id="seat_host", is_gm_view=True
        )
        cleaned_svg = base64.b64decode(str(media_out["media_base64"])).decode("utf-8").lower()
        assert "<script" not in cleaned_svg
        assert "onclick" not in cleaned_svg

        with pytest.raises(ValueError, match="Unsupported or unrecognized"):
            rt.handle_handout_action(
                "create_handout",
                {
                    "handout_id": "ho_junk",
                    "title": "Bad",
                    "filename": "bad.bin",
                    "media_base64": base64.b64encode(b"NOT_A_VALID_FORMAT").decode("ascii"),
                },
                seat_id="seat_host",
                is_gm_view=True,
            )

        # Reveal and verify cipher + WS handout_popup redaction per recipient.
        rt.handle_handout_action(
            "reveal_handout",
            {"handout_id": "ho_svg", "pop_up": False},
            seat_id="seat_host",
            is_gm_view=True,
        )
        p1_list = cast(
            list[dict[str, object]],
            rt.handle_handout_action("list", {}, seat_id="seat_p1", is_gm_view=False)["handouts"],
        )
        p2_list = cast(
            list[dict[str, object]],
            rt.handle_handout_action("list", {}, seat_id="seat_p2", is_gm_view=False)["handouts"],
        )
        p1_ho = next(h for h in p1_list if h["handout_id"] == "ho_svg")
        p2_ho = next(h for h in p2_list if h["handout_id"] == "ho_svg")
        assert p1_ho["gm_notes"] == ""
        assert p1_ho["markdown_body"] != "Secret door under the altar."
        assert p2_ho["gm_notes"] == ""
        assert p2_ho["markdown_body"] == "Secret door under the altar."

        # Check WS handout_popup broadcast strips gm_notes and ciphers per recipient.
        class _DummyWriter:
            def __init__(self) -> None:
                self.frames: list[bytes] = []

            def write(self, data: bytes) -> None:
                self.frames.append(data)

            async def drain(self) -> None:
                return None

        srv = MeddahHeadlessServer(store, port=0)
        w_gm = _DummyWriter()
        w_p1 = _DummyWriter()
        w_p2 = _DummyWriter()
        srv._ws_clients[w_gm] = ("seat_host", "host")  # type: ignore[assignment]
        srv._ws_clients[w_p1] = ("seat_p1", "player")  # type: ignore[assignment]
        srv._ws_clients[w_p2] = ("seat_p2", "player")  # type: ignore[assignment]

        def _decode_ws_json(frame: bytes) -> dict[str, object]:
            length = frame[1] & 0x7F
            offset = 2
            if length == 126:
                length = int.from_bytes(frame[2:4], "big")
                offset = 4
            elif length == 127:
                length = int.from_bytes(frame[2:10], "big")
                offset = 10
            return cast(
                dict[str, object], json.loads(frame[offset : offset + length].decode("utf-8"))
            )

        asyncio.run(
            srv._maybe_broadcast_after_http_rpc(
                "handout.action",
                {"action": "show_handout", "handout_id": "ho_svg"},
                {
                    "handout": ho_dict,
                    "pop_up": True,
                    "visibility_mode": "all_party",
                    "allowed_seat_ids": [],
                },
                source_seat_id="seat_host",
            )
        )
        msg_gm = _decode_ws_json(w_gm.frames[-1])
        msg1 = _decode_ws_json(w_p1.frames[-1])
        msg2 = _decode_ws_json(w_p2.frames[-1])
        assert msg_gm["type"] == "handout_popup"
        assert cast(dict[str, object], msg_gm["handout"])["gm_notes"] == "GM ONLY TRAP DC 18"
        assert msg1["type"] == "handout_popup"
        assert cast(dict[str, object], msg1["handout"])["gm_notes"] == ""
        assert (
            cast(dict[str, object], msg1["handout"])["markdown_body"]
            != "Secret door under the altar."
        )
        assert cast(dict[str, object], msg2["handout"])["gm_notes"] == ""
        assert (
            cast(dict[str, object], msg2["handout"])["markdown_body"]
            == "Secret door under the altar."
        )
    finally:
        rt.close()


def test_fow_spoiler_scrubbing_and_host_player_orthogonality(tmp_path: Path) -> None:
    """Scrub room/hint/reaction/split-party/spectator snapshots & host_player orthogonality."""
    store, rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        # Configure seat_host as spoiler-shielded host_player.
        store.lobby.seats["seat_host"] = store.lobby.seats["seat_host"].model_copy(
            update={"seat_role": "host_player", "spoiler_peek_enabled": False}
        )
        adm_tok = store.ensure_admin_token()
        srv = MeddahHeadlessServer(store, port=0)
        authed, sid, srole = srv._authenticate_tcp(
            {"authorization": f"Bearer {adm_tok}"}, None, allow_seat=True
        )
        assert authed
        assert sid == "seat_host"
        assert srole == "host_player"

        # Non-GM snapshot scrubs room spoilers, quest hints, and other split-party rooms.
        snap_p1 = rt.build_snapshot(
            seat=store.lobby.seats["seat_p1"],
            policy=store.lobby.policy,
        )
        cur_room = cast(dict[str, object], cast(dict[str, object], snap_p1["mud"])["current_room"])
        assert "exit_gates" not in cur_room
        assert "entry_hazard_action_id" not in cur_room
        props = cast(list[dict[str, object]], cur_room["props"])
        assert "grants_flag" not in props[0]
        assert "search_text" not in props[0]
        assert "reveals_item_id" not in props[0]
        assert props[0]["prop_id"] == "prop_chest"
        mp_rooms = cast(
            dict[str, object],
            cast(dict[str, object], snap_p1["multiplayer"])["split_party_rooms"],
        )
        assert "room_a" in mp_rooms
        assert "room_b" not in mp_rooms

        # Spectator buffering must NOT fall back to live filtered_view.
        store.lobby.connection = store.lobby.connection.model_copy(
            update={"spectator_delay_seconds": 30}
        )
        spec_buf = store.get_spectator_buffer("seat_spec", seat_role="spectator")
        snap_spec = rt.build_snapshot(
            seat=store.lobby.seats["seat_spec"],
            policy=store.lobby.policy,
            spectator_buffer=spec_buf,
            now_ms=1000,
        )
        spec_view = cast(dict[str, object], snap_spec["filtered_seat_view"])
        assert spec_view.get("buffering") is True
        assert spec_view.get("entities") == []
        assert cast(dict[str, object], snap_spec["vtt"])["fow_states"] == {}

        # host_player CAN run operational studio/module/director/X-Card RPCs.
        mod_res = rt.handle_module_action(
            "apply_profile",
            {"profile_id": "minimal"},
            seat_id="seat_host",
            seat_role="host_player",
        )
        assert "checkpoint_id" in mod_res
        dir_res = rt.handle_director_action(
            "reset_ai_circuit", {}, seat_id="seat_host", seat_role="host_player"
        )
        assert "ai_status" in dir_res
    finally:
        rt.close()


def test_xcard_pause_enforcement_veil_non_destructive_and_seat_isolation(tmp_path: Path) -> None:
    """Enforce X-Card turn halt, entity scrubbing, non-destructive /veil, silence & seat_lines."""
    store, rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        # Seat P1 sets a line + a veil; P2 must see empty seat_lines/seat_veils.
        rt.handle_safety_action(
            "update_contract",
            {"lines": ["body_horror"], "veils": ["torture"]},
            seat_id="seat_p1",
            seat_role="player",
        )
        snap_p2 = rt.build_snapshot(seat=store.lobby.seats["seat_p2"], policy=store.lobby.policy)
        s_p2 = cast(dict[str, object], snap_p2["safety"])
        assert s_p2["seat_lines"] == []
        assert s_p2["seat_veils"] == []
        assert "body_horror" in cast(list[str], s_p2["lines"])

        # /veil appends without wiping body_horror or torture and does NOT pause the table.
        rt.execute_mud_command("/veil public_humiliation", seat_id="seat_p1", seat_role="player")
        assert rt.active_xcard_pause is None
        snap_p1 = rt.build_snapshot(seat=store.lobby.seats["seat_p1"], policy=store.lobby.policy)
        s_p1 = cast(dict[str, object], snap_p1["safety"])
        assert "body_horror" in cast(list[str], s_p1["seat_lines"])
        assert set(cast(list[str], s_p1["seat_veils"])) >= {"torture", "public_humiliation"}

        # /xcard spider pauses, scrubs spider entity, cuts audio to silence & halts commands/VTT.
        rt.execute_mud_command("/xcard spider", seat_id="seat_p1", seat_role="player")
        assert rt.active_xcard_pause is not None
        assert rt.active_xcard_pause["paused"] is True
        assert rt.last_audio_cue.mood == "silence"
        blocked_turn = rt.execute_mud_command("look", seat_id="seat_p1", seat_role="player")
        assert blocked_turn.error == "xcard_paused"
        with pytest.raises(PermissionError):
            rt.handle_vtt_action("move_token", {}, seat_id="seat_p1", is_gm_view=False)

        # host_player can resolve the X-Card pause cleanly.
        resolved = rt.handle_safety_action(
            "resolve_xcard", {"rewind": False}, seat_id="seat_host", seat_role="host_player"
        )
        assert resolved["paused"] is False
    finally:
        rt.close()


def test_covert_gate_secrets_wal_restore_ambient_cli_and_ruleset_migrated(tmp_path: Path) -> None:
    """Cover PvP covert gate, secrets.enc, WAL cleanup, path traversal, ambient, CLI & migration."""
    store, rt = _build_runtime(tmp_path, with_covert=True, with_extra_seats=True)
    try:
        # 1. PvP covert gate blocks unapproved player->player hide under npc_only.
        rt.engine.state = rt.engine.state.model_copy(update={"pvp_covert_policy": "npc_only"})
        rt.engine.entity_rooms["pc_two"] = "room_a"
        hide_res = rt.engine.execute_command("hide pc_two", seat_id="seat_p1", seat_role="player")
        assert hide_res.error is not None
        assert "pvp_covert_policy" in hide_res.error

        # 2. secrets.enc wired into resolve_headless_secret.
        vault = HeadlessSecretsStore(store.config_dir)
        vault.set_secret("OPENAI_API_KEY", "sk-enc-test-12345")
        assert (
            resolve_headless_secret("OPENAI_API_KEY", config_dir=store.config_dir, env={})
            == "sk-enc-test-12345"
        )

        # 3. Backup restore removes stale -wal/-shm & rejects traversal outside backups_dir.
        bak_manifest = rt.event_store.create_rolling_backup(store.backups_dir, reason="test")
        stale_wal = rt.campaign_dir / "campaign.sqlite-wal"
        stale_shm = rt.campaign_dir / "campaign.sqlite-shm"
        stale_wal.write_bytes(b"stale")
        stale_shm.write_bytes(b"stale")
        CampaignEventStore.restore_from_backup(
            Path(bak_manifest.archive_path), rt.campaign_dir, rt.engine.ruleset
        )
        assert not stale_wal.exists()
        assert not stale_shm.exists()

        outside_zip = tmp_path / "outside.zip"
        outside_zip.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
        with pytest.raises(ValueError, match="backups directory"):
            store.restore_session_backup(outside_zip)

        # 4. Ambient ticker uses room_id/__global__ pool keys.
        amb_out = rt.handle_director_action("tick_ambient", {}, seat_id="seat_host", seat_role="gm")
        assert amb_out["emitted"] is True

        # 5. CLI lobby approve/reject map to lobby.approve_request / lobby.reject_request.
        inv = store.create_lobby_invite({"seat_role": "player"})
        code = str(cast(dict[str, object], inv["invite"])["invite_code"])
        store.lobby.connection = store.lobby.connection.model_copy(
            update={"require_waiting_room": True}
        )
        hs = store.process_lobby_handshake({"invite_code": code, "display_name": "Pending Guest"})
        req_id = str(cast(dict[str, object], hs["handshake"])["waiting_request_id"])
        assert req_id
        rc = cli_main(
            [
                "--data-dir",
                str(tmp_path),
                "lobby",
                "approve",
                req_id,
            ]
        )
        assert rc == 0

        # 6. RULESET_MIGRATED replays identically with default_overrides.
        new_rs = rt.engine.ruleset.model_copy(
            update={
                "properties": {
                    **rt.engine.ruleset.properties,
                    "luck": PropertyBlock(
                        prop_id="luck", label="Luck", value_kind="int", default_value=7
                    ),
                }
            }
        )
        initial_state = rt.engine.state.model_copy(
            update={"entities": dict(rt.engine.state.entities), "event_seq": 0}
        )
        base_rs = rt.engine.ruleset
        store.studio_service.save_ruleset(new_rs.model_dump(mode="json"))
        store.studio_service.hot_reload_campaign(
            {"ruleset_id": new_rs.manifest.package_id, "default_overrides": {"luck": 13}}
        )
        _ = base_rs
        replayed = replay_events(
            new_rs,
            initial_state.model_copy(
                update={
                    "entities": {
                        k: v.model_copy(
                            update={
                                "base_properties": {
                                    pk: pv for pk, pv in v.base_properties.items() if pk != "luck"
                                }
                            }
                        )
                        for k, v in initial_state.entities.items()
                    }
                }
            ),
            rt.engine.event_log,
        )
        assert replayed.entities["pc_lead"].base_properties["luck"] == 13
        assert rt.engine.state.entities["pc_lead"].base_properties["luck"] == 13
    finally:
        rt.close()


def test_chronicle_tags_switch_lifecycle_split_room_log_cogm_clock_and_lobby_persist(
    tmp_path: Path,
) -> None:
    """Verify chronicle tags, switch_session, room_log isolation, Co-GM whisper, clocks & lobby."""
    store, rt = _build_runtime(tmp_path, with_extra_seats=True)
    try:
        # 1. Chronicle entries carry active session_id & branch_id.
        rt.execute_mud_command("look", seat_id="seat_host", seat_role="gm")
        logs = rt.chronicle_store.search_logs(seat_id="seat_host", is_gm=True, limit=20)
        assert logs
        assert rt.active_session_record is not None
        assert any(ln.session_id == rt.active_session_record.session_id for ln in logs)
        assert all(ln.branch_id == "main" for ln in logs)

        # 2. SplitPartyEngine preserves isolated room_log across sync_split_party_rooms.
        from app.cli.runtime_multiplayer_and_media_ops import sync_split_party_rooms

        sync_split_party_rooms(rt)
        rt.split_party_engine.rooms["room_b"].room_log.append("Unique Hall B Whisper")
        sync_split_party_rooms(rt)
        assert "Unique Hall B Whisper" in rt.split_party_engine.rooms["room_b"].room_log
        assert "Unique Hall B Whisper" not in rt.split_party_engine.rooms["room_a"].room_log

        # 3. Co-GM suggest_whisper queues draft & cogm_resolve_whisper publishes it.
        rt.gm_director.set_domain_mode("scene_description", "suggest_whisper")
        look_turn = rt.engine._make_turn_result(
            raw="examine ceiling", category="freeform", lines=()
        )
        out_turn = _route_freeform_through_orchestrator(rt, look_turn, seat_id="seat_host")
        assert any("queued for GM approval" in ln for ln in out_turn.output_lines)
        assert rt.pending_whispers
        wid = str(rt.pending_whispers[-1]["whisper_id"])
        approved = rt.handle_director_action(
            "cogm_resolve_whisper",
            {"whisper_id": wid, "decision": "approve"},
            seat_id="seat_host",
            seat_role="gm",
        )
        assert cast(dict[str, object], approved["whisper"])["status"] == "approved"

        # 4. apply_dialogue_outcome emits CLOCK_ADVANCED VmEvent.
        prev_len = len(rt.engine.event_log)
        apply_dialogue_outcome(
            rt,
            DialogueOutcomeSpec(advance_clock_id="clock_alert", advance_clock_delta=2),
        )
        assert len(rt.engine.event_log) == prev_len + 1
        assert rt.engine.event_log[-1].event_type == "CLOCK_ADVANCED"
        assert rt.engine.state.clocks["clock_alert"] == 2

        # 5. Custom command target_confirmation keys under target seat ID.
        rt.command_registry = rt.command_registry.register_command(
            CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True),
            CustomMudCommandBlock(
                command_id="cmd_spar",
                verb="spar",
                description="Friendly spar requiring target consent.",
                requires_target=True,
                pipeline=CommandActionPipeline(
                    resolution_step=CommandResolutionStep(
                        kind="target_confirmation",
                        resolution_id="check_under",
                        confirmation_prompt="Accept spar from {actor}?",
                    )
                ),
            ),
        )
        rt.engine.entity_rooms["pc_two"] = "room_a"
        rt.execute_mud_command("spar pc_two", seat_id="seat_p1", seat_role="player")
        assert "seat_p2" in rt._pending_custom_confirmations
        assert "seat_p1" not in rt._pending_custom_confirmations
        conf_turn = rt.execute_mud_command("confirm", seat_id="seat_p2", seat_role="player")
        assert (
            "spar" in " ".join(conf_turn.output_lines).lower()
            or conf_turn.category == "custom_command"
        )

        # 6. Lobby state persists across HeadlessLibraryStore restart.
        inv = store.create_lobby_invite({"seat_role": "player"})
        code = str(cast(dict[str, object], inv["invite"])["invite_code"])
        reloaded = HeadlessLibraryStore(tmp_path)
        assert code in reloaded.lobby.invites
        assert "seat_p1" in reloaded.lobby.seats
    finally:
        rt.close()
