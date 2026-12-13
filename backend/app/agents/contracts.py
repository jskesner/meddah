"""Shared frozen Pydantic v2 contracts for Phase 4 deterministic & AI GM directors."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm.vm import SceneState, VmEvent

DeedValence = Literal["positive", "neutral", "negative", "mixed"]
MemoryTier = Literal["scene", "session", "arc"]
MemoryProvenance = Literal["deterministic_digest", "tier_b_llm", "tier_c_llm", "user_edit"]
DispositionTier = Literal["hostile", "guarded", "neutral", "friendly", "trusted"]
DialogueSocialAction = Literal["persuade", "intimidate", "deceive", "bribe"]
StuntOutcomeKind = Literal[
    "improvised_damage_push",
    "inflict_condition",
    "create_advantage",
    "traverse_obstacle",
]
OracleOdds = Literal[
    "impossible",
    "unlikely",
    "fifty_fifty",
    "likely",
    "very_likely",
    "near_certain",
]
OracleFateVerdict = Literal["exceptional_yes", "yes", "no", "exceptional_no"]
CoGmDomain = Literal[
    "scene_description",
    "npc_dialogue",
    "combat_tactics",
    "rules_oracle",
    "world_generation",
]
CoGmAutomationMode = Literal["off", "suggest_whisper", "auto_execute"]


class DeedFact(BaseModel):
    """Canonical structured campaign fact surviving infinite sessions & Tier A/B hot-swaps."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    deed_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    event_seq: int = Field(ge=0)
    actor_id: str | None = None
    target_id: str | None = None
    location_id: str | None = None
    faction_ids: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    valence: DeedValence = "neutral"
    importance: int = Field(default=5, ge=1, le=10)
    summary: str = Field(min_length=1)
    pinned: bool = False
    soft_deleted: bool = False
    provenance: MemoryProvenance = "deterministic_digest"
    created_at_iso: str = "2026-01-01T00:00:00Z"


class EpisodicMemorySummary(BaseModel):
    """Hierarchical rolling scene -> session -> arc summary with decay & pin protection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    tier: MemoryTier
    scope_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    importance: int = Field(default=5, ge=1, le=10)
    decay_score: float = Field(default=1.0, ge=0.0, le=1.0)
    pinned: bool = False
    source_deed_ids: tuple[str, ...] = ()
    provenance: MemoryProvenance = "deterministic_digest"
    created_at_iso: str = "2026-01-01T00:00:00Z"


class DialogueOutcomeSpec(BaseModel):
    """Deterministic engine side effects linked to selecting a dialogue topic chip."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reveal_clue_ids: tuple[str, ...] = ()
    grant_item_ids: tuple[str, ...] = ()
    unlock_merchant_tier: str | None = None
    advance_clock_id: str | None = None
    advance_clock_delta: int = 0
    trust_delta: int = 0
    respect_delta: int = 0
    fear_delta: int = 0
    emit_deed_tag: str | None = None


class NpcKnowledgeEntry(BaseModel):
    """Indexed topic/rumor entry with unlock preconditions & disposition-tiered text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    topic_label: str = Field(min_length=1)
    keywords: tuple[str, ...] = ()
    is_rumor: bool = False
    min_disposition_tier: DispositionTier = "hostile"
    required_clue_ids: tuple[str, ...] = ()
    required_item_ids: tuple[str, ...] = ()
    required_deed_tags: tuple[str, ...] = ()
    required_clock_id: str | None = None
    required_clock_min: int = 0
    responses_by_tier: dict[DispositionTier, str] = Field(default_factory=dict)
    default_response: str = Field(min_length=1)
    outcome: DialogueOutcomeSpec = Field(default_factory=DialogueOutcomeSpec)


class NpcDialogueProfile(BaseModel):
    """Deterministic Tier-A dialogue profile, disposition matrix & bark fallbacks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    npc_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    temperament: str = "pragmatic"
    trust: int = 0
    respect: int = 0
    fear: int = 0
    persuasion_clocks: dict[str, int] = Field(default_factory=dict)
    social_action_bindings: dict[DialogueSocialAction, str] = Field(default_factory=dict)
    knowledge_entries: tuple[NpcKnowledgeEntry, ...] = ()
    unknown_topic_barks: dict[str, str] = Field(
        default_factory=lambda: {
            "pragmatic": "That falls outside anything I can confirm.",
            "cynical": "You're chasing wind if you expect an answer from me.",
            "devout": "The signs reveal nothing of that matter.",
            "jovial": "Ha! Ask someone who keeps better records than I do!",
        }
    )


