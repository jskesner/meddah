"""Content safety pipeline, Lines & Veils contracts, X-Card rewind & accessibility models."""

from __future__ import annotations

from app.safety.contracts import (
    AccessibilityFont,
    AccessibilityProfile,
    AnonymousSessionSafetyContract,
    ContentRatingMatrix,
    ContentRatingPreset,
    CvdMode,
    PlayerSafetyPreferences,
    SafetyActionTaken,
    SafetyBoundaryKind,
    SafetyCheckResult,
    SafetyFilterHitRecord,
    SafetyModality,
    TriggerBoundaryEntry,
    XCardEventRecord,
    XCardMode,
)
from app.safety.pipeline import (
    DEFAULT_FADE_TO_BLACK,
    DEFAULT_REFUSAL_STUB,
    LayeredSafetyPipeline,
    is_provider_refusal,
)
from app.safety.pipeline import (
    MODULE_MANIFEST as PIPELINE_MODULE_MANIFEST,
)
from app.safety.safety_rewrite_filter import (
    BUILTIN_TRIGGER_TAXONOMY,
    RATING_BLOCKED_KEYWORDS,
    compile_safety_prompt_directives,
    merge_anonymous_safety_contract,
    scan_text_against_contract,
    scrub_scene_entities_for_lines,
    substitute_text_for_lines,
)
from app.safety.safety_rewrite_filter import (
    MODULE_MANIFEST as FILTER_MODULE_MANIFEST,
)

SAFETY_MODULE_MANIFESTS = (
    FILTER_MODULE_MANIFEST,
    PIPELINE_MODULE_MANIFEST,
)

__all__ = [
    "BUILTIN_TRIGGER_TAXONOMY",
    "DEFAULT_FADE_TO_BLACK",
    "DEFAULT_REFUSAL_STUB",
    "FILTER_MODULE_MANIFEST",
    "PIPELINE_MODULE_MANIFEST",
    "RATING_BLOCKED_KEYWORDS",
    "SAFETY_MODULE_MANIFESTS",
    "AccessibilityFont",
    "AccessibilityProfile",
    "AnonymousSessionSafetyContract",
    "ContentRatingMatrix",
    "ContentRatingPreset",
    "CvdMode",
    "LayeredSafetyPipeline",
    "PlayerSafetyPreferences",
    "SafetyActionTaken",
    "SafetyBoundaryKind",
    "SafetyCheckResult",
    "SafetyFilterHitRecord",
    "SafetyModality",
    "TriggerBoundaryEntry",
    "XCardEventRecord",
    "XCardMode",
    "compile_safety_prompt_directives",
    "is_provider_refusal",
    "merge_anonymous_safety_contract",
    "scan_text_against_contract",
    "scrub_scene_entities_for_lines",
    "substitute_text_for_lines",
]
