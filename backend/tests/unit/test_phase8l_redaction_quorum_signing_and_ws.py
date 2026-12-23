"""Zero-AI regression tests for PR 8L redaction, quorum, signing, world import & WS hardening."""

from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path
from typing import cast

import pytest

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.server_daemon import (
    MeddahHeadlessServer,
    _encode_ws_frame,
    _read_ws_frame_async,
    dispatch_rpc_method,
)
from app.cli.session_director_ops import _run_cogm_domain
from app.cli.session_runtime import SessionRuntime
from app.mud_parser import LanguageBlock, ListenerLanguageProfile
from app.mud_parser.custom_commands import (
    CommandActionPipeline,
    CustomMudCommandBlock,
)
from app.mud_parser.diegetic_comms import ChannelPreset
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.multiplayer.contracts import TablePolicyConfig
from app.ruleset_vm import (
    CovertOpsConfigBlock,
    DisguisePillarConfig,
    EntityState,
    PackageManifest,
    PropertyBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
)
from app.ruleset_vm.covert_ops import apply_disguise, set_awareness_level
from app.storage.package_manager import (
    export_character_package,
    export_world_package,
    import_character_package,
)
from app.world_gen.contracts import WorldNode, WorldTemplate

pytestmark = pytest.mark.zero_ai


def _make_ruleset(*, rs_id: str = "test_p8l_rs") -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id=rs_id,
            package_type="ruleset",
            name="Test PR 8L Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat", "stealth", "disguise"),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=2
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(pool_id="hp", label="HP", default_current=10, max_formula="10"),
        },
        covert_ops=CovertOpsConfigBlock(
            stealth=StealthPillarConfig(awareness_levels=("unaware", "suspicious", "detected")),
            disguise=DisguisePillarConfig(),
        ),
    )


def _make_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8l",
        title="PR 8L Sanctum",
        ruleset_id="test_p8l_rs",
        start_room_id="hall",
        rooms=(
            RoomNodeSpec(
                room_id="hall",
                name="Echo Hall",
                description="Lanterns flicker across stone arches.",
                exits={"east": "vault"},
            ),
            RoomNodeSpec(
                room_id="vault",
                name="Locked Vault",
                description="A quiet octagonal chamber.",
                exits={"west": "hall"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_keeper",
                name="Archivist Vera",
                role="neutral",
                room_id="hall",
                description="Adjusts copper spectacles.",
                greeting="Quiet in the stacks.",
            ),
            AdventureNpcSpec(
                entity_id="npc_shadow",
                name="Hidden Spy",
                role="hostile",
                room_id="hall",
                description="Waits behind the tapestry.",
                greeting="...",
            ),
            AdventureNpcSpec(
                entity_id="npc_far",
                name="Vault Warden",
                role="neutral",
                room_id="vault",
                description="Stands far from the hall.",
                greeting="Locked.",
            ),
        ),
    )


def _write_ruleset_file(tmp_path: Path, rs: RulesetSchema) -> Path:
    rs_dir = tmp_path / "rs_files"
    rs_dir.mkdir(parents=True, exist_ok=True)
    p = rs_dir / f"{rs.manifest.package_id}.json"
    p.write_text(rs.model_dump_json(indent=2), encoding="utf-8")
    return p


