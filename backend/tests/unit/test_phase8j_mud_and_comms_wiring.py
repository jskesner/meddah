"""Zero-AI regression tests for PR 8J MUD movement, hypertext links, comms & turn recording."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.cli.models import (
    AdventureModuleSpec,
    AdventureNpcSpec,
    CampaignMetadata,
    ExitGateSpec,
    RoomItemSpec,
    RoomNodeSpec,
    RoomPropSpec,
)
from app.cli.mud_session import MudSessionEngine
from app.cli.session_runtime import SessionRuntime
from app.mud_parser.diegetic_languages import LanguageBlock
from app.ruleset_vm import (
    PackageManifest,
    PropertyBlock,
    ResourcePoolBlock,
    RulesetSchema,
)

pytestmark = pytest.mark.zero_ai


def _make_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_id="test_p8j_rs",
            package_type="ruleset",
            name="Test PR 8J Ruleset",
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
    )


def _make_adventure() -> AdventureModuleSpec:
    return AdventureModuleSpec(
        module_id="adv_p8j",
        title="PR 8J Relay Station",
        ruleset_id="test_p8j_rs",
        start_room_id="atrium",
        rooms=(
            RoomNodeSpec(
                room_id="atrium",
                name="Atrium Hall",
                description="Brass conduits hum overhead.",
                exits={"north": "observatory", "east": "vault"},
                exit_gates={
                    "east": ExitGateSpec(
                        required_flag="vault_open",
                        locked_description="The vault hatch is sealed.",
                    )
                },
                props=(
                    RoomPropSpec(
                        prop_id="brass_dial",
                        name="Brass Dial",
                        short_description="A notched dial.",
                        examine_text="Etched markings ring the dial.",
                    ),
                ),
            ),
            RoomNodeSpec(
                room_id="observatory",
                name="Star Observatory",
                description="A domed skylight opens to the clouds.",
                exits={"south": "atrium"},
            ),
            RoomNodeSpec(
                room_id="vault",
                name="Sealed Vault",
                description="Silent shelves line the steel walls.",
                exits={"west": "atrium"},
            ),
        ),
        npcs=(
            AdventureNpcSpec(
                entity_id="npc_watchman",
                name="Watchman Sol",
                role="neutral",
                room_id="atrium",
                description="Wears a heavy brass badge.",
                greeting="Evening.",
            ),
        ),
        items=(
            RoomItemSpec(
                item_id="relay_key",
                name="Relay Key",
                room_id="atrium",
                description="A small stamped brass key.",
            ),
        ),
    )


def _make_runtime(tmp_path: Path) -> SessionRuntime:
    rs = _make_ruleset()
    adv = _make_adventure()
    meta = CampaignMetadata(
        campaign_id="camp_p8j",
        name="PR 8J Test",
        ruleset_id=rs.manifest.package_id,
        ruleset_hash=rs.content_hash(),
        ruleset_path="",
        scene_seed="seed_p8j",
    )
    eng = MudSessionEngine(meta, rs, adventure=adv)
    return SessionRuntime(eng, campaign_dir=tmp_path / "camp_p8j")


def test_go_room_id_and_room_name_respect_exit_gates(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    # Locked vault stays blocked whether addressed by direction or room_id
    blocked = rt.engine.execute_command("go vault")
    assert blocked.error == "Exit is locked."
    assert blocked.current_room_id == "atrium"

    # Room id navigates cleanly
    moved = rt.engine.execute_command("go observatory")
    assert moved.error is None
    assert moved.current_room_id == "observatory"

    # Full room name navigates back cleanly
    back = rt.engine.execute_command("go Atrium Hall")
    assert back.error is None
    assert back.current_room_id == "atrium"


def test_render_room_lines_emits_hypertext_links_with_readable_labels(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    lines = "\n".join(rt.engine._render_room_lines())
    assert "[[exit:north|north -> Star Observatory]]" in lines
    assert "[[exit:east|east -> Sealed Vault [LOCKED]]]" in lines
    assert "[[entity:brass_dial|Brass Dial (brass_dial)]]" in lines
    assert "[[item:relay_key|Relay Key (relay_key)]]" in lines
    assert "[[entity:npc_watchman|Watchman Sol (npc_watchman)]]" in lines


def test_custom_comms_channel_and_language_id_or_label_lookup(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    rt.languages["high_cipher"] = LanguageBlock(
        language_id="high_cipher",
        label="High Cipher",
        phonetic_syllables=("sha", "kor", "vel"),
    )
    # Custom diegetic channel without typing "say", language passed by label
    res_label = rt.execute_mud_command(
        "Signal check on deck",
        channel="tuned_comms",
        language="High Cipher",
    )
    assert res_label.error is None
    assert any("[tuned_comms]" in ln and "[High Cipher]" in ln for ln in res_label.output_lines)

    # Language passed by canonical language_id
    res_id = rt.execute_mud_command(
        "All clear below",
        channel="tuned_comms",
        language="high_cipher",
    )
    assert res_id.error is None
    assert any("[tuned_comms]" in ln and "[High Cipher]" in ln for ln in res_id.output_lines)


def test_pre_engine_commands_record_turns_in_mud_log(tmp_path: Path) -> None:
    rt = _make_runtime(tmp_path)
    before = len(rt.chronicle_store.search_logs(limit=100))
    rt.execute_mud_command("confirm_blunder")
    rt.execute_mud_command("/stunt leap across the brass conduits")
    after_logs = rt.chronicle_store.search_logs(limit=100)
    assert len(after_logs) >= before + 2
    texts = "\n".join(entry.text for entry in after_logs)
    assert "No pending blunder confirmation." in texts
    assert "Improvised Stunt Card:" in texts
