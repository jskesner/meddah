"""Authoritative Pydantic schemas for Phase 3A event-sourced storage, packages & handouts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.ruleset_vm import EntityState, InventoryGraphState, PackageManifest, ScalarValue

SessionPhase = Literal["setup", "active", "wrapping_up", "ended", "interrupted"]
ProviderCategory = Literal["llm", "image", "tts"]
BudgetOverrunPolicy = Literal["warn_and_continue", "pause_and_fallback", "ask_each_time"]
HandoutKind = Literal["document", "image", "audio", "clue"]
HandoutVisibilityMode = Literal["gm_only", "all_party", "selected_seats"]
JournalTier = Literal["private_player", "shared_party", "gm_only"]
CodexCategory = Literal["npc", "location", "faction", "bestiary", "artifact"]
LogChannel = Literal["ic_narrative", "combat_rolls", "comms_whispers", "ooc_system"]
PackageArchiveType = Literal["ruleset", "world", "campaign", "character"]
SheetExportVariant = Literal["filled", "blank", "compact", "full"]


class CampaignPins(BaseModel):
    """Pinned versions & hashes recorded in `<campaign_dir>/pins.json`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    ruleset_id: str = Field(min_length=1)
    ruleset_hash: str = Field(min_length=1)
    ruleset_version: str = Field(default="0.1.0", min_length=1)
    world_id: str = ""
    world_hash: str = ""
    schema_version: str = Field(default="0.3.0", min_length=1)
    active_branch_id: str = Field(default="main", min_length=1)
    scene_seed: str = Field(min_length=1)


class TimelineBranch(BaseModel):
    """Named timeline branch supporting undo/rewind & 'What-If' timeline forks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    branch_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    parent_branch_id: str | None = None
    fork_event_seq: int = Field(default=0, ge=0)
    head_event_seq: int = Field(default=0, ge=0)
    head_state_hash: str = Field(min_length=1)
    created_at_iso: str = Field(min_length=1)


class CheckpointRecord(BaseModel):
    """Immutable state snapshot anchored to a specific branch & event sequence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    checkpoint_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1)
    event_seq: int = Field(ge=0)
    state_hash: str = Field(min_length=1)
    label: str = Field(min_length=1)
    created_at_iso: str = Field(min_length=1)


class BackupManifest(BaseModel):
    """Metadata describing a rolling zip backup of a WAL-checkpointed campaign folder."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    backup_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    archive_path: str = Field(min_length=1)
    archive_sha256: str = Field(min_length=1)
    event_seq: int = Field(ge=0)
    state_hash: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    created_at_iso: str = Field(min_length=1)


class RecoveryReport(BaseModel):
    """Outcome of replay verification, projection auto-repair, or backup restoration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1)
    verified: bool
    repaired: bool = False
    replayed_events: int = Field(ge=0)
    expected_state_hash: str = Field(min_length=1)
    actual_state_hash: str = Field(min_length=1)
    detail: str = ""


class SessionRecord(BaseModel):
    """Persisted lifecycle record tracking Setup -> Active -> Wrapping Up -> Ended."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    branch_id: str = Field(default="main", min_length=1)
    phase: SessionPhase = "setup"
    started_at_iso: str = Field(min_length=1)
    ended_at_iso: str | None = None
    start_event_seq: int = Field(default=0, ge=0)
    end_event_seq: int | None = Field(default=None, ge=0)
    start_world_seconds: int = Field(default=0, ge=0)
    end_world_seconds: int | None = Field(default=None, ge=0)
    wrap_up_suggested: bool = False
    wrap_up_reason: str = ""


class SessionPipelineStepResult(BaseModel):
    """Execution status for one step in the End-of-Session report pipeline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    step_id: str = Field(min_length=1)
    status: Literal["completed", "skipped", "failed"]
    detail: str = ""


