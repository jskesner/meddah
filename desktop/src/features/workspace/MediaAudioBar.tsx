import { useEffect, useId, useState } from "react";
import type { SeatRoleId, SessionSnapshot } from "../../services/types.ts";

const AUDIO_MOODS = [
  "exploration",
  "tavern",
  "stealth_tension",
  "combat_skirmish",
  "combat_boss",
  "victory_stinger",
  "camp_rest",
  "mystery",
  "silence",
] as const;

export function MediaAudioBar({
  media,
  seatRole,
  onCallRpc,
  onRefreshSnapshot,
}: {
  media?: SessionSnapshot["media"] | null;
  seatRole: SeatRoleId;
  onCallRpc?: <T = Record<string, unknown>>(
    method: string,
    params?: Record<string, unknown>,
  ) => Promise<T>;
  onRefreshSnapshot?: () => Promise<void>;
}) {
  const [ttsBackend, setTtsBackend] = useState<string>("retro_mud_blip");
  const [muted, setMuted] = useState<boolean>(false);
  const [playbackNote, setPlaybackNote] = useState<string>("");

  const ttsSelectId = useId();
  const moodSelectId = useId();

  const isGm = seatRole === "host" || seatRole === "gm" || seatRole === "co_gm";
  const cue = (media?.audio_cue ?? {}) as Record<string, unknown>;
  const mood = String(cue.mood ?? "exploration");
  const gpuPlan = (media?.gpu_plan ?? {}) as Record<string, unknown>;
  const lastTts = media?.last_tts;
  const cacheStats = media?.cache_stats;

  useEffect(() => {
    if (typeof media?.tts_backend === "string" && media.tts_backend) {
      setTtsBackend(media.tts_backend);
    }
    const musicMuted = media?.bus_prefs?.music?.muted;
    if (typeof musicMuted === "boolean") {
      setMuted(musicMuted);
    }
  }, [media?.tts_backend, media?.bus_prefs]);

  async function handleTtsModeChange(nextBackend: string) {
    setTtsBackend(nextBackend);
    if (!onCallRpc) return;
    await onCallRpc("media.action", {
      action: "set_tts_mode",
      backend: nextBackend,
      silent_subtitles: nextBackend === "silent_subtitle",
    });
    await onRefreshSnapshot?.();
  }

  async function handleToggleMute() {
    const nextMuted = !muted;
    setMuted(nextMuted);
    if (!onCallRpc) return;
    await onCallRpc("media.action", {
      action: "set_audio_bus",
      bus: "music",
      muted: nextMuted,
    });
    await onRefreshSnapshot?.();
  }

  async function handleMoodChange(nextMood: string) {
    if (!onCallRpc || !isGm) return;
    await onCallRpc("media.action", {
      action: "transition_mood",
      mood: nextMood,
    });
    await onRefreshSnapshot?.();
  }

  async function handlePlayNarration() {
    if (muted) {
      setPlaybackNote("Audio muted — subtitle mode only.");
      return;
    }
    let text = lastTts?.segments?.map((s) => s.text).join(" ") ?? "Scene ambience ready.";
    if (onCallRpc) {
      try {
        const res = await onCallRpc<{
          segments?: Array<{ text?: string }>;
          tts?: { segments?: Array<{ text?: string }> };
          backend_used?: string;
        }>("media.action", {
          action: "synthesize_tts",
          text,
        });
        const segList = Array.isArray(res?.tts?.segments)
          ? res.tts.segments
          : Array.isArray(res?.segments)
            ? res.segments
            : [];
        const synthText = segList
          .map((s) => (typeof s?.text === "string" ? s.text : ""))
          .filter(Boolean)
          .join(" ");
        if (synthText) text = synthText;
        await onRefreshSnapshot?.();
      } catch {
        // Fall back to local playback when offline or RPC fails.
      }
    }
    if (
      ttsBackend === "os_web_speech" &&
      typeof window !== "undefined" &&
      "speechSynthesis" in window &&
      typeof SpeechSynthesisUtterance !== "undefined"
    ) {
      window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
    }
    setPlaybackNote(`Playing narration (${ttsBackend}): ${text.slice(0, 80)}`);
  }

  return (
    <section className="hub-card" aria-label="Audio & TTS Controls">
      <h3>Audio &amp; Media Pipeline</h3>
      <div className="vtt-badge-row">
        <span className="status-pill">Mood: {mood}</span>
        <span className="status-pill">GPU Tier: {String(gpuPlan.hardware_tier ?? "tier_a")}</span>
        {cacheStats && (
          <span className="status-pill">Cached Assets: {cacheStats.asset_count}</span>
        )}
      </div>

      <div className="field-group">
        <label htmlFor={ttsSelectId}>TTS Mode</label>
        <select
          id={ttsSelectId}
          value={ttsBackend}
          onChange={(e) => void handleTtsModeChange(e.target.value)}
        >
          <option value="retro_mud_blip">Retro MUD Blips</option>
          <option value="os_web_speech">OS Web Speech</option>
          <option value="silent_subtitle">Silent Subtitles</option>
        </select>
      </div>

      {isGm && (
        <div className="field-group">
          <label htmlFor={moodSelectId}>GM Audio Mood</label>
          <select
            id={moodSelectId}
            value={mood}
            onChange={(e) => void handleMoodChange(e.target.value)}
          >
            {AUDIO_MOODS.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>
      )}

      <div className="vtt-badge-row">
        <button type="button" className="btn btn-secondary" onClick={() => void handlePlayNarration()}>
          Play Narration
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          aria-pressed={muted}
          onClick={() => void handleToggleMute()}
        >
          {muted ? "Unmute Audio" : "Mute Audio"}
        </button>
      </div>

      {lastTts && lastTts.segments.length > 0 && (
        <p className="vtt-muted-note">
          Subtitles ({lastTts.backend_used}): {lastTts.segments[0].text}
        </p>
      )}
      {playbackNote && (
        <p role="status" className="vtt-status-line">
          {playbackNote}
        </p>
      )}
    </section>
  );
}
