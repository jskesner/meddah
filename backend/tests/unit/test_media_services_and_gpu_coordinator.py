"""Zero-AI unit tests for GPU Coordinator, ImageService SVG/Cache, TTSService & AudioDirector."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.media import (
    MEDIA_MODULE_MANIFESTS,
    AudioDirector,
    ContentAddressedMediaCache,
    GpuInventorySpec,
    GpuResourceCoordinator,
    ImageService,
    MediaBudgetPolicy,
    PortraitSpec,
    SceneCardSpec,
    TTSService,
    VoiceProfile,
    parse_multi_voice_segments,
    plan_gpu_allocation,
    render_biome_scene_card_svg,
    render_faction_heraldry_svg,
    render_procedural_portrait_svg,
)

pytestmark = pytest.mark.zero_ai


def test_media_manifests_and_gpu_tier_allocation_plans() -> None:
    assert len(MEDIA_MODULE_MANIFESTS) == 4
    for manifest in MEDIA_MODULE_MANIFESTS:
        assert manifest.ai_dependency == "none"

    tier_a = plan_gpu_allocation(GpuInventorySpec(gpu_count=0, cpu_cores=8))
    assert tier_a.hardware_tier == "tier_a"
    assert tier_a.llm_hot_in_vram is False
    assert tier_a.default_image_backend == "procedural_svg"
    assert tier_a.default_tts_backend == "piper_cpu"

    tier_a_low_cpu = plan_gpu_allocation(GpuInventorySpec(gpu_count=0, cpu_cores=2))
    assert tier_a_low_cpu.default_tts_backend == "retro_mud_blip"

    tier_b_lite = plan_gpu_allocation(
        GpuInventorySpec(gpu_count=1, vram_gb=6.0, backend="vulkan"),
        ai_provider_configured=True,
    )
    assert tier_b_lite.hardware_tier == "tier_b_lite"
    assert tier_b_lite.comfyui_mode == "disabled"

    # Single-GPU 12GB baseline keeps LLM hot in VRAM and avoids image contention.
    tier_b_single = plan_gpu_allocation(GpuInventorySpec(gpu_count=1, vram_gb=12.0, backend="cuda"))
    assert tier_b_single.hardware_tier == "tier_b"
    assert tier_b_single.llm_hot_in_vram is True
    assert tier_b_single.default_image_backend == "procedural_svg"
    assert tier_b_single.default_tts_backend == "kokoro_low_vram"
    assert tier_b_single.comfyui_mode == "on_demand_only"
    assert tier_b_single.allow_concurrent_image_and_llm is False

    tier_c = plan_gpu_allocation(GpuInventorySpec(gpu_count=0), prefer_tier_c_cloud=True)
    assert tier_c.hardware_tier == "tier_c"

    coord = GpuResourceCoordinator(GpuInventorySpec(gpu_count=1, vram_gb=12.0, backend="cuda"))
    assert coord.acquire_vram_lease("llm_inference", "qwen_14b") is True
    assert coord.can_acquire_vram_lease("comfyui_image") is False
    assert coord.recommend_image_backend(prefer_external=True) == "procedural_svg"
    coord.release_vram_lease("llm_inference")
    assert coord.recommend_image_backend(prefer_external=True) == "comfyui_on_demand"


def test_procedural_svg_rendering_cache_budgets_and_progressive_fallback(tmp_path: Path) -> None:
    svg1 = render_procedural_portrait_svg(
        PortraitSpec(
            entity_id="pc_1",
            display_name="Aria <Script>",
            archetype_tag="sentinel",
            vitality_state="bloodied",
            condition_tags=("shielded", "hasted"),
        )
    )
    svg2 = render_procedural_portrait_svg(
        PortraitSpec(
            entity_id="pc_1",
            display_name="Aria <Script>",
            archetype_tag="sentinel",
            vitality_state="bloodied",
            condition_tags=("shielded", "hasted"),
        )
    )
    assert svg1 == svg2
    assert "<script" not in svg1.lower()
    assert "&lt;Script&gt;" in svg1

    heraldry = render_faction_heraldry_svg("iron_guild", "Iron Guild")
    assert "IR" in heraldry
    card = render_biome_scene_card_svg(
        SceneCardSpec(scene_id="s1", title="Ashen Gate", biome="stone_crypt", time_of_day="night")
    )
    assert "Ashen Gate" in card

    cache = ContentAddressedMediaCache(
        cache_dir=tmp_path,
        budget=MediaBudgetPolicy(
            max_session_bytes=4096,
            max_session_cost_usd=0.05,
            allow_external_providers=True,
            placeholder_while_generating=True,
        ),
    )
    coord = GpuResourceCoordinator(GpuInventorySpec(gpu_count=1, vram_gb=12.0, backend="cuda"))
    svc = ImageService(coordinator=coord, cache=cache)

    # Deferred external generation immediately returns a progressive 'generating' SVG placeholder.
    placeholder = svc.generate_portrait(
        PortraitSpec(entity_id="pc_1", display_name="Aria"),
        external_provider_fn=lambda _s: (b"PNGDATA", "image/png", 0.02),
        defer_external=True,
    )
    assert placeholder.status == "generating"
    assert placeholder.cache_path is not None
    assert cache.get_bytes(placeholder.sha256_hex) is not None

    # Active LLM lease forces ComfyUI fallback to instant Procedural SVG without stalling LLM.
    assert coord.acquire_vram_lease("llm_inference", "llm") is True
    busy_fb = svc.generate_scene_card(
        SceneCardSpec(scene_id="s1", title="Vault"),
        external_provider_fn=lambda _s: (b"PNGSCENE", "image/png", 0.02),
    )
    assert busy_fb.status == "fallback"
    coord.release_vram_lease("llm_inference")

    # External call succeeds when GPU is idle and within budget.
    live_ext = svc.generate_portrait(
        PortraitSpec(entity_id="pc_2", display_name="Kael"),
        external_provider_fn=lambda _s: (b"RASTER", "image/png", 0.02),
    )
    assert live_ext.status == "ready"
    assert live_ext.provider_used == "external_image"

    herald_rec = svc.generate_heraldry("iron_guild", "Iron Guild")
    assert herald_rec.kind == "heraldry_svg"

    # Over-budget direct put raises RuntimeError.
    with pytest.raises(RuntimeError, match="budget exceeded"):
        cache.put(
            "too_big",
            b"x" * 5000,
            kind="image_raster",
            mime_type="image/png",
            provider_used="external",
        )


def test_tts_multi_voice_speaker_parser_blips_and_4bus_audio_director() -> None:
    profiles = {
        "aria": VoiceProfile(
            profile_id="vp_aria",
            speaker_id="aria",
            voice_name="Aria",
            pitch_semitones=3.0,
            rate=1.1,
            blip_base_hz=440,
        ),
        "narrator": VoiceProfile(
            profile_id="vp_narrator",
            speaker_id="narrator",
            voice_name="Narrator",
        ),
    }
    text = (
        'Rain taps the slate roof. Aria says (urgently), "Hold the lantern steady!" '
        "Shadows stir in the hall."
    )
    segs = parse_multi_voice_segments(text, profiles=profiles)
    assert len(segs) == 3
    assert segs[0].is_dialogue is False
    assert segs[0].speaker_id == "narrator"
    assert segs[1].is_dialogue is True
    assert segs[1].speaker_id == "aria"
    assert segs[1].tone == "urgently"
    assert segs[1].text == "Hold the lantern steady!"
    assert segs[2].is_dialogue is False

    # Piper neural callback path + fallback Retro MUD Blip & Silent Subtitle paths.
    tts_neural = TTSService(
        profiles=profiles,
        neural_synthesizer=lambda seg, _prof, _backend: seg.text.encode("utf-8"),
    )
    neural_res = tts_neural.synthesize_utterance(text, preferred_backend="piper_cpu")
    assert neural_res.backend_used == "piper_cpu"
    assert neural_res.active_speaker_ids == ("narrator", "aria")
    assert neural_res.byte_size > 0

    tts_blip = TTSService(
        GpuResourceCoordinator(GpuInventorySpec(gpu_count=0, cpu_cores=2)),
        profiles=profiles,
    )
    blip_res = tts_blip.synthesize_utterance(text)
    assert blip_res.backend_used == "retro_mud_blip"
    assert blip_res.audio_cues[1]["frequency_hz"] > blip_res.audio_cues[0]["frequency_hz"]  # type: ignore[operator]

    silent_res = tts_blip.synthesize_utterance(text, silent_subtitles=True)
    assert silent_res.backend_used == "silent_subtitle"
    assert silent_res.audio_cues[1]["kind"] == "subtitle"

    # 4-Bus AudioDirector: Auto-DJ crossfade, GM track lock, voice ducking, dramatic silence.
    director = AudioDirector()
    cue1 = director.transition_mood("combat_boss", crossfade_ms=1500)
    assert cue1.mood == "combat_boss"
    assert cue1.bus_states["music"].active_track_id == "stem_combat_boss"

    director.lock_gm_track("custom_boss_organ")
    locked_cue = director.transition_mood("tavern")
    assert locked_cue.mood == "combat_boss"
    assert locked_cue.bus_states["music"].active_track_id == "custom_boss_organ"

    duck_cue = director.set_voice_speaking(True, duck_db=-9.0)
    assert duck_cue.music_duck_db == -9.0
    assert duck_cue.bus_states["music"].ducking_db == -9.0
    assert duck_cue.bus_states["ambience"].ducking_db == -4.5

    unduck_cue = director.set_voice_speaking(False)
    assert unduck_cue.bus_states["music"].ducking_db == 0.0

    silence_cue = director.dramatic_cut_to_silence()
    assert silence_cue.dramatic_silence is True
    assert silence_cue.mood == "silence"

    director.set_bus_muted("sfx", True)
    director.set_bus_volume("music", -10.0)
    assert director.emit_sfx_cue("sword_clang")["muted"] is True
