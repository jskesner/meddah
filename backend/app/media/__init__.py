"""Multimodal media services, procedural SVGs, TTS, AudioDirector & GPU coordinator."""

from __future__ import annotations

from app.media.audio_director import (
    MODULE_MANIFEST as AUDIO_MODULE_MANIFEST,
)
from app.media.audio_director import (
    AudioDirector,
)
from app.media.contracts import (
    AudioBusKind,
    AudioBusState,
    AudioDirectorCue,
    AudioMoodTag,
    GpuAllocationPlan,
    GpuBackendKind,
    GpuInventorySpec,
    HardwareTier,
    ImageBackendKind,
    MediaAssetKind,
    MediaAssetStatus,
    MediaBudgetPolicy,
    MediaCacheRecord,
    ParsedSpeechSegment,
    PortraitSpec,
    PromptSafetyFilter,
    PromptSafetyOutcome,
    SceneCardSpec,
    TimeOfDayLighting,
    TtsBackendKind,
    TtsSynthesisResult,
    VitalityVisualState,
    VoiceProfile,
)
from app.media.gpu_resource_coordinator import (
    MODULE_MANIFEST as GPU_MODULE_MANIFEST,
)
from app.media.gpu_resource_coordinator import (
    GpuResourceCoordinator,
    plan_gpu_allocation,
)
from app.media.image_service import (
    MODULE_MANIFEST as IMAGE_MODULE_MANIFEST,
)
from app.media.image_service import (
    ContentAddressedMediaCache,
    ImageService,
    render_biome_scene_card_svg,
    render_faction_heraldry_svg,
    render_procedural_portrait_svg,
)
from app.media.tts_service import (
    MODULE_MANIFEST as TTS_MODULE_MANIFEST,
)
from app.media.tts_service import (
    TTSService,
    build_retro_mud_blip_cue,
    parse_multi_voice_segments,
)

MEDIA_MODULE_MANIFESTS = (
    GPU_MODULE_MANIFEST,
    IMAGE_MODULE_MANIFEST,
    TTS_MODULE_MANIFEST,
    AUDIO_MODULE_MANIFEST,
)

__all__ = [
    "AUDIO_MODULE_MANIFEST",
    "GPU_MODULE_MANIFEST",
    "IMAGE_MODULE_MANIFEST",
    "MEDIA_MODULE_MANIFESTS",
    "TTS_MODULE_MANIFEST",
    "AudioBusKind",
    "AudioBusState",
    "AudioDirector",
    "AudioDirectorCue",
    "AudioMoodTag",
    "ContentAddressedMediaCache",
    "GpuAllocationPlan",
    "GpuBackendKind",
    "GpuInventorySpec",
    "GpuResourceCoordinator",
    "HardwareTier",
    "ImageBackendKind",
    "ImageService",
    "MediaAssetKind",
    "MediaAssetStatus",
    "MediaBudgetPolicy",
    "MediaCacheRecord",
    "ParsedSpeechSegment",
    "PortraitSpec",
    "PromptSafetyFilter",
    "PromptSafetyOutcome",
    "SceneCardSpec",
    "TTSService",
    "TimeOfDayLighting",
    "TtsBackendKind",
    "TtsSynthesisResult",
    "VitalityVisualState",
    "VoiceProfile",
    "build_retro_mud_blip_cue",
    "parse_multi_voice_segments",
    "plan_gpu_allocation",
    "render_biome_scene_card_svg",
    "render_faction_heraldry_svg",
    "render_procedural_portrait_svg",
]
