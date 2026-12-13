"""Hypothesis property tests verifying Phase 5A invariants (Zero-AI)."""

from __future__ import annotations

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.multiplayer import (
    ConnectionTierConfig,
    LobbyManager,
    RoomLocationTag,
    SeatRecord,
    SplitPartyEngine,
    TablePolicyConfig,
    filter_scene_state_for_seat,
    generate_invite_code,
)
from app.multiplayer.contracts import RoomCommandEnvelope
from app.ruleset_vm import (
    ActionBlock,
    ActiveCondition,
    ConditionBlock,
    CovertOpsConfigBlock,
    DeterministicRngStream,
    EntityState,
    PackageManifest,
    RulesetSchema,
    StealthPillarConfig,
    initialize_scene_state,
)

pytestmark = pytest.mark.zero_ai

INVITE_PATTERN = re.compile(r"^RPG-[A-Z2-9]{4}-[A-Z2-9]{4}$")


def _prop_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="mp_prop_rules",
            name="Multiplayer Prop Rules",
            version="0.1.0",
        ),
        conditions={"hidden": ConditionBlock(condition_id="hidden", label="Hidden")},
        actions={"step": ActionBlock(action_id="step", label="Step", category="action")},
        covert_ops=CovertOpsConfigBlock(
            stealth=StealthPillarConfig(
                awareness_levels=("unaware", "detected"),
                unaware_level="unaware",
                detected_level="detected",
                hidden_condition_ids=("hidden",),
            )
        ),
    )


@given(seed=st.text(min_size=1, max_size=24))
def test_invite_code_format_and_seed_determinism(seed: str) -> None:
    code_a = generate_invite_code(DeterministicRngStream(seed=seed, stream_name="invite"))
    code_b = generate_invite_code(DeterministicRngStream(seed=seed, stream_name="invite"))
    assert code_a == code_b
    assert INVITE_PATTERN.match(code_a) is not None


@settings(max_examples=25)
@given(
    role=st.sampled_from(["player", "spectator", "host_player"]),
    secrets=st.lists(st.text(min_size=1, max_size=20), min_size=1, max_size=4),
)
def test_non_spoiler_roles_never_receive_gm_secrets_or_unseen_hidden_entities(
    role: str,
    secrets: list[str],
) -> None:
    ruleset = _prop_ruleset()
    state = initialize_scene_state(
        ruleset,
        "scene_prop",
        entities=(
            EntityState(entity_id="hero", name="Hero", is_player_controlled=True),
            EntityState(
                entity_id="lurker",
                name="Lurker",
                is_player_controlled=False,
                conditions={"hidden": ActiveCondition(condition_id="hidden")},
            ),
        ),
    )
    seat = SeatRecord(
        seat_id="observer_seat",
        display_name="Observer",
        seat_role=role,  # type: ignore[arg-type]
        is_server_admin=(role == "host_player"),
        controlled_entity_ids=("hero",) if role != "spectator" else (),
        room_id="room_a",
    )
    view = filter_scene_state_for_seat(
        ruleset,
        state,
        seat,
        TablePolicyConfig(),
        entity_locations={
            "hero": RoomLocationTag(room_id="room_a"),
            "lurker": RoomLocationTag(room_id="room_a"),
        },
        gm_secrets=secrets,
    )
    assert view.gm_secrets == ()
    assert all(ent.entity_id != "lurker" for ent in view.entities)


@settings(max_examples=20)
@given(duration=st.integers(min_value=1, max_value=7200))
def test_committed_time_skip_synchronizes_all_split_rooms(duration: int) -> None:
    ruleset = _prop_ruleset()
    lobby = LobbyManager(connection=ConnectionTierConfig(require_waiting_room=False))
    lobby.register_seat(
        SeatRecord(
            seat_id="gm",
            display_name="GM",
            seat_role="gm",
            is_server_admin=True,
            room_id="r1",
            connected=True,
        )
    )
    engine = SplitPartyEngine(ruleset, lobby)
    engine.register_room(
        "r1",
        initialize_scene_state(ruleset, "s1", entities=(EntityState(entity_id="a", name="A"),)),
        location=RoomLocationTag(room_id="r1", z_stratum=0),
    )
    engine.register_room(
        "r2",
        initialize_scene_state(ruleset, "s2", entities=(EntityState(entity_id="b", name="B"),)),
        location=RoomLocationTag(room_id="r2", z_stratum=-2),
    )

    res = engine.submit_command(
        RoomCommandEnvelope(
            command_id="ts_gm",
            room_id="r1",
            scene_id="s1",
            seat_id="gm",
            kind="time_skip_gm_trigger",
            payload={"duration_seconds": duration, "prompt_players": False},
        )
    )
    assert res.accepted is True
    assert engine.world_elapsed_seconds == duration
    assert engine.rooms["r1"].state.elapsed_world_seconds == duration
    assert engine.rooms["r2"].state.elapsed_world_seconds == duration