class DialogueTopicChip(BaseModel):
    """Clickable hypertext MUD topic chip with explicit lock/unlock indicator."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str
    label: str
    is_rumor: bool = False
    unlocked: bool = True
    lock_reason: str = ""
    social_action: DialogueSocialAction | None = None


class DialogueReplyResult(BaseModel):
    """Output from selecting a topic chip, freeform question, or social contest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    npc_id: str
    npc_name: str
    matched_entry_id: str | None = None
    disposition_tier: DispositionTier
    reply_text: str
    matched_via: Literal["topic_chip", "fts5_query", "social_valence", "social_contest", "fallback"]
    trust_after: int
    respect_after: int
    fear_after: int
    outcome: DialogueOutcomeSpec = Field(default_factory=DialogueOutcomeSpec)


class RollPromptProposal(BaseModel):
    """Deterministic roll/stunt proposal emitted from freeform player intent."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    action_summary: str = Field(min_length=1)
    matched_action_id: str | None = None
    matched_resolution_id: str | None = None
    matched_property_id: str | None = None
    difficulty_target: int = Field(default=12, ge=1)
    stakes_summary: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    is_improvised_stunt: bool = False
    available_outcomes: tuple[StuntOutcomeKind, ...] = (
        "improvised_damage_push",
        "inflict_condition",
        "create_advantage",
        "traverse_obstacle",
    )
    suggested_condition_id: str | None = None
    target_entity_id: str | None = None


class StuntResolutionResult(BaseModel):
    """Replay-safe audit outcome of resolving an improvised stunt or proposed check."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_id: str
    chosen_outcome: StuntOutcomeKind
    success: bool
    roll_total: int | float
    roll_breakdown: str
    applied_summary: str
    scene_state: SceneState
    events: tuple[VmEvent, ...]


class OracleFateResult(BaseModel):
    """Result of querying the built-in Mythic-style Solo RPG Fate Oracle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str = Field(min_length=1)
    odds: OracleOdds
    chaos_factor: int = Field(ge=1, le=9)
    threshold_yes: int = Field(ge=1, le=100)
    roll_d100: int = Field(ge=1, le=100)
    verdict: OracleFateVerdict
    complication_triggered: bool = False
    complication_focus: str | None = None
    meaning_action: str | None = None
    meaning_theme: str | None = None


class MeaningRollResult(BaseModel):
    """Four-axis solo meaning spark rolled deterministically from oracle word tables."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: str
    theme: str
    descriptor: str
    twist: str


class TacticalActionScore(BaseModel):
    """Deterministic <1ms tactical utility score for a legal Ruleset ActionBlock."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str
    label: str
    target_id: str | None = None
    score: float
    rationale: str


class DirectorTurnResponse(BaseModel):
    """Unified output produced by DeterministicGmDirector across all 5 Co-GM domains."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    domain: CoGmDomain
    mode: CoGmAutomationMode
    executed: bool
    narrative_text: str = ""
    dialogue_reply: DialogueReplyResult | None = None
    tactical_recommendations: tuple[TacticalActionScore, ...] = ()
    roll_proposal: RollPromptProposal | None = None
    citations: tuple[str, ...] = ()
    expanded_node_id: str | None = None