def _make_runtime(
    tmp_path: Path,
) -> tuple[SessionRuntime, dict[str, MultiplayerSeatRecord], TablePolicyConfig]:
    rs = _make_ruleset()
    adv = _make_adventure()
    camp_dir = tmp_path / "campaigns" / "camp_p8l"
    camp_dir.mkdir(parents=True, exist_ok=True)
    meta = CampaignMetadata(
        campaign_id="camp_p8l",
        name="PR 8L Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path=str(tmp_path / "rulesets" / "test_p8l_rs.json"),
        scene_seed="top_secret_seed_42",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    rt = SessionRuntime(eng, campaign_dir=camp_dir)
    rt.engine.state.entities["pc_p2"] = EntityState(
        entity_id="pc_p2",
        name="Second Hero",
        base_properties={"might": 2},
        pools={"hp": 10},
    )
    rt.engine.entity_rooms["pc_p2"] = "hall"
    rt.engine.state.entities["pc_p3"] = EntityState(
        entity_id="pc_p3",
        name="Third Hero",
        base_properties={"might": 2},
        pools={"hp": 10},
    )
    rt.engine.entity_rooms["pc_p3"] = "hall"
    seats = {
        "seat_host": MultiplayerSeatRecord(seat_id="seat_host", display_name="GM", seat_role="gm"),
        "seat_p1": MultiplayerSeatRecord(
            seat_id="seat_p1",
            display_name="Player One",
            seat_role="player",
            controlled_entity_ids=(rt.engine.active_entity_id,),
            room_id="hall",
        ),
        "seat_p2": MultiplayerSeatRecord(
            seat_id="seat_p2",
            display_name="Player Two",
            seat_role="player",
            controlled_entity_ids=("pc_p2",),
            room_id="hall",
        ),
        "seat_p3": MultiplayerSeatRecord(
            seat_id="seat_p3",
            display_name="Player Three",
            seat_role="player",
            controlled_entity_ids=("pc_p3",),
            room_id="hall",
        ),
    }
    for seat in seats.values():
        rt.lobby.register_seat(seat)
    return rt, seats, TablePolicyConfig()


def test_per_seat_tts_privacy_and_no_whisper_deed(tmp_path: Path) -> None:
    rt, seats, policy = _make_runtime(tmp_path)
    rt.languages["cipher"] = LanguageBlock(
        language_id="cipher",
        label="High Cipher",
        phonetic_syllables=("sha", "kor", "vel"),
    )
    rt.seat_language_profiles["seat_p1"] = ListenerLanguageProfile(
        seat_id="seat_p1",
        entity_id=rt.engine.active_entity_id,
        fluent_languages=("cipher",),
    )
    rt.seat_language_profiles["seat_p2"] = ListenerLanguageProfile(
        seat_id="seat_p2",
        entity_id="pc_p2",
        fluent_languages=(),
    )

    deeds_before = len(rt.deed_ledger.query_deeds(campaign_id=rt.engine.campaign.campaign_id))
    turn = rt.execute_mud_command(
        f"whisper {rt.engine.active_entity_id} Meet beneath the brass arch",
        seat_id="seat_p2",
        seat_role="player",
    )
    assert turn.error is None
    assert (
        len(rt.deed_ledger.query_deeds(campaign_id=rt.engine.campaign.campaign_id)) == deeds_before
    )

    p1_tts = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p1"], policy=policy)["media"]
        ).get("last_tts")
    )
    p2_tts = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p2"], policy=policy)["media"]
        ).get("last_tts")
    )
    p3_tts = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p3"], policy=policy)["media"]
        ).get("last_tts")
    )
    gm_tts = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_host"], policy=policy)["media"]
        ).get("last_tts")
    )
    assert "brass arch" in p1_tts
    assert "brass arch" in p2_tts
    assert "brass arch" in gm_tts
    assert "brass arch" not in p3_tts

    rt.execute_mud_command(
        "say Secret passphrase dawn",
        seat_id="seat_p1",
        seat_role="player",
        language="cipher",
    )
    p1_lang = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p1"], policy=policy)["media"]
        ).get("last_tts")
    )
    p2_lang = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p2"], policy=policy)["media"]
        ).get("last_tts")
    )
    gm_lang = json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_host"], policy=policy)["media"]
        ).get("last_tts")
    )
    assert "passphrase dawn" in p1_lang
    assert "passphrase dawn" in gm_lang
    assert "passphrase dawn" not in p2_lang

    rt.handle_media_action(
        "synthesize_tts",
        {"text": "Private player note"},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert "Private player note" in json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_p1"], policy=policy)["media"]
        ).get("last_tts")
    )
    assert "Private player note" not in json.dumps(
        cast(
            dict[str, object], rt.build_snapshot(seat=seats["seat_host"], policy=policy)["media"]
        ).get("last_tts")
    )


