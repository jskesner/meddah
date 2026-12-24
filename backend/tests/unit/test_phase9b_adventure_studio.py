"""Zero-AI unit tests for PR 9B GUI Adventure Module Authoring Studio."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from app.cli.campaign_store import HeadlessLibraryStore
from app.cli.server_daemon import dispatch_rpc_method
from app.ingestion import CompendiumEntry, SourceCitation
from app.ruleset_vm import (
    ActionBlock,
    CreationGraphSpec,
    OutcomeTier,
    PackageManifest,
    PackageOptionSpec,
    PackagePickStepSpec,
    PropertyBlock,
    RandomizerSpec,
    ResolutionMechanicBlock,
    ResourcePoolBlock,
    RulesetSchema,
)

pytestmark = pytest.mark.zero_ai


def _make_store(tmp_path: Path) -> tuple[HeadlessLibraryStore, str]:
    data_dir = tmp_path / "meddah_data"
    rs_id = "synth_studio_rs"
    rs = RulesetSchema(
        manifest=PackageManifest(
            package_id=rs_id,
            package_type="ruleset",
            name="Synthetic Studio Ruleset",
            version="0.1.0",
        ),
        declared_primitives=("combat", "stealth"),
        properties={
            "grit": PropertyBlock(prop_id="grit", label="Grit", value_kind="int", default_value=3),
        },
        resource_pools={
            "vitality": ResourcePoolBlock(
                pool_id="vitality",
                label="Vitality",
                min_value=0,
                max_formula="16",
                default_current=16,
            ),
        },
        resolutions={
            "check_2d6": ResolutionMechanicBlock(
                mech_id="check_2d6",
                label="2d6 Check",
                randomizer=RandomizerSpec(kind="dice_formula", formula="2d6"),
                modifier_formula="@self.props.grit",
                tiers=(
                    OutcomeTier(tier_id="fail", label="Fail", condition="total <= 6"),
                    OutcomeTier(
                        tier_id="partial", label="Partial", condition="total >= 7 && total <= 9"
                    ),
                    OutcomeTier(tier_id="full", label="Full", condition="total >= 10"),
                ),
            ),
        },
        actions={
            "inspect": ActionBlock(
                action_id="inspect",
                label="Inspect",
                category="action",
                resolution_id="check_2d6",
            ),
            "strike": ActionBlock(
                action_id="strike",
                label="Strike",
                category="action",
                resolution_id="check_2d6",
            ),
        },
    )
    rs_dir = data_dir / "rulesets" / rs_id
    rs_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "rulesets" / f"{rs_id}.json").write_text(
        rs.model_dump_json(indent=2), encoding="utf-8"
    )
    creation = CreationGraphSpec(
        steps=(
            PackagePickStepSpec(
                step_id="pick_archetype",
                label="Archetype",
                options=(
                    PackageOptionSpec(
                        option_id="scout",
                        label="Trail Scout",
                    ),
                ),
            ),
        ),
    )
    (rs_dir / "creation.json").write_text(creation.model_dump_json(indent=2), encoding="utf-8")
    comp_entries = [
        CompendiumEntry(
            entry_id="creature_sentinel",
            category="creature",
            title="Stone Sentinel",
            body="An animated basalt guardian protecting inner chambers.",
            tags=("construct",),
            structured_fields={"threat": "1.5"},
            citation=SourceCitation(source_name="Synthetic SRD", source_kind="json"),
            content_hash="abc123sentinel",
        ),
        CompendiumEntry(
            entry_id="item_signal_flare",
            category="item",
            title="Signal Flare",
            body="A bright flare used to illuminate distant ledges.",
            tags=("gear",),
            structured_fields={"weight": "1"},
            citation=SourceCitation(source_name="Synthetic SRD", source_kind="json"),
            content_hash="abc123flare",
        ),
    ]
    (data_dir / "rulesets" / f"{rs_id}.compendium.json").write_text(
        json.dumps([e.model_dump(mode="json") for e in comp_entries], indent=2),
        encoding="utf-8",
    )
    store = HeadlessLibraryStore(data_dir=data_dir)
    return store, rs_id


def _valid_adventure(rs_id: str, module_id: str = "custom_watchtower") -> dict[str, Any]:
    return {
        "module_id": module_id,
        "title": "The Broken Watchtower",
        "subtitle": "A custom user-authored mystery",
        "ruleset_id": rs_id,
        "opening_briefing": ["Rain sweeps the ridge above the watchtower."],
        "victory_epilogue": ["The beacon burns again."],
        "defeat_epilogue": ["Darkness takes the ridge."],
        "defeat_pool_id": "vitality",
        "start_room_id": "gatehouse",
        "flow_mode": "round_initiative",
        "campaign_structure_mode": "serialized_acts",
        "pc_name": "Kira Vance",
        "pc_archetype_id": "scout",
        "pc_background": "Ridge Cartographer",
        "pc_motivation": "Recover the missing signal log.",
        "pc_biography": "Mapped the northern peaks for a decade.",
        "starter_item_ids": ["lantern"],
        "rooms": [
            {
                "room_id": "gatehouse",
                "name": "Outer Gatehouse",
                "description": "Wind howls beneath a rusted iron arch.",
                "floor_index": 0,
                "z_stratum": "Z0",
                "exposure_type": "outdoor",
                "exits": {"north": "vault"},
                "exit_gates": {
                    "north": {
                        "required_item_id": "brass_key",
                        "locked_description": "The iron door is bolted.",
                        "unlock_description": "The brass key turns cleanly.",
                    }
                },
                "props": [
                    {
                        "prop_id": "guard_desk",
                        "name": "Guard Desk",
                        "short_description": "A splintered wooden desk.",
                        "examine_text": "Scratched initials line the top drawer.",
                        "check_action_id": "inspect",
                        "success_tier_ids": ["partial", "full"],
                        "reveals_item_id": "brass_key",
                        "one_time": True,
                    }
                ],
                "vtt_map": {
                    "scene_id": "scene_gatehouse",
                    "room_id": "gatehouse",
                    "floor_id": "floor_0",
                    "scale": {
                        "topology": "square",
                        "diagonal_metric": "chebyshev",
                        "cell_distance": 5.0,
                        "distance_unit": "ft",
                        "scale_preset": "skirmish",
                        "width_cells": 10,
                        "height_cells": 10,
                    },
                    "cell_elevations": {},
                    "difficult_cells": [],
                    "walls": [
                        {
                            "wall_id": "wall_1",
                            "x1": 0.0,
                            "y1": 0.0,
                            "x2": 5.0,
                            "y2": 0.0,
                        }
                    ],
                    "lights": [
                        {
                            "light_id": "light_1",
                            "x": 2.0,
                            "y": 2.0,
                            "bright_radius_cells": 4.0,
                            "dim_radius_cells": 6.0,
                        }
                    ],
                },
            },
            {
                "room_id": "vault",
                "name": "Beacon Vault",
                "description": "A domed room centered on a brass reflector.",
                "floor_index": 1,
                "z_stratum": "Z+1",
                "exposure_type": "indoor",
                "exits": {"south": "gatehouse"},
                "exit_gates": {},
                "props": [],
            },
        ],
        "items": [
            {
                "item_id": "lantern",
                "name": "Storm Lantern",
                "description": "Oil lantern shielded against gale winds.",
                "room_id": None,
            },
            {
                "item_id": "brass_key",
                "name": "Brass Key",
                "description": "Heavy gate key stamped with a tower crest.",
                "room_id": None,
                "hidden": True,
            },
        ],
        "npcs": [
            {
                "entity_id": "warden_ghost",
                "name": "Hollow Sentinel",
                "room_id": "vault",
                "role": "boss",
                "description": "A patrolling construct.",
                "greeting": "Halt, intruder.",
                "combat_action_id": "strike",
                "counter_action_id": "strike",
                "retaliates_on_attack": True,
                "pool_overrides": {"vitality": 14},
                "topics": [],
            }
        ],
        "languages": [{"language_id": "old_cant", "label": "Old Signal Cant"}],
        "comms_channels": [
            {
                "preset_id": "ridge_radio",
                "label": "Ridge Radio",
                "frequency_or_address": "142.4 MHz",
            }
        ],
        "clue_matrix": {
            "matrix_id": "tower_clues",
            "title": "Watchtower Mystery",
            "revelations": {
                "rev_sabotage": {
                    "revelation_id": "rev_sabotage",
                    "title": "Who cut the beacon wire",
                    "clue_sources": [
                        {
                            "source_id": "c1",
                            "kind": "room_prop",
                            "label": "Desk scratch marks",
                            "target_id": "guard_desk",
                        },
                        {
                            "source_id": "c2",
                            "kind": "item",
                            "label": "Oil residue on key",
                            "target_id": "brass_key",
                        },
                        {
                            "source_id": "c3",
                            "kind": "npc_dialogue",
                            "label": "Sentinel patrol log",
                            "target_id": "warden_ghost",
                        },
                    ],
                }
            },
        },
        "quest_graphs": [
            {
                "quest_id": "quest_beacon",
                "title": "Relight the Beacon",
                "current_stage_id": "stage_open",
                "stages": {
                    "stage_open": {
                        "stage_id": "stage_open",
                        "title": "Reach the Vault",
                        "objectives": [
                            {
                                "objective_id": "obj_vault",
                                "description": "Enter the Beacon Vault",
                                "trigger_kind": "room",
                                "trigger_target": "vault",
                                "target_poi_node_id": "vault",
                            }
                        ],
                    }
                },
            }
        ],
    }


def test_adventure_studio_crud_context_export_import_and_threat(tmp_path: Path) -> None:
    store, rs_id = _make_store(tmp_path)

    # Ruleset context exposes actions, pools, archetypes, and FTS5 compendium search
    ctx = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "adventure.ruleset_context",
            {"ruleset_id": rs_id, "compendium_query": "sentinel", "category": "creature"},
        ),
    )
    assert ctx["ruleset_id"] == rs_id
    action_ids = {a["action_id"] for a in ctx["actions"]}
    assert action_ids == {"inspect", "strike"}
    assert ctx["resource_pools"][0]["pool_id"] == "vitality"
    assert ctx["archetypes"][0]["option_id"] == "scout"
    assert len(ctx["compendium_entries"]) == 1
    assert ctx["compendium_entries"][0]["name"] == "Stone Sentinel"

    # Save valid user adventure
    adv_payload = _valid_adventure(rs_id)
    saved = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.save", {"adventure": adv_payload}),
    )
    assert saved["module_id"] == "custom_watchtower"
    assert saved["lint"]["valid"] is True
    assert saved["lint"]["diagnostics"] == []

    # List includes user adventure
    listed = cast(
        list[dict[str, Any]],
        dispatch_rpc_method(store, "adventure.list", {"ruleset_id": rs_id}),
    )
    assert any(it["module_id"] == "custom_watchtower" and it["source"] == "user" for it in listed)

    # Get user adventure and sandbox adventure
    got = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.get", {"module_id": "custom_watchtower"}),
    )
    assert got["source"] == "user"
    assert got["adventure"]["pc_name"] == "Kira Vance"

    sandbox = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.get", {"module_id": f"sandbox:{rs_id}"}),
    )
    assert sandbox["source"] == "sandbox"

    # Export and re-import under a new module_id (inside store data_dir)
    export_path = store.backups_dir / "watchtower_export.json"
    exp = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "adventure.export",
            {"module_id": "custom_watchtower", "output_path": str(export_path)},
        ),
    )
    assert Path(exp["output_path"]).is_file()

    imp = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "adventure.import",
            {"source_path": str(export_path), "module_id": "watchtower_clone"},
        ),
    )
    assert imp["module_id"] == "watchtower_clone"
    assert imp["lint"]["valid"] is True

    # Threat estimate works pre-game (no active session yet)
    threat = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "adventure.estimate_threat",
            {
                "ruleset_id": rs_id,
                "party_size": 2,
                "adversaries": [{"count": 1, "threat_rating": 1.5, "pool_value": 14}],
            },
        ),
    )
    assert threat["primary_pool"] == "vitality"
    assert "Threat tier" in threat["summary"]

    # Delete user clone
    deleted = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.delete", {"module_id": "watchtower_clone"}),
    )
    assert deleted["deleted"] == "watchtower_clone"


def test_adventure_linter_catches_reachability_softlock_refs_and_clues(tmp_path: Path) -> None:
    store, rs_id = _make_store(tmp_path)
    broken = _valid_adventure(rs_id, "broken_tower")
    # Put key behind its own locked door (soft-lock) and remove guard_desk reveal
    broken["rooms"][0]["props"][0]["reveals_item_id"] = None
    broken["items"][1]["room_id"] = "vault"
    # Add unreachable room with broken action ref and invalid vtt_map
    broken["rooms"].append(
        {
            "room_id": "secret_cellar",
            "name": "Secret Cellar",
            "description": "No exit leads here.",
            "entry_hazard_action_id": "nonexistent_spell",
            "exits": {},
            "exit_gates": {},
            "props": [],
            "vtt_map": {"bad_field": 123},
        }
    )
    # Add unknown starter item and trim clue sources to <3
    broken["starter_item_ids"].append("missing_item")
    broken["clue_matrix"]["revelations"]["rev_sabotage"]["clue_sources"] = [
        {"source_id": "only_one", "kind": "rumor", "label": "Single whisper"}
    ]

    report = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.lint", {"adventure": broken}),
    )
    assert report["valid"] is False
    codes = {d["code"] for d in report["diagnostics"]}
    assert "LOCK_SOFT_LOCK" in codes
    assert "UNREACHABLE_ROOM" in codes
    assert "UNKNOWN_ACTION_REF" in codes
    assert "UNKNOWN_ITEM_REF" in codes
    assert "CLUE_BOTTLENECK" in codes
    assert "INVALID_VTT_MAP" in codes


def test_campaign_create_custom_adventure_persistence_rbac_and_live_director(
    tmp_path: Path,
) -> None:
    store, rs_id = _make_store(tmp_path)
    adv_payload = _valid_adventure(rs_id)
    dispatch_rpc_method(store, "adventure.save", {"adventure": adv_payload})

    # RBAC: player & spectator cannot call GM-gated adventure mutations
    for role in ("player", "spectator"):
        with pytest.raises(PermissionError):
            dispatch_rpc_method(store, "adventure.save", {"adventure": adv_payload}, seat_role=role)
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store, "adventure.delete", {"module_id": "custom_watchtower"}, seat_role=role
            )
        with pytest.raises(PermissionError):
            dispatch_rpc_method(
                store,
                "adventure.import",
                {"source_path": str(store.backups_dir / "x.json")},
                seat_role=role,
            )

    # Create campaign from custom adventure
    meta = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "campaign.create",
            {
                "campaign_id": "camp_watchtower",
                "name": "Watchtower Run",
                "ruleset": rs_id,
                "adventure_id": "custom_watchtower",
            },
        ),
    )
    assert meta["adventure_id"] == "custom_watchtower"
    persisted_adv = store.campaigns_dir / "camp_watchtower" / "adventure.json"
    assert persisted_adv.is_file()

    # Boot session and confirm custom PC metadata, languages & comms channels hydrate
    store.start_session("camp_watchtower")
    rt = store.ensure_active_runtime()
    host_seat = store.lobby.seats["seat_host"]
    snap = rt.build_snapshot(seat=host_seat, policy=store.lobby.policy)
    camp_snap = cast(dict[str, Any], snap["campaign"])
    assert camp_snap["pc_background"] == "Ridge Cartographer"
    assert camp_snap["pc_motivation"] == "Recover the missing signal log."
    assert camp_snap["pc_biography"] == "Mapped the northern peaks for a decade."
    assert "old_cant" in rt.languages
    assert rt.channel_registry.resolve("ridge_radio") is not None
    assert rt.engine.state.entities["pc_lead"].name == "Kira Vance"

    # Load active session via adventure.get
    active = cast(
        dict[str, Any],
        dispatch_rpc_method(store, "adventure.get", {"from_active_session": True}),
    )
    assert active["source"] == "active_session"
    assert active["adventure"]["module_id"] == "custom_watchtower"

    # Live save & apply updates active session rooms/adventure
    updated = dict(adv_payload)
    updated["title"] = "The Broken Watchtower (Revised)"
    saved_live = cast(
        dict[str, Any],
        dispatch_rpc_method(
            store,
            "adventure.save",
            {"adventure": updated, "apply_to_active_session": True},
        ),
    )
    assert saved_live["applied_to_active_session"] is True
    assert rt.engine.adventure.title == "The Broken Watchtower (Revised)"

    # Multi-revelation 3-Clue Matrix & branching quest graph live director actions
    matrix_after = cast(
        dict[str, Any],
        rt.handle_director_action(
            "clue_upsert_revelation",
            {
                "revelation_id": "rev_motive",
                "title": "The Saboteur's Motive",
                "grants_flag": "f_m",
            },
            seat_id="seat_host",
            seat_role="gm",
        ),
    )
    assert "rev_motive" in matrix_after["revelations"]
    matrix_after2 = cast(
        dict[str, Any],
        rt.handle_director_action(
            "clue_add_source",
            {
                "revelation_id": "rev_motive",
                "source_id": "src_letter",
                "kind": "handout",
                "label": "Burned letter",
                "target_id": "handout_1",
                "grants_flag": "found_letter",
            },
            seat_id="seat_host",
            seat_role="gm",
        ),
    )
    motive_src = matrix_after2["revelations"]["rev_motive"]["clue_sources"][0]
    assert motive_src["target_id"] == "handout_1"
    assert motive_src["grants_flag"] == "found_letter"

    qg_after = cast(
        dict[str, Any],
        rt.handle_director_action(
            "quest_graph_upsert",
            {
                "quest_graph": {
                    "quest_id": "quest_alt",
                    "title": "Confront the Guild",
                    "current_stage_id": "s1",
                    "stages": {
                        "s1": {
                            "stage_id": "s1",
                            "title": "Enter Hall",
                            "objectives": [],
                        }
                    },
                }
            },
            seat_id="seat_host",
            seat_role="gm",
        ),
    )
    assert qg_after["quest_id"] == "quest_alt"
    assert "quest_alt" in rt.quests

    # Persistence reload from disk restores custom adventure.json
    reloaded = store._load_engine_from_disk("camp_watchtower")
    assert reloaded.adventure.module_id == "custom_watchtower"
    assert reloaded.adventure.title == "The Broken Watchtower (Revised)"
    assert reloaded.adventure.pc_name == "Kira Vance"
