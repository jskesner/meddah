"""Multi-voice speaker parser, Piper/Kokoro/WebSpeech & Retro MUD Blip TTS Service."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from app.media.contracts import (
    ParsedSpeechSegment,
    PromptSafetyFilter,
    TtsBackendKind,
    TtsSynthesisResult,
    VoiceProfile,
)
from app.media.gpu_resource_coordinator import GpuResourceCoordinator
from app.ruleset_vm import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="media_tts_service",
    spec_section="1.6",
    label="Multi-Voice Speaker Parser, Piper/Kokoro & Retro Blip TTS Service",
    requires_primitives=(),
    provides=ModuleProvides(
        ui_panels=("multi_voice_audio_queue", "tts_subtitles"),
        schema_blocks=("VoiceProfile", "ParsedSpeechSegment", "TtsSynthesisResult"),
    ),
    scope="campaign",
    ai_dependency="none",
)

_SPEAKER_QUOTE_RE = re.compile(
    r"(?:(?P<speaker>[A-Za-z0-9_\- ]{1,32}?)\s+"
    r"(?:says|whispers|shouts|replies|mutters|asks)"
    r'(?:\s*\((?P<tone>[^)]{1,40})\))?[,:]\s*)?"(?P<quote>[^"]+)"'
)


def _match_profile(
    speaker_hint: str,
    default_speaker_id: str,
    profiles: Mapping[str, VoiceProfile],
) -> VoiceProfile:
    key = speaker_hint.strip().lower().replace(" ", "_")
    if key in profiles:
        return profiles[key]
    for profile in profiles.values():
        if profile.voice_name.lower() == speaker_hint.strip().lower():
            return profile
    return profiles.get(
        default_speaker_id,
        VoiceProfile(
            profile_id=f"vp_{key or 'narrator'}",
            speaker_id=key or default_speaker_id,
            voice_name=speaker_hint.strip() or default_speaker_id,
        ),
    )


def parse_multi_voice_segments(
    text: str,
    *,
    default_speaker_id: str = "narrator",
    profiles: Mapping[str, VoiceProfile] | None = None,
) -> tuple[ParsedSpeechSegment, ...]:
    """Split prose + quoted dialogue beats, attributing speakers & parenthetical delivery tones."""
    profile_map = dict(profiles or {})
    segments: list[ParsedSpeechSegment] = []
    cursor = 0

    for match in _SPEAKER_QUOTE_RE.finditer(text):
        start, end = match.span()
        if start > cursor:
            narration = text[cursor:start].strip()
            if narration:
                narr_prof = _match_profile(default_speaker_id, default_speaker_id, profile_map)
                segments.append(
                    ParsedSpeechSegment(
                        segment_index=len(segments),
                        speaker_id=default_speaker_id,
                        is_dialogue=False,
                        text=narration,
                        voice_profile_id=narr_prof.profile_id,
                    )
                )

        speaker_raw = match.group("speaker") or default_speaker_id
        tone = match.group("tone")
        quote = match.group("quote").strip()
        prof = _match_profile(speaker_raw, default_speaker_id, profile_map)
        segments.append(
            ParsedSpeechSegment(
                segment_index=len(segments),
                speaker_id=prof.speaker_id,
                is_dialogue=True,
                tone=tone.strip() if tone else None,
                text=quote,
                voice_profile_id=prof.profile_id,
            )
        )
        cursor = end

    if cursor < len(text):
        trailing = text[cursor:].strip()
        if trailing:
            narr_prof = _match_profile(default_speaker_id, default_speaker_id, profile_map)
            segments.append(
                ParsedSpeechSegment(
                    segment_index=len(segments),
                    speaker_id=default_speaker_id,
                    is_dialogue=False,
                    text=trailing,
                    voice_profile_id=narr_prof.profile_id,
                )
            )

    return tuple(segments)


def build_retro_mud_blip_cue(
    segment: ParsedSpeechSegment,
    profile: VoiceProfile,
) -> dict[str, object]:
    """Generate a deterministic Retro MUD Text-Blip frequency/cadence descriptor."""
    pitch_scale = 2.0 ** (profile.pitch_semitones / 12.0)
    hz = max(80, min(2000, round(profile.blip_base_hz * pitch_scale)))
    word_count = max(1, len(segment.text.split()))
    cadence_ms = max(40, round(110 / profile.rate))
    return {
        "kind": "retro_mud_blip",
        "segment_index": segment.segment_index,
        "speaker_id": segment.speaker_id,
        "is_dialogue": segment.is_dialogue,
        "tone": segment.tone,
        "frequency_hz": hz,
        "cadence_ms": cadence_ms,
        "pulse_count": min(24, word_count),
    }


class TTSService:
    """Multi-voice TTS service supporting Piper/Kokoro, Web Speech, Blips & Silent Subtitles."""

    def __init__(
        self,
        coordinator: GpuResourceCoordinator | None = None,
        *,
        profiles: Mapping[str, VoiceProfile] | None = None,
        prompt_filter: PromptSafetyFilter | None = None,
        neural_synthesizer: Callable[[ParsedSpeechSegment, VoiceProfile, TtsBackendKind], bytes]
        | None = None,
    ) -> None:
        self.coordinator = coordinator or GpuResourceCoordinator()
        self.profiles = dict(profiles or {})
        self.prompt_filter = prompt_filter
        self.neural_synthesizer = neural_synthesizer

    def synthesize_utterance(
        self,
        text: str,
        *,
        default_speaker_id: str = "narrator",
        preferred_backend: TtsBackendKind | None = None,
        silent_subtitles: bool = False,
    ) -> TtsSynthesisResult:
        """Screen text via safety filter, parse voices, and emit neural or fallback audio cues."""
        if self.prompt_filter is not None:
            outcome = self.prompt_filter(text)
            if not outcome.allowed:
                return TtsSynthesisResult(
                    segments=(),
                    backend_used="silent_subtitle",
                    active_speaker_ids=(),
                    audio_cues=(),
                    safety_blocked=True,
                    byte_size=0,
                )

        segments = parse_multi_voice_segments(
            text,
            default_speaker_id=default_speaker_id,
            profiles=self.profiles,
        )
        backend: TtsBackendKind = preferred_backend or self.coordinator.recommend_tts_backend(
            silent_subtitles=silent_subtitles
        )
        if silent_subtitles:
            backend = "silent_subtitle"

        cues: list[dict[str, object]] = []
        total_bytes = 0
        speakers: list[str] = []

        for seg in segments:
            if seg.speaker_id not in speakers:
                speakers.append(seg.speaker_id)
            prof = self.profiles.get(
                seg.speaker_id,
                VoiceProfile(profile_id=seg.voice_profile_id, speaker_id=seg.speaker_id),
            )
            if backend == "silent_subtitle":
                cues.append(
                    {
                        "kind": "subtitle",
                        "segment_index": seg.segment_index,
                        "speaker_id": seg.speaker_id,
                        "text": seg.text,
                        "tone": seg.tone,
                    }
                )
            elif (
                backend in {"piper_cpu", "kokoro_low_vram", "cloud_api"}
                and self.neural_synthesizer is not None
            ):
                audio_bytes = self.neural_synthesizer(seg, prof, backend)
                total_bytes += len(audio_bytes)
                cues.append(
                    {
                        "kind": backend,
                        "segment_index": seg.segment_index,
                        "speaker_id": seg.speaker_id,
                        "voice_name": prof.voice_name,
                        "tone": seg.tone,
                        "byte_size": len(audio_bytes),
                    }
                )
            elif backend == "retro_mud_blip":
                cues.append(build_retro_mud_blip_cue(seg, prof))
            else:
                effective_fb: TtsBackendKind = (
                    "os_web_speech"
                    if self.neural_synthesizer is None
                    and backend in {"piper_cpu", "kokoro_low_vram"}
                    else backend
                )
                backend = effective_fb
                if effective_fb == "retro_mud_blip":
                    cues.append(build_retro_mud_blip_cue(seg, prof))
                else:
                    cues.append(
                        {
                            "kind": "os_web_speech",
                            "segment_index": seg.segment_index,
                            "speaker_id": seg.speaker_id,
                            "text": seg.text,
                            "pitch_semitones": prof.pitch_semitones,
                            "rate": prof.rate,
                            "tone": seg.tone,
                        }
                    )

        return TtsSynthesisResult(
            segments=segments,
            backend_used=backend,
            active_speaker_ids=tuple(speakers),
            audio_cues=tuple(cues),
            safety_blocked=False,
            byte_size=total_bytes,
        )
