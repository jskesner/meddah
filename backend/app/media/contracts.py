"""Multimodal media, GPU resource coordination, TTS, and 4-bus AudioDirector contracts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

HardwareTier = Literal["tier_a", "tier_b_lite", "tier_b", "tier_c"]
GpuBackendKind = Literal["none", "cuda", "rocm", "vulkan", "metal"]
ImageBackendKind = Literal["procedural_svg", "comfyui_on_demand", "cloud_api"]
TtsBackendKind = Literal[
    "piper_cpu",
    "kokoro_low_vram",
    "os_web_speech",
    "retro_mud_blip",
    "silent_subtitle",
    "cloud_api",
]
AudioBusKind = Literal["music", "ambience", "sfx", "voice_tts"]
AudioMoodTag = Literal[
    "exploration",
    "tavern",
    "stealth_tension",
    "combat_skirmish",
    "combat_boss",
    "victory_stinger",
    "camp_rest",
    "mystery",
    "silence",
]
VitalityVisualState = Literal["healthy", "bloodied", "critical", "dead"]
TimeOfDayLighting = Literal["dawn", "day", "dusk", "night", "deep_indoor"]
MediaAssetKind = Literal[
    "portrait_svg",
    "heraldry_svg",
    "scene_card_svg",
    "image_raster",
    "tts_audio",
    "blip_cue",
]
MediaAssetStatus = Literal["ready", "generating", "fallback", "blocked_by_safety"]


class PromptSafetyOutcome(Protocol):
    """Structural protocol connecting media prompt checks without Layer-3 sibling imports."""

    @property
    def allowed(self) -> bool: ...

    @property
    def output_text(self) -> str: ...


PromptSafetyFilter = Callable[[str], PromptSafetyOutcome]


class GpuInventorySpec(BaseModel):
    """Detected hardware compute & VRAM inventory used by GpuResourceCoordinator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    gpu_count: int = Field(default=0, ge=0)
    vram_gb: float = Field(default=0.0, ge=0.0)
    backend: GpuBackendKind = "none"
    llm_vram_reserved_gb: float = Field(default=0.0, ge=0.0)
    cpu_cores: int = Field(default=4, ge=1)


class GpuAllocationPlan(BaseModel):
    """Deterministic hardware tier & VRAM scheduling policy keeping Tier B LLM hot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hardware_tier: HardwareTier
    llm_hot_in_vram: bool
    default_image_backend: ImageBackendKind
    default_tts_backend: TtsBackendKind
    comfyui_mode: Literal["disabled", "on_demand_only", "dedicated_gpu"]
    allow_concurrent_image_and_llm: bool
    estimated_tts_vram_mb: int = Field(ge=0)
    rationale: str = Field(min_length=1)


class MediaBudgetPolicy(BaseModel):
    """Per-session storage size & API cost caps for content-addressed media caching (ADR-0062)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_session_bytes: int = Field(default=64 * 1024 * 1024, ge=0)
    max_session_cost_usd: float = Field(default=2.0, ge=0.0)
    allow_external_providers: bool = False
    placeholder_while_generating: bool = True


class MediaCacheRecord(BaseModel):
    """Content-addressed media entry persisted inside campaign assets without secrets."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    asset_id: str = Field(min_length=1)
    sha256_hex: str = Field(min_length=1)
    kind: MediaAssetKind
    mime_type: str = Field(min_length=1)
    byte_size: int = Field(ge=0)
    cache_path: str | None = None
    status: MediaAssetStatus = "ready"
    provider_used: str = Field(min_length=1)
    safety_rewritten: bool = False


class PortraitSpec(BaseModel):
    """Input descriptor for deterministic procedural layered SVG portrait synthesis."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    archetype_tag: str = "wanderer"
    faction_tag: str = "neutral"
    vitality_state: VitalityVisualState = "healthy"
    condition_tags: tuple[str, ...] = ()
    accent_color: str | None = None
    seed: str = "meddah"


class SceneCardSpec(BaseModel):
    """Input descriptor for biome/season/time-of-day atmospheric scene cards."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scene_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    biome: str = "stone_crypt"
    season: str = "autumn"
    time_of_day: TimeOfDayLighting = "dusk"
    weather: str = "clear"
    prompt_override: str | None = None
    seed: str = "meddah"


class VoiceProfile(BaseModel):
    """Speaker voice parameters used by Piper/Kokoro, Web Speech, and Retro MUD Blip synth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    profile_id: str = Field(min_length=1)
    speaker_id: str = Field(min_length=1)
    voice_name: str = "narrator"
    pitch_semitones: float = Field(default=0.0, ge=-12.0, le=12.0)
    rate: float = Field(default=1.0, ge=0.5, le=2.0)
    blip_base_hz: int = Field(default=320, ge=80, le=2000)
    preferred_backend: TtsBackendKind = "piper_cpu"


class ParsedSpeechSegment(BaseModel):
    """Separated narration beat or quoted speaker dialogue with parenthetical delivery tone."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    segment_index: int = Field(ge=0)
    speaker_id: str = Field(min_length=1)
    is_dialogue: bool
    tone: str | None = None
    text: str
    voice_profile_id: str = Field(min_length=1)


class TtsSynthesisResult(BaseModel):
    """Non-blocking TTS synthesis output with per-speaker cues and fallback metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    segments: tuple[ParsedSpeechSegment, ...] = ()
    backend_used: TtsBackendKind
    active_speaker_ids: tuple[str, ...] = ()
    audio_cues: tuple[dict[str, object], ...] = ()
    safety_blocked: bool = False
    byte_size: int = Field(default=0, ge=0)


class AudioBusState(BaseModel):
    """Independent mixer state for one of the 4 client AudioDirector buses."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bus: AudioBusKind
    volume_db: float = Field(default=0.0, ge=-60.0, le=6.0)
    ducking_db: float = Field(default=0.0, ge=-24.0, le=0.0)
    muted: bool = False
    active_track_id: str | None = None


class AudioDirectorCue(BaseModel):
    """Deterministic 4-bus mood crossfade, ducking, and silence cue emitted by AudioDirector."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cue_id: str = Field(min_length=1)
    mood: AudioMoodTag
    crossfade_ms: int = Field(default=2000, ge=0, le=10000)
    music_duck_db: float = Field(default=0.0, ge=-24.0, le=0.0)
    dramatic_silence: bool = False
    bus_states: dict[AudioBusKind, AudioBusState]
