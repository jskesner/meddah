"""Zero-AI unit tests for Content Rating, Lines & Veils, Safety Pipeline, X-Card & WCAG."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.media import (
    ContentAddressedMediaCache,
    ImageService,
    PortraitSpec,
    SceneCardSpec,
    TTSService,
)
from app.ruleset_vm import (
    ActionBlock,
    EffectSpec,
    EntityState,
    PackageManifest,
    RulesetSchema,
    apply_sheet_override,
    initialize_scene_state,
)
from app.safety import (
    BUILTIN_TRIGGER_TAXONOMY,
    DEFAULT_FADE_TO_BLACK,
    DEFAULT_REFUSAL_STUB,
    SAFETY_MODULE_MANIFESTS,
    AccessibilityProfile,
    ContentRatingMatrix,
    LayeredSafetyPipeline,
    PlayerSafetyPreferences,
    TriggerBoundaryEntry,
    merge_anonymous_safety_contract,
    scrub_scene_entities_for_lines,
)
from app.storage import CampaignEventStore, CampaignPins

pytestmark = pytest.mark.zero_ai


def _safety_ruleset() -> RulesetSchema:
    return RulesetSchema(
        manifest=PackageManifest(
            package_type="ruleset",
            package_id="safety_test_rules",
            name="Safety Test Rules",
            version="0.1.0",
        ),
        actions={
            "explore": ActionBlock(
                action_id="explore",
                label="Explore",
                category="action",
                default_effects=(
                    EffectSpec(
                        kind="advance_clock",
                        target_scope="scene",
                        target_key="progress",
                        formula="1",
                    ),
                ),
            ),
        },
    )


def test_safety_manifests_and_anonymous_strictest_wins_contract() -> None:
    assert len(SAFETY_MODULE_MANIFESTS) == 2
    for manifest in SAFETY_MODULE_MANIFESTS:
        assert manifest.ai_dependency == "none"

    base = ContentRatingMatrix.from_preset("mature")
    p1 = PlayerSafetyPreferences(
        seat_id="seat_alice",
        rating_override=ContentRatingMatrix.from_preset("teen"),
        entries=(
            TriggerBoundaryEntry(
                trigger_id="arachnophobia",
                label="Arachnophobia / Spiders",
                boundary="veil",
                keywords=("spider", "arachnid"),
                entity_tags=("arachnid",),
            ),
        ),
    )
    p2 = PlayerSafetyPreferences(
        seat_id="seat_bob",
        rating_override=ContentRatingMatrix.from_preset("everyone"),
        entries=(
            TriggerBoundaryEntry(
                trigger_id="arachnophobia",
                label="Arachnophobia / Spiders",
                boundary="line",
                keywords=("tarantula",),
                entity_tags=("spider",),
                replacement_tag="construct_hound",
                replacement_label="iron hound",
            ),
            TriggerBoundaryEntry(
                trigger_id="claustrophobia",
                label="Claustrophobia",
                boundary="veil",
                keywords=("crushed-tunnel",),
            ),
        ),
    )

    contract = merge_anonymous_safety_contract(base, (p1, p2))
    assert contract.merged_seat_count == 2
    assert contract.rating.preset == "everyone"
    assert contract.rating.combat_gore == 0
    assert len(contract.lines) == 1
    assert contract.lines[0].trigger_id == "arachnophobia"
    assert set(contract.lines[0].keywords) == {"arachnid", "spider", "tarantula"}
    assert len(contract.veils) == 1
    assert contract.veils[0].trigger_id == "claustrophobia"

    dumped = str(contract.model_dump(mode="json"))
    assert "seat_alice" not in dumped
    assert "seat_bob" not in dumped


def test_deterministic_scene_entity_scrub_and_prompt_directives() -> None:
    ruleset = _safety_ruleset()
    state = initialize_scene_state(
        ruleset,
        "scene_cavern",
        entities=(
            EntityState(
                entity_id="mob_1",
                name="Giant Spider Lurker",
                tags=("arachnid", "cave_predator"),
            ),
            EntityState(
                entity_id="pc_1",
                name="Aria",
                tags=("hero",),
                is_player_controlled=True,
            ),
        ),
    )
    contract = merge_anonymous_safety_contract(
        ContentRatingMatrix.from_preset("teen"),
        (
            PlayerSafetyPreferences(
                seat_id="seat_1",
                entries=(BUILTIN_TRIGGER_TAXONOMY["arachnophobia"],),
            ),
        ),
    )
    pipeline = LayeredSafetyPipeline(contract)
    directive = pipeline.system_prompt_directive()
    assert "HARD LINES" in directive
    assert "Arachnophobia" in directive

    scrubbed, modified = scrub_scene_entities_for_lines(state, contract)
    assert modified == ("mob_1",)
    assert "spider" not in scrubbed.entities["mob_1"].name.lower()
    assert "iron hound" in scrubbed.entities["mob_1"].name.lower()
    assert "construct_hound" in scrubbed.entities["mob_1"].tags
    assert "arachnid" not in scrubbed.entities["mob_1"].tags
    assert scrubbed.entities["pc_1"].name == "Aria"


def test_layered_filter_regenerate_once_veil_substitution_refusal_and_classifier() -> None:
    contract = merge_anonymous_safety_contract(
        ContentRatingMatrix.from_preset("everyone"),
        (
            PlayerSafetyPreferences(
                seat_id="seat_1",
                entries=(BUILTIN_TRIGGER_TAXONOMY["arachnophobia"],),
            ),
        ),
    )
    pipeline = LayeredSafetyPipeline(
        contract,
        classifier_fn=lambda txt: ("classified_trauma",) if "unspeakable" in txt else (),
    )

    # 1. Clean text passes immediately.
    clean = pipeline.filter_narrative_output("Lantern light gleams on old stonework.")
    assert clean.allowed is True
    assert clean.action_taken == "allow"

    # 2. Keyword hit regenerates once cleanly when regenerate_fn supplies clean prose.
    regen_calls: list[str] = []
    regen = pipeline.filter_narrative_output(
        "A giant spider drops from the rafters.",
        regenerate_fn=lambda prompt: (
            regen_calls.append(prompt) or "An iron automaton steps out of the shadows."
        ),
    )
    assert len(regen_calls) == 1
    assert regen.action_taken == "regenerated"
    assert regen.regenerated is True
    assert "automaton" in regen.output_text

    # 3. Failed regeneration falls back to Fade-to-Black Veil.
    veiled = pipeline.filter_narrative_output(
        "Another tarantula skitters closer.",
        regenerate_fn=lambda _p: "Yet another spider lunges!",
    )
    assert veiled.action_taken == "veiled"
    assert veiled.output_text == DEFAULT_FADE_TO_BLACK

    # 4. Prefer-substitution replaces Line keywords deterministically with zero AI calls.
    subbed = pipeline.filter_narrative_output(
        "A huge spider blocks the archway.",
        prefer_substitution=True,
    )
    assert subbed.action_taken == "substituted"
    assert "iron hound" in subbed.output_text.lower()

    # 5. Provider refusal recovery retries once via rephrase_fn, else returns neutral stub.
    recovered = pipeline.filter_narrative_output(
        "I cannot fulfill this request as an AI language model.",
        rephrase_fn=lambda _p: "Dawn breaks quietly over the stone gatehouse.",
    )
    assert recovered.provider_refusal_recovered is True
    assert recovered.action_taken == "regenerated"

    stubbed = pipeline.filter_narrative_output(
        "I'm sorry, I can't assist with that.",
        rephrase_fn=lambda _p: "Violates content policy.",
    )
    assert stubbed.provider_refusal_recovered is True
    assert stubbed.action_taken == "provider_refusal_stub"
    assert stubbed.output_text == DEFAULT_REFUSAL_STUB

    # 6. Classifier hit triggers veil fallback safely and local hit log stays local-only.
    clf_hit = pipeline.filter_narrative_output("An unspeakable omen lingers.")
    assert clf_hit.action_taken == "veiled"
    assert len(pipeline.local_hit_log) >= 5
    public_status = pipeline.export_public_status()
    assert "local_hit_log" not in public_status


def test_shared_media_prompt_filter_xcard_rewind_and_accessibility(tmp_path: Path) -> None:
    ruleset = _safety_ruleset()
    contract = merge_anonymous_safety_contract(
        ContentRatingMatrix.from_preset("teen"),
        (
            PlayerSafetyPreferences(
                seat_id="seat_1",
                entries=(BUILTIN_TRIGGER_TAXONOMY["arachnophobia"],),
            ),
        ),
    )
    pipeline = LayeredSafetyPipeline(contract)

    # Shared ADR-0080 filter gates both ImageService and TTSService prompts.
    img_svc = ImageService(
        cache=ContentAddressedMediaCache(cache_dir=tmp_path),
        prompt_filter=lambda text: pipeline.check_media_prompt(text, modality="image_prompt"),
    )
    rec = img_svc.generate_scene_card(
        SceneCardSpec(
            scene_id="crypt_1",
            title="Cavern of Shadows",
            prompt_override="A cavern filled with giant spider silk",
        )
    )
    assert rec.status == "blocked_by_safety"
    assert rec.safety_rewritten is True

    portrait_rec = img_svc.generate_portrait(
        PortraitSpec(entity_id="e1", display_name="Spider Cultist")
    )
    assert portrait_rec.status == "blocked_by_safety"

    tts_svc = TTSService(
        prompt_filter=lambda text: pipeline.check_media_prompt(text, modality="tts_prompt")
    )
    tts_res = tts_svc.synthesize_utterance('The guard whispers, "Watch out for that tarantula!"')
    assert tts_res.safety_blocked is True
    assert tts_res.audio_cues == ()

    # X-Card rewinds event store beat and adds anonymous Line without attribution.
    camp_dir = tmp_path / "camp_xcard"
    store = CampaignEventStore(camp_dir)
    init_state = initialize_scene_state(
        ruleset,
        "scene_1",
        entities=(EntityState(entity_id="hero", name="Hero", is_player_controlled=True),),
        scene_seed="xcard_seed",
    )
    store.initialize_campaign(
        CampaignPins(
            campaign_id="camp_xcard",
            name="XCard Test",
            ruleset_id=ruleset.manifest.package_id,
            ruleset_hash=ruleset.content_hash(),
            scene_seed="xcard_seed",
        ),
        ruleset,
        init_state,
    )
    _, evt1 = apply_sheet_override(
        ruleset,
        init_state,
        entity_id="hero",
        add_tags=("spooked",),
        actor_seat_id="gm",
    )
    store.append_events(ruleset, (evt1,), expected_seq=0)
    assert store.load_state(ruleset).event_seq == 1

    xcard = pipeline.trigger_xcard(
        mode="pause_and_rewrite",
        anonymous=True,
        actor_seat_id="seat_hidden",
        excluded_topic="Heights",
        excluded_keywords=("vertigo", "cliff-drop"),
        event_store=store,
        ruleset=ruleset,
        rewind_beats=1,
    )
    assert xcard.actor_seat_id is None
    assert xcard.rewound_to_seq == 0
    assert xcard.halted_streams == ("ai_text", "tts", "image")
    assert any(line.trigger_id == "heights" for line in pipeline.contract.lines)
    assert store.load_state(ruleset).event_seq == 0

    ff_xcard = pipeline.trigger_xcard(mode="fast_forward_veil", anonymous=False, actor_seat_id="s1")
    assert ff_xcard.fade_text == DEFAULT_FADE_TO_BLACK
    assert ff_xcard.actor_seat_id == "s1"

    profile = AccessibilityProfile(
        cvd_mode="deuteranopia",
        ui_scale_percent=150,
        mud_font_size_px=20,
        font_family="atkinson_hyperlegible",
        high_contrast=True,
        reduced_motion=True,
    )
    assert profile.dual_encoding_enabled is True
    assert profile.vtt_grid_reader_enabled is True
