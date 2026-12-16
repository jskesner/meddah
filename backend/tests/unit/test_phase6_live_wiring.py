"""End-to-end Phase 6 live wiring tests (G6.1-G6.3: VTT, Capabilities, Paradigm & RBAC)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest

from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    RoomNodeSpec,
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


def _build_phase6_runtime(tmp_path: Path) -> SessionRuntime:
    ruleset = RulesetSchema(
        manifest=PackageManifest(
            package_id="test_phase6_rs",
            package_type="ruleset",
            name="Agnostic Phase 6 Test Ruleset",
            version="0.1.0",
        ),
        properties={
            "might": PropertyBlock(
                prop_id="might", label="Might", value_kind="int", default_value=14
            ),
            "resolve": PropertyBlock(
                prop_id="resolve", label="Resolve", value_kind="int", default_value=12
            ),
        },
        resource_pools={
            "hp": ResourcePoolBlock(
                pool_id="hp", label="Health", default_current=20, max_formula="20"
            ),
            "focus": ResourcePoolBlock(
                pool_id="focus", label="Focus", default_current=5, max_formula="5"
            ),
        },
        resolutions={
            "core_check": ResolutionMechanicBlock(
                mech_id="core_check",
                label="Core Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="1d20"),
                modifier_formula="2",
                target_formula="10",
            )
        },
        conditions={
            "guard_stance": ConditionBlock(
                condition_id="guard_stance",
                label="Defensive Guard",
            )
        },
        actions={
            "strike": ActionBlock(
                action_id="strike",
                label="Measured Strike",
                category="action",
                requires_target=True,
                resolution_id="core_check",
                tags=("strike", "attack"),
            ),
            "ward_aura": ActionBlock(
                action_id="ward_aura",
                label="Ward Aura",
                category="power",
                requires_target=False,
                resolution_id="core_check",
                tags=("sustained", "ward"),
            ),
        },
    )
    adv = AdventureModuleSpec(
        module_id="adv_phase6_test",
        title="Clockwork Atrium",
        subtitle="Phase 6 Verification Scenario",
        ruleset_id="test_phase6_rs",
        start_room_id="atrium_main",
        rooms=(
            RoomNodeSpec(
                room_id="atrium_main",
                name="Main Atrium",
                description="Brass pillars beneath a glass dome.",
                floor_index=0,
                exits={"up": "bell_gallery"},
            ),
            RoomNodeSpec(
                room_id="bell_gallery",
                name="Bell Gallery",
                description="Upper bronze catwalk.",
                floor_index=1,
                exits={"down": "atrium_main"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_automaton",
                name="Bronze Automaton",
                room_id="atrium_main",
                role="hostile",
                description="Clockwork guardian.",
                greeting="STATE AUTHORIZATION.",
            ),
        ),
    )
    campaign = CampaignMetadata(
        campaign_id="camp_p6",
        name="Phase 6 Test Campaign",
        ruleset_id="test_phase6_rs",
        ruleset_hash=ruleset.content_hash(),
        scene_seed="p6_seed",
    )
    engine = MudSessionEngine(campaign, ruleset, adventure=adv)
    return SessionRuntime(engine, tmp_path / "camp_dir")


def _seats() -> tuple[MultiplayerSeatRecord, MultiplayerSeatRecord]:
    host = MultiplayerSeatRecord(seat_id="seat_host", display_name="Host GM", seat_role="host")
    player = MultiplayerSeatRecord(
        seat_id="seat_p1",
        display_name="Player One",
        seat_role="player",
        controlled_entity_ids=("pc_lead",),
    )
    return host, player


def _d(val: object) -> dict[str, Any]:
    return cast(dict[str, Any], val)


def _l(val: object) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], val)


def test_g6_vtt_scale_preset_dungeon_floors_and_paradigm(tmp_path: Path) -> None:
    """Verify VTT scale preset normalization, dungeon_floors snapshot & campaign paradigm RPC."""
    rt = _build_phase6_runtime(tmp_path)
    host, player = _seats()

    out_tactical = rt.handle_vtt_action(
        "set_scale_preset", {"preset": "battlefield"}, seat_id=host.seat_id, is_gm_view=True
    )
    assert _d(out_tactical["scale"])["scale_preset"] == "battlefield"

    out_fleet = rt.handle_vtt_action(
        "set_scale_preset", {"scale_preset": "fleet"}, seat_id=host.seat_id, is_gm_view=True
    )
    assert _d(out_fleet["scale"])["scale_preset"] == "fleet"

    snap = rt.build_snapshot(seat=host, policy=TablePolicyConfig())
    world_state = _d(_d(snap["studios"])["world_state"])
    floors = _l(world_state["dungeon_floors"])
    assert [fl["floor_index"] for fl in floors] == [0, 1]
    assert floors[0]["room_ids"] == ["atrium_main"]
    assert floors[1]["room_ids"] == ["bell_gallery"]

    with pytest.raises(PermissionError):
        rt.handle_director_action(
            "set_campaign_paradigm",
            {"paradigm": "west_marches"},
            seat_id=player.seat_id,
            seat_role="player",
        )

    res = rt.handle_director_action(
        "set_campaign_paradigm",
        {"paradigm": "west_marches", "title": "Frontier Marches"},
        seat_id=host.seat_id,
        seat_role="host",
    )
    assert _d(res["campaign_plan"])["structure_mode"] == "open_sandbox_west_marches"
    assert _d(res["campaign_plan"])["title"] == "Frontier Marches"

    ep_res = rt.handle_director_action(
        "set_campaign_paradigm",
        {"paradigm": "episodic"},
        seat_id=host.seat_id,
        seat_role="host",
    )
    assert _d(ep_res["campaign_plan"])["structure_mode"] == "episodic_series"


def test_g6_sheet_capabilities_pools_rename_and_rbac_wal(tmp_path: Path) -> None:
    """Verify sheet capabilities, stances, pools, rename, and RBAC + WAL on sheet_override."""
    rt = _build_phase6_runtime(tmp_path)
    host, player = _seats()

    strict_policy = TablePolicyConfig(allow_player_sheet_override=False)
    snap_restricted = rt.build_snapshot(seat=player, policy=strict_policy)
    char_restricted = _d(snap_restricted["character"])
    assert char_restricted["can_edit_sheet"] is False
    assert _d(char_restricted["table_policy"])["allow_player_sheet_override"] is False

    rt.lobby.policy = strict_policy
    with pytest.raises(PermissionError):
        rt.handle_sheet_action(
            "sheet_override",
            {"property_overrides": {"might": 18}},
            seat_id=player.seat_id,
            seat_role="player",
        )

    open_policy = TablePolicyConfig(allow_player_sheet_override=True)
    rt.lobby.policy = open_policy
    snap_open = rt.build_snapshot(seat=player, policy=open_policy)
    assert _d(snap_open["character"])["can_edit_sheet"] is True

    events_before = len(rt.event_store.list_events())
    ov_res = rt.handle_sheet_action(
        "sheet_override",
        {"property_overrides": {"might": 18}, "reason": "gm_approved_adjustment"},
        seat_id=player.seat_id,
        seat_role="player",
    )
    ov_entity = _d(ov_res["entity"])
    assert (
        _d(ov_entity.get("property_overrides", {})).get("might") == 18
        or _d(ov_entity.get("base_properties", {})).get("might") == 18
    )
    events_after = rt.event_store.list_events()
    assert len(events_after) > events_before
    assert any(ev.event_type == "SHEET_OVERRIDE" for ev in events_after)

    stance_on = rt.handle_sheet_action(
        "toggle_stance",
        {"action_id": "guard_stance"},
        seat_id=player.seat_id,
        seat_role="player",
    )
    assert "guard_stance" in cast(list[str], stance_on["active_stances"])

    sustained_on = rt.handle_sheet_action(
        "toggle_sustained",
        {"action_id": "ward_aura"},
        seat_id=player.seat_id,
        seat_role="player",
    )
    assert "ward_aura" in cast(list[str], sustained_on["sustained_capabilities"])

    pool_res = rt.handle_sheet_action(
        "adjust_pool",
        {"pool_id": "focus", "delta": -2},
        seat_id=player.seat_id,
        seat_role="player",
    )
    assert _d(pool_res["pools"])["focus"] == 3

    cap_res = rt.handle_sheet_action(
        "use_capability",
        {"action_id": "strike", "target_id": "npc_automaton"},
        seat_id=player.seat_id,
        seat_role="player",
    )
    assert "output_lines" in _d(cap_res["turn"])

    rename_res = rt.handle_sheet_action(
        "rename_character",
        {"name": "Lyra Voss"},
        seat_id=host.seat_id,
        seat_role="host",
    )
    assert rename_res["name"] == "Lyra Voss"

    snap_after = rt.build_snapshot(seat=host, policy=open_policy)
    char = _d(snap_after["character"])
    assert char["name"] == "Lyra Voss"
    assert _d(char["properties"])["might"] == 18
    assert _d(char["pools"])["focus"] == 3
    assert "guard_stance" in cast(list[str], char["active_stances"])
    assert "ward_aura" in cast(list[str], char["sustained_capabilities"])
    assert any(entry["action"] == "SHEET_OVERRIDE" for entry in _l(char["audit_log"]))
