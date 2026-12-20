"""Zero-AI unit tests for PR 8F VTT, Studio, Character, Media, Chronology & contract hardening."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.models import (
    AdventureModuleSpec,
    CampaignMetadata,
    RoomNodeSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_runtime import SessionRuntime
from app.cli.studio_service import RulesetStudioService
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    CovertOpsConfigBlock,
    DeckSpec,
    EventHookBlock,
    PackageManifest,
    PropertyBlock,
    RulesetSchema,
    StealthPillarConfig,
    TheftPillarConfig,
)
from app.storage import export_ruleset_package

pytestmark = pytest.mark.zero_ai


def _make_ruleset(*, with_extras: bool = False) -> RulesetSchema:
    covert = (
        CovertOpsConfigBlock(
            stealth=StealthPillarConfig(awareness_levels=("unaware", "suspicious", "detected")),
            theft=TheftPillarConfig(),
        )
        if with_extras
        else None
    )
    event_hooks = (
        {
            "on_turn": EventHookBlock(
                hook_id="on_turn",
                event_name="ROUND_STARTED",
                condition="true",
                effects=(),
            )
        }
        if with_extras
        else {}
    )
    decks = (
        {
            "fate": DeckSpec(
                deck_id="fate",
                label="Fate Deck",
                cards=("Sun", "Moon", "Tower"),
            )
        }
        if with_extras
        else {}
    )
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8f_rs",
            package_type="ruleset",
            name="Test PR 8F Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat", "stealth", "theft") if with_extras else ("combat",),
        properties={
            "might": PropertyBlock(
                prop_id="might",
                label="Might",
                value_kind="int",
                default_value=10,
            ),
        },
        covert_ops=covert,
        event_hooks=event_hooks,
        decks=decks,
    )


def _make_runtime(
    tmp_path: Path,
    *,
    exposure_type: str = "deep_indoor",
    z_stratum: str = "Z-2",
) -> tuple[SessionRuntime, MultiplayerSeatRecord]:
    store = HeadlessLibraryStore(tmp_path / "lib")
    rs = _make_ruleset()
    camp_id = "camp_p8f"
    cdir = tmp_path / "lib" / "campaigns" / camp_id
    cdir.mkdir(parents=True, exist_ok=True)
    meta = CampaignMetadata(
        campaign_id=camp_id,
        name="PR 8F Test Campaign",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        scene_seed="p8f_seed",
    )
    adv = AdventureModuleSpec(
        module_id="adv_p8f",
        title="PR 8F Test",
        ruleset_id=rs.manifest.package_id,
        start_room_id="r_vault",
        rooms=(
            RoomNodeSpec(
                room_id="r_vault",
                name="Vault",
                description="A sealed vault.",
                exposure_type=exposure_type,
                z_stratum=z_stratum,
            ),
        ),
    )
    eng = MudSessionEngine(meta, rs, adventure=adv, actor_name="Rowan")
    rt = SessionRuntime(
        eng,
        cdir,
        ai_provider="none",
        lobby=store.lobby,
        config_dir=store.config_dir,
    )
    gm_seat = MultiplayerSeatRecord(
        seat_id="seat_host",
        display_name="Host GM",
        seat_role="gm",
        controlled_entity_ids=("pc_lead",),
    )
    store.lobby.register_seat(gm_seat)
    return rt, gm_seat


def test_run_wizard_returns_staging_job_and_stages_all_archive_categories(tmp_path: Path) -> None:
    store = HeadlessLibraryStore(tmp_path / "lib")
    studio = RulesetStudioService(store)

    wiz = studio.run_wizard(
        {
            "package_id": "wiz_p8f",
            "name": "Wizard P8F",
            "paradigm": "roll_over",
            "flow_mode": "freeform",
            "creation_paradigm": "point_buy",
            "save_to_library": True,
        }
    )
    assert wiz["staging_job"] is not None
    assert "creation_graph" in wiz
    assert wiz["creation_graph"] is None

    incoming = _make_ruleset(with_extras=True)
    archive_path = tmp_path / "incoming.rpgrules"
    export_ruleset_package(incoming, archive_path)

    staged = studio.stage_ruleset_archive_import(archive_path)
    job = staged["job"]
    assert isinstance(job, dict)
    proposals = job["proposals"]
    assert isinstance(proposals, list)
    categories = {p["block_category"] for p in proposals if isinstance(p, dict)}
    assert {"event_hook", "deck", "manifest", "flow_config", "covert_ops"} <= categories


def test_set_campaign_paradigm_allows_host_player_and_blocks_regular_player(
    tmp_path: Path,
) -> None:
    rt, _ = _make_runtime(tmp_path)

    res = rt.handle_director_action(
        "set_campaign_paradigm",
        {"structure_mode": "episodic_series", "title": "Season 1"},
        seat_id="seat_hp",
        seat_role="host_player",
    )
    plan = res["campaign_plan"]
    assert isinstance(plan, dict)
    assert plan["structure_mode"] == "episodic_series"
    assert plan["title"] == "Season 1"

    with pytest.raises(PermissionError):
        rt.handle_director_action(
            "set_campaign_paradigm",
            {"structure_mode": "west_marches"},
            seat_id="seat_p2",
            seat_role="player",
        )


def test_roll_creation_pool_is_deterministic_and_preserves_in_order(tmp_path: Path) -> None:
    rt, _ = _make_runtime(tmp_path)
    first = rt.handle_sheet_action(
        "roll_creation_pool",
        {"step_id": "stats", "dice_formula": "3d6", "count": 6, "in_order": True},
        seat_id="seat_p1",
        seat_role="player",
    )
    second = rt.handle_sheet_action(
        "roll_creation_pool",
        {"step_id": "stats", "dice_formula": "3d6", "count": 6, "in_order": True},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert first == second
    assert first["step_id"] == "stats"
    assert first["dice_formula"] == "3d6"
    assert first["in_order"] is True
    vals = first["rolled_values"]
    assert isinstance(vals, list)
    assert len(vals) == 6
    assert all(isinstance(v, int) and 3 <= v <= 18 for v in vals)


def test_media_prefs_are_isolated_per_seat(tmp_path: Path) -> None:
    rt, _ = _make_runtime(tmp_path)
    gm_orig_backend = rt.tts_preferred_backend
    gm_orig_silent = rt.tts_silent_subtitles
    gm_orig_music_db = rt.audio_director.buses["music"].volume_db

    # Non-GM seat changes TTS and audio bus settings
    p1 = rt.handle_media_action(
        "set_tts_mode",
        {"backend": "piper_cpu", "silent_subtitles": True},
        seat_id="seat_p1",
        seat_role="player",
    )
    assert p1["seat_id"] == "seat_p1"
    assert p1["tts_backend"] == "piper_cpu"
    assert p1["silent_subtitles"] is True

    rt.handle_media_action(
        "set_audio_bus",
        {"bus": "music", "volume_db": -24.0, "muted": True},
        seat_id="seat_p1",
        seat_role="player",
    )

    # Global GM state must remain unchanged
    assert rt.tts_preferred_backend == gm_orig_backend
    assert rt.tts_silent_subtitles == gm_orig_silent
    assert rt.audio_director.buses["music"].volume_db == gm_orig_music_db

    p1_status = rt.handle_media_action("status", {}, seat_id="seat_p1", seat_role="player")
    p2_status = rt.handle_media_action("status", {}, seat_id="seat_p2", seat_role="player")
    assert p1_status["silent_subtitles"] is True
    assert p2_status["silent_subtitles"] is gm_orig_silent
    assert p1_status["bus_prefs"] != p2_status["bus_prefs"]


def test_build_snapshot_forwards_room_spatial_context_to_chronology(tmp_path: Path) -> None:
    rt, gm_seat = _make_runtime(
        tmp_path,
        exposure_type="indoor_windowed",
        z_stratum="Z-3",
    )
    captured: dict[str, object] = {}

    import app.cli.session_runtime as sr_mod

    orig_eval = sr_mod.evaluate_chronology

    def _spy_eval(*args: object, **kwargs: object) -> object:
        captured.update(kwargs)
        return orig_eval(*args, **kwargs)  # type: ignore[arg-type]

    with patch.object(sr_mod, "evaluate_chronology", side_effect=_spy_eval):
        rt.build_snapshot(seat=gm_seat, policy=rt.lobby.policy)

    assert captured.get("exposure_type") == "windowed_indoor"
    assert captured.get("z_stratum") == "Z-3"
    assert captured.get("biome") == "temperate"
    assert captured.get("dimension_id") == "prime"


def test_rpc_and_studio_contract_linter_passes() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "tools" / "lint_rpc_contracts.py"
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "contracts OK" in proc.stdout