class SessionReportBundle(BaseModel):
    """Generated outputs & step statuses produced by the End-of-Session pipeline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    checkpoint_id: str | None = None
    backup_path: str | None = None
    mechanical_summary: dict[str, ScalarValue] = Field(default_factory=dict)
    player_report_paths: dict[str, str] = Field(default_factory=dict)
    gm_report_paths: dict[str, str] = Field(default_factory=dict)
    steps: tuple[SessionPipelineStepResult, ...] = ()


class PriceTableEntry(BaseModel):
    """Editable unit price configuration for cloud/local provider cost estimation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    category: ProviderCategory
    input_usd_per_1m_tokens: float = Field(default=0.0, ge=0.0)
    output_usd_per_1m_tokens: float = Field(default=0.0, ge=0.0)
    cached_usd_per_1m_tokens: float = Field(default=0.0, ge=0.0)
    per_image_usd: float = Field(default=0.0, ge=0.0)
    usd_per_1k_chars: float = Field(default=0.0, ge=0.0)
    is_local: bool = False
    notes: str = "Prices may be stale; edit in settings for your current plan."


class UsageLedgerEntry(BaseModel):
    """Single non-replayable provider usage record stored separately from events."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    session_id: str = Field(default="default", min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    category: ProviderCategory
    task_id: str = Field(min_length=1)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    images_count: int = Field(default=0, ge=0)
    tts_chars: int = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    estimated_cost_usd: float = Field(default=0.0, ge=0.0)
    token_source: Literal["provider", "estimated"] = "provider"
    day_iso: str = Field(min_length=1)
    created_at_iso: str = Field(min_length=1)


class BudgetConfig(BaseModel):
    """Optional session, campaign, and daily budget caps across provider categories."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_cap_usd: float | None = Field(default=None, ge=0.0)
    campaign_cap_usd: float | None = Field(default=None, ge=0.0)
    daily_cap_usd: float | None = Field(default=None, ge=0.0)
    category_caps_usd: dict[ProviderCategory, float] = Field(default_factory=dict)
    confirm_threshold_usd: float = Field(default=0.25, ge=0.0)
    overrun_policy: BudgetOverrunPolicy = "warn_and_continue"


class BudgetCheckResult(BaseModel):
    """Pre-call budget evaluation signal returned before dispatching a provider request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool = True
    warning_80_pct: bool = False
    exceeded_100_pct: bool = False
    requires_confirmation: bool = False
    overrun_policy: BudgetOverrunPolicy = "warn_and_continue"
    reasons: tuple[str, ...] = ()
    current_spend_usd: float = Field(default=0.0, ge=0.0)


class UsageSummary(BaseModel):
    """Aggregated token/latency/spend totals grouped by provider and task."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    total_calls: int = Field(default=0, ge=0)
    total_prompt_tokens: int = Field(default=0, ge=0)
    total_completion_tokens: int = Field(default=0, ge=0)
    total_cached_tokens: int = Field(default=0, ge=0)
    total_cost_usd: float = Field(default=0.0, ge=0.0)
    by_provider: dict[str, float] = Field(default_factory=dict)
    by_task: dict[str, float] = Field(default_factory=dict)
    by_category: dict[str, float] = Field(default_factory=dict)


class HandoutBlock(BaseModel):
    """Campaign-scoped handout (ciphered letter, image/map, audio clip, or clue)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    handout_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    kind: HandoutKind = "document"
    markdown_body: str = ""
    media_sha256: str = ""
    media_mime: str = ""
    language_id: str | None = None
    clue_id: str | None = None
    visibility_mode: HandoutVisibilityMode = "gm_only"
    allowed_seat_ids: tuple[str, ...] = ()
    pinned_in_drawer: bool = False
    attached_room_id: str | None = None
    attached_entity_id: str | None = None
    attached_quest_id: str | None = None
    tags: tuple[str, ...] = ()
    folder: str = ""
    gm_notes: str = ""
    source_label: str = ""
    license_note: str = ""


class HandoutVisibilityEvent(BaseModel):
    """Replayable audit record capturing handout visibility & show-to-player transitions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1)
    handout_id: str = Field(min_length=1)
    visibility_mode: HandoutVisibilityMode
    allowed_seat_ids: tuple[str, ...] = ()
    pop_up: bool = False
    actor_seat_id: str = Field(min_length=1)
    recorded_at_iso: str = Field(min_length=1)


