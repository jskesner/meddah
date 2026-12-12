"""Zero-LLM scheduled multi-layer atmospheric & sensory MUD ticker."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict

from app.ruleset_vm.module_registry import MeddahModuleManifest, ModuleProvides
from app.ruleset_vm.rng import DeterministicRngStream
from app.world_gen.contracts import (
    AmbientEntrySpec,
    AmbientFrequencyPreset,
    AmbientProfile,
    AmbientTickResult,
    ChronologySnapshot,
    WorldEdge,
    WorldNode,
)

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="ambient_ticker",
    spec_section="1.7.3",
    label="Deterministic Atmospheric & Sensory MUD Ticker",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("ambient",),
        ui_panels=("AmbientFrequencySelector",),
        schema_blocks=("AmbientEntrySpec", "AmbientTickResult"),
    ),
    scope="player_local",
    ai_dependency="none",
)

_INTERVAL_BOUNDS: dict[AmbientProfile, tuple[int, int]] = {
    "high_activity": (35, 75),
    "moderate": (60, 140),
    "quiet": (120, 240),
}

_PRESET_MULTIPLIER: dict[AmbientFrequencyPreset, float] = {
    "frequent": 0.6,
    "normal": 1.0,
    "rare": 2.0,
    "off": 0.0,
}

_TOKEN_PATTERN = re.compile(r"\{([a-zA-Z0-9_]+)\}")


class NeighborBleedSource(BaseModel):
    """Adjacent unsealed room and exit context for 1-hop sensory bleed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge: WorldEdge
    neighbor_node: WorldNode
    bleed_entries: tuple[AmbientEntrySpec, ...] = ()


