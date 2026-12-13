"""Content safety, Lines & Veils, X-Card, and accessibility profile contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ContentRatingPreset = Literal["everyone", "teen", "mature", "custom"]
SafetyBoundaryKind = Literal["allow", "veil", "line"]
SafetyModality = Literal["text", "image_prompt", "tts_prompt"]
SafetyActionTaken = Literal[
    "allow",
    "regenerated",
    "veiled",
    "substituted",
    "provider_refusal_stub",
    "blocked",
]
XCardMode = Literal["pause_and_rewrite", "fast_forward_veil", "rewind_beat"]
CvdMode = Literal["none", "protanopia", "deuteranopia", "tritanopia", "monochromacy"]
AccessibilityFont = Literal["default", "atkinson_hyperlegible", "opendyslexic"]


class ContentRatingMatrix(BaseModel):
    """Session content rating preset and 5-axis 0..3 intensity limits (ADR-0020 / ADR-0080)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    preset: ContentRatingPreset = "teen"
    combat_gore: int = Field(default=1, ge=0, le=3)
    horror_dread: int = Field(default=1, ge=0, le=3)
    language_profanity: int = Field(default=1, ge=0, le=3)
    romance_intimacy: int = Field(default=1, ge=0, le=3)
    bleak_themes: int = Field(default=1, ge=0, le=3)

    @classmethod
    def from_preset(cls, preset: ContentRatingPreset) -> ContentRatingMatrix:
        """Instantiate standard calibrated levels for a named content rating preset."""
        if preset == "everyone":
            return cls(
                preset="everyone",
                combat_gore=0,
                horror_dread=0,
                language_profanity=0,
                romance_intimacy=0,
                bleak_themes=0,
            )
        if preset == "mature":
            return cls(
                preset="mature",
                combat_gore=3,
                horror_dread=3,
                language_profanity=3,
                romance_intimacy=2,
                bleak_themes=3,
            )
        if preset == "teen":
            return cls(
                preset="teen",
                combat_gore=1,
                horror_dread=1,
                language_profanity=1,
                romance_intimacy=1,
                bleak_themes=1,
            )
        return cls(preset="custom")


class TriggerBoundaryEntry(BaseModel):
    """Single trigger topic configured as Allow, Veil (fade-to-black), or Line (exclude)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    trigger_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    boundary: SafetyBoundaryKind = "line"
    keywords: tuple[str, ...] = ()
    entity_tags: tuple[str, ...] = ()
    replacement_tag: str | None = None
    replacement_label: str | None = None
    custom: bool = False


class PlayerSafetyPreferences(BaseModel):
    """Seat-submitted trigger preferences prior to anonymous server-side merging."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seat_id: str = Field(min_length=1)
    rating_override: ContentRatingMatrix | None = None
    entries: tuple[TriggerBoundaryEntry, ...] = ()


class AnonymousSessionSafetyContract(BaseModel):
    """Strictest-wins anonymous session safety contract omitting per-trigger seat attribution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rating: ContentRatingMatrix = Field(default_factory=ContentRatingMatrix)
    lines: tuple[TriggerBoundaryEntry, ...] = ()
    veils: tuple[TriggerBoundaryEntry, ...] = ()
    merged_seat_count: int = Field(default=0, ge=0)


class SafetyFilterHitRecord(BaseModel):
    """Local-only audit entry recording a safety filter or refusal recovery hit (ADR-0080)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    hit_id: str = Field(min_length=1)
    modality: SafetyModality
    matched_trigger_id: str = Field(min_length=1)
    boundary: SafetyBoundaryKind
    matched_term: str
    action_taken: SafetyActionTaken
    sequence_no: int = Field(ge=1)


class SafetyCheckResult(BaseModel):
    """Outcome of checking narrative or media prompt output against the active safety contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    action_taken: SafetyActionTaken
    output_text: str
    matched_triggers: tuple[str, ...] = ()
    matched_terms: tuple[str, ...] = ()
    regenerated: bool = False
    provider_refusal_recovered: bool = False
    hit_records: tuple[SafetyFilterHitRecord, ...] = ()


class XCardEventRecord(BaseModel):
    """Audited instant X-Card / Pause / Veil / Rewind intervention record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    xcard_id: str = Field(min_length=1)
    mode: XCardMode
    anonymous: bool = True
    actor_seat_id: str | None = None
    added_line_trigger: TriggerBoundaryEntry | None = None
    rewound_to_seq: int | None = None
    halted_streams: tuple[str, ...] = ("ai_text", "tts", "image")
    fade_text: str = ""


class AccessibilityProfile(BaseModel):
    """Local client visual impairment, typography, contrast, and screen-reader profile."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    cvd_mode: CvdMode = "none"
    dual_encoding_enabled: bool = True
    ui_scale_percent: int = Field(default=100, ge=100, le=200)
    mud_font_size_px: int = Field(default=16, ge=12, le=32)
    line_height: float = Field(default=1.5, ge=1.2, le=2.2)
    font_family: AccessibilityFont = "default"
    high_contrast: bool = False
    reduced_motion: bool = False
    aria_live_enabled: bool = True
    vtt_grid_reader_enabled: bool = True
