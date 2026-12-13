"""4-Bus AudioDirector state machine, Auto-DJ crossfading & voice ducking (§1.7.6)."""

from __future__ import annotations

from app.media.contracts import AudioBusKind, AudioBusState, AudioDirectorCue, AudioMoodTag
from app.ruleset_vm import MeddahModuleManifest, ModuleProvides

MODULE_MANIFEST = MeddahModuleManifest(
    module_id="media_audio_director",
    spec_section="1.7",
    label="4-Bus Audio Director, Auto-DJ Mood Crossfader & Ducking",
    requires_primitives=(),
    provides=ModuleProvides(
        commands=("audio",),
        ui_panels=("audio_mixer_drawer", "gm_soundboard_dj"),
        schema_blocks=("AudioBusState", "AudioDirectorCue"),
    ),
    scope="session",
    ai_dependency="none",
)


class AudioDirector:
    """Deterministic 4-bus mixer emitting crossfade, ducking & dramatic-silence cues."""

    def __init__(self) -> None:
        self.buses: dict[AudioBusKind, AudioBusState] = {
            "music": AudioBusState(bus="music", volume_db=-4.0),
            "ambience": AudioBusState(bus="ambience", volume_db=-6.0),
            "sfx": AudioBusState(bus="sfx", volume_db=0.0),
            "voice_tts": AudioBusState(bus="voice_tts", volume_db=0.0),
        }
        self.current_mood: AudioMoodTag = "exploration"
        self.gm_locked_track_id: str | None = None
        self.voice_ducking_active = False
        self._cue_seq = 0

    def _next_cue(
        self,
        *,
        crossfade_ms: int = 2000,
        music_duck_db: float = 0.0,
        dramatic_silence: bool = False,
    ) -> AudioDirectorCue:
        self._cue_seq += 1
        return AudioDirectorCue(
            cue_id=f"audio_cue_{self._cue_seq:06d}",
            mood=self.current_mood,
            crossfade_ms=crossfade_ms,
            music_duck_db=music_duck_db,
            dramatic_silence=dramatic_silence,
            bus_states=dict(self.buses),
        )

    def set_bus_volume(self, bus: AudioBusKind, volume_db: float) -> AudioBusState:
        """Update per-bus master gain inside [-60.0, 6.0] dB."""
        updated = self.buses[bus].model_copy(update={"volume_db": volume_db})
        self.buses[bus] = updated
        return updated

    def set_bus_muted(self, bus: AudioBusKind, muted: bool) -> AudioBusState:
        """Mute or unmute an individual mixer bus."""
        updated = self.buses[bus].model_copy(update={"muted": muted})
        self.buses[bus] = updated
        return updated

    def lock_gm_track(self, track_id: str | None) -> AudioBusState:
        """Lock or release a GM Soundboard override track blocking Auto-DJ transitions."""
        self.gm_locked_track_id = track_id
        if track_id is not None:
            self.buses["music"] = self.buses["music"].model_copy(
                update={"active_track_id": track_id}
            )
        return self.buses["music"]

    def transition_mood(
        self,
        mood: AudioMoodTag,
        *,
        track_id: str | None = None,
        crossfade_ms: int = 2000,
        force: bool = False,
    ) -> AudioDirectorCue:
        """Crossfade between scene mood stems unless a GM track lock is active."""
        if self.gm_locked_track_id is not None and not force:
            return self._next_cue(
                crossfade_ms=0,
                music_duck_db=self.buses["music"].ducking_db,
            )

        self.current_mood = mood
        resolved_track = track_id or f"stem_{mood}"
        self.buses["music"] = self.buses["music"].model_copy(
            update={"active_track_id": resolved_track}
        )
        return self._next_cue(
            crossfade_ms=crossfade_ms,
            music_duck_db=self.buses["music"].ducking_db,
            dramatic_silence=(mood == "silence"),
        )

    def set_voice_speaking(self, speaking: bool, *, duck_db: float = -8.0) -> AudioDirectorCue:
        """Automatically duck music & ambience while Voice/TTS plays, then restore."""
        if duck_db < -24.0 or duck_db > 0.0:
            raise ValueError("duck_db must be within [-24.0, 0.0].")
        self.voice_ducking_active = speaking
        applied_duck = duck_db if speaking else 0.0
        self.buses["music"] = self.buses["music"].model_copy(update={"ducking_db": applied_duck})
        self.buses["ambience"] = self.buses["ambience"].model_copy(
            update={"ducking_db": applied_duck * 0.5}
        )
        return self._next_cue(crossfade_ms=250, music_duck_db=applied_duck)

    def dramatic_cut_to_silence(self) -> AudioDirectorCue:
        """Execute a 1-click Dramatic Cut to Silence clearing GM track lock."""
        self.gm_locked_track_id = None
        self.current_mood = "silence"
        self.buses["music"] = self.buses["music"].model_copy(update={"active_track_id": None})
        self.buses["ambience"] = self.buses["ambience"].model_copy(update={"active_track_id": None})
        return self._next_cue(crossfade_ms=0, dramatic_silence=True)

    def emit_sfx_cue(self, sfx_id: str) -> dict[str, object]:
        """Emit a deterministic SFX cue payload unless the SFX bus is muted."""
        sfx_bus = self.buses["sfx"]
        return {
            "bus": "sfx",
            "sfx_id": sfx_id,
            "muted": sfx_bus.muted,
            "volume_db": sfx_bus.volume_db,
        }
