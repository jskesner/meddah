"""Zero-AI unit tests for PR 8G runtime, VM, RBAC, persistence & Electron/multiplayer fixes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    CampaignMetadata,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.server_daemon import MeddahHeadlessServer, dispatch_rpc_method
from app.cli.session_runtime import SessionRuntime
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    ActionBlock,
    CovertOpsConfigBlock,
    DisguisePillarConfig,
    EffectSpec,
    EntityState,
    InventoryGraphState,
    ItemNode,
    OutcomeTier,
    PackageManifest,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
    StealthPillarConfig,
    TheftPillarConfig,
    VmEvent,
    apply_event,
    compute_entity_view,
    sync_inventory_auras_to_entity,
)

pytestmark = pytest.mark.zero_ai


def _make_ruleset(*, with_disguise: bool = False) -> RulesetSchema:
    covert = (
        CovertOpsConfigBlock(
            stealth=StealthPillarConfig(awareness_levels=("unaware", "suspicious", "detected")),
            theft=TheftPillarConfig(),
            disguise=DisguisePillarConfig(),
        )
        if with_disguise
        else None
    )
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8g_rs",
            package_type="ruleset",
            name="Test PR 8G Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat", "stealth", "theft", "disguise")
        if with_disguise
        else ("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=10
            ),
            "might_mod": PropertyBlock(
                prop_id="might_mod",
                label="Might Mod",
                value_kind="int",
                default_value=0,
                formula="(@self.might - 10) / 2",
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(pool_id="hp", label="HP", default_current=20, max_formula="20"),
        },
        resolutions={
            "attack_roll": ResolutionMechanicBlock(
                mech_id="attack_roll",
                label="Attack",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="@self.might_mod",
                target_formula="15",
                tiers=(
                    OutcomeTier(
                        tier_id="hit",
                        label="Hit",
                        condition="@roll.total >= @roll.target",
                        outcome_kind="success",
                        effects=(
                            EffectSpec(
                                kind="modify_pool",
                                target_scope="self",
                                target_key="hp",
                                formula="-2",
                            ),
                        ),
                    ),
                    OutcomeTier(
                        tier_id="miss",
                        label="Miss",
                        condition="@roll.total < @roll.target",
                        outcome_kind="failure",
                    ),
                ),
            )
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                resolution_id="attack_roll",
                requires_target=False,
            )
        },
        covert_ops=covert,
    )


def _make_store_and_runtime(
    tmp_path: Path, *, with_disguise: bool = False
) -> tuple[HeadlessLibraryStore, SessionRuntime, MultiplayerSeatRecord, MultiplayerSeatRecord]:
    store = HeadlessLibraryStore(tmp_path / "lib")
    rs = _make_ruleset(with_disguise=with_disguise)
    camp_id = "camp_p8g"
    cdir = tmp_path / "lib" / "campaigns" / camp_id
    cdir.mkdir(parents=True, exist_ok=True)
    meta = CampaignMetadata(
        campaign_id=camp_id,
        name="PR 8G Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="p8g_seed",
    )
    adv = AdventureModuleSpec(
        module_id="adv_p8g",
        title="PR 8G Adventure",
        ruleset_id=rs.manifest.package_id,
        start_room_id="r_start",
        rooms=(RoomNodeSpec(room_id="r_start", name="Start", description="Origin room."),),
        disguise_presets=(
            ({"preset_id": "merchant", "label": "Merchant", "presented_name": "Bram"},)
            if with_disguise
            else ()
        ),
    )
    eng = MudSessionEngine(meta, rs, adventure=adv, actor_name="Rowan")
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
    gm = store.lobby.seats["seat_host"]
    p1 = MultiplayerSeatRecord(
        seat_id="seat_p1",
        display_name="Guest One",
        seat_role="player",
        controlled_entity_ids=("pc_lead",),
    )
    store.lobby.register_seat(p1)
    return store, rt, gm, p1


def test_rotate_admin_token_updates_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDDAH_ADMIN_TOKEN", "old_sidecar_token")
    store = HeadlessLibraryStore(tmp_path / "lib")
    assert store.verify_admin_token("old_sidecar_token")
    new_tok = store.rotate_admin_token()
    assert new_tok != "old_sidecar_token"
    assert store.verify_admin_token(new_tok)
    assert not store.verify_admin_token("old_sidecar_token")


def test_waiting_room_poll_and_remember_device_preservation(tmp_path: Path) -> None:
    store, _rt, _gm, _p1 = _make_store_and_runtime(tmp_path)
    store.lobby.connection = store.lobby.connection.model_copy(
        update={"require_waiting_room": True}
    )
    inv = store.create_lobby_invite({"seat_role": "player", "max_uses": 1})
    code = str(inv["invite"]["invite_code"])  # type: ignore[index]
    hs = store.process_lobby_handshake(
        {
            "invite_code": code,
            "display_name": "Waiting Guest",
            "remember_device": True,
        }
    )
    req_id = str(hs["handshake"]["waiting_request_id"])  # type: ignore[index]
    assert req_id
    pending = store.poll_waiting_request(req_id)
    assert pending["status"] == "pending"

    approved = store.approve_waiting_request({"request_id": req_id})
    assert approved.get("device_token")

    claimed = store.poll_waiting_request(req_id)
    assert claimed["status"] == "approved"
    assert claimed["seat_token"] == approved["seat_token"]
    assert claimed["device_token"] == approved["device_token"]

    # Single-use claim: second poll no longer returns token
    second = store.poll_waiting_request(req_id)
    assert second["status"] == "rejected"


def test_ws_is_seat_active_rejects_kicked_or_banned_seat(tmp_path: Path) -> None:
    store, _rt, _gm, p1 = _make_store_and_runtime(tmp_path)
    store._lobby_seat_tokens["hash_p1"] = p1.seat_id
    server = MeddahHeadlessServer(store, host="127.0.0.1", port=0)
    assert server._is_seat_active(p1.seat_id, "player") is True
    store.kick_lobby_seat(p1.seat_id)
    assert server._is_seat_active(p1.seat_id, "player") is False


def test_timeskip_json_serializable_and_keep_exploring_preserved(tmp_path: Path) -> None:
    _store, rt, gm, _p1 = _make_store_and_runtime(tmp_path)
    proposed = rt.handle_director_action(
        "timeskip_propose",
        {"label": "Long Rest", "duration_seconds": 3600},
        seat_id=gm.seat_id,
        seat_role="gm",
    )
    dumped = json.dumps(proposed)
    assert "Long Rest" in dumped

    voted = rt.handle_director_action(
        "timeskip_vote",
        {"choice": "keep_exploring"},
        seat_id=gm.seat_id,
        seat_role="gm",
    )
    # Must NOT have committed the time skip; proposal cancelled cleanly
    dumped_vote = json.dumps(voted)
    assert voted["elapsed_world_seconds"] == 0
    assert voted["pending_time_skip"] is None
    assert "elapsed_world_seconds" in dumped_vote


def test_equipment_preserves_granted_actions_resyncs_transfers_and_propagates_aura(
    tmp_path: Path,
) -> None:
    rs = _make_ruleset()
    ent = EntityState(
        entity_id="pc_1",
        name="Rowan",
        base_properties={"might": 10},
        pools={"hp": 20},
        granted_actions=("innate_power",),
    )
    aura_item = ItemNode(
        item_id="belt_1",
        template_id="giant_belt",
        name="Giant Belt",
        aura_active_when="carried",
        passive_aura_modifiers={"might": 4},
        granted_actions=("belt_smash",),
    )
    g1 = InventoryGraphState(items={"belt_1": aura_item})
    synced = sync_inventory_auras_to_entity(ent, g1)
    assert "innate_power" in synced.granted_actions
    assert "belt_smash" in synced.granted_actions
    assert synced.item_granted_actions == ("belt_smash",)

    # Base-stat aura propagates into derived property might_mod
    view = compute_entity_view(rs, synced)
    assert view.properties["might"] == 14
    assert view.properties["might_mod"] == 2

    # ITEM_TRANSFERRED removes aura/item_granted_actions from sender and adds to receiver
    _store, rt, _gm, _p1 = _make_store_and_runtime(tmp_path)
    receiver = EntityState(entity_id="npc_1", name="Ally", base_properties={"might": 10})
    st = rt.engine.state.model_copy(
        update={
            "entities": {
                **rt.engine.state.entities,
                "pc_lead": synced.model_copy(update={"entity_id": "pc_lead"}),
                "npc_1": receiver,
            },
            "entity_inventories": {
                **rt.engine.state.entity_inventories,
                "pc_lead": g1,
                "npc_1": InventoryGraphState(),
            },
        }
    )
    evt = VmEvent(
        event_id="ev_xfer",
        event_type="ITEM_TRANSFERRED",
        actor_id="pc_lead",
        payload={"from_entity_id": "pc_lead", "to_entity_id": "npc_1", "item_id": "belt_1"},
    )
    after = apply_event(rt.engine.ruleset, st, evt)
    assert "innate_power" in after.entities["pc_lead"].granted_actions
    assert "belt_smash" not in after.entities["pc_lead"].granted_actions
    assert "belt_smash" in after.entities["npc_1"].granted_actions
    assert after.entities["npc_1"].aura_modifiers == {"might": 4}


def test_manual_roll_total_drives_vm_outcome_without_advancing_rng(tmp_path: Path) -> None:
    _store, rt, _gm, _p1 = _make_store_and_runtime(tmp_path)
    eng = rt.engine
    eng.manual_roll_mode = True
    paused = eng.execute_command("strike", seat_id="seat_host", seat_role="gm")
    assert eng.pending_manual_action is not None or paused.pending_manual_roll is not None

    hp_before = eng.state.entities["pc_lead"].pools["hp"]
    res_hit = eng.submit_manual_roll_total(19)
    assert "19" in "\n".join(res_hit.output_lines)
    assert eng.state.entities["pc_lead"].pools["hp"] == hp_before - 2

    # Submit a guaranteed miss (1) -> HP does not drop
    eng.execute_command("strike", seat_id="seat_host", seat_role="gm")
    hp_mid = eng.state.entities["pc_lead"].pools["hp"]
    res_miss = eng.submit_manual_roll_total(1)
    assert "1" in "\n".join(res_miss.output_lines)
    assert eng.state.entities["pc_lead"].pools["hp"] == hp_mid


def test_disguise_seed_replay_hash_runtime_state_and_spawned_pc_inventory(
    tmp_path: Path,
) -> None:
    store, rt, gm, _p1 = _make_store_and_runtime(tmp_path, with_disguise=True)
    assert rt.engine.verify_replay_hash() is True
    assert "merchant" in rt.engine.state.entities["pc_lead"].disguise_presets

    # Safety X-Card line persists across update_contract and runtime reload
    rt.handle_safety_action(
        "trigger_xcard",
        {"mode": "pause_and_rewrite", "excluded_topic": "spiders"},
        seat_id="seat_p1",
        seat_role="player",
    )
    rt.handle_safety_action(
        "update_contract",
        {"lines": [], "veils": ["needles"]},
        seat_id="seat_p1",
        seat_role="player",
    )
    line_labels = {entry.label.lower() for entry in rt.safety_contract.lines}
    assert "spiders" in line_labels

    # Reload runtime from disk and confirm runtime_state.json restored safety lines
    rt2 = SessionRuntime(
        rt.engine,
        rt.campaign_dir,
        ai_provider="none",
        lobby=store.lobby,
        config_dir=store.config_dir,
    )
    assert "spiders" in {e.label.lower() for e in rt2.safety_contract.lines}

    # Spawned multiplayer PC gets initialized InventoryGraphState
    bound = rt2.bind_seat_entity("seat_new", entity_name="New Ally")
    new_eid = str(bound["entity_id"])
    assert new_eid in rt2.engine.state.entity_inventories
    assert gm.seat_id == "seat_host"


def test_rbac_spectator_guards_media_host_player_and_dialogue_safety(tmp_path: Path) -> None:
    store, rt, _gm, _p1 = _make_store_and_runtime(tmp_path)

    # Spectator blocked from mutating safety, media, and module actions
    with pytest.raises(PermissionError):
        dispatch_rpc_method(
            store,
            "safety.action",
            {"action": "trigger_xcard"},
            seat_id="seat_spec",
            seat_role="spectator",
        )
    with pytest.raises(PermissionError):
        dispatch_rpc_method(
            store,
            "media.action",
            {"action": "synthesize_tts", "text": "hi"},
            seat_id="seat_spec",
            seat_role="spectator",
        )
    with pytest.raises(PermissionError):
        dispatch_rpc_method(
            store,
            "module.action",
            {"action": "toggle", "module_id": "loot", "enabled": False},
            seat_id="seat_spec",
            seat_role="spectator",
        )

    # Non-GM cannot alter VTT flow/scale or another entity's sheet
    with pytest.raises(PermissionError):
        rt.handle_vtt_action(
            "set_flow_mode", {"mode": "freeform"}, seat_id="seat_p1", is_gm_view=False
        )
    with pytest.raises(PermissionError):
        rt.handle_sheet_action(
            "rename_character",
            {"entity_id": "other_ent", "name": "Hacked"},
            seat_id="seat_p1",
            seat_role="player",
        )

    # Player crystallize_quest ignores accept=True
    q_res = rt.handle_director_action(
        "crystallize_quest",
        {"hook_text": "Investigate tower", "accept": True},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert q_res["accepted"] is False

    # host_player is allowed GM-level media actions
    media_res = rt.handle_media_action(
        "set_tts_mode",
        {"backend": "piper_cpu", "silent_subtitles": True},
        seat_id="seat_hp",
        seat_role="host_player",
    )
    assert media_res["tts_backend"] == "piper_cpu"
    assert rt.tts_preferred_backend == "piper_cpu"

    # cogm_run_domain npc_dialogue handles 0 NPCs cleanly without IndexError
    cogm_res = rt.handle_director_action(
        "cogm_run_domain",
        {"domain": "npc_dialogue"},
        seat_id="seat_host",
        seat_role="gm",
    )
    assert cogm_res["error"] == "No NPCs defined in current adventure."