def test_non_gm_snapshot_redaction_and_cogm_scene_filtering(tmp_path: Path) -> None:
    rt, seats, policy = _make_runtime(tmp_path)
    rt.channel_registry = rt.channel_registry.model_copy(
        update={
            "presets": {
                **rt.channel_registry.presets,
                "secret_net": ChannelPreset(
                    preset_id="secret_net",
                    label="Shadow Freq",
                    frequency_or_address="99.7-BLACK",
                    tier="personal_contact",
                    is_encrypted=True,
                ),
                "radio_ch": ChannelPreset(
                    preset_id="radio_ch",
                    label="Dock Radio",
                    frequency_or_address="144.2-DOCK",
                    tier="personal_contact",
                    is_encrypted=False,
                ),
            }
        }
    )
    rt.command_registry.commands["secret_cmd"] = CustomMudCommandBlock(
        command_id="secret_cmd",
        verb="peekvault",
        description="Inspect secret hatch",
        pipeline=CommandActionPipeline(failure_notice="GM secret text"),
    )

    hidden = set_awareness_level(
        rt.engine.ruleset,
        rt.engine.state,
        "pc_p2",
        "npc_shadow",
        "unaware",
        bypass_pvp_policy=True,
    ).state
    hidden = set_awareness_level(
        rt.engine.ruleset,
        hidden,
        rt.engine.active_entity_id,
        "npc_shadow",
        "unaware",
        bypass_pvp_policy=True,
    ).state
    rt.engine.state = hidden
    disguised = apply_disguise(
        rt.engine.ruleset,
        rt.engine.state,
        "npc_keeper",
        "alias_maren",
        "Janitor Maren",
    ).state
    rt.engine.state = disguised

    gm_snap = rt.build_snapshot(seat=seats["seat_host"], policy=policy)
    p_snap = rt.build_snapshot(seat=seats["seat_p2"], policy=policy)

    gm_camp = cast(dict[str, object], gm_snap["campaign"])
    p_camp = cast(dict[str, object], p_snap["campaign"])
    assert gm_camp["scene_seed"] == "top_secret_seed_42"
    assert "scene_seed" not in p_camp or not p_camp["scene_seed"]
    assert "ruleset_path" not in p_camp or not p_camp["ruleset_path"]

    p_mud = cast(dict[str, object], p_snap["mud"])
    p_channels = cast(list[dict[str, object]], p_mud.get("channels", []))
    ch_ids = {str(c.get("preset_id")) for c in p_channels}
    assert "secret_net" not in ch_ids
    radio = next((c for c in p_channels if c.get("preset_id") == "radio_ch"), None)
    assert radio is not None
    assert radio.get("frequency_or_address") != "144.2-DOCK"

    p_cmds = cast(list[dict[str, object]], p_mud.get("custom_commands", []))
    assert p_cmds
    assert "pipeline" not in p_cmds[0]

    spec_seat = MultiplayerSeatRecord(
        seat_id="seat_spec",
        display_name="Spectator",
        seat_role="spectator",
        controlled_entity_ids=(),
        room_id="hall",
    )
    spec_snap = rt.build_snapshot(seat=spec_seat, policy=policy)
    spec_char = cast(dict[str, object], spec_snap["character"])
    assert spec_char.get("audit_log") in (None, [])

    p_dir = cast(dict[str, object], p_snap["director"])
    p_tables = cast(list[dict[str, object]], p_dir.get("custom_tables", []))
    for tbl in p_tables:
        assert tbl.get("entries") == []

    p_npcs = cast(list[dict[str, object]], cast(dict[str, object], p_snap["dialogue"])["npcs"])
    npc_ids = {str(n["npc_id"]) for n in p_npcs}
    assert "npc_shadow" not in npc_ids
    keeper = next(n for n in p_npcs if n["npc_id"] == "npc_keeper")
    assert keeper["name"] == "Janitor Maren"
    assert "trust" not in keeper
    assert "respect" not in keeper
    assert "fear" not in keeper
    assert "disposition_tier" in keeper

    gm_npcs = cast(list[dict[str, object]], cast(dict[str, object], gm_snap["dialogue"])["npcs"])
    gm_keeper = next(n for n in gm_npcs if n["npc_id"] == "npc_keeper")
    assert "trust" in gm_keeper

    cogm = _run_cogm_domain(rt, {"domain": "scene_description"}, seat_id="seat_host")
    txt = json.dumps(cogm)
    assert "Hidden Spy" not in txt
    assert "Vault Warden" not in txt
    assert "Janitor Maren" in txt