class AmbientTickContext(BaseModel):
    """Authoritative room, sky, neighbor, entity & suppression state for one ambient tick."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    room: WorldNode
    chronology: ChronologySnapshot
    neighbors: tuple[NeighborBleedSource, ...] = ()
    present_npc_names: tuple[str, ...] = ()
    present_companion_names: tuple[str, ...] = ()
    entity_idle_entries: tuple[AmbientEntrySpec, ...] = ()
    in_combat: bool = False
    allow_combat_ambient: bool = False
    ai_streaming: bool = False
    tts_speaking: bool = False
    seconds_since_user_typing: float = 10.0
    preset: AmbientFrequencyPreset = "normal"


def _interpolate_tokens(template: str, variables: Mapping[str, str]) -> str:
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return variables.get(key, match.group(0))

    return _TOKEN_PATTERN.sub(_replace, template)


def _entry_matches_context(entry: AmbientEntrySpec, ctx: AmbientTickContext) -> bool:
    if entry.allowed_time_bands and ctx.chronology.time_band not in entry.allowed_time_bands:
        return False
    if entry.allowed_seasons and ctx.chronology.season_id not in entry.allowed_seasons:
        return False
    if entry.allowed_weather and ctx.chronology.weather_state not in entry.allowed_weather:
        return False
    if entry.allowed_exposures and ctx.room.exposure_type not in entry.allowed_exposures:
        return False
    if entry.allowed_z_strata and ctx.room.world_z_stratum not in entry.allowed_z_strata:
        return False
    if entry.required_tags and not set(entry.required_tags).issubset(set(ctx.room.tags)):
        return False
    if entry.pool == "weather_season" and ctx.room.exposure_type == "deep_indoor":
        return False
    return not (
        entry.pool == "entity_idle" and not (ctx.present_npc_names or ctx.present_companion_names)
    )


class AmbientTickerEngine:
    """Schedules jittered sensory ticks across 5 pools with AFK cap & LRU-10 dedup."""

    def __init__(
        self,
        *,
        seed: str = "ambient_seed",
        max_idle_consecutive_ticks: int = 3,
        lru_capacity: int = 10,
    ) -> None:
        self._seed = seed
        self._max_idle = max_idle_consecutive_ticks
        self._lru_capacity = lru_capacity
        self._streams: dict[str, DeterministicRngStream] = {}
        self._recent_ids: dict[str, deque[str]] = {}
        self._idle_counts: dict[str, int] = {}

    def _stream(self, room_id: str) -> DeterministicRngStream:
        stream = self._streams.get(room_id)
        if stream is None:
            stream = DeterministicRngStream(self._seed, f"ambient:{room_id}")
            self._streams[room_id] = stream
        return stream

    def record_player_activity(self, room_id: str) -> None:
        """Reset consecutive unprompted tick counter whenever a seat acts or types."""
        self._idle_counts[room_id] = 0

    def next_interval_seconds(
        self,
        room_id: str,
        profile: AmbientProfile,
        preset: AmbientFrequencyPreset,
    ) -> int:
        """Compute deterministic jittered interval scaled by client frequency preset."""
        if preset == "off":
            return 0
        low, high = _INTERVAL_BOUNDS[profile]
        base_sec = self._stream(room_id).randint(low, high)
        return max(1, round(base_sec * _PRESET_MULTIPLIER[preset]))

    def _collect_candidates(
        self,
        ctx: AmbientTickContext,
        world_pools: Mapping[str, Sequence[AmbientEntrySpec]],
        overlay_entries: Sequence[AmbientEntrySpec],
    ) -> list[tuple[AmbientEntrySpec, dict[str, str]]]:
        base_vars = {
            "room_name": ctx.room.name,
            "weather_noun": ctx.chronology.weather_state,
            "season_name": ctx.chronology.season_name,
            "npc_name": ctx.present_npc_names[0] if ctx.present_npc_names else "someone nearby",
            "companion_name": (
                ctx.present_companion_names[0] if ctx.present_companion_names else "your companion"
            ),
            "active_merchant_name": (
                ctx.present_npc_names[0] if ctx.present_npc_names else "a street vendor"
            ),
            "neighbor_exit": "",
            "neighbor_name": "",
        }
        candidates: list[tuple[AmbientEntrySpec, dict[str, str]]] = []
        room_entries = tuple(world_pools.get(ctx.room.node_id, ()))
        global_entries = (
            *world_pools.get("__global__", ()),
            *world_pools.get(ctx.room.world_z_stratum, ()),
        )
        for entry in (*room_entries, *global_entries, *overlay_entries, *ctx.entity_idle_entries):
            if _entry_matches_context(entry, ctx):
                candidates.append((entry, dict(base_vars)))

        for nb in ctx.neighbors:
            if nb.edge.locked or not nb.edge.acoustic_bleed:
                continue
            nb_vars = dict(base_vars)
            nb_vars["neighbor_exit"] = nb.edge.direction_label
            nb_vars["neighbor_name"] = nb.neighbor_node.name
            for entry in nb.bleed_entries:
                if entry.pool == "neighbor_bleed" and _entry_matches_context(entry, ctx):
                    candidates.append((entry, nb_vars))
        return candidates

    def tick(
        self,
        ctx: AmbientTickContext,
        *,
        world_pools: Mapping[str, Sequence[AmbientEntrySpec]] | None = None,
        overlay_entries: Sequence[AmbientEntrySpec] = (),
    ) -> AmbientTickResult:
        """Evaluate suppressions, filter 5 pools, avoid LRU repeats & interpolate safely."""
        room_id = ctx.room.node_id
        next_sec = self.next_interval_seconds(room_id, ctx.room.ambient_profile, ctx.preset)

        if ctx.preset == "off":
            return AmbientTickResult(
                emitted=False,
                suppression_reason="preset_off",
                next_interval_seconds=next_sec,
            )
        if ctx.in_combat and not ctx.allow_combat_ambient:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="in_combat",
                next_interval_seconds=next_sec,
            )
        if ctx.ai_streaming:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="ai_streaming",
                next_interval_seconds=next_sec,
            )
        if ctx.tts_speaking:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="tts_speaking",
                next_interval_seconds=next_sec,
            )
        if ctx.seconds_since_user_typing < 5.0:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="user_typing",
                next_interval_seconds=next_sec,
            )

        idle_cnt = self._idle_counts.get(room_id, 0)
        if idle_cnt >= self._max_idle:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="afk_idle_cap",
                next_interval_seconds=next_sec,
            )

        candidates = self._collect_candidates(ctx, world_pools or {}, overlay_entries)
        if not candidates:
            return AmbientTickResult(
                emitted=False,
                suppression_reason="no_eligible_entries",
                next_interval_seconds=next_sec,
            )

        recent = self._recent_ids.setdefault(room_id, deque(maxlen=self._lru_capacity))
        fresh = [pair for pair in candidates if pair[0].entry_id not in recent]
        pool = fresh or candidates
        total_weight = sum(entry.weight for entry, _ in pool)
        roll = self._stream(room_id).randint(1, total_weight)
        acc = 0
        chosen_entry, chosen_vars = pool[-1]
        for entry, vmap in pool:
            acc += entry.weight
            if roll <= acc:
                chosen_entry, chosen_vars = entry, vmap
                break

        recent.append(chosen_entry.entry_id)
        self._idle_counts[room_id] = idle_cnt + 1
        rendered = _interpolate_tokens(chosen_entry.text, chosen_vars)
        return AmbientTickResult(
            emitted=True,
            entry_id=chosen_entry.entry_id,
            pool=chosen_entry.pool,
            rendered_text=rendered,
            next_interval_seconds=next_sec,
        )
