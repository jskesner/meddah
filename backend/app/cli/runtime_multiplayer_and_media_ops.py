"""Modular Phase 5 runtime helpers for multiplayer split-party & progressive media."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, cast

from app.cli.gpu_and_service import run_gpu_check
from app.media import (
    AudioBusKind,
    AudioMoodTag,
    GpuBackendKind,
    GpuInventorySpec,
    MediaCacheRecord,
    PortraitSpec,
    SceneCardSpec,
    TtsBackendKind,
)
from app.multiplayer import RoomLocationTag, SeatRecord
from app.ruleset_vm import (
    DEFAULT_BODY_LOCATIONS,
    DEFAULT_WEARABLE_LAYERS,
    EntityState,
    InventoryGraphState,
    ScalarValue,
    SeatRole,
)
from app.ruleset_vm.vm import VmEvent

if TYPE_CHECKING:
    from app.cli.session_runtime import SessionRuntime

_VALID_TTS_BACKENDS: frozenset[str] = frozenset(
    {
        "piper_cpu",
        "kokoro_low_vram",
        "os_web_speech",
        "retro_mud_blip",
        "silent_subtitle",
        "cloud_api",
    }
)
_VALID_AUDIO_MOODS: frozenset[str] = frozenset(
    {
        "exploration",
        "tavern",
        "stealth_tension",
        "combat_skirmish",
        "combat_boss",
        "victory_stinger",
        "camp_rest",
        "mystery",
        "silence",
    }
)
_VALID_AUDIO_BUSES: frozenset[str] = frozenset({"music", "ambience", "sfx", "voice_tts"})


def build_live_gpu_inventory() -> GpuInventorySpec:
    """Populate GpuInventorySpec from live host hardware probes with safe CPU fallback."""
    try:
        report = run_gpu_check()
        backend: GpuBackendKind = (
            "cuda"
            if report.vendor == "nvidia"
            else (
                "rocm"
                if report.vendor == "amd"
                else ("vulkan" if report.vendor == "intel" else "none")
            )
        )
        return GpuInventorySpec(
            gpu_count=len(report.gpu_names),
            vram_gb=report.vram_gb_estimate or 0.0,
            backend=backend,
            cpu_cores=max(1, os.cpu_count() or 4),
        )
    except Exception:
        return GpuInventorySpec(cpu_cores=max(1, os.cpu_count() or 4))


def sync_split_party_rooms(rt: SessionRuntime) -> None:
    """Register and synchronize per-room SceneStates & entities in SplitPartyEngine."""
    rt.split_party_engine.world_elapsed_seconds = max(
        rt.split_party_engine.world_elapsed_seconds,
        rt.engine.state.elapsed_world_seconds,
    )
    for room_id, room_spec in rt.engine.rooms.items():
        room_entities = {
            eid: ent
            for eid, ent in rt.engine.state.entities.items()
            if eid.startswith("__")
            or rt.engine.entity_rooms.get(eid, rt.engine.adventure.start_room_id) == room_id
        }
        loc = RoomLocationTag(
            room_id=room_id,
            floor_id=f"floor_{room_spec.floor_index}",
            z_stratum=int(room_spec.floor_index),
        )
        room_state = rt.engine.state.model_copy(
            update={
                "scene_id": room_id,
                "entities": room_entities,
            }
        )
        existing = rt.split_party_engine.rooms.get(room_id)
        if existing is None:
            rt.split_party_engine.register_room(room_id, room_state, location=loc)
        else:
            existing.location = loc
            existing.state = room_state

    # Sync seat room_id bindings to their primary controlled entity's current room.
    for seat_id, seat in list(rt.lobby.seats.items()):
        for eid in seat.controlled_entity_ids:
            rm = rt.engine.entity_rooms.get(eid)
            if rm and rm != seat.room_id:
                rt.lobby.seats[seat_id] = seat.model_copy(update={"room_id": rm})
                break


def resolve_seat_actor_entity_id(
    rt: SessionRuntime,
    seat_id: str,
    seat_role: SeatRole,
) -> str:
    """Resolve the authoritative controlled entity_id for a seat cleanly."""
    if seat_role in {"host", "gm", "co_gm"} or seat_id == "seat_host":
        return rt.engine.active_entity_id
    seat = rt.lobby.seats.get(seat_id)
    if seat is not None:
        for eid in seat.controlled_entity_ids:
            if eid in rt.engine.state.entities:
                return eid
    return rt.engine.active_entity_id


def bind_or_spawn_seat_entity(
    rt: SessionRuntime,
    seat_id: str,
    *,
    entity_id: str | None = None,
    entity_name: str | None = None,
    room_id: str | None = None,
) -> dict[str, object]:
    """Bind a multiplayer seat to an existing entity or spawn an isolated per-seat PC."""
    target_room = (
        room_id
        if room_id and room_id in rt.engine.rooms
        else rt.engine.entity_rooms.get(
            rt.engine.active_entity_id,
            rt.engine.adventure.start_room_id,
        )
    )
    candidate_eid = (entity_id or "").strip()
    if candidate_eid and candidate_eid in rt.engine.state.entities:
        target_eid = candidate_eid
        if room_id and room_id in rt.engine.rooms:
            rt.engine.entity_rooms[target_eid] = target_room
        else:
            target_room = rt.engine.entity_rooms.get(target_eid, target_room)
    else:
        slug_base = "".join(
            ch.lower() if ch.isalnum() else "_" for ch in (entity_id or seat_id or "player")
        ).strip("_")
        target_eid = slug_base or f"pc_{len(rt.engine.state.entities) + 1}"
        while target_eid in rt.engine.state.entities:
            target_eid = f"{target_eid}_pc"

        seat_rec = rt.lobby.seats.get(seat_id)
        display_name = (
            (entity_name or "").strip()
            or (seat_rec.display_name if seat_rec is not None else "")
            or f"Traveler ({seat_id})"
        )
        base_props: dict[str, ScalarValue] = {
            pid: prop.default_value
            for pid, prop in rt.engine.ruleset.properties.items()
            if prop.formula is None
        }
        pools: dict[str, int] = {}
        for pool_id, pool_spec in rt.engine.ruleset.resource_pools.items():
            if isinstance(pool_spec.default_current, int) and not isinstance(
                pool_spec.default_current, bool
            ):
                pools[pool_id] = pool_spec.default_current
            else:
                pools[pool_id] = 10
        new_ent = EntityState(
            entity_id=target_eid,
            name=display_name,
            is_player_controlled=True,
            tags=("player_pc", f"seat:{seat_id}"),
            base_properties=base_props,
            pools=pools,
        )
        rt.engine._apply_new_event(
            VmEvent(
                event_id=rt.engine._next_event_id(),
                event_type="ENTITY_SPAWNED",
                actor_id="gm",
                payload={"entity": new_ent.model_dump(mode="json")},
            )
        )
        if target_eid not in rt.engine.state.entity_inventories:
            inv_cfg = rt.engine.ruleset.inventory_config
            init_inv = (
                InventoryGraphState(
                    attachment_nodes=inv_cfg.attachment_nodes
                    or InventoryGraphState().attachment_nodes,
                    layer_order=inv_cfg.layer_order or DEFAULT_WEARABLE_LAYERS,
                    body_locations=inv_cfg.body_locations or DEFAULT_BODY_LOCATIONS,
                )
                if inv_cfg is not None
                else InventoryGraphState()
            )
            next_invs = dict(rt.engine.state.entity_inventories)
            next_invs[target_eid] = init_inv
            rt.engine.state = rt.engine.state.model_copy(update={"entity_inventories": next_invs})
            rt.engine.initial_state = rt.engine.initial_state.model_copy(
                update={
                    "entity_inventories": {
                        **rt.engine.initial_state.entity_inventories,
                        target_eid: init_inv,
                    }
                }
            )
        rt.engine.entity_rooms[target_eid] = target_room

    existing_seat = rt.lobby.seats.get(seat_id)
    if existing_seat is not None:
        rt.lobby.seats[seat_id] = existing_seat.model_copy(
            update={
                "controlled_entity_ids": (target_eid,),
                "room_id": target_room,
                "connected": True,
            }
        )
    else:
        rt.lobby.seats[seat_id] = SeatRecord(
            seat_id=seat_id,
            display_name=(entity_name or seat_id),
            seat_role="player",
            controlled_entity_ids=(target_eid,),
            room_id=target_room,
            connected=True,
        )

    sync_split_party_rooms(rt)
    rt.sync_event_store()
    rt._sync_room_maps_with_engine()
    return {
        "seat_id": seat_id,
        "entity_id": target_eid,
        "room_id": target_room,
        **serialize_multiplayer_status(rt),
    }


def serialize_multiplayer_status(
    rt: SessionRuntime,
    *,
    is_gm_view: bool = True,
    viewer_room_id: str | None = None,
    viewer_seat_id: str | None = None,
) -> dict[str, object]:
    """Serialize live split-party room queues, seat bindings & disconnect handoffs."""
    sync_split_party_rooms(rt)
    seats_by_room: dict[str, list[str]] = {}
    seat_bindings: dict[str, dict[str, object]] = {}
    for sid, seat in rt.lobby.seats.items():
        rm_id = seat.room_id
        if not rm_id and seat.controlled_entity_ids:
            rm_id = rt.engine.entity_rooms.get(seat.controlled_entity_ids[0])
        if rm_id:
            seats_by_room.setdefault(rm_id, []).append(sid)
        if (
            not is_gm_view
            and viewer_room_id
            and rm_id
            and rm_id != viewer_room_id
            and sid != viewer_seat_id
        ):
            continue
        seat_bindings[sid] = {
            "seat_id": sid,
            "seat_role": seat.seat_role,
            "controlled_entity_ids": list(seat.controlled_entity_ids),
            "room_id": rm_id,
            "connected": seat.connected,
        }

    split_rooms = {
        rm_id: {
            "room_id": rm_id,
            "floor_id": queue.location.floor_id,
            "entity_ids": sorted(eid for eid in queue.state.entities if not eid.startswith("__")),
            "seat_ids": sorted(seats_by_room.get(rm_id, [])),
            "log_count": len(queue.room_log),
        }
        for rm_id, queue in rt.split_party_engine.rooms.items()
        if is_gm_view or (viewer_room_id is not None and rm_id == viewer_room_id)
    }
    return {
        "split_party_rooms": split_rooms,
        "seat_bindings": seat_bindings,
        "handoffs": (
            [h.model_dump(mode="json") for h in rt.split_party_engine.handoffs.values()]
            if is_gm_view
            else [
                h.model_dump(mode="json")
                for h in rt.split_party_engine.handoffs.values()
                if viewer_seat_id is not None and h.seat_id == viewer_seat_id
            ]
        ),
    }


def _spec_fingerprint(prefix: str, payload: str, safety_digest: str) -> str:
    raw = f"{prefix}:{safety_digest}:{payload}".encode()
    return hashlib.sha256(raw).hexdigest()


def _contract_digest(rt: SessionRuntime) -> str:
    return hashlib.sha256(rt.safety_contract.model_dump_json().encode("utf-8")).hexdigest()[:16]


def render_cached_portrait_svg(
    rt: SessionRuntime,
    spec: PortraitSpec,
) -> tuple[str, MediaCacheRecord]:
    """Generate and memoize portrait SVG via ImageService + ContentAddressedMediaCache."""
    fp = _spec_fingerprint("portrait", spec.model_dump_json(), _contract_digest(rt))
    cached_rec = rt._media_spec_records.get(fp)
    if cached_rec is not None:
        blob = rt.media_cache.get_bytes(cached_rec.sha256_hex)
        if blob is not None:
            return blob.decode("utf-8"), cached_rec

    rec = rt.image_service.generate_portrait(spec)
    rt._media_spec_records[fp] = rec
    blob = rt.media_cache.get_bytes(rec.sha256_hex)
    svg_text = blob.decode("utf-8") if blob is not None else ""
    return svg_text, rec


def render_cached_scene_card_svg(
    rt: SessionRuntime,
    spec: SceneCardSpec,
) -> tuple[str, MediaCacheRecord]:
    """Generate and memoize scene card SVG via ImageService + ContentAddressedMediaCache."""
    fp = _spec_fingerprint("scene_card", spec.model_dump_json(), _contract_digest(rt))
    cached_rec = rt._media_spec_records.get(fp)
    if cached_rec is not None:
        blob = rt.media_cache.get_bytes(cached_rec.sha256_hex)
        if blob is not None:
            return blob.decode("utf-8"), cached_rec

    rec = rt.image_service.generate_scene_card(spec)
    rt._media_spec_records[fp] = rec
    blob = rt.media_cache.get_bytes(rec.sha256_hex)
    svg_text = blob.decode("utf-8") if blob is not None else ""
    return svg_text, rec


def render_cached_heraldry_svgs(rt: SessionRuntime) -> dict[str, str]:
    """Generate and memoize faction heraldry SVGs via ImageService + cache."""
    world_now = rt.world_overlay.materialize_world()
    factions: dict[str, str] = {}
    for clk in world_now.faction_clocks.values():
        factions.setdefault(clk.faction_id, clk.label)
    for fid in rt.faction_dispositions:
        factions.setdefault(fid, fid.replace("_", " ").title())
    out: dict[str, str] = {}
    digest = _contract_digest(rt)
    for fid, fac_name in sorted(factions.items()):
        fp = _spec_fingerprint(
            "heraldry", f"{fid}:{fac_name}:{rt.engine.campaign.scene_seed}", digest
        )
        cached_rec = rt._media_spec_records.get(fp)
        if cached_rec is not None:
            blob = rt.media_cache.get_bytes(cached_rec.sha256_hex)
            if blob is not None:
                out[fid] = blob.decode("utf-8")
                continue
        rec = rt.image_service.generate_heraldry(
            fid,
            fac_name,
            seed=rt.engine.campaign.scene_seed,
        )
        rt._media_spec_records[fp] = rec
        blob = rt.media_cache.get_bytes(rec.sha256_hex)
        if blob is not None:
            out[fid] = blob.decode("utf-8")
    return out


def synthesize_turn_tts_and_mood(
    rt: SessionRuntime,
    text: str,
    *,
    speaker_name: str,
    turn_category: str,
) -> None:
    """Synthesize non-blocking TTS cues and update Auto-DJ AudioDirector mood on turns."""
    default_speaker = (
        speaker_name.strip().lower().replace(" ", "_") if speaker_name.strip() else "narrator"
    )
    if text.strip():
        rt.last_tts_result = rt.tts_service.synthesize_utterance(
            text,
            default_speaker_id=default_speaker or "narrator",
            preferred_backend=rt.tts_preferred_backend,
            silent_subtitles=rt.tts_silent_subtitles,
        )

    if rt.active_xcard_pause is not None and bool(rt.active_xcard_pause.get("paused")):
        return

    target_mood: AudioMoodTag = "exploration"
    if rt.engine.adventure_outcome == "victory":
        target_mood = "victory_stinger"
    elif rt.engine.adventure_outcome == "defeat":
        target_mood = "stealth_tension"
    elif rt.engine.state.flow.mode == "round_initiative" or turn_category == "combat":
        target_mood = "combat_skirmish"
    elif turn_category in {"investigate", "inspect", "search"}:
        target_mood = "mystery"
    elif turn_category == "rest":
        target_mood = "camp_rest"

    if rt.audio_director.current_mood != target_mood:
        rt.last_audio_cue = rt.audio_director.transition_mood(target_mood)


def handle_media_action(
    rt: SessionRuntime,
    action: str,
    params: Mapping[str, object],
    *,
    seat_id: str = "seat_host",
    seat_role: SeatRole = "player",
) -> dict[str, object]:
    """Dispatch progressive image, TTS & AudioDirector controls cleanly (per-seat prefs)."""
    is_gm = seat_role in {"host", "gm", "co_gm", "host_player"}
    seat_prefs = rt._seat_media_prefs.setdefault(seat_id, {})

    if action == "status":
        return {
            "gpu_inventory": rt.gpu_inventory.model_dump(mode="json"),
            "audio_cue": rt.last_audio_cue.model_dump(mode="json"),
            "tts_backend": seat_prefs.get("tts_backend", rt.tts_preferred_backend),
            "silent_subtitles": bool(seat_prefs.get("silent_subtitles", rt.tts_silent_subtitles)),
            "bus_prefs": dict(cast(Mapping[str, object], seat_prefs.get("bus_prefs", {}))),
            "last_tts": rt.last_tts_result.model_dump(mode="json") if rt.last_tts_result else None,
            "cache_asset_count": len(rt.media_cache.records),
            "cache_bytes_written": rt.media_cache.bytes_written,
        }

    if action == "synthesize_tts":
        text = str(params.get("text") or "").strip()
        if not text:
            raise ValueError("synthesize_tts requires non-empty 'text'.")
        pref_backend = seat_prefs.get("tts_backend", rt.tts_preferred_backend)
        eff_backend = (
            cast(TtsBackendKind, pref_backend)
            if isinstance(pref_backend, str) and pref_backend in _VALID_TTS_BACKENDS
            else None
        )
        eff_silent = bool(
            params.get(
                "silent_subtitles",
                seat_prefs.get("silent_subtitles", rt.tts_silent_subtitles),
            )
        )
        res = rt.tts_service.synthesize_utterance(
            text,
            default_speaker_id=str(params.get("speaker_id") or "narrator"),
            preferred_backend=eff_backend,
            silent_subtitles=eff_silent,
        )
        rt._seat_last_tts[seat_id] = res
        if is_gm:
            rt.last_tts_result = res
        return {"tts": res.model_dump(mode="json")}

    if action == "set_tts_mode":
        backend_raw = params.get("backend")
        chosen_backend: TtsBackendKind | None = None
        if isinstance(backend_raw, str) and backend_raw in _VALID_TTS_BACKENDS:
            chosen_backend = cast(TtsBackendKind, backend_raw)
        seat_prefs["tts_backend"] = chosen_backend
        if "silent_subtitles" in params:
            seat_prefs["silent_subtitles"] = bool(params["silent_subtitles"])
        if is_gm:
            rt.tts_preferred_backend = chosen_backend
            if "silent_subtitles" in params:
                rt.tts_silent_subtitles = bool(params["silent_subtitles"])
        return {
            "seat_id": seat_id,
            "tts_backend": seat_prefs.get("tts_backend"),
            "silent_subtitles": bool(seat_prefs.get("silent_subtitles", rt.tts_silent_subtitles)),
        }

    if action == "set_audio_bus":
        bus_raw = str(params.get("bus", "music"))
        if bus_raw not in _VALID_AUDIO_BUSES:
            raise ValueError(f"Unknown audio bus '{bus_raw}'.")
        bus = cast(AudioBusKind, bus_raw)
        raw_buses = seat_prefs.get("bus_prefs")
        bus_prefs = (
            dict(cast(Mapping[str, dict[str, object]], raw_buses))
            if isinstance(raw_buses, Mapping)
            else {}
        )
        entry = dict(bus_prefs.get(bus, {}))
        if "volume_db" in params and params["volume_db"] is not None:
            vol = float(str(params["volume_db"]))
            entry["volume_db"] = vol
            if is_gm:
                rt.audio_director.set_bus_volume(bus, vol)
        if "muted" in params:
            muted_val = bool(params["muted"])
            entry["muted"] = muted_val
            if is_gm:
                rt.audio_director.set_bus_muted(bus, muted_val)
        bus_prefs[bus] = entry
        seat_prefs["bus_prefs"] = bus_prefs
        if is_gm:
            rt.last_audio_cue = rt.audio_director.transition_mood(
                rt.audio_director.current_mood,
                crossfade_ms=0,
                force=True,
            )
        return {
            "seat_id": seat_id,
            "bus_prefs": bus_prefs,
            "audio_cue": rt.last_audio_cue.model_dump(mode="json"),
        }

    if action == "transition_mood":
        if not is_gm:
            raise PermissionError("Transitioning scene audio mood requires Host/GM permission.")
        mood_raw = str(params.get("mood", "exploration"))
        if mood_raw not in _VALID_AUDIO_MOODS:
            raise ValueError(f"Unknown audio mood '{mood_raw}'.")
        mood = cast(AudioMoodTag, mood_raw)
        rt.last_audio_cue = rt.audio_director.transition_mood(mood, force=True)
        return {"audio_cue": rt.last_audio_cue.model_dump(mode="json")}

    if action == "dramatic_silence":
        if not is_gm:
            raise PermissionError("Dramatic silence requires Host/GM permission.")
        rt.last_audio_cue = rt.audio_director.dramatic_cut_to_silence()
        return {"audio_cue": rt.last_audio_cue.model_dump(mode="json")}

    if action == "generate_heraldry":
        if not is_gm:
            raise PermissionError("Generating faction heraldry requires Host/GM permission.")
        heraldry = render_cached_heraldry_svgs(rt)
        return {"heraldry_svgs": heraldry}

    raise KeyError(f"Unknown media action '{action}'.")