def test_quest_abandon_quorum_blunder_isolation_and_stunt_ownership(tmp_path: Path) -> None:
    rt, seats, policy = _make_runtime(tmp_path)
    created_q = rt.handle_director_action(
        "propose_emergent_quest",
        {
            "quest_id": "quest_quorum_test",
            "title": "Archive Sweep",
            "hook_text": "Sweep the stacks",
        },
        seat_id="seat_host",
        seat_role="gm",
    )
    qid = str(cast(dict[str, object], created_q["quest"])["quest_id"])
    prop = rt.handle_director_action(
        "quest_abandon_propose",
        {"quest_id": qid, "required_voters": ["seat_p1", "seat_p2", "seat_p3"]},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert prop["status"] == "voting"
    assert prop["required_voters"] == ["seat_p1", "seat_p2", "seat_p3"]

    after_p2 = rt.handle_director_action(
        "quest_abandon_vote",
        {"quest_id": qid, "choice": "keep"},
        seat_id="seat_p2",
        seat_role="player",
    )
    assert after_p2["status"] == "voting"

    after_p3 = rt.handle_director_action(
        "quest_abandon_vote",
        {"quest_id": qid, "choice": "abandon"},
        seat_id="seat_p3",
        seat_role="player",
    )
    assert after_p3["status"] == "abandoned"

    rt.pending_blunder_warnings["seat_p1"] = {
        "warning_id": "bw_p1",
        "command_raw": "attack npc_keeper",
        "seat_id": "seat_p1",
        "warning_message": "Careful!",
    }
    p1_dir = cast(
        dict[str, object], rt.build_snapshot(seat=seats["seat_p1"], policy=policy)["director"]
    )
    p2_dir = cast(
        dict[str, object], rt.build_snapshot(seat=seats["seat_p2"], policy=policy)["director"]
    )
    assert p1_dir["pending_blunder_warning"] is not None
    assert p2_dir["pending_blunder_warning"] is None

    created = rt.handle_director_action(
        "stunt_propose",
        {"text": "Vault over the lectern"},
        seat_id="seat_p1",
        seat_role="player",
    )
    pid = str(cast(dict[str, object], created["prompt"])["prompt_id"])
    p2_dir_after = cast(
        dict[str, object], rt.build_snapshot(seat=seats["seat_p2"], policy=policy)["director"]
    )
    p2_prompts = cast(list[dict[str, object]], p2_dir_after["pending_roll_prompts"])
    assert all(p.get("prompt_id") != pid for p in p2_prompts)

    with pytest.raises(PermissionError):
        rt.handle_director_action(
            "stunt_resolve",
            {"prompt_id": pid},
            seat_id="seat_p2",
            seat_role="player",
        )
    with pytest.raises(PermissionError):
        rt.handle_director_action(
            "stunt_dismiss",
            {"prompt_id": pid},
            seat_id="seat_p2",
            seat_role="player",
        )
    assert pid in rt.pending_roll_prompts
    dismissed = rt.handle_director_action(
        "stunt_dismiss",
        {"prompt_id": pid},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert dismissed["dismissed"] is True


def test_character_hmac_signing_and_world_archive_validation(tmp_path: Path) -> None:
    rs = _make_ruleset()
    rs_file = _write_ruleset_file(tmp_path, rs)
    store = HeadlessLibraryStore(tmp_path / "lib")
    store.import_ruleset(rs_file)
    store.create_campaign("c_world", "World Test", rs.manifest.package_id)
    store.start_session("c_world")
    active_rt = store.ensure_active_runtime()

    key = active_rt._ensure_character_signing_key()
    assert len(key) >= 32
    char_zip = tmp_path / "hero.rpgcharacter"
    ent = active_rt.engine.state.entities[active_rt.engine.active_entity_id]
    export_character_package(active_rt.engine.ruleset, ent, char_zip, signing_key=key)

    ok_report = import_character_package(
        char_zip,
        active_rt.engine.ruleset,
        signing_key=key,
        require_signature=True,
    )
    assert ok_report.signature_verified is True

    with pytest.raises(ValueError, match="signature verification failed"):
        import_character_package(
            char_zip,
            active_rt.engine.ruleset,
            signing_key=b"wrong-key-bytes-1234567890123456",
            require_signature=True,
        )

    tampered = tmp_path / "hero_tampered.rpgcharacter"
    with zipfile.ZipFile(char_zip, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "character.json":
                data = data + b" "
            zout.writestr(info, data)
    with pytest.raises(ValueError, match="hash mismatch"):
        import_character_package(tampered, active_rt.engine.ruleset, signing_key=key)

    other_rs = _make_ruleset(rs_id="other_p8l_rs")
    world = WorldTemplate(
        world_id="w_test",
        name="Fresh World",
        nodes={
            "new_room": WorldNode(
                node_id="new_room",
                name="New Room",
                scale=4,
            )
        },
        edges={},
    )
    bad_zip = tmp_path / "bad.rpgworld"
    export_world_package(
        world.model_dump(mode="json"),
        bad_zip,
        package_id="w_test",
        name="Fresh World",
        bundled_ruleset=other_rs,
    )
    with pytest.raises(ValueError, match="ruleset hash mismatch"):
        store.import_world_archive(bad_zip)

    good_zip = tmp_path / "good.rpgworld"
    export_world_package(
        world.model_dump(mode="json"),
        good_zip,
        package_id="w_test",
        name="Fresh World",
        bundled_ruleset=active_rt.engine.ruleset,
    )
    store.import_world_archive(good_zip)
    assert list(active_rt.engine.rooms) == ["new_room"]
    assert all(rm == "new_room" for rm in active_rt.engine.entity_rooms.values())


def test_ws_malformed_json_xcard_pause_and_path_sandbox(tmp_path: Path) -> None:
    store = HeadlessLibraryStore(tmp_path / "srv")
    rs = _make_ruleset()
    rs_file = _write_ruleset_file(tmp_path, rs)
    store.import_ruleset(rs_file)
    store.create_campaign("c_ws", "WS Campaign", rs.manifest.package_id)
    store.start_session("c_ws")
    rt = store.ensure_active_runtime()
    _, guest_tok = store.invite_seat(role="player", label="Guest", auto_approve=True)

    with pytest.raises(PermissionError, match="Path traversal"):
        dispatch_rpc_method(
            store,
            "campaign.export",
            {"campaign_id": "c_ws", "output_path": "../escape.rpgcampaign"},
            seat_id="seat_host",
            seat_role="gm",
        )
    with pytest.raises(PermissionError, match="inside the server data directory"):
        dispatch_rpc_method(
            store,
            "campaign.export",
            {"campaign_id": "c_ws", "output_path": str(tmp_path / "outside.rpgcampaign")},
            seat_id="seat_other_gm",
            seat_role="gm",
        )

    rt.active_xcard_pause = {"paused": True, "reason": "boundary"}
    with pytest.raises(PermissionError, match="X-Card"):
        dispatch_rpc_method(
            store,
            "studio.action",
            {"action": "list_rulesets"},
            seat_id="seat_player_1",
            seat_role="player",
        )
    with pytest.raises(PermissionError, match="X-Card"):
        dispatch_rpc_method(
            store,
            "module.action",
            {"action": "set_module_mode", "module_id": "x", "mode": "dormant"},
            seat_id="seat_player_1",
            seat_role="player",
        )
    with pytest.raises(PermissionError, match="X-Card"):
        dispatch_rpc_method(
            store,
            "timeline.fork",
            {"branch_id": "b2", "label": "Fork"},
            seat_id="seat_hp",
            seat_role="host_player",
        )
    rt.active_xcard_pause = None

    async def _run_ws() -> None:
        server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
        await server.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.bound_port)
            req = (
                f"GET /ws/mud?token={guest_tok} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{server.bound_port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            writer.write(req.encode("ascii"))
            await writer.drain()
            hdr = await reader.readuntil(b"\r\n\r\n")
            assert b"101" in hdr

            writer.write(_encode_ws_frame(b"{not valid json", opcode=0x1, mask=True))
            await writer.drain()
            f1 = await _read_ws_frame_async(reader)
            assert f1 is not None
            msg1 = json.loads(f1[1].decode("utf-8"))
            assert msg1["type"] == "error"
            assert "Invalid JSON" in msg1["error"]

            writer.write(_encode_ws_frame(b"[1, 2, 3]", opcode=0x1, mask=True))
            await writer.drain()
            f2 = await _read_ws_frame_async(reader)
            assert f2 is not None
            msg2 = json.loads(f2[1].decode("utf-8"))
            assert msg2["type"] == "error"
            assert "JSON object" in msg2["error"]

            writer.write(
                _encode_ws_frame(
                    json.dumps({"type": "handshake", "protocol_version": "1.0"}).encode("utf-8"),
                    opcode=0x1,
                    mask=True,
                )
            )
            await writer.drain()
            f3 = await _read_ws_frame_async(reader)
            assert f3 is not None
            msg3 = json.loads(f3[1].decode("utf-8"))
            assert msg3["type"] == "handshake_ack"
            writer.close()
        finally:
            await server.shutdown()

    asyncio.run(_run_ws())