class JournalEntry(BaseModel):
    """Private scratchpad, shared party journal, or GM prep note with @backlinks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    tier: JournalTier = "shared_party"
    author_seat_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    markdown_body: str = ""
    backlinks: tuple[str, ...] = ()
    updated_at_iso: str = Field(min_length=1)


class CodexEntry(BaseModel):
    """Fog-of-War campaign Lore Codex & Bestiary knowledge entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entry_id: str = Field(min_length=1)
    category: CodexCategory
    title: str = Field(min_length=1)
    summary: str = ""
    known_traits: dict[str, str] = Field(default_factory=dict)
    hidden_traits: dict[str, str] = Field(default_factory=dict)
    discovered_by_seats: tuple[str, ...] = ()
    discovered_all_party: bool = False
    gm_secrets: str = ""
    source_ref: str = ""


class ChronicleLogEntry(BaseModel):
    """Indexed MUD log entry backing channel filtering, FTS5 search & Chronicle export."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    log_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    session_id: str = Field(default="default", min_length=1)
    branch_id: str = Field(default="main", min_length=1)
    event_seq: int = Field(default=0, ge=0)
    channel: LogChannel = "ic_narrative"
    speaker_name: str = ""
    room_id: str = ""
    text: str = ""
    roll_detail: str = ""
    visible_to_seats: tuple[str, ...] = ()
    gm_only: bool = False
    handout_id: str | None = None
    created_at_iso: str = Field(min_length=1)


class MomentBookmark(BaseModel):
    """Highlighted campaign log moment pinned into the session Highlights Drawer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bookmark_id: str = Field(min_length=1)
    log_id: str = Field(min_length=1)
    tag: str = Field(min_length=1)
    seat_id: str = Field(min_length=1)
    created_at_iso: str = Field(min_length=1)


class PackageArchiveManifest(BaseModel):
    """Root `manifest.json` embedded in portable `.rpgrules`/`.rpgworld`/`.rpgcampaign` archives."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    package_type: PackageArchiveType
    package_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(default="0.1.0", min_length=1)
    schema_version: str = Field(default="0.3.0", min_length=1)
    engine_min_version: str = Field(default="0.3.0", min_length=1)
    content_hash: str = Field(min_length=1)
    dependency_hashes: dict[str, str] = Field(default_factory=dict)
    license: str = "AGPL-3.0-only"
    attribution: str = ""
    redacted_compendium: bool = True
    player_safe: bool = False
    signature_alg: str | None = None
    signature_hex: str | None = None
    created_at_iso: str = Field(min_length=1)


class PortableCharacterPayload(BaseModel):
    """Self-contained `.rpgcharacter` archive payload preserving sheet, gear & history."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    character_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    source_ruleset_id: str = Field(min_length=1)
    source_ruleset_hash: str = Field(min_length=1)
    entity: EntityState
    inventory: InventoryGraphState | None = None
    biography: str = ""
    portrait_ref: str = ""
    advancement_history: tuple[str, ...] = ()
    package_manifest: PackageManifest | None = None


class CharacterImportReport(BaseModel):
    """Compatibility & sanitization summary returned when importing a `.rpgcharacter`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    character_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    hash_match: Literal["exact", "compatible_minor", "mismatch"]
    missing_properties: tuple[str, ...] = ()
    missing_pools: tuple[str, ...] = ()
    stripped_quest_items: tuple[str, ...] = ()
    pending_host_approval: bool = False
    signature_verified: bool | None = None
    character: PortableCharacterPayload
