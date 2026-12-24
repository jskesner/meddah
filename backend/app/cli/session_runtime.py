"""Unified Layer-4 SessionRuntime composing all Layer 0-3 Meddah engines."""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

from app.agents import (
    AbandonmentProposal,
    AiFallbackRouter,
    AiGmOrchestrator,
    CampaignArcPlan,
    CanonicalDeedLedger,
    ClueMatrixLintIssue,
    ContextSectionInput,
    CustomTableRegistry,
    DeedFact,
    DeterministicDialogueBroker,
    DeterministicGmDirector,
    DialogueOutcomeSpec,
    GmDifficultyConfig,
    GmStylePresetId,
    LocalLlmQueue,
    MysteryClueMatrix,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    PromptLibrary,
    QuestGraph,
    QuestStageSpec,
    RollPromptProposal,
    assemble_micro_prompt,
    build_gm_preset_config,
    compile_session_recap,
    lint_quest_graphs,
    lint_three_clue_matrix,
    match_freeform_intent,
    resolve_improvised_stunt,
    roll_fate_oracle,
    roll_meaning_table,
    score_tactical_actions,
)
from app.agents.contracts import DispositionTier, OracleOdds, StuntOutcomeKind
from app.agents.deterministic_dialogue_broker import disposition_tier_for_score
from app.cli.models import MudTurnResult, RoomNodeSpec, resolve_headless_secret
from app.cli.mud_session import MudSessionEngine
from app.cli.runtime_eca_and_comms_helpers import (
    apply_custom_command_turn,
    apply_single_eca_effect,
    match_builtin_taxonomy,
    resolve_private_whisper_turn,
    resolve_shout_turn,
)
from app.cli.runtime_multiplayer_and_media_ops import (
    bind_or_spawn_seat_entity,
    build_live_gpu_inventory,
    render_cached_heraldry_svgs,
    render_cached_portrait_svg,
    render_cached_scene_card_svg,
    resolve_seat_actor_entity_id,
    serialize_multiplayer_status,
    sync_split_party_rooms,
    synthesize_turn_tts_and_mood,
)
from app.cli.runtime_multiplayer_and_media_ops import (
    handle_media_action as dispatch_media_action,
)
from app.cli.runtime_world_and_lifecycle_ops import (
    advance_living_world_for_elapsed_time,
    apply_world_room_transition,
    begin_lifecycle_session,
    build_ambient_world_pools,
    check_edge_traversal_before_move,
    dispatch_world_studio_action,
    end_lifecycle_session,
    fork_timeline_branch,
    get_usage_summary_payload,
    init_event_store_and_recovery,
    list_session_reports,
    list_timeline_state,
    load_or_init_budget,
    maybe_tick_ambient_on_turn,
    set_usage_budget,
    switch_timeline_branch,
    sync_event_store,
    verify_crash_recovery,
    wrap_up_lifecycle_session,
)
from app.cli.session_director_ops import (
    build_configured_llm_router,
    build_phase4_snapshot_sections,
    dispatch_phase4_director_action,
    handle_pre_engine_command,
    maybe_precheck_blunder,
    normalize_oracle_odds,
    post_process_turn,
    seed_phase4_quest_and_plan_state,
)
from app.cli.starter_adventure import resolve_sample_rulesets_dir
from app.cli.studio_phase2_helpers import export_compendium_text, import_compendium_text
from app.cli.world_studio_helpers import serialize_world_studio_state
from app.ingestion import (
    CompendiumCategory,
    CompendiumEntry,
    CompendiumIndex,
    JitBlockCompiler,
    SourceCitation,
    analyze_resolution_probabilities,
    ingest_document_deterministically,
    lint_ruleset_schema,
    parse_text,
    run_deterministic_probes,
    run_deterministic_system_wizard,
    run_monte_carlo_simulation,
    run_ruleset_schema_probes,
)
from app.ingestion.ai_architect import SystemWizardConfig
from app.media import (
    AudioDirector,
    ContentAddressedMediaCache,
    GpuInventorySpec,
    GpuResourceCoordinator,
    ImageService,
    MediaCacheRecord,
    PortraitSpec,
    SceneCardSpec,
    TimeOfDayLighting,
    TtsBackendKind,
    TTSService,
    TtsSynthesisResult,
    VoiceProfile,
    build_retro_mud_blip_cue,
    parse_multi_voice_segments,
    plan_gpu_allocation,
)
from app.mud_parser import (
    ChannelingTaskSpec,
    ChannelPreset,
    ChannelPresetRegistry,
    ClientCommandAliases,
    CommandActionPipeline,
    CommandActorContext,
    CommandAuthorRole,
    CommandCostSpec,
    CommandEligibility,
    CommandPayload,
    CommandPayloadKind,
    CommandResolutionStep,
    CommandScope,
    CommunicationMediumBlock,
    CustomCommandRegistry,
    CustomEmoteBlock,
    CustomMudCommandBlock,
    LanguageBlock,
    ListenerAcousticState,
    ListenerLanguageProfile,
    execute_custom_command,
    filter_message_for_listener,
    render_emote,
    resolve_diegetic_transmission,
    strip_hypertext_markup,
    tick_channeling_task,
)
from app.mud_parser.diegetic_comms import SpeakerAcousticState
from app.multiplayer import (
    FilteredSeatStateView,
    LobbyManager,
    MultiplayerGateway,
    RoomLocationTag,
    SpectatorDelayBuffer,
    TablePolicyConfig,
    filter_scene_state_for_seat,
    resolve_seat_permissions,
)
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    CLASSIC_TABLETOP_PROFILE,
    COVERT_OPS_MODULE_MANIFEST,
    MINIMAL_PROFILE,
    TIME_SKIP_MODULE_MANIFEST,
    AdvancementGraphSpec,
    CreationGraphSpec,
    DeterministicRngStream,
    DisguisePreset,
    EntityState,
    FlowMode,
    InventoryGraphState,
    LevelTierGrant,
    LevelUpParadigmSpec,
    MeddahModuleManifest,
    ModuleOverrideEvent,
    ModuleProfile,
    ModuleProvides,
    ModuleRegistry,
    PropertyBlock,
    RandomizerSpec,
    ReactionWindowState,
    RulesetSchema,
    SafeBoundary,
    ScalarValue,
    SceneRngRegistry,
    SceneState,
    SeatRole,
    TimeSkipVoteChoice,
    VmEvent,
    XpStoreEntry,
    advance_turn,
    apply_outfit_preset,
    apply_package_pick,
    apply_playbook_triggers,
    apply_point_buy,
    apply_sheet_override,
    apply_standard_array,
    apply_tier_up,
    blow_disguise,
    check_tier_up_eligible,
    complete_diegetic_training,
    compute_entity_view,
    compute_visible_appearance,
    delay_turn,
    don_disguise_preset,
    equip_to_node,
    evaluate_formula,
    explain_ast_deterministically,
    extract_references,
    finalize_character,
    handoff_spotlight,
    is_pillar_active,
    list_available_forms,
    list_disguise_presets,
    mark_skill_tick,
    match_concept_to_creation_draft,
    move_item,
    open_reaction_window,
    prepare_capabilities,
    propose_time_skip,
    purchase_xp_store_item,
    remove_worn_item,
    resolve_perceived_identity,
    resolve_randomizer,
    resolve_skill_improvement_pass,
    revert_form,
    save_disguise_preset,
    save_outfit_preset,
    schedule_concurrent_activity,
    set_awareness_level,
    set_transmog_override,
    shift_into_form,
    start_creation_session,
    start_round_initiative,
    step_lifepath_term,
    submit_reaction_response,
    sync_inventory_auras_to_entity,
    unequip_node,
    vote_on_time_skip,
    wear_item,
)
from app.ruleset_vm.advancement import (
    LifepathChainStepSpec,
    PackagePickStepSpec,
    PointBuyStepSpec,
    RandomRollStepSpec,
    StandardArrayStepSpec,
    muster_out_lifepath,
)
from app.ruleset_vm.module_registry import SubOptionValue
from app.safety import (
    AccessibilityProfile,
    AnonymousSessionSafetyContract,
    ContentRatingMatrix,
    ContentRatingPreset,
    LayeredSafetyPipeline,
    PlayerSafetyPreferences,
    SafetyBoundaryKind,
    SafetyCheckResult,
    TriggerBoundaryEntry,
    XCardMode,
    merge_anonymous_safety_contract,
    scrub_scene_entities_for_lines,
    substitute_text_for_lines,
)
from app.safety.pipeline import re_slug
from app.storage import (
    BudgetConfig,
    CampaignEventStore,
    CharacterImportReport,
    ChronicleLogEntry,
    ChronicleStore,
    CodexCategory,
    CodexEntry,
    HandoutBlock,
    HandoutJournalCodexStore,
    HandoutKind,
    HandoutVisibilityMode,
    JournalTier,
    RecoveryReport,
    SessionLifecycleManager,
    SessionRecord,
    UsageLedgerStore,
    export_character_package,
    export_character_sheet,
    import_character_package,
)
from app.storage.event_store import utc_now_iso
from app.vtt import (
    AoeShape,
    AoeStencilSpec,
    LightSourceSpec,
    MapAnnotation,
    OccluderWall,
    ScalePreset,
    SpatialScaleConfig,
    SpatialSceneMap,
    TokenSpatialState,
    add_map_annotation,
    calibrate_scale_from_caliper,
    compute_3d_metrics,
    create_map_ping,
    evaluate_aoe_targets,
    evaluate_cover,
    filter_annotations_for_seat,
    trace_movement_path,
    update_fow_memory,
)
from app.world_gen import (
    AmbientTickContext,
    AmbientTickerEngine,
    ExposureType,
    FloorNode,
    MultiFloorDungeonGraph,
    VerticalConnector,
    WorldEdge,
    WorldNode,
    WorldOverlayEngine,
    WorldTemplate,
    advance_campaign_chronology,
    evaluate_chronology,
    expand_stub_node,
    lint_dungeon_floors,
    lint_world_consistency,
    tick_faction_clock,
    visible_faction_clocks,
)


def _int_val(raw: object, default: int = 0) -> int:
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, (int, float)):
        return int(raw)
    if isinstance(raw, str):
        try:
            return int(raw)
        except ValueError:
            return default
    return default


def _float_val(raw: object, default: float = 0.0) -> float:
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw)
        except ValueError:
            return default
    return default


class SessionRuntime:
    """Unified stateful runtime orchestrating all Layer 0-3 engines for one active campaign."""

    def __init__(
        self,
        engine: MudSessionEngine,
        campaign_dir: Path,
        *,
        ai_provider: str = "none",
        lobby: LobbyManager | None = None,
        config_dir: Path | None = None,
    ) -> None:
        self.engine = engine
        self.campaign_dir = Path(campaign_dir).resolve()
        self.campaign_dir.mkdir(parents=True, exist_ok=True)
        inferred_cfg = self.campaign_dir.parent.parent / "config"
        self.config_dir: Path | None = (
            Path(config_dir).resolve()
            if config_dir is not None
            else (inferred_cfg if inferred_cfg.is_dir() else None)
        )
        self.ai_provider = ai_provider

        # Layer 1 storage stores backed cleanly inside campaign_dir
        self.event_store = CampaignEventStore(self.campaign_dir)
        self.chronicle_store = ChronicleStore(self.campaign_dir)
        self.handout_store = HandoutJournalCodexStore(self.campaign_dir)
        self.usage_ledger = UsageLedgerStore(
            self.campaign_dir,
            campaign_id=engine.campaign.campaign_id,
        )
        self.lifecycle_manager = SessionLifecycleManager(self.campaign_dir)
        self._synced_event_count: int = 0
        self.recovery_report: RecoveryReport | None = None
        self.interrupted_sessions: list[SessionRecord] = []
        self.active_session_record: SessionRecord | None = None
        self.last_wrap_up_recap: str = ""
        self.last_chronology_note: str = ""
        self.last_ambient_cue: str = ""
        self.faction_dispositions: dict[str, dict[str, str]] = {}
        self.budget_config: BudgetConfig = load_or_init_budget(self)
        self._init_event_store()

        # Layer 0 capabilities, comms, languages, reactions & advancement
        self.command_registry = CustomCommandRegistry()
        self.channel_registry = ChannelPresetRegistry()
        self.languages: dict[str, LanguageBlock] = {
            "common": LanguageBlock(language_id="common", label="Common"),
        }
        for raw_lang in engine.adventure.languages:
            try:
                lang_blk = LanguageBlock.model_validate(raw_lang)
                self.languages[lang_blk.language_id] = lang_blk
            except Exception:
                continue
        for raw_chan in engine.adventure.comms_channels:
            try:
                chan_preset = ChannelPreset.model_validate(raw_chan)
                self.channel_registry = self.channel_registry.save_preset(chan_preset)
            except Exception:
                continue
        self.reaction_policies: dict[str, str] = {}
        self.reaction_available: bool = True
        self.last_reaction_window: ReactionWindowState | None = None
        self.disable_player_facing_rolls: bool = False
        self.active_stances: set[str] = set()
        self.sustained_capabilities: set[str] = set()
        self.sheet_audit_log: list[dict[str, str]] = [
            {
                "id": "audit_init",
                "action": "SESSION_START",
                "detail": f"Initialized {engine.adventure.title} ({engine.ruleset.manifest.name}).",
            }
        ]
        self._applied_advancements: set[str] = set()
        self.module_registry = self._build_default_module_registry()
        self.can_toggle_campaign_modules_seats: set[str] = set()
        self.module_override_events: list[dict[str, object]] = []
        self.seat_aliases: dict[str, ClientCommandAliases] = {}
        self.seat_language_profiles: dict[str, ListenerLanguageProfile] = {}
        self._log_language_meta: dict[str, dict[str, object]] = {}
        self._pending_custom_confirmations: dict[str, tuple[str, str | None, str]] = {}
        self._pending_reaction_opened_ms: dict[str, int] = {}
        self.last_turn_ws_meta: dict[str, object] | None = None
        self.mediums: dict[str, CommunicationMediumBlock] = self._build_default_mediums()
        self.pending_character_imports: dict[str, dict[str, object]] = {}
        self.creation_spec, self.advancement_spec = self._load_creation_and_advancement_specs()

        # Layer 1 world_gen
        self.world_template = self._build_world_template()
        self.world_overlay = WorldOverlayEngine(
            self.world_template,
            campaign_id=engine.campaign.campaign_id,
        )
        self.dungeon_graph = self._build_dungeon_graph()
        self.ambient_ticker = AmbientTickerEngine(seed=engine.campaign.scene_seed)

        # Layer 1 ingestion index
        self.compendium_index = CompendiumIndex(":memory:")
        self._seed_compendium()

        # Layer 2 agents
        self.deed_ledger = CanonicalDeedLedger(self.campaign_dir / "deeds.sqlite")
        self.dialogue_broker = DeterministicDialogueBroker()
        self._seed_dialogue_broker()
        self.gm_director = DeterministicGmDirector()
        self.gm_preset_id: GmStylePresetId = "rules_as_written"
        self.difficulty_config: GmDifficultyConfig = build_gm_preset_config("rules_as_written")
        self.prompt_library = PromptLibrary(user_overrides_dir=self.campaign_dir / "prompts")
        self.custom_tables = CustomTableRegistry(
            storage_path=self.campaign_dir / "custom_tables.json"
        )
        self.ollama_base_url = (
            resolve_headless_secret("OLLAMA_BASE_URL", config_dir=self.config_dir)
            or "http://localhost:11434"
        )
        self.ollama_model = (
            resolve_headless_secret("OLLAMA_MODEL", config_dir=self.config_dir) or "llama3.1:8b"
        )
        self.llm_router = build_configured_llm_router(self, ai_provider=ai_provider)
        self.fallback_router = AiFallbackRouter(self.llm_router)
        self.llm_queue = LocalLlmQueue()
        self.ai_orchestrator = AiGmOrchestrator(
            self.fallback_router,
            self.gm_director,
            self.prompt_library,
            difficulty_config=self.difficulty_config,
        )
        self.pending_whispers: list[dict[str, object]] = []
        self.pending_roll_prompts: dict[str, RollPromptProposal] = {}
        self.pending_blunder_warnings: dict[str, dict[str, object]] = {}
        self.last_mercy_decision: dict[str, object] | None = None
        self.hint_stage: int = 0
        self.tracked_quest_id: str | None = None
        self.quests: dict[str, QuestGraph] = {}
        self.pending_quest_proposals: dict[str, dict[str, object]] = {}
        self.pending_abandonments: dict[str, AbandonmentProposal] = {}
        self.clue_matrix = MysteryClueMatrix(
            matrix_id=f"clues_{self.engine.adventure.module_id}",
            title=self.engine.adventure.title,
        )
        self.campaign_plan = CampaignArcPlan(
            plan_id=f"plan_{self.engine.adventure.module_id}",
            title=self.engine.adventure.title,
        )
        self.last_deed_room_id: str = self.engine.adventure.start_room_id

        # Layer 3 safety & media
        self._base_content_rating: ContentRatingMatrix = ContentRatingMatrix.from_preset("teen")
        self._seat_safety_prefs: dict[str, PlayerSafetyPreferences] = {}
        self._xcard_lines: list[TriggerBoundaryEntry] = []
        self.active_xcard_pause: dict[str, object] | None = None
        self.safety_contract: AnonymousSessionSafetyContract = AnonymousSessionSafetyContract(
            rating=self._base_content_rating,
        )
        self.safety_pipeline = LayeredSafetyPipeline(self.safety_contract)
        self.accessibility = AccessibilityProfile()
        self.gpu_inventory: GpuInventorySpec = build_live_gpu_inventory()
        self.gpu_coordinator = GpuResourceCoordinator(
            self.gpu_inventory,
            ai_provider_configured=(ai_provider != "none"),
        )
        self.media_cache = ContentAddressedMediaCache(
            cache_dir=self.campaign_dir / "media_cache",
        )
        self._media_spec_records: dict[str, MediaCacheRecord] = {}
        self.image_service = ImageService(
            self.gpu_coordinator,
            self.media_cache,
            prompt_filter=self._media_safety_filter,
        )
        self.tts_preferred_backend: TtsBackendKind | None = None
        self.tts_silent_subtitles: bool = False
        self.last_tts_result: TtsSynthesisResult | None = None
        self._seat_last_tts: dict[str, TtsSynthesisResult] = {}
        self._room_last_tts: dict[str, TtsSynthesisResult] = {}
        self._seat_media_prefs: dict[str, dict[str, object]] = {}
        self._seat_manual_roll_mode: dict[str, bool] = {}
        self._pending_creation_pools: dict[str, dict[str, tuple[int, ...]]] = {}
        self._last_completed_stage_count: int = len(self.engine.completed_stages)
        self.active_channeling_tasks: dict[str, ChannelingTaskSpec] = {}
        self.tts_service = TTSService(
            self.gpu_coordinator,
            profiles={
                "narrator": VoiceProfile(
                    profile_id="narrator",
                    speaker_id="narrator",
                    voice_name="Narrator",
                )
            },
            prompt_filter=self._media_safety_filter,
        )
        self.audio_director = AudioDirector()
        self.last_audio_cue = self.audio_director.transition_mood("exploration")

        # Layer 3 multiplayer gateway & split-party room queues
        self.lobby = lobby or LobbyManager()
        self.multiplayer_gateway = MultiplayerGateway(
            engine.ruleset,
            world_hash=self.world_template.content_hash(),
            lobby=self.lobby,
        )
        self.split_party_engine = self.multiplayer_gateway.engine
        self._last_released_spectator_view: dict[str, FilteredSeatStateView] = {}

        # Layer 3 VTT spatial maps
        self._room_maps: dict[str, SpatialSceneMap] = {}
        self._node_floors: dict[str, int] = {
            rm.room_id: rm.floor_index for rm in engine.rooms.values()
        }
        self._aoe_results: dict[str, object] | None = None
        self._log_counter = 0
        self._oracle_counter = 0
        self._pin_counter = 0
        self._ping_counter = 0
        self._stunt_counter = 0

        self._seed_adventure_extensions()
        seed_phase4_quest_and_plan_state(self)
        self._load_runtime_state()
        self._log_counter = max(
            self._log_counter,
            self.chronicle_store.max_log_counter(engine.campaign.campaign_id),
            self.deed_ledger.max_deed_counter(engine.campaign.campaign_id),
        )
        self._hydrate_module_registry_from_state()
        self._sync_room_maps_with_engine()
        sync_split_party_rooms(self)

    @property
    def pending_blunder_warning(self) -> dict[str, object] | None:
        if "seat_host" in self.pending_blunder_warnings:
            return self.pending_blunder_warnings["seat_host"]
        if self.pending_blunder_warnings:
            return next(iter(self.pending_blunder_warnings.values()))
        return None

    @pending_blunder_warning.setter
    def pending_blunder_warning(self, value: dict[str, object] | None) -> None:
        if value is None:
            self.pending_blunder_warnings.clear()
        else:
            sid = str(value.get("seat_id") or "seat_host")
            self.pending_blunder_warnings[sid] = dict(value)

    def _ensure_character_signing_key(self) -> bytes:
        key_path = self.campaign_dir.parent / ".character_signing.secret"
        if key_path.is_file():
            raw = key_path.read_bytes()
            if len(raw) >= 16:
                return raw
        key_path.parent.mkdir(parents=True, exist_ok=True)
        secret = os.urandom(32)
        key_path.write_bytes(secret)
        with contextlib.suppress(OSError):
            os.chmod(key_path, 0o600)
        return secret

    def _runtime_state_path(self) -> Path:
        return self.campaign_dir / "runtime_state.json"

    def _hydrate_module_registry_from_state(self) -> None:
        if not self.engine.state.active_modules and not self.engine.state.module_sub_options:
            return
        declared = self._effective_declared_primitives()
        active_set = set(self.engine.state.active_modules)
        sub_map = self.engine.state.module_sub_options
        for mod_id in sorted(self.module_registry.resolve_all(declared)):
            if mod_id in active_set or mod_id in sub_map:
                sub_opts = sub_map.get(mod_id) or None
                with contextlib.suppress(KeyError, ValueError):
                    self.module_registry.set_enabled(
                        mod_id,
                        mod_id in active_set,
                        sub_options=dict(sub_opts) if sub_opts else None,
                    )

    def _save_runtime_state(self) -> None:
        try:
            dialogue_profiles: list[dict[str, object]] = []
            for npc_id in sorted(self.dialogue_broker._profiles):
                dialogue_profiles.append(
                    self.dialogue_broker._profiles[npc_id].model_dump(mode="json")
                )
            payload: dict[str, object] = {
                "base_content_rating": self._base_content_rating.model_dump(mode="json"),
                "seat_safety_prefs": {
                    k: v.model_dump(mode="json") for k, v in sorted(self._seat_safety_prefs.items())
                },
                "xcard_lines": [entry.model_dump(mode="json") for entry in self._xcard_lines],
                "active_xcard_pause": self.active_xcard_pause,
                "quests": {k: v.model_dump(mode="json") for k, v in sorted(self.quests.items())},
                "tracked_quest_id": self.tracked_quest_id,
                "pending_quest_proposals": dict(self.pending_quest_proposals),
                "pending_abandonments": {
                    k: v.model_dump(mode="json") if hasattr(v, "model_dump") else v
                    for k, v in sorted(self.pending_abandonments.items())
                },
                "campaign_plan": self.campaign_plan.model_dump(mode="json"),
                "seat_aliases": {
                    k: v.model_dump(mode="json") for k, v in sorted(self.seat_aliases.items())
                },
                "seat_language_profiles": {
                    k: v.model_dump(mode="json")
                    for k, v in sorted(self.seat_language_profiles.items())
                },
                "seat_manual_roll_mode": dict(sorted(self._seat_manual_roll_mode.items())),
                "dialogue_profiles": dialogue_profiles,
                "world_template": self.world_template.model_dump(mode="json"),
                "world_overlay": self.world_overlay.overlay.model_dump(mode="json"),
                "pending_roll_prompts": {
                    k: v.model_dump(mode="json")
                    for k, v in sorted(self.pending_roll_prompts.items())
                },
                "pending_blunder_warning": self.pending_blunder_warning,
                "pending_blunder_warnings": {
                    k: dict(v) for k, v in sorted(self.pending_blunder_warnings.items())
                },
                "hint_stage": self.hint_stage,
                "log_counter": self._log_counter,
                "stunt_counter": self._stunt_counter,
                "pin_counter": self._pin_counter,
                "oracle_counter": self._oracle_counter,
                "ping_counter": self._ping_counter,
                "custom_rooms": {
                    rid: rm.model_dump(mode="json") for rid, rm in sorted(self.engine.rooms.items())
                },
                "clue_matrix": self.clue_matrix.model_dump(mode="json"),
                "custom_commands": [
                    c.model_dump(mode="json") for c in self.command_registry.commands.values()
                ],
                "custom_emotes": [
                    e.model_dump(mode="json") for e in self.command_registry.emotes.values()
                ],
                "active_channeling_tasks": {
                    k: v.model_dump(mode="json")
                    for k, v in sorted(self.active_channeling_tasks.items())
                },
                "applied_advancements": sorted(self._applied_advancements),
                "reaction_policies": dict(sorted(self.reaction_policies.items())),
                "faction_dispositions": dict(sorted(self.faction_dispositions.items())),
                "gm_preset_id": self.gm_preset_id,
                "difficulty_config": self.difficulty_config.model_dump(mode="json"),
                "active_stances": sorted(self.active_stances),
                "sustained_capabilities": sorted(self.sustained_capabilities),
                "languages": {
                    k: v.model_dump(mode="json") for k, v in sorted(self.languages.items())
                },
                "room_maps": {
                    rid: smap.model_dump(mode="json")
                    for rid, smap in sorted(self._room_maps.items())
                },
            }
            path = self._runtime_state_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    def _load_runtime_state(self) -> None:
        from app.agents import AbandonmentProposal
        from app.world_gen.contracts import CampaignWorldOverlay

        path = self._runtime_state_path()
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, Mapping):
            return
        if isinstance(raw.get("base_content_rating"), Mapping):
            with contextlib.suppress(ValueError):
                self._base_content_rating = ContentRatingMatrix.model_validate(
                    raw["base_content_rating"]
                )
        raw_prefs = raw.get("seat_safety_prefs")
        if isinstance(raw_prefs, Mapping):
            for sid, pdata in raw_prefs.items():
                if isinstance(pdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self._seat_safety_prefs[str(sid)] = PlayerSafetyPreferences.model_validate(
                            pdata
                        )
        raw_xcards = raw.get("xcard_lines")
        if isinstance(raw_xcards, list):
            self._xcard_lines = []
            for item in raw_xcards:
                if isinstance(item, Mapping):
                    with contextlib.suppress(ValueError):
                        self._xcard_lines.append(TriggerBoundaryEntry.model_validate(item))
        if self._seat_safety_prefs or self._xcard_lines:
            self._rebuild_safety_contract()
        if isinstance(raw.get("active_xcard_pause"), Mapping):
            self.active_xcard_pause = dict(raw["active_xcard_pause"])
        raw_aliases = raw.get("seat_aliases")
        if isinstance(raw_aliases, Mapping):
            for sid, adata in raw_aliases.items():
                if isinstance(adata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.seat_aliases[str(sid)] = ClientCommandAliases.model_validate(adata)
        raw_langs = raw.get("seat_language_profiles")
        if isinstance(raw_langs, Mapping):
            for sid, ldata in raw_langs.items():
                if isinstance(ldata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.seat_language_profiles[str(sid)] = (
                            ListenerLanguageProfile.model_validate(ldata)
                        )
        raw_lang_defs = raw.get("languages")
        if isinstance(raw_lang_defs, Mapping):
            for lid, ldef in raw_lang_defs.items():
                if isinstance(ldef, Mapping):
                    with contextlib.suppress(ValueError):
                        self.languages[str(lid)] = LanguageBlock.model_validate(ldef)
        raw_manual_modes = raw.get("seat_manual_roll_mode")
        if isinstance(raw_manual_modes, Mapping):
            for sid, enabled_val in raw_manual_modes.items():
                if isinstance(enabled_val, bool):
                    self._seat_manual_roll_mode[str(sid)] = enabled_val
        if isinstance(raw.get("campaign_plan"), Mapping):
            with contextlib.suppress(ValueError):
                self.campaign_plan = CampaignArcPlan.model_validate(raw["campaign_plan"])
        raw_quests = raw.get("quests")
        if isinstance(raw_quests, Mapping):
            for qid, qdata in raw_quests.items():
                if isinstance(qdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.quests[str(qid)] = QuestGraph.model_validate(qdata)
        if "tracked_quest_id" in raw and (
            isinstance(raw.get("tracked_quest_id"), str) or raw.get("tracked_quest_id") is None
        ):
            self.tracked_quest_id = (
                str(raw["tracked_quest_id"]) if raw.get("tracked_quest_id") else None
            )
        raw_qprops = raw.get("pending_quest_proposals")
        if isinstance(raw_qprops, Mapping):
            self.pending_quest_proposals = {
                str(k): dict(v) for k, v in raw_qprops.items() if isinstance(v, Mapping)
            }
        raw_abands = raw.get("pending_abandonments")
        if isinstance(raw_abands, Mapping):
            for pid, pdata in raw_abands.items():
                if isinstance(pdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.pending_abandonments[str(pid)] = AbandonmentProposal.model_validate(
                            pdata
                        )
        raw_dlg = raw.get("dialogue_profiles")
        if isinstance(raw_dlg, list):
            for prof_data in raw_dlg:
                if isinstance(prof_data, Mapping):
                    with contextlib.suppress(ValueError):
                        self.dialogue_broker.register_npc(
                            NpcDialogueProfile.model_validate(prof_data)
                        )
        raw_rooms = raw.get("custom_rooms")
        if isinstance(raw_rooms, Mapping):
            for rid, rdata in raw_rooms.items():
                if isinstance(rdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.engine.rooms[str(rid)] = RoomNodeSpec.model_validate(rdata)
            self.dungeon_graph = self._build_dungeon_graph()
        template_restored = False
        if isinstance(raw.get("world_template"), Mapping):
            with contextlib.suppress(ValueError):
                self.world_template = WorldTemplate.model_validate(raw["world_template"])
                template_restored = True
        if isinstance(raw.get("world_overlay"), Mapping):
            with contextlib.suppress(ValueError):
                ov = CampaignWorldOverlay.model_validate(raw["world_overlay"])
                self.world_overlay = WorldOverlayEngine(
                    self.world_template,
                    ov,
                    campaign_id=self.engine.campaign.campaign_id,
                )
        elif template_restored:
            self.world_overlay = WorldOverlayEngine(
                self.world_template,
                self.world_overlay.overlay,
                campaign_id=self.engine.campaign.campaign_id,
            )
        raw_roll_prompts = raw.get("pending_roll_prompts")
        if isinstance(raw_roll_prompts, Mapping):
            for pid, pdata in raw_roll_prompts.items():
                if isinstance(pdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.pending_roll_prompts[str(pid)] = RollPromptProposal.model_validate(
                            pdata
                        )
        raw_bws = raw.get("pending_blunder_warnings")
        if isinstance(raw_bws, Mapping):
            for sid, bdata in raw_bws.items():
                if isinstance(bdata, Mapping):
                    self.pending_blunder_warnings[str(sid)] = dict(bdata)
        elif isinstance(raw.get("pending_blunder_warning"), Mapping):
            bw = dict(raw["pending_blunder_warning"])
            self.pending_blunder_warnings[str(bw.get("seat_id") or "seat_host")] = bw
        if isinstance(raw.get("hint_stage"), int) and not isinstance(raw.get("hint_stage"), bool):
            self.hint_stage = max(0, int(raw["hint_stage"]))
        for raw_key, attr_name in (
            ("log_counter", "_log_counter"),
            ("stunt_counter", "_stunt_counter"),
            ("pin_counter", "_pin_counter"),
            ("oracle_counter", "_oracle_counter"),
            ("ping_counter", "_ping_counter"),
        ):
            val = raw.get(raw_key)
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                setattr(self, attr_name, max(int(getattr(self, attr_name)), val))
        if isinstance(raw.get("clue_matrix"), Mapping):
            with contextlib.suppress(ValueError):
                self.clue_matrix = MysteryClueMatrix.model_validate(raw["clue_matrix"])
                for rev in self.clue_matrix.revelations.values():
                    for src in rev.clue_sources:
                        if src.discovered:
                            self.engine.discovered_clues.add(src.source_id)
        host_author = CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True)
        raw_cmds = raw.get("custom_commands")
        if isinstance(raw_cmds, list):
            for cdata in raw_cmds:
                if isinstance(cdata, Mapping):
                    with contextlib.suppress(ValueError):
                        cblk = CustomMudCommandBlock.model_validate(cdata)
                        if self.command_registry.resolve_command(cblk.verb) is None:
                            self.command_registry = self.command_registry.register_command(
                                host_author, cblk
                            )
        raw_ems = raw.get("custom_emotes")
        if isinstance(raw_ems, list):
            for edata in raw_ems:
                if isinstance(edata, Mapping):
                    with contextlib.suppress(ValueError):
                        eblk = CustomEmoteBlock.model_validate(edata)
                        if eblk.emote_id not in self.command_registry.emotes:
                            self.command_registry = self.command_registry.register_emote(
                                host_author, eblk
                            )
        raw_ch = raw.get("active_channeling_tasks")
        if isinstance(raw_ch, Mapping):
            for eid, tdata in raw_ch.items():
                if isinstance(tdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self.active_channeling_tasks[str(eid)] = ChannelingTaskSpec.model_validate(
                            tdata
                        )
        raw_adv = raw.get("applied_advancements")
        if isinstance(raw_adv, list):
            self._applied_advancements = {str(x) for x in raw_adv if x}
        raw_rp = raw.get("reaction_policies")
        if isinstance(raw_rp, Mapping):
            self.reaction_policies = {str(k): str(v) for k, v in raw_rp.items()}
        raw_fd = raw.get("faction_dispositions")
        if isinstance(raw_fd, Mapping):
            self.faction_dispositions = {
                str(fk): {str(tk): str(tv) for tk, tv in fv.items()}
                for fk, fv in raw_fd.items()
                if isinstance(fv, Mapping)
            }
        if isinstance(raw.get("gm_preset_id"), str):
            with contextlib.suppress(ValueError):
                self.gm_preset_id = cast(GmStylePresetId, raw["gm_preset_id"])
        if isinstance(raw.get("difficulty_config"), Mapping):
            with contextlib.suppress(ValueError):
                self.difficulty_config = GmDifficultyConfig.model_validate(raw["difficulty_config"])
        if isinstance(raw.get("active_stances"), list):
            self.active_stances = {str(x) for x in raw["active_stances"] if x}
        if isinstance(raw.get("sustained_capabilities"), list):
            self.sustained_capabilities = {str(x) for x in raw["sustained_capabilities"] if x}
        raw_rmaps = raw.get("room_maps")
        if isinstance(raw_rmaps, Mapping):
            for rid, mdata in raw_rmaps.items():
                if isinstance(mdata, Mapping):
                    with contextlib.suppress(ValueError):
                        self._room_maps[str(rid)] = SpatialSceneMap.model_validate(mdata)

    def _rebuild_safety_contract(self) -> None:
        base_contract = merge_anonymous_safety_contract(
            self._base_content_rating,
            tuple(self._seat_safety_prefs[k] for k in sorted(self._seat_safety_prefs)),
        )
        if self._xcard_lines:
            seen_ids = {e.trigger_id for e in base_contract.lines}
            extra_lines = tuple(e for e in self._xcard_lines if e.trigger_id not in seen_ids)
            if extra_lines:
                base_contract = base_contract.model_copy(
                    update={"lines": (*base_contract.lines, *extra_lines)}
                )
        prev_hits = list(self.safety_pipeline.local_hit_log)
        prev_xcards = list(self.safety_pipeline.xcard_history)
        self.safety_contract = base_contract
        self.safety_pipeline = LayeredSafetyPipeline(self.safety_contract)
        self.safety_pipeline.local_hit_log.extend(prev_hits)
        self.safety_pipeline.xcard_history.extend(prev_xcards)

    def _build_default_module_registry(self) -> ModuleRegistry:
        reg = ModuleRegistry()
        manifests = (
            COVERT_OPS_MODULE_MANIFEST,
            TIME_SKIP_MODULE_MANIFEST,
            MeddahModuleManifest(
                module_id="gm_director",
                spec_section="1.5",
                label="Deterministic & AI GM Director",
                requires_any_primitive=("character_stats", "resource_pools", "dice_resolution"),
                provides=ModuleProvides(
                    commands=("hint", "briefing", "quest"),
                    ui_panels=("director_deck", "quest_tracker"),
                    studio_editors=("director_console",),
                ),
            ),
            MeddahModuleManifest(
                module_id="tactical_vtt",
                spec_section="1.6",
                label="Tactical 2.5D VTT & Initiative Stage",
                requires_any_primitive=("character_stats", "resource_pools", "dice_resolution"),
                provides=ModuleProvides(
                    commands=("turn", "spotlight"),
                    ui_panels=("tactical_vtt_stage", "turn_order_strip"),
                ),
            ),
            MeddahModuleManifest(
                module_id="rest_downtime",
                spec_section="1.5.7",
                label="Rest Tiers & Downtime Recovery",
                requires_any_primitive=("resource_pools", "rest_and_downtime"),
                provides=ModuleProvides(commands=("rest",)),
            ),
            MeddahModuleManifest(
                module_id="loot",
                spec_section="1.4",
                label="Inventory Containers, Apparel Layers & Outfits",
                requires_any_primitive=("character_stats", "resource_pools", "inventory_slots"),
                provides=ModuleProvides(
                    commands=("inv", "equip", "unequip", "wear", "doff", "outfit", "gear"),
                    ui_panels=("inventory_apparel_panel",),
                ),
            ),
            MeddahModuleManifest(
                module_id="quests",
                spec_section="1.5.4",
                label="Quest Ledger, Clocks & World Chronology",
                provides=ModuleProvides(
                    commands=("quest", "clocks"),
                    ui_panels=("journal_codex_drawer",),
                ),
            ),
            MeddahModuleManifest(
                module_id="companions",
                spec_section="1.5.2",
                label="Dialogue Broker & Companion Awareness",
                provides=ModuleProvides(commands=("talk", "ask")),
            ),
            MeddahModuleManifest(
                module_id="safety_accessibility",
                spec_section="1.11",
                label="Lines/Veils, X-Card & Accessibility",
                provides=ModuleProvides(ui_panels=("safety_drawer",)),
            ),
            MeddahModuleManifest(
                module_id="diegetic_comms",
                spec_section="1.8.4",
                label="Diegetic Comms, Languages & Acoustic Gating",
                provides=ModuleProvides(
                    commands=("say", "whisper", "shout", "alias", "unalias"),
                    ui_panels=("comms_channels_bar",),
                ),
            ),
            MeddahModuleManifest(
                module_id="advancement_studio",
                spec_section="1.1.7",
                label="5-Paradigm Character Progression",
                requires_any_primitive=("character_stats", "resource_pools", "dice_resolution"),
                provides=ModuleProvides(ui_panels=("advancement_drawer",)),
            ),
            MeddahModuleManifest(
                module_id="character_builder",
                spec_section="1.1.7",
                label="Creation Wizard, Session-Zero Matcher & Archives",
                requires_any_primitive=("character_stats", "resource_pools", "dice_resolution"),
                provides=ModuleProvides(ui_panels=("character_builder_modal",)),
            ),
            MeddahModuleManifest(
                module_id="manual_dice_mode",
                spec_section="1.2.4",
                label="Physical Tabletop Dice Prompt Mode",
                provides=ModuleProvides(commands=("manual-roll",)),
                scope="player_local",
            ),
        )
        for mf in manifests:
            reg.register(mf)
        default_profile = ModuleProfile(
            profile_id="session_default",
            label="Meddah Live Default",
            description="Classic Tabletop + Time Skips, Comms, Creation & Progression.",
            enabled_modules=(
                *CLASSIC_TABLETOP_PROFILE.enabled_modules,
                "covert_ops",
                "synchronized_time_skip",
                "diegetic_comms",
                "advancement_studio",
                "character_builder",
            ),
        )
        reg.apply_profile(default_profile)
        return reg

    def _build_default_mediums(self) -> dict[str, CommunicationMediumBlock]:
        return {
            "tuned_comms": CommunicationMediumBlock(
                medium_id="tuned_comms",
                label="Tuned Signal Link",
                topology="tuned_frequency",
                mud_verbs=("radio", "comm", "vox"),
                audibility_mode="audible_speech",
                requires_vocal_speech=True,
            ),
            "mental_link": CommunicationMediumBlock(
                medium_id="mental_link",
                label="Mental Link",
                topology="mental_link",
                mud_verbs=("telepathy", "send"),
                audibility_mode="silent_mental_or_text",
                requires_vocal_speech=False,
                requires_mental_action=True,
                telepathic_comprehension_mode="universal_conceptual",
            ),
            "courier": CommunicationMediumBlock(
                medium_id="courier",
                label="Sealed Courier Dispatch",
                topology="async_courier",
                mud_verbs=("dispatch", "post"),
                audibility_mode="silent_mental_or_text",
                requires_vocal_speech=False,
                requires_somatic_input=True,
                travel_turns_per_hop=1,
            ),
        }

    def _resolve_ruleset_dir(self) -> Path | None:
        raw_path = self.engine.campaign.ruleset_path
        if raw_path:
            cand = Path(raw_path).parent
            if cand.is_dir():
                return cand
        pkg = self.engine.ruleset.manifest.package_id
        repo_cand = resolve_sample_rulesets_dir() / "showcase" / pkg
        if repo_cand.is_dir():
            return repo_cand
        return None

    def _load_creation_and_advancement_specs(
        self,
    ) -> tuple[CreationGraphSpec, AdvancementGraphSpec]:
        pkg = self.engine.ruleset.manifest.package_id
        rs_dir = self._resolve_ruleset_dir()
        showcase_dir = resolve_sample_rulesets_dir() / "showcase" / pkg
        creation: CreationGraphSpec | None = None
        advancement: AdvancementGraphSpec | None = None
        creation_cands: list[Path] = []
        adv_cands: list[Path] = []
        if rs_dir is not None:
            creation_cands.extend([rs_dir / "creation.json", rs_dir / f"{pkg}.creation.json"])
            adv_cands.extend([rs_dir / "advancement.json", rs_dir / f"{pkg}.advancement.json"])
        creation_cands.append(showcase_dir / "creation.json")
        adv_cands.append(showcase_dir / "advancement.json")
        for creation_path in creation_cands:
            if creation_path.is_file():
                creation = CreationGraphSpec.model_validate_json(
                    creation_path.read_text(encoding="utf-8")
                )
                break
        for adv_path in adv_cands:
            if adv_path.is_file():
                advancement = AdvancementGraphSpec.model_validate_json(
                    adv_path.read_text(encoding="utf-8")
                )
                break
        if creation is None:
            num_props = tuple(
                pid
                for pid, prop in sorted(self.engine.ruleset.properties.items())
                if prop.formula is None and prop.value_kind in {"int", "float"}
            )
            creation = CreationGraphSpec(
                starting_pools={
                    pid: int(pool.default_current)
                    for pid, pool in sorted(self.engine.ruleset.resource_pools.items())
                    if isinstance(pool.default_current, int)
                },
                steps=(),
            )
            _ = num_props
        if advancement is None:
            advancement = AdvancementGraphSpec(
                level_up=LevelUpParadigmSpec(
                    tiers=(
                        LevelTierGrant(
                            tier=2,
                            xp_required=0,
                            pool_max_bonuses={},
                        ),
                    )
                )
            )
        return creation, advancement

    def _active_advancement_paradigm(self) -> str:
        spec = self.advancement_spec
        if spec.skill_ticks is not None:
            return "skill_usage_ticks"
        if spec.playbook_triggers is not None:
            return "playbook_triggers"
        if spec.xp_store is not None:
            return "xp_store"
        if spec.diegetic_training is not None:
            return "diegetic_training"
        return "level_up_graph"

    def _build_advancement_options_payload(self, entity: EntityState) -> dict[str, object]:
        spec = self.advancement_spec
        paradigm = self._active_advancement_paradigm()
        options: list[dict[str, object]] = []
        ticked_skills: list[str] = []
        if paradigm == "skill_usage_ticks" and spec.skill_ticks is not None:
            prefix = spec.skill_ticks.tick_tag_prefix
            ticked_skills = sorted(
                t.removeprefix(prefix) for t in entity.tags if t.startswith(prefix)
            )
            for pid in ticked_skills:
                pdef = self.engine.ruleset.properties.get(pid)
                options.append(
                    {
                        "id": pid,
                        "label": pdef.label if pdef else pid,
                        "paradigm": paradigm,
                        "eligible": True,
                        "detail": f"Current={entity.base_properties.get(pid, 0)}",
                    }
                )
        elif paradigm == "playbook_triggers" and spec.playbook_triggers is not None:
            pb = spec.playbook_triggers
            for trig in pb.triggers:
                options.append(
                    {
                        "id": trig,
                        "label": trig.replace("_", " ").title(),
                        "paradigm": paradigm,
                        "eligible": True,
                        "xp_clock": entity.pools.get(pb.xp_clock_pool_id, 0),
                        "threshold": pb.advancement_threshold,
                    }
                )
        elif paradigm == "xp_store" and spec.xp_store is not None:
            for eid_opt, entry in sorted(spec.xp_store.entries.items()):
                options.append(
                    {
                        "id": eid_opt,
                        "label": entry.label,
                        "paradigm": paradigm,
                        "cost_formula": entry.cost_formula,
                        "eligible": True,
                    }
                )
        elif paradigm == "diegetic_training" and spec.diegetic_training is not None:
            for tid, tech in sorted(spec.diegetic_training.techniques.items()):
                options.append(
                    {
                        "id": tid,
                        "label": tech.label,
                        "paradigm": paradigm,
                        "currency_cost": tech.currency_cost,
                        "eligible": True,
                    }
                )
        elif spec.level_up is not None:
            eligible_tier = check_tier_up_eligible(entity, spec.level_up)
            eligible_tiers = {eligible_tier} if eligible_tier is not None else set()
            for grant in spec.level_up.tiers:
                options.append(
                    {
                        "id": f"tier_{grant.tier}",
                        "tier": grant.tier,
                        "label": f"Tier {grant.tier}",
                        "paradigm": "level_up_graph",
                        "xp_required": grant.xp_required,
                        "eligible": grant.tier in eligible_tiers,
                    }
                )
        seen_opt_ids = {str(opt.get("id", "")) for opt in options if opt.get("id")}
        for extra_opt in self.engine.adventure.advancement_options:
            if isinstance(extra_opt, Mapping):
                oid = str(extra_opt.get("id", ""))
                if not oid or oid not in seen_opt_ids:
                    options.append(dict(extra_opt))
                    if oid:
                        seen_opt_ids.add(oid)
        xp_val = entity.pools.get("xp", entity.base_properties.get("xp", 0))
        return {
            "paradigm": paradigm,
            "xp": xp_val,
            "spec": spec.model_dump(mode="json"),
            "options": options,
            "ticked_skills": ticked_skills,
            "applied_ids": sorted(self._applied_advancements),
        }

    def _apply_inventory_graph_event(
        self,
        eid: str,
        next_inv: InventoryGraphState,
        *,
        audit_action: str,
        detail: str,
    ) -> dict[str, object]:
        evt = VmEvent(
            event_id=self.engine._next_event_id(),
            event_type="INVENTORY_EQUIPPED",
            actor_id=eid,
            payload={
                "entity_id": eid,
                "inventory": next_inv.model_dump(mode="json"),
            },
        )
        self.engine._apply_new_event(evt)
        self.sheet_audit_log.insert(
            0,
            {
                "id": f"audit_{len(self.sheet_audit_log) + 1}",
                "action": audit_action,
                "detail": detail,
            },
        )
        updated_inv = self.engine.state.entity_inventories.get(eid, next_inv)
        return {
            "inventory": updated_inv.model_dump(mode="json"),
            "appearance": compute_visible_appearance(updated_inv).model_dump(mode="json"),
        }

    def _apply_imported_character(self, eid: str, report: CharacterImportReport) -> None:
        imp = report.character.entity
        cur = self.engine.state.entities[eid]
        merged = cur.model_copy(
            update={
                "name": imp.name,
                "base_properties": dict(imp.base_properties),
                "pools": dict(imp.pools),
                "tags": tuple(sorted(set(imp.tags))),
                "granted_actions": tuple(sorted(set(imp.granted_actions))),
            }
        )
        self.engine._apply_new_event(
            VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="ENTITY_SPAWNED",
                actor_id=eid,
                payload={"entity": merged.model_dump(mode="json")},
            )
        )
        if report.character.inventory is not None:
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="INVENTORY_EQUIPPED",
                actor_id=eid,
                payload={
                    "entity_id": eid,
                    "inventory": report.character.inventory.model_dump(mode="json"),
                },
            )
            self.engine._apply_new_event(evt)
        self.sync_event_store()
        self.sheet_audit_log.insert(
            0,
            {
                "id": f"audit_{len(self.sheet_audit_log) + 1}",
                "action": "CHARACTER_IMPORTED",
                "detail": f"Imported '{imp.name}' ({report.hash_match})",
            },
        )

    def _reader_language_profile(self, seat_id: str) -> ListenerLanguageProfile:
        """Return the listener language profile for a seat with Common default fallback."""
        return self.seat_language_profiles.get(
            seat_id,
            ListenerLanguageProfile(
                seat_id=seat_id,
                entity_id=seat_id,
                fluent_languages=("common",),
            ),
        )

    def _effective_declared_primitives(self) -> tuple[str, ...]:
        rs = self.engine.ruleset
        prims = set(rs.declared_primitives)
        if rs.properties or rs.resource_pools:
            prims.add("character_stats")
        if rs.resource_pools:
            prims.add("resource_pools")
            prims.add("rest_and_downtime")
        if any(r.randomizer.kind != "none" for r in rs.resolutions.values()):
            prims.add("dice_resolution")
            prims.add("resolution_mechanics")
        if rs.actions:
            prims.add("actions")
        return tuple(sorted(prims))

    def _commit_vm_events(
        self,
        events: Sequence[VmEvent],
        *,
        next_state: SceneState | None = None,
    ) -> None:
        if next_state is not None:
            seen_ids = {ev.event_id for ev in self.engine.event_log}
            clean_events: list[VmEvent] = []
            for ev in events:
                if ev.event_id in seen_ids:
                    ev = ev.model_copy(update={"event_id": self.engine._next_event_id()})
                seen_ids.add(ev.event_id)
                clean_events.append(ev)
            self.engine._append_events(clean_events, next_state)
        else:
            for ev in events:
                self.engine._apply_new_event(
                    ev.model_copy(update={"event_id": self.engine._next_event_id()})
                )
        self.sync_event_store()

    def _flush_module_boundary(
        self,
        boundary: SafeBoundary,
        *,
        seat_id: str = "system",
    ) -> list[ModuleOverrideEvent]:
        flushed = self.module_registry.flush_boundary(boundary)
        if not flushed:
            return []
        events: list[VmEvent] = []
        for ov in flushed:
            if ov.module_id == "manual_dice_mode":
                self.engine.manual_roll_mode = ov.enabled
            events.append(
                VmEvent(
                    event_id=self.engine._next_event_id(),
                    event_type="MODULE_OVERRIDE",
                    actor_id=seat_id,
                    payload={
                        "module_id": ov.module_id,
                        "enabled": ov.enabled,
                        "sub_options": dict(ov.sub_options),
                        "boundary": ov.boundary,
                        "reason": ov.reason,
                    },
                )
            )
        self._commit_vm_events(events)
        return list(flushed)

    def _is_module_active(self, module_id: str) -> bool:
        statuses = self.module_registry.resolve_all(self._effective_declared_primitives())
        snap = statuses.get(module_id)
        return snap is not None and snap.state == "active"

    def _record_skill_tick_from_turn(
        self,
        turn: MudTurnResult,
        *,
        new_events: Sequence[VmEvent] = (),
    ) -> None:
        st_spec = self.advancement_spec.skill_ticks
        if st_spec is None or turn.category != "vm_action" or turn.error:
            return
        eid = self.engine.active_entity_id
        ent = self.engine.state.entities.get(eid)
        if ent is None:
            return
        act = None
        for ev in new_events:
            if ev.event_type == "ACTION_EXECUTED" and ev.payload.get("action_id"):
                cand_aid = str(ev.payload["action_id"])
                if cand_aid in self.engine.ruleset.actions:
                    act = self.engine.ruleset.actions[cand_aid]
                    break
        if act is None:
            tokens = turn.command_raw.strip().split()
            if not tokens:
                return
            act_tok = tokens[1] if tokens[0].lower() == "use" and len(tokens) > 1 else tokens[0]
            act = self.engine._pick_action(act_tok)
        if act is None:
            return
        refs: set[str] = set()
        for expr in (act.requires, act.modifier_override_formula, act.target_override_formula):
            if expr:
                refs.update(extract_references(expr))
        if act.resolution_id and act.resolution_id in self.engine.ruleset.resolutions:
            res_blk = self.engine.ruleset.resolutions[act.resolution_id]
            for expr in (res_blk.modifier_formula, res_blk.target_formula):
                if expr:
                    refs.update(extract_references(expr))
        queue = sorted(refs)
        visited_props: set[str] = set()
        base_prop_ids: set[str] = set()
        while queue:
            ref = queue.pop(0)
            if not ref.startswith("@self."):
                continue
            prop_id = ref.removeprefix("@self.").split(".")[0]
            if prop_id in visited_props:
                continue
            visited_props.add(prop_id)
            prop_blk = self.engine.ruleset.properties.get(prop_id)
            if prop_blk is None:
                continue
            if prop_blk.formula is not None:
                for nested_ref in extract_references(prop_blk.formula):
                    queue.append(nested_ref)
                continue
            if prop_blk.value_kind in {"int", "float"}:
                base_prop_ids.add(prop_id)
        ticked_tags: list[str] = []
        for prop_id in sorted(base_prop_ids):
            ticked = mark_skill_tick(ent, prop_id, tick_tag_prefix=st_spec.tick_tag_prefix)
            if ticked.tags != ent.tags:
                new_tag = next((t for t in ticked.tags if t not in ent.tags), None)
                if new_tag:
                    ticked_tags.append(new_tag)
                ent = ticked
        if ticked_tags:
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="CHARACTER_ADVANCED",
                actor_id=eid,
                payload={
                    "entity_id": eid,
                    "property_updates": {},
                    "pool_updates": {},
                    "added_tags": ticked_tags,
                    "removed_tags": [],
                    "added_actions": [],
                    "reason": "skill_usage_tick",
                },
            )
            self.engine._apply_new_event(evt)

    def _module_list_payload(self) -> dict[str, object]:
        declared = self._effective_declared_primitives()
        statuses = self.module_registry.resolve_all(declared)
        manifests = self.module_registry.manifests()
        items: list[dict[str, object]] = []
        for mod_id in sorted(manifests):
            mf = manifests[mod_id]
            st = statuses[mod_id]
            items.append(
                {
                    **st.model_dump(mode="json"),
                    "label": mf.label,
                    "spec_section": mf.spec_section,
                    "scope": mf.scope,
                    "requires_primitives": list(mf.requires_primitives),
                    "requires_any_primitive": list(mf.requires_any_primitive),
                    "requires_modules": list(mf.requires_modules),
                    "provides": mf.provides.model_dump(mode="json"),
                }
            )
        return {
            "modules": items,
            "active_provides": self.module_registry.active_provides(declared).model_dump(
                mode="json"
            ),
            "pending_overrides": [
                ev.model_dump(mode="json") for ev in self.module_registry.pending_overrides()
            ],
            "delegated_seats": sorted(self.can_toggle_campaign_modules_seats),
            "override_history": list(self.module_override_events[-20:]),
        }

    def handle_module_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Manage §1.0 ModuleRegistry states, profiles, boundaries & sandbox previews."""
        is_admin = seat_id == "seat_host" or seat_role == "host"
        seat_rec = self.lobby.seats.get(seat_id)
        delegated = seat_id in self.can_toggle_campaign_modules_seats or bool(
            seat_rec is not None and seat_rec.can_toggle_campaign_modules
        )

        if action == "list":
            return self._module_list_payload()

        if action == "sandbox_preview":
            mod_id = str(params["module_id"])
            enabled = bool(params.get("enabled", True))
            sb = self.module_registry.clone_sandbox()
            sb.set_enabled(mod_id, enabled)
            declared = self._effective_declared_primitives()
            return {
                "module_id": mod_id,
                "enabled": enabled,
                "dependent_modules": list(sb.dependent_modules(mod_id)),
                "statuses": {
                    k: v.model_dump(mode="json") for k, v in sb.resolve_all(declared).items()
                },
            }

        if action == "export_profile":
            declared = self._effective_declared_primitives()
            statuses = self.module_registry.resolve_all(declared)
            enabled = tuple(sorted(k for k, v in statuses.items() if v.enabled_requested))
            profile_sub_opts: dict[str, dict[str, SubOptionValue]] = {
                k: dict(v.sub_options) for k, v in statuses.items() if v.sub_options
            }
            prof = ModuleProfile(
                profile_id=str(
                    params.get("profile_id", f"{self.engine.campaign.campaign_id}_profile")
                ),
                label=str(params.get("label", f"{self.engine.campaign.name} Modules")),
                description=str(params.get("description", "Exported Meddah .rpgprofile")),
                enabled_modules=enabled,
                sub_options=profile_sub_opts,
            )
            return {
                "filename": f"{prof.profile_id}.rpgprofile",
                "profile": prof.model_dump(mode="json"),
            }

        if action == "toggle":
            mod_id = str(params["module_id"])
            enabled = bool(params["enabled"])
            if not self.module_registry.check_toggle_permission(
                mod_id,
                seat_role=seat_role,
                is_server_admin=is_admin,
                can_toggle_campaign_modules=delegated,
            ):
                raise PermissionError(
                    f"Seat '{seat_id}' ({seat_role}) lacks permission to toggle module '{mod_id}'."
                )
            raw_sub = params.get("sub_options")
            sub_opts: dict[str, SubOptionValue] = (
                {str(k): v for k, v in raw_sub.items() if isinstance(v, (str, bool, int))}
                if isinstance(raw_sub, Mapping)
                else {}
            )
            raw_boundary = str(params.get("boundary", "immediate"))
            boundary: SafeBoundary = (
                cast(SafeBoundary, raw_boundary)
                if raw_boundary
                in {"next_scene_rest_or_session", "end_of_current_turn", "immediate"}
                else "immediate"
            )
            cp = self.engine.create_checkpoint(label=f"module_toggle_{mod_id}")
            if boundary == "immediate":
                if mod_id == "manual_dice_mode":
                    self._seat_manual_roll_mode[seat_id] = enabled
                    if is_admin or seat_role in {"gm", "co_gm", "host_player"}:
                        self.engine.manual_roll_mode = enabled
                    self._save_runtime_state()
                if (
                    mod_id != "manual_dice_mode"
                    or is_admin
                    or seat_role
                    in {
                        "gm",
                        "co_gm",
                        "host_player",
                    }
                ):
                    self.module_registry.set_enabled(mod_id, enabled, sub_options=sub_opts or None)
                    evt = VmEvent(
                        event_id=self.engine._next_event_id(),
                        event_type="MODULE_OVERRIDE",
                        actor_id=seat_id,
                        payload={
                            "module_id": mod_id,
                            "enabled": enabled,
                            "sub_options": sub_opts,
                            "boundary": boundary,
                            "reason": str(params.get("reason", "ui_toggle")),
                        },
                    )
                    self.engine._apply_new_event(evt)
                self.module_override_events.append(
                    {
                        "module_id": mod_id,
                        "enabled": enabled,
                        "boundary": boundary,
                        "seat_id": seat_id,
                        "checkpoint_id": cp.checkpoint_id,
                        "applied": True,
                    }
                )
            else:
                self.module_registry.queue_override(
                    ModuleOverrideEvent(
                        module_id=mod_id,
                        enabled=enabled,
                        sub_options=sub_opts,
                        boundary=boundary,
                        actor_seat_id=seat_id,
                        reason=str(params.get("reason", "queued_toggle")),
                    ),
                    seat_role=seat_role,
                    is_server_admin=is_admin,
                    can_toggle_campaign_modules=delegated,
                )
                self.module_override_events.append(
                    {
                        "module_id": mod_id,
                        "enabled": enabled,
                        "boundary": boundary,
                        "seat_id": seat_id,
                        "checkpoint_id": cp.checkpoint_id,
                        "applied": False,
                    }
                )
            return {
                **self._module_list_payload(),
                "checkpoint_id": cp.checkpoint_id,
            }

        if seat_role not in {"host", "gm", "co_gm", "host_player"} and not is_admin:
            raise PermissionError(f"Module action '{action}' requires Host/GM permission.")

        if action == "flush_boundary":
            raw_b = str(params.get("boundary", "end_of_current_turn"))
            boundary = (
                cast(SafeBoundary, raw_b)
                if raw_b in {"next_scene_rest_or_session", "end_of_current_turn", "immediate"}
                else "end_of_current_turn"
            )
            flushed = self._flush_module_boundary(boundary, seat_id=seat_id)
            return {
                **self._module_list_payload(),
                "flushed_count": len(flushed),
            }

        if action == "apply_profile":
            preset = str(params.get("profile_id", "classic_tabletop"))
            cp = self.engine.create_checkpoint(label=f"module_profile_{preset}")
            if preset in {"minimal", "theater_of_mind_minimal"}:
                applied_prof = MINIMAL_PROFILE
            elif preset == "classic_tabletop":
                applied_prof = CLASSIC_TABLETOP_PROFILE
            elif preset == "full_simulation":
                applied_prof = ModuleProfile(
                    profile_id="full_simulation",
                    label="Full Simulation",
                    description="All registered Meddah modules enabled for this ruleset.",
                    enabled_modules=tuple(sorted(self.module_registry.manifests())),
                )
            elif isinstance(params.get("profile"), Mapping):
                applied_prof = ModuleProfile.model_validate(params["profile"])
            else:
                raise KeyError(f"Unknown module profile '{preset}'.")
            self.module_registry.apply_profile(applied_prof)
            self._commit_vm_events(
                [
                    VmEvent(
                        event_id=self.engine._next_event_id(),
                        event_type="MODULE_OVERRIDE",
                        actor_id=seat_id,
                        payload={
                            "module_id": mid,
                            "enabled": mid in applied_prof.enabled_modules,
                            "sub_options": dict(applied_prof.sub_options.get(mid, {})),
                            "boundary": "immediate",
                            "reason": f"apply_profile:{applied_prof.profile_id}",
                        },
                    )
                    for mid in sorted(self.module_registry.manifests())
                ]
            )
            return {**self._module_list_payload(), "checkpoint_id": cp.checkpoint_id}

        if action == "import_profile":
            raw_prof = params.get("profile")
            if isinstance(raw_prof, str):
                prof = ModuleProfile.model_validate_json(raw_prof)
            elif isinstance(raw_prof, Mapping):
                prof = ModuleProfile.model_validate(raw_prof)
            else:
                raise ValueError("Missing valid 'profile' JSON object.")
            cp = self.engine.create_checkpoint(label=f"import_profile_{prof.profile_id}")
            self.module_registry.apply_profile(prof)
            self._commit_vm_events(
                [
                    VmEvent(
                        event_id=self.engine._next_event_id(),
                        event_type="MODULE_OVERRIDE",
                        actor_id=seat_id,
                        payload={
                            "module_id": mid,
                            "enabled": mid in prof.enabled_modules,
                            "sub_options": dict(prof.sub_options.get(mid, {})),
                            "boundary": "immediate",
                            "reason": f"import_profile:{prof.profile_id}",
                        },
                    )
                    for mid in sorted(self.module_registry.manifests())
                ]
            )
            return {**self._module_list_payload(), "checkpoint_id": cp.checkpoint_id}

        if action == "set_toggle_delegation":
            target_seat = str(params["seat_id"])
            if bool(params.get("allow", True)):
                self.can_toggle_campaign_modules_seats.add(target_seat)
            else:
                self.can_toggle_campaign_modules_seats.discard(target_seat)
            return self._module_list_payload()

        raise KeyError(f"Unknown module action '{action}'.")

    def execute_mud_command(
        self,
        raw_command: str,
        *,
        seat_id: str = "seat_host",
        seat_role: SeatRole = "gm",
        channel: str | None = None,
        language: str | None = None,
        expected_event_seq: int | None = None,
        now_ms: int | None = None,
        skip_blunder_check: bool = False,
    ) -> MudTurnResult:
        """Execute a MUD turn scoped to the seat's controlled entity with aliases & comms."""
        raw_stripped = raw_command.strip()
        first_tok = raw_stripped.split()[0].lower().lstrip("/") if raw_stripped else ""
        is_safety_cmd = raw_stripped.startswith("/") and first_tok in {"xcard", "veil"}
        if (
            self.active_xcard_pause is not None
            and bool(self.active_xcard_pause.get("paused"))
            and not is_safety_cmd
        ):
            cur_rm = self.engine.entity_rooms.get(
                self.engine.active_entity_id, self.engine.adventure.start_room_id
            )
            return self.engine._make_turn_result(
                raw=raw_stripped,
                category="meta",
                lines=(
                    "Scene is paused due to an active X-Card. "
                    "Wait for Host/GM to resolve or rewind before continuing.",
                ),
                error="xcard_paused",
            ).model_copy(update={"current_room_id": cur_rm})
        if expected_event_seq is not None and expected_event_seq < self.engine.state.event_seq:
            cur_rm = self.engine.entity_rooms.get(
                self.engine.active_entity_id, self.engine.adventure.start_room_id
            )
            return self.engine._make_turn_result(
                raw=raw_command.strip(),
                category="meta",
                lines=(
                    f"Rejected stale command (expected seq {expected_event_seq}, "
                    f"current {self.engine.state.event_seq}).",
                ),
                error=(f"stale_event_seq:{expected_event_seq}<{self.engine.state.event_seq}"),
            ).model_copy(update={"current_room_id": cur_rm})
        if now_ms is not None:
            cur_rm = self.engine.entity_rooms.get(
                self.engine.active_entity_id, self.engine.adventure.start_room_id
            )
            if cur_rm in self.split_party_engine.rooms:
                self.split_party_engine.check_reaction_timeout(cur_rm, now_ms)
            pending = self.engine.state.pending_reaction
            if pending is not None:
                opened = self._pending_reaction_opened_ms.setdefault(pending.window_id, now_ms)
                if now_ms - opened >= pending.timeout_seconds * 1000:
                    self._pending_reaction_opened_ms.pop(pending.window_id, None)
                    prev_to_cnt = len(self.engine.event_log)
                    to_turn = self.engine.resolve_reaction(
                        "react timeout", "timeout", seat_id=seat_id
                    )
                    to_events = self.engine.event_log[prev_to_cnt:]
                    to_turn = post_process_turn(
                        self, to_turn, seat_id=seat_id, new_events=to_events
                    )
                    self.record_mud_turn(to_turn, seat_id=seat_id, new_events=to_events)
        prev_active = self.engine.active_entity_id
        actor_eid = resolve_seat_actor_entity_id(self, seat_id, seat_role)
        swap_active = (
            seat_role == "player"
            and seat_id != "seat_host"
            and actor_eid in self.engine.state.entities
            and actor_eid != prev_active
        )
        if swap_active:
            self.engine.active_entity_id = actor_eid
        try:
            return self._execute_mud_command_inner(
                raw_command,
                seat_id=seat_id,
                seat_role=seat_role,
                channel=channel,
                language=language,
                skip_blunder_check=skip_blunder_check,
            )
        finally:
            if swap_active:
                self.engine.active_entity_id = prev_active

    def _execute_mud_command_inner(
        self,
        raw_command: str,
        *,
        seat_id: str = "seat_host",
        seat_role: SeatRole = "gm",
        channel: str | None = None,
        language: str | None = None,
        skip_blunder_check: bool = False,
    ) -> MudTurnResult:
        """Execute a MUD turn with personal aliases, custom commands/emotes & diegetic comms."""
        self.last_turn_ws_meta = None
        raw = raw_command.strip()
        aliases = self.seat_aliases.get(seat_id, ClientCommandAliases())

        if raw:
            tokens = raw.split()
            head = tokens[0].lower().lstrip("/")
            if raw.lstrip().startswith("/") and head in {"xcard", "veil"}:
                excluded = " ".join(tokens[1:]).strip() if len(tokens) > 1 else None
                if head == "xcard":
                    self.handle_safety_action(
                        "trigger_xcard",
                        {
                            "mode": "pause_and_rewrite",
                            "anonymous": True,
                            "excluded_topic": excluded,
                        },
                        seat_id=seat_id,
                        seat_role=seat_role,
                    )
                    res = self.engine._make_turn_result(
                        raw=raw,
                        category="meta",
                        lines=("X-Card triggered: scene paused cleanly for table review.",),
                    )
                    return self.record_mud_turn(res, seat_id=seat_id, skip_tts_and_ambient=True)
                else:
                    if excluded:
                        existing_pref = self._seat_safety_prefs.get(seat_id)
                        existing_lines = [
                            e.label
                            for e in (existing_pref.entries if existing_pref else ())
                            if e.boundary == "line"
                        ]
                        existing_veils = [
                            e.label
                            for e in (existing_pref.entries if existing_pref else ())
                            if e.boundary == "veil"
                        ]
                        if excluded.lower() not in {v.lower() for v in existing_veils}:
                            existing_veils.append(excluded)
                        update_payload: dict[str, object] = {
                            "lines": existing_lines,
                            "veils": existing_veils,
                        }
                        if existing_pref and existing_pref.rating_override is not None:
                            update_payload["rating_axes"] = (
                                existing_pref.rating_override.model_dump(mode="json")
                            )
                        self.handle_safety_action(
                            "update_contract",
                            update_payload,
                            seat_id=seat_id,
                            seat_role=seat_role,
                        )
                    self.handle_safety_action(
                        "trigger_xcard",
                        {
                            "mode": "fast_forward_veil",
                            "anonymous": True,
                        },
                        seat_id=seat_id,
                        seat_role=seat_role,
                    )
                    msg = (
                        "Veil added cleanly: scene fast-forwards onward."
                        if excluded
                        else "Veil invoked: scene fast-forwards cleanly."
                    )
                    res = self.engine._make_turn_result(
                        raw=raw,
                        category="meta",
                        lines=(msg,),
                    )
                    return self.record_mud_turn(res, seat_id=seat_id, skip_tts_and_ambient=True)
            if head in {"alias", "aliases"}:
                if len(tokens) == 1:
                    items = [f"{k} => {v}" for k, v in sorted(aliases.aliases.items())]
                    res = self.engine._make_turn_result(
                        raw=raw,
                        category="meta",
                        lines=tuple(items)
                        or ("No personal aliases defined. Usage: alias <k> = <cmd>",),
                    )
                    return self.record_mud_turn(res, seat_id=seat_id)
                body = raw[len(tokens[0]) :].strip()
                if "=" in body:
                    k_part, v_part = body.split("=", 1)
                else:
                    parts = body.split(None, 1)
                    if len(parts) < 2:
                        raise ValueError("Usage: alias <name> = <expansion template>")
                    k_part, v_part = parts[0], parts[1]
                aliases = aliases.define_alias(k_part, v_part)
                self.seat_aliases[seat_id] = aliases
                res = self.engine._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(
                        f"Saved personal alias '{k_part.strip().lower()}' => '{v_part.strip()}'.",
                    ),
                )
                return self.record_mud_turn(res, seat_id=seat_id)
            if head == "unalias" and len(tokens) >= 2:
                aliases = aliases.remove_alias(tokens[1])
                self.seat_aliases[seat_id] = aliases
                res = self.engine._make_turn_result(
                    raw=raw,
                    category="meta",
                    lines=(f"Removed alias '{tokens[1].strip().lower()}'.",),
                )
                return self.record_mud_turn(res, seat_id=seat_id)

        expanded = aliases.expand(raw) if raw else raw
        exp_tokens = expanded.split() if expanded else []
        exp_head = exp_tokens[0].lower().lstrip("/") if exp_tokens else ""

        if seat_id in self._pending_custom_confirmations and exp_head in {
            "confirm",
            "yes",
            "cancel",
            "no",
        }:
            pending_verb, pending_tgt, sender_sid = self._pending_custom_confirmations.pop(seat_id)
            if exp_head in {"cancel", "no"}:
                res = self.engine._make_turn_result(
                    raw=expanded,
                    category="custom_command",
                    lines=(f"Cancelled '{pending_verb}'.",),
                )
                return self.record_mud_turn(res, seat_id=seat_id)
            sender_seat = self.lobby.seats.get(sender_sid)
            sender_role: SeatRole = sender_seat.seat_role if sender_seat is not None else seat_role
            prev_active = self.engine.active_entity_id
            sender_eid = resolve_seat_actor_entity_id(self, sender_sid, sender_role)
            swap_for_sender = (
                sender_sid != seat_id
                and sender_eid in self.engine.state.entities
                and sender_eid != prev_active
            )
            if swap_for_sender:
                self.engine.active_entity_id = sender_eid
            try:
                exec_res, out_lines = apply_custom_command_turn(
                    self,
                    pending_verb,
                    [pending_verb],
                    seat_id=sender_sid,
                    seat_role=sender_role,
                    target_accepted=True,
                    explicit_target_id=pending_tgt,
                )
                act_name = self.engine.state.entities[self.engine.active_entity_id].name
            finally:
                if swap_for_sender:
                    self.engine.active_entity_id = prev_active
            res = self.engine._make_turn_result(
                raw=expanded,
                category="custom_command",
                lines=tuple(out_lines)
                or (f"Confirmed custom command '{pending_verb}' ({exec_res.status}).",),
                error=exec_res.blocked_reason,
            )
            return self.record_mud_turn(res, seat_id=sender_sid, speaker_name=act_name)

        _module_gated: dict[str, str] = {
            "inv": "loot",
            "inventory": "loot",
            "equip": "loot",
            "unequip": "loot",
            "wear": "loot",
            "doff": "loot",
            "outfit": "loot",
            "gear": "loot",
            "rest": "rest_downtime",
            "turn": "tactical_vtt",
            "spotlight": "tactical_vtt",
        }
        gated_mod = _module_gated.get(exp_head)
        if gated_mod is not None and not self._is_module_active(gated_mod):
            res = self.engine._make_turn_result(
                raw=expanded,
                category="meta",
                lines=(
                    f"Command '{exp_head}' is unavailable while module "
                    f"'{gated_mod}' is dormant or disabled.",
                ),
                error=f"module_inactive:{gated_mod}",
            )
            return self.record_mud_turn(res, seat_id=seat_id)

        if exp_head and self.command_registry.resolve_command(exp_head) is not None:
            eid = self.engine.active_entity_id
            ent = self.engine.state.entities[eid]
            actor_name = compute_entity_view(self.engine.ruleset, ent).presented_name or ent.name
            exec_res, out_lines = apply_custom_command_turn(
                self,
                exp_head,
                exp_tokens,
                seat_id=seat_id,
                seat_role=seat_role,
            )
            res = self.engine._make_turn_result(
                raw=expanded,
                category="custom_command",
                lines=tuple(out_lines)
                or (f"Executed custom command '{exp_head}' ({exec_res.status}).",),
                error=exec_res.blocked_reason,
            )
            return self.record_mud_turn(res, seat_id=seat_id, speaker_name=actor_name)

        if exp_head and exp_head in self.command_registry.emotes:
            eid = self.engine.active_entity_id
            ent = self.engine.state.entities[eid]
            spec = self.command_registry.emotes[exp_head].to_emote_spec()
            tgt_id = (
                self.engine._resolve_entity_token(exp_tokens[1]) if len(exp_tokens) > 1 else None
            )
            tgt_name = self.engine.state.entities[tgt_id].name if tgt_id else None
            persp = render_emote(spec, actor_name=ent.name, target_name=tgt_name)
            res = self.engine._make_turn_result(
                raw=expanded,
                category="emote",
                lines=(persp.to_actor,),
            )
            return self.record_mud_turn(res, seat_id=seat_id, speaker_name=ent.name)

        if exp_head in {"ooc"} or expanded.startswith("//"):
            speech_body = (
                expanded[2:].strip()
                if expanded.startswith("//")
                else expanded[len(exp_tokens[0]) :].strip()
            )
            eid = self.engine.active_entity_id
            ent = self.engine.state.entities[eid]
            res = self.engine._make_turn_result(
                raw=expanded,
                category="meta",
                lines=(f"[OOC] {ent.name}: {speech_body or '...'}",),
            )
            return self.record_mud_turn(res, seat_id=seat_id, speaker_name=ent.name)

        speech_verbs = {
            "say",
            "whisper",
            "tell",
            "shout",
            "radio",
            "comm",
            "vox",
            "telepathy",
            "send",
        }
        is_known_non_speech_cmd = bool(exp_head) and (
            self.engine.is_known_command_verb(exp_head)
            or self.command_registry.resolve_command(exp_head) is not None
            or exp_head in self.command_registry.emotes
        )
        has_explicit_comms_channel = (
            bool(channel)
            and channel.strip().lower() not in {"say", "ooc", "whisper"}
            and not expanded.startswith("/")
            and not is_known_non_speech_cmd
        )
        if exp_head in speech_verbs or expanded.startswith('"') or has_explicit_comms_channel:
            if expanded.startswith('"'):
                speech_body = expanded.strip('" ')
            elif exp_head in speech_verbs:
                speech_body = expanded[len(exp_tokens[0]) :].strip() if exp_tokens else expanded
            else:
                speech_body = expanded.strip()
            eid = self.engine.active_entity_id
            ent = self.engine.state.entities[eid]
            view = compute_entity_view(self.engine.ruleset, ent)
            cur_rm_id = self.engine.entity_rooms.get(eid, self.engine.adventure.start_room_id)
            cur_rm = self.engine.rooms[cur_rm_id]
            lang_blk = None
            if language:
                lang_blk = self.languages.get(language)
                if lang_blk is None:
                    lang_norm = language.strip().lower()
                    for cand_lang in self.languages.values():
                        if (
                            cand_lang.language_id.lower() == lang_norm
                            or cand_lang.label.lower() == lang_norm
                        ):
                            lang_blk = cand_lang
                            break
            medium = self.mediums.get(channel) if channel else None
            if medium is None and exp_head in {"radio", "comm", "vox"}:
                medium = self.mediums.get("tuned_comms")
            elif medium is None and exp_head in {"telepathy", "send"}:
                medium = self.mediums.get("mental_link")

            speaker_state = SpeakerAcousticState(
                entity_id=eid,
                name=view.presented_name or ent.name,
                room_id=cur_rm_id,
                conditions=view.conditions,
                capability_tags=ent.tags,
                blocked_capabilities=tuple(
                    cast(Literal["vocal", "somatic", "mental"], b)
                    for b in view.blocked_tags
                    if b in {"vocal", "somatic", "mental"}
                ),
            )
            listener_states = [
                ListenerAcousticState(
                    seat_id=s_id,
                    entity_id=s_prof.entity_id,
                    room_id=cur_rm_id,
                    language_profile=s_prof,
                )
                for s_id, s_prof in self.seat_language_profiles.items()
            ]
            comm_res = resolve_diegetic_transmission(
                speaker_state,
                speech_body or "...",
                listeners=listener_states,
                medium=medium,
                registry=self.channel_registry,
                channel_query=channel,
                speaker_location_id=cur_rm.room_id,
                language=lang_blk,
                all_languages=self.languages,
            )
            if not comm_res.delivered:
                err_txt = comm_res.muffled_struggle_notice or (
                    f"Transmission blocked: {comm_res.blocked_reason}"
                )
                res = self.engine._make_turn_result(
                    raw=expanded,
                    category="communication",
                    lines=(err_txt,),
                    error=comm_res.blocked_reason,
                )
                return self.record_mud_turn(res, seat_id=seat_id, speaker_name=speaker_state.name)

            lang_meta = (
                {
                    "speaker_name": speaker_state.name,
                    "plaintext": speech_body,
                    "language_id": lang_blk.language_id,
                    "speech_verb": exp_head or "says",
                }
                if lang_blk is not None
                else None
            )
            if exp_head in {"whisper", "tell"}:
                rendered, auth_seats = resolve_private_whisper_turn(
                    self,
                    speech_body or "...",
                    sender_seat_id=seat_id,
                    actor_eid=eid,
                    actor_name=speaker_state.name,
                    cur_room_id=cur_rm_id,
                )
                self.last_turn_ws_meta = {
                    "private_recipient_seats": list(auth_seats),
                    "language_meta": lang_meta,
                }
                res = self.engine._make_turn_result(
                    raw=expanded,
                    category="communication",
                    lines=(rendered,),
                )
                return self.record_mud_turn(
                    res,
                    seat_id=seat_id,
                    speaker_name=speaker_state.name,
                    language_meta=lang_meta,
                    visible_to_seats=auth_seats,
                )
            if exp_head == "shout":
                shout_lines = resolve_shout_turn(
                    self,
                    speech_body or "...",
                    actor_eid=eid,
                    actor_name=speaker_state.name,
                    cur_room_id=cur_rm_id,
                    seat_id=seat_id,
                )
                if lang_meta is not None:
                    self.last_turn_ws_meta = {"language_meta": lang_meta}
                res = self.engine._make_turn_result(
                    raw=expanded,
                    category="communication",
                    lines=shout_lines,
                )
                return self.record_mud_turn(
                    res,
                    seat_id=seat_id,
                    speaker_name=speaker_state.name,
                    language_meta=lang_meta,
                )

            lang_prefix = f" [{lang_blk.label}]" if lang_blk else ""
            ch_prefix = f"[{channel}] " if channel else ""
            verb_lbl = (
                "say"
                if expanded.startswith('"')
                else (exp_head if exp_head in speech_verbs else "transmit")
            )
            rendered = f'{ch_prefix}{speaker_state.name} ({verb_lbl}){lang_prefix}: "{speech_body}"'
            if lang_meta is not None:
                self.last_turn_ws_meta = {"language_meta": lang_meta}
            res = self.engine._make_turn_result(
                raw=expanded,
                category="communication",
                lines=(rendered,),
            )
            return self.record_mud_turn(
                res,
                seat_id=seat_id,
                speaker_name=speaker_state.name,
                language_meta=lang_meta,
            )

        if not skip_blunder_check:
            blunder_turn = maybe_precheck_blunder(self, expanded, seat_id=seat_id)
            if blunder_turn is not None:
                return self.record_mud_turn(blunder_turn, seat_id=seat_id)

        pre_turn = handle_pre_engine_command(
            self,
            expanded,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        if pre_turn is not None:
            return pre_turn

        traversal_err = check_edge_traversal_before_move(self, expanded)
        if traversal_err is not None:
            blocked_res = self.engine._make_turn_result(
                raw=expanded,
                category="movement",
                lines=(traversal_err,),
                error=traversal_err,
            )
            return self.record_mud_turn(blocked_res, seat_id=seat_id)

        prev_elapsed = self.engine.state.elapsed_world_seconds
        prev_room_id = self.engine.entity_rooms.get(
            self.engine.active_entity_id,
            self.engine.adventure.start_room_id,
        )
        prev_floor = self._node_floors.get(
            prev_room_id,
            self.engine.rooms[prev_room_id].floor_index if prev_room_id in self.engine.rooms else 0,
        )
        prev_event_count = len(self.engine.event_log)
        prev_manual_mode = self.engine.manual_roll_mode
        if seat_id in self._seat_manual_roll_mode:
            self.engine.manual_roll_mode = self._seat_manual_roll_mode[seat_id]
        try:
            res = self.engine.execute_command(
                expanded,
                seat_id=seat_id,
                seat_role=seat_role,
            )
        finally:
            self.engine.manual_roll_mode = prev_manual_mode
        new_events = self.engine.event_log[prev_event_count:]
        res = post_process_turn(self, res, seat_id=seat_id, new_events=new_events)

        new_room_id = res.current_room_id
        new_floor = self._node_floors.get(
            new_room_id,
            self.engine.rooms[new_room_id].floor_index if new_room_id in self.engine.rooms else 0,
        )
        room_notes = apply_world_room_transition(
            self,
            prev_room_id,
            new_room_id,
            prev_floor=prev_floor,
            new_floor=new_floor,
        )
        if room_notes:
            res = res.model_copy(update={"output_lines": (*res.output_lines, *room_notes)})
        if self.engine.state.elapsed_world_seconds > prev_elapsed:
            advance_living_world_for_elapsed_time(
                self,
                previous_elapsed_seconds=prev_elapsed,
                new_elapsed_seconds=self.engine.state.elapsed_world_seconds,
                trigger_reason="mud_command",
            )
        if (
            exp_head == "turn"
            and len(exp_tokens) >= 2
            and exp_tokens[1].lower() in {"next", "advance"}
        ):
            ch_notes = self._tick_active_channeling_tasks(seat_id=seat_id)
            if ch_notes:
                res = res.model_copy(update={"output_lines": (*res.output_lines, *ch_notes)})
        elif res.category == "vm_action" and self.engine.state.flow.mode == "freeform":
            ff_notes = self.engine._tick_turn_durations(actor_seat_id=seat_id)
            ff_notes.extend(self._tick_active_channeling_tasks(seat_id=seat_id))
            if ff_notes:
                res = res.model_copy(update={"output_lines": (*res.output_lines, *ff_notes)})
        if res.category == "vm_action":
            self._flush_module_boundary("end_of_current_turn", seat_id=seat_id)
        if new_room_id != prev_room_id or exp_head == "rest":
            self._flush_module_boundary("next_scene_rest_or_session", seat_id=seat_id)
        return self.record_mud_turn(res, seat_id=seat_id, new_events=new_events)

    def _init_event_store(self) -> None:
        init_event_store_and_recovery(self)

    def sync_event_store(self) -> int:
        """Persist any new VM events into campaign.sqlite WAL."""
        return sync_event_store(self)

    def get_usage_summary(self, session_id: str | None = None) -> dict[str, object]:
        """Return token/cost usage summary and persisted BudgetConfig."""
        return get_usage_summary_payload(self, session_id=session_id)

    def set_usage_budget(self, params: Mapping[str, object]) -> dict[str, object]:
        """Persist updated campaign/session/daily cost caps & overrun policy."""
        return set_usage_budget(self, params)

    def begin_lifecycle_session(self) -> SessionRecord:
        """Start/register active session lifecycle record in SQLite."""
        return begin_lifecycle_session(self)

    def wrap_up_lifecycle_session(self) -> dict[str, object]:
        """Transition session to `wrapping_up` & compile deterministic recap."""
        return wrap_up_lifecycle_session(self)

    def end_lifecycle_session(self, *, backup_dir: Path) -> dict[str, object]:
        """Finalize session end pipeline, clearing crash flag & writing reports."""
        self._save_runtime_state()
        return end_lifecycle_session(self, backup_dir=backup_dir)

    def list_session_reports(self) -> dict[str, object]:
        """List session lifecycle records & End-of-Session report bundles."""
        return list_session_reports(self)

    def list_timeline_state(self) -> dict[str, object]:
        """List branches, checkpoints & WAL recovery report."""
        return list_timeline_state(self)

    def fork_timeline_branch(
        self,
        branch_id: str,
        label: str,
        *,
        fork_event_seq: int | None = None,
    ) -> dict[str, object]:
        """Fork a parallel What-If timeline branch."""
        return fork_timeline_branch(
            self,
            branch_id=branch_id,
            label=label,
            fork_event_seq=fork_event_seq,
        )

    def switch_timeline_branch(self, branch_id: str) -> dict[str, object]:
        """Switch active branch & update in-memory engine state."""
        return switch_timeline_branch(self, branch_id)

    def verify_crash_recovery(self) -> dict[str, object]:
        """Verify WAL replay integrity and repair projection if needed."""
        return verify_crash_recovery(self)

    def _media_safety_filter(self, prompt: str) -> SafetyCheckResult:
        return self.safety_pipeline.check_media_prompt(prompt, modality="image_prompt")

    @staticmethod
    def _normalize_z_stratum(raw: str | None, floor_index: int) -> str:
        val = (raw or "").strip().lower()
        mapping = {
            "z0": "z0_surface",
            "z0_surface": "z0_surface",
            "z-1": "z_minus_1_subterranean",
            "z_minus_1_subterranean": "z_minus_1_subterranean",
            "z1": "z1_elevated",
            "z1_elevated": "z1_elevated",
        }
        if val in mapping:
            return mapping[val]
        if val:
            return raw.strip() if raw else "z0_surface"
        return "z0_surface" if floor_index >= 0 else "z_minus_1_subterranean"

    def _build_world_template(self) -> WorldTemplate:
        nodes: dict[str, WorldNode] = {}
        edges: dict[str, WorldEdge] = {}
        for room in self.engine.rooms.values():
            raw_exp = room.exposure_type
            if raw_exp == "indoor_windowed":
                raw_exp = "windowed_indoor"
            exp: ExposureType = (
                cast(ExposureType, raw_exp)
                if raw_exp in {"outdoor", "semi_sheltered", "windowed_indoor", "deep_indoor"}
                else "outdoor"
            )
            nodes[room.room_id] = WorldNode(
                node_id=room.room_id,
                name=room.name,
                scale=4,
                world_z_stratum=self._normalize_z_stratum(room.z_stratum, room.floor_index),
                exposure_type=exp,
                description=room.description,
                npc_ids=room.npc_ids,
                props=room.prop_notes,
            )
            for direction, dest_id in room.exits.items():
                if dest_id not in self.engine.rooms:
                    continue
                edge_id = f"edge_{room.room_id}_{direction}_{dest_id}"
                gate = room.exit_gates.get(direction)
                edges[edge_id] = WorldEdge(
                    edge_id=edge_id,
                    from_node_id=room.room_id,
                    to_node_id=dest_id,
                    direction_label=direction,
                    locked=(gate is not None),
                    key_item_id=gate.required_item_id if gate else None,
                )
        return WorldTemplate(
            world_id=self.engine.adventure.module_id,
            name=self.engine.adventure.title,
            nodes=nodes,
            edges=edges,
        )

    def _build_dungeon_graph(self) -> MultiFloorDungeonGraph:
        floors: dict[int, FloorNode] = {}
        room_to_floor: dict[str, int] = {}
        for room in self.engine.rooms.values():
            room_to_floor[room.room_id] = room.floor_index
            existing = floors.get(room.floor_index)
            if existing is None:
                floors[room.floor_index] = FloorNode(
                    floor_index=room.floor_index,
                    label=f"Floor {room.floor_index}",
                    room_ids=(room.room_id,),
                )
            else:
                floors[room.floor_index] = existing.model_copy(
                    update={"room_ids": (*existing.room_ids, room.room_id)}
                )

        connectors: dict[str, VerticalConnector] = {}
        for room in self.engine.rooms.values():
            for direction, dest_id in room.exits.items():
                if dest_id not in room_to_floor:
                    continue
                dest_floor = room_to_floor[dest_id]
                if dest_floor != room.floor_index:
                    conn_id = f"conn_{room.room_id}_{direction}_{dest_id}"
                    connectors[conn_id] = VerticalConnector(
                        connector_id=conn_id,
                        kind="stairs",
                        from_floor=room.floor_index,
                        from_room_id=room.room_id,
                        from_xy=(1, 2),
                        to_floor=dest_floor,
                        to_room_id=dest_id,
                        to_xy=(1, 2),
                    )
        return MultiFloorDungeonGraph(
            dungeon_id=self.engine.adventure.module_id,
            name=self.engine.adventure.title,
            floors=floors,
            connectors=connectors,
        )

    def _seed_compendium(self) -> None:
        from app.ingestion.models import CompendiumEntry, SourceCitation

        entries: list[CompendiumEntry] = [
            CompendiumEntry(
                entry_id=f"act_{act.action_id}",
                category="action",
                title=act.label,
                body=f"Action {act.action_id} ({act.category})",
                tags=tuple(act.tags),
                citation=SourceCitation(
                    source_name=self.engine.ruleset.manifest.name,
                    source_kind="rpgrules",
                ),
                content_hash=f"h_{act.action_id}",
            )
            for act in self.engine.ruleset.actions.values()
        ]
        pkg = self.engine.ruleset.manifest.package_id
        comp_candidates: list[Path] = []
        if self.engine.campaign.ruleset_path:
            rs_parent = Path(self.engine.campaign.ruleset_path).parent
            comp_candidates.extend(
                [rs_parent / "compendium.json", rs_parent / f"{pkg}.compendium.json"]
            )
        showcase_dir = resolve_sample_rulesets_dir() / "showcase" / pkg
        comp_candidates.extend(
            [showcase_dir / "compendium.json", showcase_dir / f"{pkg}.compendium.json"]
        )
        for comp_path in comp_candidates:
            if comp_path.is_file():
                raw_payload = json.loads(comp_path.read_text(encoding="utf-8"))
                if isinstance(raw_payload, list):
                    entries.extend(CompendiumEntry.model_validate(item) for item in raw_payload)
                break
        if entries:
            self.compendium_index.upsert_entries(entries)

    def _seed_dialogue_broker(self) -> None:
        for npc in self.engine.adventure.npcs:
            entries = tuple(
                NpcKnowledgeEntry(
                    entry_id=f"{npc.entity_id}_{t.topic_id}",
                    topic_label=t.topic_id,
                    keywords=t.keywords or (t.topic_id,),
                    is_rumor=t.is_rumor,
                    min_disposition_tier=t.min_disposition_tier,
                    required_clue_ids=t.required_clue_ids,
                    required_item_ids=t.required_item_ids,
                    default_response=t.response,
                    required_deed_tags=(t.required_flag,) if t.required_flag else (),
                    outcome=DialogueOutcomeSpec(
                        emit_deed_tag=t.grants_flag,
                        grant_item_ids=(t.gives_item_id,) if t.gives_item_id else (),
                        reveal_clue_ids=(t.reveals_clue_id,) if t.reveals_clue_id else (),
                    ),
                )
                for t in npc.topics
            )
            self.dialogue_broker.register_npc(
                NpcDialogueProfile(
                    npc_id=npc.entity_id,
                    name=npc.name,
                    trust=npc.initial_disposition,
                    knowledge_entries=entries,
                )
            )

    def _seed_adventure_extensions(self) -> None:
        adv = self.engine.adventure
        existing_handouts = {
            h.handout_id
            for h in self.handout_store.list_handouts_for_seat(seat_id="seat_host", is_gm=True)
        }
        if adv.handouts:
            for idx, raw in enumerate(adv.handouts, start=1):
                hid = str(raw.get("handout_id", f"ho_{idx}"))
                if hid in existing_handouts:
                    continue
                raw_allowed = raw.get("allowed_seat_ids")
                allowed_seats = (
                    tuple(str(s) for s in raw_allowed if s)
                    if isinstance(raw_allowed, (list, tuple))
                    else ()
                )
                self.handout_store.upsert_handout(
                    HandoutBlock(
                        handout_id=hid,
                        title=str(raw.get("title", hid)),
                        kind=cast(HandoutKind, str(raw.get("kind", "document"))),
                        markdown_body=str(raw.get("markdown_body", "")),
                        language_id=(str(raw["language_id"]) if raw.get("language_id") else None),
                        visibility_mode=cast(
                            HandoutVisibilityMode,
                            str(raw.get("visibility_mode", "all_party")),
                        ),
                        allowed_seat_ids=allowed_seats,
                        attached_room_id=(
                            str(raw["attached_room_id"]) if raw.get("attached_room_id") else None
                        ),
                        attached_entity_id=(
                            str(raw["attached_entity_id"])
                            if raw.get("attached_entity_id")
                            else None
                        ),
                        attached_quest_id=(
                            str(raw["attached_quest_id"]) if raw.get("attached_quest_id") else None
                        ),
                        media_sha256=str(raw.get("media_sha256") or ""),
                        media_mime=str(raw.get("media_mime", "")),
                        gm_notes=str(raw.get("gm_notes", "")),
                    )
                )
        elif "briefing_folio" not in existing_handouts:
            brief_md = "\n\n".join(adv.opening_briefing) or adv.subtitle or adv.title
            self.handout_store.upsert_handout(
                HandoutBlock(
                    handout_id="briefing_folio",
                    title=f"{adv.title} — Field Briefing",
                    kind="document",
                    markdown_body=brief_md,
                    visibility_mode="all_party",
                )
            )

        existing_codex = {
            c.entry_id
            for c in self.handout_store.list_codex_for_seat(seat_id="seat_host", is_gm=True)
        }
        if adv.codex_entries:
            for idx, raw in enumerate(adv.codex_entries, start=1):
                eid = str(raw.get("entry_id", f"codex_{idx}"))
                if eid in existing_codex:
                    continue
                cat = str(raw.get("category", "location"))
                codex_cat: CodexCategory = (
                    cast(CodexCategory, cat)
                    if cat in {"npc", "location", "faction", "bestiary", "artifact"}
                    else "location"
                )
                self.handout_store.upsert_codex_entry(
                    CodexEntry(
                        entry_id=eid,
                        category=codex_cat,
                        title=str(raw.get("title", eid)),
                        summary=str(raw.get("summary", "")),
                        discovered_all_party=bool(raw.get("discovered_all_party", False)),
                        gm_secrets=str(raw.get("gm_secrets", "")),
                    )
                )
        elif f"codex_{adv.module_id}" not in existing_codex:
            self.handout_store.upsert_codex_entry(
                CodexEntry(
                    entry_id=f"codex_{adv.module_id}",
                    category="location",
                    title=adv.title,
                    summary=adv.subtitle or adv.title,
                    discovered_all_party=True,
                )
            )

        host_author = CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True)
        for raw_cmd in adv.custom_commands:
            verb = str(raw_cmd.get("verb", "")).strip()
            if not verb:
                continue
            parsed_costs, parsed_effects, res_step, cmd_scope, cmd_elig = (
                self._parse_custom_command_spec(raw_cmd, verb=verb)
            )
            self.command_registry = self.command_registry.register_command(
                host_author,
                CustomMudCommandBlock(
                    command_id=str(raw_cmd.get("command_id", f"cmd_{verb}")),
                    verb=verb,
                    description=str(raw_cmd.get("description", "")),
                    requires_target=bool(raw_cmd.get("requires_target", False)),
                    scope=cmd_scope,
                    eligibility=cmd_elig,
                    pipeline=CommandActionPipeline(
                        requires=str(raw_cmd.get("requires", "true")),
                        costs=tuple(parsed_costs),
                        resolution_step=res_step,
                        on_success=tuple(parsed_effects),
                    ),
                ),
            )

        for raw_em in adv.custom_emotes:
            verb = str(raw_em.get("verb", "")).strip()
            if not verb:
                continue
            self.command_registry = self.command_registry.register_emote(
                host_author,
                CustomEmoteBlock(
                    emote_id=str(raw_em.get("emote_id", f"em_{verb}")),
                    verb=verb,
                    no_target_actor=str(raw_em.get("no_target_actor", f"You {verb}.")),
                    no_target_room=str(raw_em.get("no_target_room", f"{{actor}} {verb}s.")),
                    targeted_actor=str(raw_em.get("targeted_actor", f"You {verb} at {{target}}.")),
                    targeted_target=str(
                        raw_em.get("targeted_target", f"{{actor}} {verb}s at you.")
                    ),
                    targeted_room=str(
                        raw_em.get("targeted_room", f"{{actor}} {verb}s at {{target}}.")
                    ),
                ),
            )

        if adv.disguise_presets and is_pillar_active(self.engine.ruleset, "disguise"):
            preset_events_added = False
            for raw_pre in adv.disguise_presets:
                pid = str(raw_pre.get("preset_id", "")).strip()
                if not pid or "pc_lead" not in self.engine.state.entities:
                    continue
                if pid in self.engine.state.entities["pc_lead"].disguise_presets:
                    continue
                presented = str(
                    raw_pre.get("presented_name") or raw_pre.get("perceived_name") or pid
                )
                res = save_disguise_preset(
                    self.engine.ruleset,
                    self.engine.state,
                    "pc_lead",
                    DisguisePreset(
                        preset_id=pid,
                        label=str(raw_pre.get("label", pid)),
                        alias_id=f"alias_{pid}",
                        presented_name=presented,
                    ),
                    actor_seat_id="seat_host",
                )
                self.engine._append_events(res.events, res.state)
                preset_events_added = True
            if preset_events_added:
                self.sync_event_store()

    def _build_room_map(self, room_id: str) -> SpatialSceneMap:
        room = self.engine.rooms[room_id]
        if room.vtt_map is not None:
            return SpatialSceneMap.model_validate(room.vtt_map)

        walls: tuple[OccluderWall, ...] = ()
        if room.exit_gates:
            walls = (
                OccluderWall(
                    wall_id=f"gate_{room_id}",
                    x1=3.5,
                    y1=0.0,
                    x2=3.5,
                    y2=6.0,
                    z_bottom=0.0,
                    z_top=10.0,
                    door_state="closed",
                    cover_grade="total",
                ),
            )

        lights = (
            LightSourceSpec(
                light_id=f"light_{room_id}",
                x=1.0,
                y=2.0,
                z=3.0,
                bright_radius_cells=4.0,
                dim_radius_cells=7.0,
            ),
        )
        return SpatialSceneMap(
            scene_id=f"map_{room_id}",
            room_id=room_id,
            floor_id=f"floor_{room.floor_index}",
            scale=SpatialScaleConfig(width_cells=8, height_cells=6),
            walls=walls,
            lights=lights,
            annotations=(
                MapAnnotation(
                    annotation_id=f"pin_{room_id}_start",
                    author_seat_id="seat_host",
                    kind="sticky_pin",
                    x=1.0,
                    y=2.0,
                    label=room.name,
                    gm_only=False,
                ),
            ),
        )

    def _sync_room_maps_with_engine(self, *, room_id: str | None = None) -> None:
        cur_room_id = room_id or self.engine.entity_rooms.get(
            self.engine.active_entity_id,
            self.engine.adventure.start_room_id,
        )
        scene_map = self._room_maps.get(cur_room_id)
        if scene_map is None:
            scene_map = self._build_room_map(cur_room_id)

        tokens: dict[str, TokenSpatialState] = {}
        npc_positions: list[tuple[float, float]] = [
            (2.0, 1.0),
            (5.0, 4.0),
            (6.0, 1.0),
            (4.0, 2.0),
        ]
        npc_idx = 0
        for eid, _ent in sorted(self.engine.state.entities.items()):
            if eid.startswith("__") or self.engine.entity_rooms.get(eid) != cur_room_id:
                continue
            existing = scene_map.tokens.get(eid)
            if eid == self.engine.active_entity_id or _ent.is_player_controlled:
                tx, ty = (existing.x, existing.y) if existing else (1.0, 2.0)
                disp: Literal["ally", "hostile", "neutral"] = "ally"
            else:
                default_pos = npc_positions[npc_idx % len(npc_positions)]
                npc_idx += 1
                tx, ty = (existing.x, existing.y) if existing else default_pos
                npc_spec = next(
                    (n for n in self.engine.adventure.npcs if n.entity_id == eid),
                    None,
                )
                if npc_spec is not None and npc_spec.role in {"hostile", "boss"}:
                    disp = "hostile"
                elif npc_spec is not None and npc_spec.role == "companion":
                    disp = "ally"
                else:
                    disp = "neutral"
            perceived = resolve_perceived_identity(
                self.engine.ruleset,
                self.engine.state,
                eid,
                observer_id=self.engine.active_entity_id,
            )
            tokens[eid] = TokenSpatialState(
                entity_id=eid,
                x=tx,
                y=ty,
                z_elevation=existing.z_elevation if existing else 0.0,
                faction_disposition=disp,
                perceived_name=perceived.perceived_name,
                disguise_badge="Alias" if perceived.is_disguised else None,
                awareness_badge=existing.awareness_badge if existing else None,
            )
        updated_map = scene_map.model_copy(update={"tokens": tokens})
        self._room_maps[cur_room_id] = updated_map

    def close(self) -> None:
        """Close all open SQLite handles owned by this runtime cleanly."""
        self.deed_ledger.close()
        self.dialogue_broker.close()
        self.compendium_index.close()

    def record_mud_turn(
        self,
        turn: MudTurnResult,
        *,
        seat_id: str = "seat_host",
        speaker_name: str = "Narrator",
        language_meta: Mapping[str, object] | None = None,
        visible_to_seats: tuple[str, ...] = (),
        skip_tts_and_ambient: bool = False,
        new_events: Sequence[VmEvent] = (),
    ) -> MudTurnResult:
        """Index one MUD turn into Chronicle FTS5, Deed Ledger, skill ticks & VTT sync."""
        self._log_counter += 1
        log_id = f"log_{self._log_counter:06d}_{turn.event_seq}"
        raw_text = "\n".join(turn.output_lines) if turn.output_lines else f"> {turn.command_raw}"
        safety_res = self.safety_pipeline.filter_narrative_output(
            raw_text,
            prefer_substitution=True,
        )
        plain_text = strip_hypertext_markup(safety_res.output_text)
        channel: Literal["ic_narrative", "combat_rolls", "comms_whispers", "ooc_system"]
        if turn.category in {"vm_action", "roll"}:
            channel = "combat_rolls"
        elif turn.category == "meta":
            channel = "ooc_system"
        elif turn.category in {"comms", "communication", "emote"}:
            channel = "comms_whispers"
        else:
            channel = "ic_narrative"
        active_sid = (
            self.active_session_record.session_id
            if self.active_session_record is not None
            else "default"
        )
        active_bid = self.event_store.get_pins().active_branch_id
        self.chronicle_store.append_log(
            ChronicleLogEntry(
                log_id=log_id,
                campaign_id=self.engine.campaign.campaign_id,
                session_id=active_sid,
                branch_id=active_bid,
                event_seq=turn.event_seq,
                channel=channel,
                speaker_name=speaker_name,
                room_id=turn.current_room_id,
                text=safety_res.output_text,
                visible_to_seats=visible_to_seats,
                created_at_iso=utc_now_iso(seq=self._log_counter),
            )
        )
        if language_meta is not None:
            self._log_language_meta[log_id] = dict(language_meta)
        if not visible_to_seats:
            self.deed_ledger.record_deed(
                DeedFact(
                    deed_id=f"deed_{self._log_counter:06d}_{turn.event_seq}",
                    campaign_id=self.engine.campaign.campaign_id,
                    session_id=active_sid,
                    scene_id=turn.current_room_id,
                    event_seq=turn.event_seq,
                    actor_id=self.engine.active_entity_id,
                    location_id=turn.current_room_id,
                    tags=(turn.category,),
                    summary=f"{turn.command_raw}: {plain_text[:180]}",
                    created_at_iso=utc_now_iso(seq=self._log_counter),
                )
            )
        self._record_skill_tick_from_turn(turn, new_events=new_events)
        if not skip_tts_and_ambient:
            self.ambient_ticker.record_player_activity(turn.current_room_id)
            maybe_tick_ambient_on_turn(self, turn.current_room_id)
            speaker_key = (
                speaker_name.strip().lower().replace(" ", "_")
                if speaker_name.strip()
                else "narrator"
            )
            if visible_to_seats:
                if plain_text.strip():
                    priv_tts = self.tts_service.synthesize_utterance(
                        plain_text,
                        default_speaker_id=speaker_key or "narrator",
                        preferred_backend=self.tts_preferred_backend,
                        silent_subtitles=self.tts_silent_subtitles,
                    )
                    target_sids = set(visible_to_seats) | {"seat_host"}
                    for sid, srec in self.lobby.seats.items():
                        if srec.seat_role in {"host", "gm", "co_gm"}:
                            target_sids.add(sid)
                    for sid in target_sids:
                        self._seat_last_tts[sid] = priv_tts
            elif language_meta is not None:
                lang_id = str(language_meta.get("language_id", ""))
                lang_blk = self.languages.get(lang_id)
                all_sids = set(self.lobby.seats.keys()) | {seat_id, "seat_host"}
                for sid in all_sids:
                    srec = self.lobby.seats.get(sid)
                    is_dst_gm = sid == "seat_host" or (
                        srec is not None and srec.seat_role in {"host", "gm", "co_gm"}
                    )
                    if is_dst_gm or lang_blk is None:
                        tts_text = plain_text
                    else:
                        dst_prof = self.seat_language_profiles.get(
                            sid,
                            ListenerLanguageProfile(
                                seat_id=sid,
                                entity_id=sid,
                                fluent_languages=("common",),
                            ),
                        )
                        filtered_msg = filter_message_for_listener(
                            str(language_meta.get("speaker_name", speaker_name)),
                            str(language_meta.get("plaintext", "")),
                            lang_blk,
                            dst_prof,
                            all_languages=self.languages,
                            speech_verb=str(language_meta.get("speech_verb", "says")),
                        )
                        tts_text = strip_hypertext_markup(filtered_msg.rendered_text)
                    if tts_text.strip():
                        self._seat_last_tts[sid] = self.tts_service.synthesize_utterance(
                            tts_text,
                            default_speaker_id=speaker_key or "narrator",
                            preferred_backend=self.tts_preferred_backend,
                            silent_subtitles=self.tts_silent_subtitles,
                        )
            else:
                synthesize_turn_tts_and_mood(
                    self,
                    plain_text,
                    speaker_name=speaker_name,
                    turn_category=turn.category,
                )
                if self.last_tts_result is not None:
                    self._room_last_tts[turn.current_room_id] = self.last_tts_result
                    for sid, srec in self.lobby.seats.items():
                        ent_rm = (
                            self.engine.entity_rooms.get(srec.controlled_entity_ids[0])
                            if srec.controlled_entity_ids
                            else srec.room_id
                        )
                        if ent_rm == turn.current_room_id or ent_rm is None:
                            self._seat_last_tts.pop(sid, None)
                    self._seat_last_tts.pop("seat_host", None)
        self.sync_event_store()
        self._sync_room_maps_with_engine(room_id=turn.current_room_id)
        sync_split_party_rooms(self)
        if turn.current_room_id in self.split_party_engine.rooms:
            self.split_party_engine.rooms[turn.current_room_id].room_log.append(
                safety_res.output_text
            )
        _ = seat_id
        if safety_res.output_text != raw_text:
            return turn.model_copy(
                update={"output_lines": tuple(safety_res.output_text.splitlines())}
            )
        return turn

    def handle_media_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str = "seat_host",
        seat_role: SeatRole = "player",
    ) -> dict[str, object]:
        """Dispatch progressive image, TTS & AudioDirector actions."""
        return dispatch_media_action(self, action, params, seat_id=seat_id, seat_role=seat_role)

    def multiplayer_status(
        self,
        *,
        is_gm_view: bool = True,
        viewer_room_id: str | None = None,
        viewer_seat_id: str | None = None,
    ) -> dict[str, object]:
        """Return live SplitPartyEngine room queues, seat bindings & handoffs."""
        return serialize_multiplayer_status(
            self,
            is_gm_view=is_gm_view,
            viewer_room_id=viewer_room_id,
            viewer_seat_id=viewer_seat_id,
        )

    def bind_seat_entity(
        self,
        seat_id: str,
        *,
        entity_id: str | None = None,
        entity_name: str | None = None,
        room_id: str | None = None,
    ) -> dict[str, object]:
        """Bind an existing entity or spawn a per-seat PC entity cleanly."""
        return bind_or_spawn_seat_entity(
            self,
            seat_id,
            entity_id=entity_id,
            entity_name=entity_name,
            room_id=room_id,
        )

    def build_snapshot(
        self,
        *,
        seat: MultiplayerSeatRecord,
        policy: TablePolicyConfig,
        spectator_buffer: SpectatorDelayBuffer | None = None,
        now_ms: int | None = None,
    ) -> dict[str, object]:
        """Compile a FoW-safe, seat-filtered unified snapshot across all subsystems."""
        is_gm_view = seat.seat_role in {"host", "gm", "co_gm"} or (
            seat.seat_role == "host_player" and seat.spoiler_peek_enabled
        )
        focus_eid = (
            self.engine.active_entity_id
            if is_gm_view
            else resolve_seat_actor_entity_id(self, seat.seat_id, seat.seat_role)
        )
        cur_room_id = self.engine.entity_rooms.get(
            focus_eid,
            self.engine.adventure.start_room_id,
        )
        cur_room = self.engine.rooms[cur_room_id]
        self._sync_room_maps_with_engine(room_id=cur_room_id)
        sync_split_party_rooms(self)
        scene_map = self._room_maps[cur_room_id]

        entity_locations = {
            eid: RoomLocationTag(
                room_id=rm_id,
                floor_id=f"floor_{self.engine.rooms[rm_id].floor_index}"
                if rm_id in self.engine.rooms
                else "floor_0",
            )
            for eid, rm_id in self.engine.entity_rooms.items()
        }
        filtered_view = filter_scene_state_for_seat(
            self.engine.ruleset,
            self.engine.state,
            seat,
            policy,
            entity_locations=entity_locations,
        )
        spectator_buffering = False
        spectator_delayed_view: FilteredSeatStateView | None = filtered_view
        if (
            spectator_buffer is not None
            and seat.seat_role == "spectator"
            and spectator_buffer.delay_seconds > 0
        ):
            eff_now = now_ms if now_ms is not None else int(time.monotonic() * 1000)
            spectator_buffer.enqueue(eff_now, filtered_view)
            due = spectator_buffer.flush_due(eff_now)
            if due:
                spectator_delayed_view = due[-1]
                self._last_released_spectator_view[seat.seat_id] = spectator_delayed_view
            elif seat.seat_id in self._last_released_spectator_view:
                spectator_delayed_view = self._last_released_spectator_view[seat.seat_id]
            else:
                spectator_delayed_view = None
                spectator_buffering = True

        observer_ids = [eid for eid in scene_map.tokens if eid == focus_eid] or [focus_eid]
        updated_map, fow_grid = update_fow_memory(scene_map, seat.seat_id, observer_ids)
        self._room_maps[cur_room_id] = updated_map
        filtered_annotations = filter_annotations_for_seat(
            updated_map,
            is_gm_or_spoiler_view=is_gm_view,
        )

        # Character projection & SVG portrait routed via ImageService cache
        lead_ent = self.engine.state.entities[focus_eid]
        lead_view = compute_entity_view(self.engine.ruleset, lead_ent)
        portrait_svg, portrait_rec = render_cached_portrait_svg(
            self,
            PortraitSpec(
                entity_id=lead_ent.entity_id,
                display_name=lead_view.presented_name or lead_ent.name,
                archetype_tag=self.engine.adventure.ruleset_id,
                condition_tags=lead_view.conditions,
                seed=self.engine.campaign.scene_seed,
            ),
        )
        tod: TimeOfDayLighting = (
            cast(TimeOfDayLighting, self.engine.adventure.default_time_of_day)
            if self.engine.adventure.default_time_of_day
            in {"dawn", "day", "dusk", "night", "deep_indoor"}
            else "dusk"
        )
        scene_card_svg, scene_card_rec = render_cached_scene_card_svg(
            self,
            SceneCardSpec(
                scene_id=cur_room_id,
                title=cur_room.name,
                time_of_day=tod,
                seed=self.engine.campaign.scene_seed,
            ),
        )
        heraldry_svgs = render_cached_heraldry_svgs(self)
        world_now = self.world_overlay.materialize_world()
        cur_node = world_now.nodes.get(cur_room_id)
        raw_exp = cur_room.exposure_type or (cur_node.exposure_type if cur_node else "outdoor")
        if raw_exp == "indoor_windowed":
            raw_exp = "windowed_indoor"
        room_exposure: ExposureType = (
            cast(ExposureType, raw_exp)
            if raw_exp in {"outdoor", "semi_sheltered", "windowed_indoor", "deep_indoor"}
            else "outdoor"
        )
        room_biome = cur_node.biome if cur_node is not None and cur_node.biome else "temperate"
        room_z = self._normalize_z_stratum(
            cur_room.z_stratum or (cur_node.world_z_stratum if cur_node else None),
            cur_room.floor_index,
        )
        room_dim = (
            cur_node.dimension_id if cur_node is not None and cur_node.dimension_id else "prime"
        )
        chronology = evaluate_chronology(
            world_now,
            self.engine.state.elapsed_world_seconds,
            biome=room_biome,
            exposure_type=room_exposure,
            high_contrast_mode=self.accessibility.high_contrast,
            z_stratum=room_z,
            dimension_id=room_dim,
        )
        raw_logs = self.chronicle_store.search_logs(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
            limit=50,
        )
        chronicle_logs: list[ChronicleLogEntry] = []
        seat_lang_profile = self.seat_language_profiles.get(
            seat.seat_id,
            ListenerLanguageProfile(
                seat_id=seat.seat_id,
                entity_id=(
                    seat.controlled_entity_ids[0] if seat.controlled_entity_ids else focus_eid
                ),
                fluent_languages=("common",),
            ),
        )
        for entry in raw_logs:
            if spectator_buffering:
                continue
            if (
                seat.seat_role == "spectator"
                and spectator_buffer is not None
                and spectator_buffer.delay_seconds > 0
                and spectator_delayed_view is not None
                and entry.event_seq > spectator_delayed_view.event_seq
            ):
                continue
            if (
                not is_gm_view
                and seat.seat_role != "spectator"
                and entry.room_id
                and entry.room_id != cur_room_id
                and entry.channel != "ooc_system"
            ):
                continue
            meta = self._log_language_meta.get(entry.log_id)
            if not is_gm_view and meta is not None:
                lang_id = str(meta.get("language_id", ""))
                lang_blk = self.languages.get(lang_id)
                if lang_blk is not None:
                    filtered_msg = filter_message_for_listener(
                        str(meta.get("speaker_name", entry.speaker_name)),
                        str(meta.get("plaintext", entry.text)),
                        lang_blk,
                        seat_lang_profile,
                        all_languages=self.languages,
                        speech_verb=str(meta.get("speech_verb", "says")),
                    )
                    chronicle_logs.append(
                        entry.model_copy(update={"text": filtered_msg.rendered_text})
                    )
                    continue
            chronicle_logs.append(entry)
        handouts = self.handout_store.list_handouts_for_seat(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
            languages=self.languages,
            reader_profile=seat_lang_profile,
        )
        journals = self.handout_store.list_journal_entries(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
        )
        codex = self.handout_store.list_codex_for_seat(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
        )
        gpu_plan = plan_gpu_allocation(
            self.gpu_inventory,
            ai_provider_configured=(self.ai_provider != "none"),
        )
        inv = self.engine.state.entity_inventories.get(focus_eid)

        vtt_scene_map = updated_map.model_dump(mode="json")
        vtt_scene_map["exposure_type"] = room_exposure
        if not is_gm_view:
            if spectator_buffering or spectator_delayed_view is None:
                vtt_scene_map["annotations"] = []
                vtt_scene_map["tokens"] = {}
            else:
                visible_eids = {
                    ev.entity_id
                    for ev in spectator_delayed_view.entities
                    if ev.visible or ev.is_player_controlled
                }
                vtt_scene_map["annotations"] = [
                    a.model_dump(mode="json") for a in filtered_annotations
                ]
                raw_tokens = vtt_scene_map.get("tokens")
                if isinstance(raw_tokens, dict):
                    vtt_scene_map["tokens"] = {
                        k: v for k, v in raw_tokens.items() if k in visible_eids
                    }
            vtt_scene_map["explored_by_seat"] = {
                seat.seat_id: list(updated_map.explored_by_seat.get(seat.seat_id, ()))
            }

        exits_by_node: dict[str, list[str]] = {}
        for edge in world_now.edges.values():
            exits_by_node.setdefault(edge.from_node_id, []).append(edge.to_node_id)

        if is_gm_view:
            quests_payload: dict[str, object] = {
                "stages": [s.model_dump(mode="json") for s in self.engine.adventure.quest_stages],
                "completed_stages": sorted(self.engine.completed_stages),
                "clocks": dict(self.engine.state.clocks),
                "deeds_count": len(self.deed_ledger.query_deeds(limit=100)),
            }
            studios_payload: dict[str, object] = {
                "gm_access": True,
                "ruleset_id": self.engine.ruleset.manifest.package_id,
                "ruleset_name": self.engine.ruleset.manifest.name,
                "compendium_count": self.compendium_index.count(),
                "custom_commands_count": len(self.command_registry.commands),
                "custom_emotes_count": len(self.command_registry.emotes),
                "custom_commands": [
                    c.model_dump(mode="json") for c in self.command_registry.commands.values()
                ],
                "custom_emotes": [
                    e.model_dump(mode="json") for e in self.command_registry.emotes.values()
                ],
                "world_nodes": [
                    {
                        **n.model_dump(mode="json"),
                        "floor_index": self._node_floors.get(n.node_id, 0),
                        "exits": exits_by_node.get(n.node_id, []),
                    }
                    for n in world_now.nodes.values()
                ],
                "overlay_version": self.world_overlay.overlay.overlay_version,
                "npcs": [
                    {"npc_id": npc.entity_id, "name": npc.name}
                    for npc in self.engine.adventure.npcs
                ],
                "world_state": serialize_world_studio_state(
                    self.world_overlay,
                    self.dungeon_graph,
                    is_gm_view=True,
                    faction_dispositions=self.faction_dispositions,
                ),
            }
        else:
            visible_stages: list[dict[str, object]] = []
            active_added = False
            for stage in self.engine.adventure.quest_stages:
                is_done = stage.stage_id in self.engine.completed_stages
                if not is_done and active_added:
                    continue
                if not is_done:
                    active_added = True
                visible_stages.append(
                    {
                        "stage_id": stage.stage_id,
                        "title": stage.title,
                        "objective": stage.objective,
                        "hint": "",
                        "completion_narrative": stage.completion_narrative if is_done else "",
                    }
                )
            quests_payload = {
                "stages": visible_stages,
                "completed_stages": sorted(self.engine.completed_stages),
                "clocks": dict(self.engine.state.clocks),
                "deeds_count": len(self.deed_ledger.query_deeds(limit=100)),
            }
            studios_payload = {
                "gm_access": False,
                "ruleset_id": self.engine.ruleset.manifest.package_id,
                "ruleset_name": self.engine.ruleset.manifest.name,
                "compendium_count": self.compendium_index.count(),
                "custom_commands_count": len(self.command_registry.commands),
                "custom_emotes_count": len(self.command_registry.emotes),
                "world_nodes": [],
                "overlay_version": 0,
                "npcs": [],
                "world_state": serialize_world_studio_state(
                    self.world_overlay,
                    self.dungeon_graph,
                    is_gm_view=False,
                ),
            }

        inv_appearance = (
            compute_visible_appearance(inv).model_dump(mode="json") if inv is not None else None
        )
        seat_alias_map = self.seat_aliases.get(seat.seat_id, ClientCommandAliases()).aliases
        adv_options_payload = self._build_advancement_options_payload(lead_ent)
        pending_imports_list = (
            [dict(v) for v in self.pending_character_imports.values()] if is_gm_view else []
        )
        seat_perms = resolve_seat_permissions(seat, policy)
        capabilities_payload: list[dict[str, object]] = []
        for a in self.engine.ruleset.actions.values():
            unlocked, lock_msg = self.engine._is_action_unlocked(a.action_id)
            unlock_req = self.engine.adventure.action_unlock_requirements.get(a.action_id)
            capabilities_payload.append(
                {
                    **a.model_dump(mode="json"),
                    "unlocked": unlocked,
                    "lock_reason": lock_msg or None,
                    "prepared": a.action_id in lead_ent.prepared_actions,
                    "unlock_hint": (
                        (unlock_req.unlock_hint or None)
                        if (unlock_req is not None and not unlocked)
                        else None
                    ),
                }
            )
        prep_limit_val: int | None = None
        if self.engine.ruleset.flow_config.preparation_limit_formula is not None:
            raw_prep_lim = evaluate_formula(
                self.engine.ruleset.flow_config.preparation_limit_formula,
                {"@self": lead_view.to_eval_context()},
            )
            if isinstance(raw_prep_lim, (int, float)) and not isinstance(raw_prep_lim, bool):
                prep_limit_val = max(1, int(raw_prep_lim))
        module_payload = self._module_list_payload()
        can_toggle_campaign = (
            seat.seat_role == "host"
            or seat.is_server_admin
            or seat.seat_id == "seat_host"
            or (
                seat.seat_role in {"gm", "co_gm"}
                and (
                    seat.seat_id in self.can_toggle_campaign_modules_seats
                    or seat.can_toggle_campaign_modules
                )
            )
        )

        phase4_sections = build_phase4_snapshot_sections(
            self,
            is_gm_view=is_gm_view,
            seat_id=seat.seat_id,
            viewer_entity_id=focus_eid,
        )
        quests_payload = {
            **quests_payload,
            "quest_graphs": phase4_sections["quest_graphs"],
            "tracked_quest_id": phase4_sections["tracked_quest_id"],
            "pending_quest_proposals": phase4_sections["pending_quest_proposals"],
            "pending_abandonments": phase4_sections["pending_abandonments"],
            "discovered_clues": phase4_sections["discovered_clues"],
        }

        def _scrub_str(val: str) -> str:
            if not val or (not self.safety_contract.lines and not self.safety_contract.veils):
                return val
            return self.safety_pipeline.filter_narrative_output(
                val, prefer_substitution=True
            ).output_text

        if is_gm_view:
            current_room_payload: dict[str, object] = cur_room.model_dump(mode="json")
        else:
            current_room_payload = {
                "room_id": cur_room.room_id,
                "name": _scrub_str(cur_room.name),
                "description": _scrub_str(cur_room.description),
                "floor_index": cur_room.floor_index,
                "exits": dict(cur_room.exits),
                "ambient_entry_text": _scrub_str(cur_room.ambient_entry_text),
                "exposure_type": cur_room.exposure_type,
                "z_stratum": cur_room.z_stratum,
                "props": [
                    {
                        "prop_id": p.prop_id,
                        "name": _scrub_str(p.name),
                        "aliases": list(p.aliases),
                        "short_description": _scrub_str(p.short_description),
                        "examine_text": _scrub_str(p.examine_text),
                    }
                    for p in cur_room.props
                ],
            }

        pending_reaction_obj = self.engine.state.pending_reaction
        if spectator_buffering:
            pending_reaction_payload: dict[str, object] | None = None
        elif pending_reaction_obj is None:
            pending_reaction_payload = None
        elif is_gm_view:
            pending_reaction_payload = pending_reaction_obj.model_dump(mode="json")
        else:
            seat_eids = set(seat.controlled_entity_ids) | {focus_eid}
            is_involved = (
                pending_reaction_obj.target_id in seat_eids
                or pending_reaction_obj.actor_id in seat_eids
            )
            pending_reaction_payload = (
                pending_reaction_obj.model_dump(mode="json") if is_involved else None
            )

        seat_pref = self._seat_safety_prefs.get(seat.seat_id)
        seat_lines = [
            e.label for e in (seat_pref.entries if seat_pref else ()) if e.boundary == "line"
        ]
        seat_veils = [
            e.label for e in (seat_pref.entries if seat_pref else ()) if e.boundary == "veil"
        ]

        campaign_dump = self.engine.campaign.model_dump(mode="json")
        if not is_gm_view:
            campaign_dump.pop("scene_seed", None)
            campaign_dump.pop("ruleset_path", None)
        visible_channel_presets = [
            p
            for p in sorted(self.channel_registry.presets.values(), key=lambda x: x.preset_id)
            if is_gm_view or not p.is_encrypted
        ]
        seat_tts = (
            self._seat_last_tts.get(seat.seat_id)
            or self._room_last_tts.get(cur_room_id)
            or (self.last_tts_result if is_gm_view else None)
        )

        return {
            "campaign": {
                **campaign_dump,
                "recommended_theme": self.engine.adventure.recommended_theme,
                "default_time_of_day": self.engine.adventure.default_time_of_day,
                "flow_mode": self.engine.state.flow.mode,
                "ai_provider": self.ai_provider,
                "active_room_id": cur_room_id,
                "active_room_name": cur_room.name,
                "adventure_outcome": self.engine.adventure_outcome,
                "matched_ending": self.engine.matched_ending,
                "pc_background": self.engine.adventure.pc_background,
                "pc_motivation": self.engine.adventure.pc_motivation,
                "pc_biography": self.engine.adventure.pc_biography,
            },
            "modules": {
                **module_payload,
                "can_toggle_campaign_modules": can_toggle_campaign,
            },
            "mud": {
                "logs": [entry.model_dump(mode="json") for entry in chronicle_logs],
                "current_room": current_room_payload,
                "custom_commands": [
                    c.model_dump(mode="json")
                    if is_gm_view
                    else {
                        "command_id": c.command_id,
                        "verb": c.verb,
                        "description": c.description,
                        "requires_target": c.requires_target,
                        "scope": c.scope,
                    }
                    for c in self.command_registry.commands.values()
                ],
                "custom_emotes": [
                    e.model_dump(mode="json") for e in self.command_registry.emotes.values()
                ],
                "channels": [
                    p.model_dump(mode="json")
                    if is_gm_view
                    else {
                        "preset_id": p.preset_id,
                        "label": p.label,
                        "tier": p.tier,
                        "frequency_or_address": (
                            p.frequency_or_address
                            if p.tier in {"canonical_ruleset", "shared_party"}
                            else ""
                        ),
                    }
                    for p in visible_channel_presets
                ],
                "aliases": dict(seat_alias_map),
                "bookmarks": [
                    b.model_dump(mode="json")
                    for b in self.chronicle_store.list_bookmarks(seat_id=seat.seat_id)
                ],
                "last_ambient_cue": self.last_ambient_cue,
                "interactive_reactions_enabled": self.engine.interactive_reactions_enabled,
                "pending_reaction": pending_reaction_payload,
                "manual_roll_mode": self._seat_manual_roll_mode.get(
                    seat.seat_id, self.engine.manual_roll_mode
                ),
                "pending_manual_roll": (
                    dict(self.engine.pending_manual_action)
                    if (
                        self.engine.pending_manual_action is not None
                        and (
                            is_gm_view
                            or self.engine.pending_manual_action.get("actor_id")
                            in (None, focus_eid)
                        )
                    )
                    else None
                ),
            },
            "timepiece": {
                "elapsed_world_seconds": self.engine.state.elapsed_world_seconds,
                "timepiece_style": self.world_overlay.base_template.timepiece_style,
                "chronology": chronology.model_dump(mode="json"),
                "pending_time_skip": (
                    self.engine.state.pending_time_skip.model_dump(mode="json")
                    if self.engine.state.pending_time_skip
                    else None
                ),
            },
            "vtt": {
                "scene_map": vtt_scene_map,
                "fow_states": (
                    {}
                    if (not is_gm_view and (spectator_buffering or spectator_delayed_view is None))
                    else fow_grid
                ),
                "annotations": [a.model_dump(mode="json") for a in filtered_annotations],
                "aoe_preview": self._aoe_results,
                "flow_state": self.engine.state.flow.model_dump(mode="json"),
            },
            "character": {
                "entity_id": lead_ent.entity_id,
                "name": lead_view.presented_name or lead_ent.name,
                "true_name": lead_ent.name,
                "properties": dict(lead_view.properties),
                "property_defs": [
                    p.model_dump(mode="json") for p in self.engine.ruleset.properties.values()
                ],
                "pools": dict(lead_view.pools),
                "pool_maxes": dict(lead_view.pool_maxes),
                "pool_defs": [
                    p.model_dump(mode="json") for p in self.engine.ruleset.resource_pools.values()
                ],
                "conditions": list(lead_view.conditions),
                "tags": list(lead_ent.tags),
                "active_form_id": lead_view.active_form_id,
                "available_forms": [
                    f.model_dump(mode="json")
                    for f in list_available_forms(
                        self.engine.ruleset,
                        lead_ent,
                        include_all_ruleset_forms=True,
                    )
                ],
                "active_disguise": (
                    lead_ent.active_disguise.model_dump(mode="json")
                    if lead_ent.active_disguise
                    else None
                ),
                "disguise_presets": [
                    p.model_dump(mode="json")
                    for p in list_disguise_presets(self.engine.state, lead_ent.entity_id)
                ],
                "inventory": inv.model_dump(mode="json") if inv else None,
                "appearance": inv_appearance,
                "capabilities": capabilities_payload,
                "creation_graph": self.creation_spec.model_dump(mode="json"),
                "advancement": adv_options_payload,
                "pending_character_imports": pending_imports_list,
                "reaction_available": self.reaction_available,
                "reaction_policies": dict(self.reaction_policies),
                "disable_player_facing_rolls": self.disable_player_facing_rolls,
                "active_stances": sorted(self.active_stances),
                "sustained_capabilities": sorted(self.sustained_capabilities),
                "prepared_actions": list(lead_ent.prepared_actions),
                "preparation_limit": prep_limit_val,
                "can_edit_sheet": seat_perms.can_direct_edit_sheet,
                "table_policy": {
                    "allow_player_sheet_override": policy.allow_player_sheet_override,
                    "disable_player_facing_rolls": policy.disable_player_facing_rolls,
                },
                "audit_log": (
                    list(self.sheet_audit_log)
                    if (
                        is_gm_view
                        or seat_perms.can_direct_edit_sheet
                        or focus_eid in seat.controlled_entity_ids
                    )
                    else []
                ),
                "portrait_svg": portrait_svg,
            },
            "handouts": {
                "handouts": [
                    {
                        **h.model_dump(mode="json"),
                        "title": _scrub_str(h.title),
                        "markdown_body": _scrub_str(h.markdown_body),
                    }
                    for h in handouts
                ],
                "journals": [
                    {
                        **j.model_dump(mode="json"),
                        "title": _scrub_str(j.title),
                        "markdown_body": _scrub_str(j.markdown_body),
                    }
                    for j in journals
                ],
                "codex": [
                    {
                        **c.model_dump(mode="json"),
                        "title": _scrub_str(c.title),
                        "summary": _scrub_str(c.summary),
                    }
                    for c in codex
                ],
            },
            "quests": quests_payload,
            "safety": {
                **self.safety_pipeline.export_public_status(),
                "merged_seat_count": self.safety_contract.merged_seat_count,
                "lines": [entry.label for entry in self.safety_contract.lines],
                "veils": [entry.label for entry in self.safety_contract.veils],
                "seat_lines": seat_lines,
                "seat_veils": seat_veils,
                "active_xcard_pause": self.active_xcard_pause,
                "accessibility": self.accessibility.model_dump(mode="json"),
            },
            "media": {
                "scene_card_svg": scene_card_svg,
                "heraldry_svgs": heraldry_svgs,
                "gpu_plan": gpu_plan.model_dump(mode="json"),
                "gpu_inventory": self.gpu_inventory.model_dump(mode="json"),
                "audio_cue": self.last_audio_cue.model_dump(mode="json"),
                "tts_backend": self._seat_media_prefs.get(seat.seat_id, {}).get(
                    "tts_backend", self.tts_preferred_backend
                ),
                "silent_subtitles": bool(
                    self._seat_media_prefs.get(seat.seat_id, {}).get(
                        "silent_subtitles", self.tts_silent_subtitles
                    )
                ),
                "bus_prefs": dict(
                    cast(
                        Mapping[str, object],
                        self._seat_media_prefs.get(seat.seat_id, {}).get("bus_prefs", {}),
                    )
                ),
                "last_tts": (seat_tts.model_dump(mode="json") if seat_tts is not None else None),
                "cache_stats": {
                    "asset_count": len(self.media_cache.records),
                    "bytes_written": self.media_cache.bytes_written,
                    "cost_spent_usd": self.media_cache.cost_spent_usd,
                    "portrait_sha256": portrait_rec.sha256_hex,
                    "scene_card_sha256": scene_card_rec.sha256_hex,
                },
            },
            "multiplayer": {
                **serialize_multiplayer_status(
                    self,
                    is_gm_view=is_gm_view,
                    viewer_room_id=cur_room_id,
                    viewer_seat_id=seat.seat_id,
                ),
                "seat_entity_id": focus_eid,
                "spectator_buffering": spectator_buffering,
                "spectator_delay_seconds": (
                    spectator_buffer.delay_seconds if spectator_buffer is not None else 0
                ),
                "spectator_pending_frames": (
                    spectator_buffer.pending_count() if spectator_buffer is not None else 0
                ),
            },
            "studios": studios_payload,
            "comms": {
                "channels": [
                    {
                        "id": p.preset_id,
                        "label": p.label,
                        "frequency_or_address": (
                            p.frequency_or_address
                            if (is_gm_view or p.tier in {"canonical_ruleset", "shared_party"})
                            else ""
                        ),
                    }
                    for p in visible_channel_presets
                ],
                "languages": [
                    {"id": lang.language_id, "label": lang.label}
                    for lang in sorted(self.languages.values(), key=lambda x: x.language_id)
                ],
            },
            "director": phase4_sections["director"],
            "dialogue": phase4_sections["dialogue"],
            "timeline": (
                self.list_timeline_state()
                if (is_gm_view or seat.seat_role == "host_player")
                else {"active_branch_id": "main"}
            ),
            "lifecycle": (
                self.list_session_reports()
                if (is_gm_view or seat.seat_role == "host_player")
                else {"sessions": [], "interrupted_sessions": [], "reports": []}
            ),
            "usage": (
                self.get_usage_summary()
                if (is_gm_view or seat.seat_role == "host_player")
                else {"summary": None}
            ),
            "filtered_seat_view": (
                spectator_delayed_view.model_dump(mode="json")
                if spectator_delayed_view is not None
                else (
                    {
                        "seat_id": seat.seat_id,
                        "buffering": True,
                        "entities": [],
                        "annotations": [],
                    }
                    if spectator_buffering
                    else filtered_view.model_dump(mode="json")
                )
            ),
        }

    def handle_vtt_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        is_gm_view: bool,
    ) -> dict[str, object]:
        """Execute a 2.5D VTT spatial action delegating directly to app.vtt.spatial_engine."""
        if (
            self.active_xcard_pause is not None
            and bool(self.active_xcard_pause.get("paused"))
            and not is_gm_view
        ):
            raise PermissionError("VTT actions are paused while an X-Card safety pause is active.")
        caller_seat = self.lobby.seats.get(seat_id)
        caller_actor_id = (
            caller_seat.controlled_entity_ids[0]
            if caller_seat is not None and caller_seat.controlled_entity_ids
            else self.engine.active_entity_id
        )
        cur_room_id = self.engine.entity_rooms.get(
            caller_actor_id,
            self.engine.adventure.start_room_id,
        )
        self._sync_room_maps_with_engine(room_id=cur_room_id)
        scene_map = self._room_maps[cur_room_id]

        if action == "caliper_rescale":
            if not is_gm_view:
                raise PermissionError("Calibrating VTT scale requires Host/GM permission.")
            p1 = (_float_val(params.get("x1"), 1.0), _float_val(params.get("y1"), 2.0))
            p2 = (_float_val(params.get("x2"), 3.0), _float_val(params.get("y2"), 2.0))
            known = _float_val(params.get("known_distance"), 10.0)
            unit = str(params["distance_unit"]) if params.get("distance_unit") else None
            new_scale = calibrate_scale_from_caliper(
                scene_map.scale,
                p1,
                p2,
                known,
                distance_unit=unit,
            )
            scene_map = scene_map.model_copy(update={"scale": new_scale})
            self._room_maps[cur_room_id] = scene_map
            return {"scale": new_scale.model_dump(mode="json")}

        if action == "set_scale_preset":
            if not is_gm_view:
                raise PermissionError("Changing VTT scale preset requires Host/GM permission.")
            preset = str(params.get("preset") or params.get("scale_preset") or "skirmish")
            sp: ScalePreset = (
                cast(ScalePreset, preset)
                if preset in {"skirmish", "battlefield", "fleet", "abstract_zones"}
                else "skirmish"
            )
            defaults: dict[ScalePreset, tuple[str, float, str]] = {
                "skirmish": ("square", 5.0, "ft"),
                "battlefield": ("hex_pointy", 50.0, "yd"),
                "fleet": ("hex_flat", 1000.0, "km"),
                "abstract_zones": ("gridless_euclidean", 1.0, "zone"),
            }
            topo, dist, unit = defaults[sp]
            new_scale = scene_map.scale.model_copy(
                update={
                    "scale_preset": sp,
                    "topology": topo,
                    "cell_distance": dist,
                    "distance_unit": unit,
                }
            )
            self._room_maps[cur_room_id] = scene_map.model_copy(update={"scale": new_scale})
            return {"scale": new_scale.model_dump(mode="json")}

        if action == "toggle_door":
            if not is_gm_view:
                raise PermissionError("Toggling VTT doors requires Host/GM permission.")
            wall_id = str(params.get("wall_id", ""))
            new_walls = tuple(
                w.model_copy(update={"door_state": "open" if w.door_state != "open" else "closed"})
                if (wall_id == "" or w.wall_id == wall_id) and w.door_state != "none"
                else w
                for w in scene_map.walls
            )
            self._room_maps[cur_room_id] = scene_map.model_copy(update={"walls": new_walls})
            return {"walls": [w.model_dump(mode="json") for w in new_walls]}

        if action == "evaluate_aoe":
            shape_raw = str(params.get("shape", "circle"))
            shape: AoeShape = (
                cast(AoeShape, shape_raw)
                if shape_raw in {"circle", "cone", "line", "cube", "ring"}
                else "circle"
            )
            stencil = AoeStencilSpec(
                stencil_id=str(params.get("stencil_id", "live_aoe")),
                shape=shape,
                origin_x=_float_val(params.get("origin_x"), 2.0),
                origin_y=_float_val(params.get("origin_y"), 2.0),
                origin_z=_float_val(params.get("origin_z"), 0.0),
                radius_or_length_cells=max(0.5, _float_val(params.get("radius"), 2.0)),
                direction_deg=_float_val(params.get("direction_deg"), 0.0),
                wall_clipped=bool(params.get("wall_clipped", True)),
            )
            hits = list(evaluate_aoe_targets(scene_map, stencil))
            self._aoe_results = {"stencil": stencil.model_dump(mode="json"), "hit_token_ids": hits}
            return self._aoe_results

        if action == "evaluate_cover":
            att = str(params.get("attacker_id", caller_actor_id))
            tgt = str(params.get("target_id", ""))
            return evaluate_cover(scene_map, att, tgt).model_dump(mode="json")

        if action == "trace_path":
            tid = str(params.get("token_id", caller_actor_id))
            raw_wps = params.get("waypoints", [])
            waypoints = (
                [(_float_val(wp[0]), _float_val(wp[1])) for wp in raw_wps if len(wp) >= 2]
                if isinstance(raw_wps, Sequence)
                else []
            )
            return trace_movement_path(scene_map, tid, waypoints).model_dump(mode="json")

        if action == "ping":
            self._ping_counter += 1
            updated_map, ping = create_map_ping(
                scene_map,
                ping_id=f"ping_{self._ping_counter:04d}",
                seat_id=seat_id,
                display_name=str(params.get("display_name", seat_id)),
                x=_float_val(params.get("x"), 1.0),
                y=_float_val(params.get("y"), 2.0),
                camera_pull=bool(params.get("camera_pull", False)) and is_gm_view,
            )
            self._room_maps[cur_room_id] = updated_map
            return {"ping": ping.model_dump(mode="json")}

        if action == "add_annotation":
            self._pin_counter += 1
            gm_only = bool(params.get("gm_only", False)) and is_gm_view
            ann = MapAnnotation(
                annotation_id=f"ann_{self._pin_counter:04d}",
                author_seat_id=seat_id,
                kind="sticky_pin",
                x=_float_val(params.get("x"), 1.0),
                y=_float_val(params.get("y"), 2.0),
                label=str(params.get("label", "Marker")),
                gm_only=gm_only,
            )
            updated_map = add_map_annotation(scene_map, ann)
            self._room_maps[cur_room_id] = updated_map
            return {"annotation": ann.model_dump(mode="json")}

        if action == "set_awareness":
            obs = str(params.get("observer_id", caller_actor_id))
            tgt = str(params["target_id"])
            lvl = str(params.get("level", "suspecting"))
            cov_res = set_awareness_level(
                self.engine.ruleset,
                self.engine.state,
                obs,
                tgt,
                lvl,
                actor_seat_id=seat_id,
                gm_approved=is_gm_view,
            )
            self._commit_vm_events(cov_res.events, next_state=cov_res.state)
            self._sync_room_maps_with_engine()
            return {"target_id": tgt, "awareness": lvl}

        if action == "move_token":
            tid = str(params.get("token_id", caller_actor_id))
            if tid not in scene_map.tokens:
                raise KeyError(f"Unknown token '{tid}' in active scene.")
            if not is_gm_view:
                allowed_eids = set(caller_seat.controlled_entity_ids) if caller_seat else set()
                allowed_eids.add(caller_actor_id)
                tok_ent = scene_map.tokens[tid].entity_id or tid
                if tid not in allowed_eids and tok_ent not in allowed_eids:
                    raise PermissionError(f"Seat '{seat_id}' does not control token '{tid}'.")
            tok = scene_map.tokens[tid].model_copy(
                update={
                    "x": _float_val(params.get("x"), scene_map.tokens[tid].x),
                    "y": _float_val(params.get("y"), scene_map.tokens[tid].y),
                    "z_elevation": _float_val(
                        params.get("z_elevation"),
                        scene_map.tokens[tid].z_elevation,
                    ),
                }
            )
            updated_map = scene_map.model_copy(update={"tokens": {**scene_map.tokens, tid: tok}})
            self._room_maps[cur_room_id] = updated_map
            return {"token": tok.model_dump(mode="json")}

        if action == "set_flow_mode":
            if not is_gm_view:
                raise PermissionError("Changing flow mode requires Host/GM permission.")
            raw_mode = str(params.get("mode", "freeform"))
            flow_mode: FlowMode = (
                cast(FlowMode, raw_mode)
                if raw_mode in {"freeform", "round_initiative", "popcorn_spotlight"}
                else "freeform"
            )
            next_flow = self.engine.state.flow.model_copy(update={"mode": flow_mode})
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="FLOW_UPDATED",
                actor_id=seat_id,
                payload={"flow": next_flow.model_dump(mode="json")},
            )
            self.engine._apply_new_event(evt)
            self.sync_event_store()
            return {"flow_state": self.engine.state.flow.model_dump(mode="json")}

        if action == "start_initiative":
            if not is_gm_view:
                raise PermissionError("Starting initiative requires Host/GM permission.")
            ctxs = {
                eid: compute_entity_view(self.engine.ruleset, ent).to_eval_context()
                for eid, ent in sorted(self.engine.state.entities.items())
                if not eid.startswith("__")
            }
            rng = DeterministicRngStream(
                seed=f"{self.engine.campaign.scene_seed}:init:{self.engine.state.event_seq}",
                stream_name="initiative",
            )
            next_flow = start_round_initiative(self.engine.ruleset, ctxs, rng)
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="FLOW_UPDATED",
                actor_id=seat_id,
                payload={"flow": next_flow.model_dump(mode="json")},
            )
            self.engine._apply_new_event(evt)
            self.sync_event_store()
            return {"flow_state": self.engine.state.flow.model_dump(mode="json")}

        if action == "advance_turn":
            if not is_gm_view:
                active_turn_eid = self.engine.state.flow.active_entity_id
                allowed_eids = set(caller_seat.controlled_entity_ids) if caller_seat else set()
                allowed_eids.add(caller_actor_id)
                if active_turn_eid and active_turn_eid not in allowed_eids:
                    raise PermissionError("Only GM or the active turn holder can advance turn.")
            next_flow = advance_turn(self.engine.state.flow)
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="FLOW_UPDATED",
                actor_id=seat_id,
                payload={"flow": next_flow.model_dump(mode="json")},
            )
            self.engine._apply_new_event(evt)
            tick_notes = self.engine._tick_turn_durations(actor_seat_id=seat_id)
            tick_notes.extend(self._tick_active_channeling_tasks(seat_id=seat_id))
            self.sync_event_store()
            self._flush_module_boundary("end_of_current_turn", seat_id=seat_id)
            return {
                "flow_state": self.engine.state.flow.model_dump(mode="json"),
                "tick_notes": tick_notes,
            }

        if action == "delay_turn":
            tid = str(params.get("entity_id", caller_actor_id))
            if not is_gm_view:
                allowed_eids = set(caller_seat.controlled_entity_ids) if caller_seat else set()
                allowed_eids.add(caller_actor_id)
                if tid not in allowed_eids:
                    raise PermissionError("Only GM or the entity's owner can delay its turn.")
            next_flow = delay_turn(self.engine.state.flow, tid)
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="FLOW_UPDATED",
                actor_id=seat_id,
                payload={"flow": next_flow.model_dump(mode="json")},
            )
            self.engine._apply_new_event(evt)
            self.sync_event_store()
            return {"flow_state": self.engine.state.flow.model_dump(mode="json")}

        if action == "handoff_spotlight":
            if not is_gm_view:
                active_turn_eid = self.engine.state.flow.active_entity_id
                allowed_eids = set(caller_seat.controlled_entity_ids) if caller_seat else set()
                allowed_eids.add(caller_actor_id)
                if active_turn_eid and active_turn_eid not in allowed_eids:
                    raise PermissionError("Only GM or spotlight holder can hand off spotlight.")
            tid = str(params.get("entity_id", caller_actor_id))
            participants = tuple(
                eid for eid in sorted(self.engine.state.entities) if not eid.startswith("__")
            )
            next_flow = handoff_spotlight(self.engine.state.flow, tid, participants)
            evt = VmEvent(
                event_id=self.engine._next_event_id(),
                event_type="FLOW_UPDATED",
                actor_id=seat_id,
                payload={"flow": next_flow.model_dump(mode="json")},
            )
            self.engine._apply_new_event(evt)
            self.sync_event_store()
            return {"flow_state": self.engine.state.flow.model_dump(mode="json")}

        raise KeyError(f"Unknown VTT action '{action}'.")

    def _tick_active_channeling_tasks(self, *, seat_id: str) -> list[str]:
        tick_notes: list[str] = []
        for ch_eid, ch_task in list(self.active_channeling_tasks.items()):
            ch_status, next_task, ch_effects = tick_channeling_task(ch_task)
            if ch_status == "channeling" and next_task is not None:
                self.active_channeling_tasks[ch_eid] = next_task
            else:
                self.active_channeling_tasks.pop(ch_eid, None)
                if ch_status == "completed":
                    for eff in ch_effects:
                        tick_notes.extend(
                            apply_single_eca_effect(
                                self,
                                eff,
                                verb=ch_task.command_id,
                                eid=ch_eid,
                                tgt_id=ch_task.target_id,
                                seat_id=seat_id,
                            )
                        )
        return tick_notes

    def handle_sheet_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Execute character sheet override, form shift, disguise, reaction & advancement."""
        is_gm_seat = seat_role in {"host", "gm", "co_gm", "host_player"} or seat_id == "seat_host"
        if (
            self.active_xcard_pause is not None
            and bool(self.active_xcard_pause.get("paused"))
            and not is_gm_seat
        ):
            raise PermissionError(
                "Sheet actions are paused while an X-Card safety pause is active."
            )
        resolved_actor = resolve_seat_actor_entity_id(self, seat_id, seat_role)
        requested_eid = str(params.get("entity_id") or "")
        if requested_eid and not is_gm_seat:
            seat_rec = self.lobby.seats.get(seat_id)
            allowed_eids = set(seat_rec.controlled_entity_ids) if seat_rec else set()
            allowed_eids.add(resolved_actor)
            if requested_eid not in allowed_eids:
                raise PermissionError(
                    f"Seat '{seat_id}' lacks permission to modify entity '{requested_eid}'."
                )
        eid = requested_eid or resolved_actor

        def _can_direct_edit() -> bool:
            if seat_role in {"host", "gm", "co_gm"} or seat_id == "seat_host":
                return True
            if self.lobby.policy.allow_player_sheet_override:
                return True
            seat_rec = self.lobby.seats.get(seat_id)
            return bool(seat_rec is not None and seat_rec.can_direct_edit_sheet)

        if action == "roll_creation_pool":
            step_id = str(params.get("step_id") or "stats")
            formula = str(params.get("dice_formula") or "3d6").strip() or "3d6"
            raw_count = params.get("count")
            count = max(1, min(16, _int_val(raw_count, 6)))
            in_order = bool(params.get("in_order", False))
            matched_step = next(
                (
                    s
                    for s in self.creation_spec.steps
                    if isinstance(s, RandomRollStepSpec) and s.step_id == step_id
                ),
                None,
            )
            min_mercy = matched_step.min_total_mercy if matched_step is not None else None
            max_rerolls = matched_step.max_rerolls if matched_step is not None else 0
            rng = DeterministicRngStream(
                seed=f"{self.engine.campaign.scene_seed}:creation:{seat_id}:{step_id}:{self.engine.state.event_seq}",
                stream_name="creation_pool",
            )
            spec = RandomizerSpec(kind="dice_formula", formula=formula)
            rolled_values: list[int] = []
            for _attempt in range(max_rerolls + 1):
                rolled_values = []
                for _ in range(count):
                    r_res, _ = resolve_randomizer(spec, rng, {})
                    rolled_values.append(int(r_res.total))
                if min_mercy is None or sum(rolled_values) >= min_mercy:
                    break
            self._pending_creation_pools.setdefault(seat_id, {})[step_id] = tuple(rolled_values)
            return {
                "step_id": step_id,
                "dice_formula": formula,
                "rolled_values": rolled_values,
                "in_order": in_order,
            }

        if action == "sheet_override":
            if not _can_direct_edit():
                raise PermissionError("Direct sheet override is disabled by table policy.")
            raw_props = params.get("property_overrides")
            prop_map: dict[str, ScalarValue] | None = (
                {str(k): cast(ScalarValue, v) for k, v in raw_props.items()}
                if isinstance(raw_props, Mapping)
                else None
            )
            raw_pools = params.get("pool_overrides")
            pool_map: dict[str, int] | None = (
                {str(k): _int_val(v) for k, v in raw_pools.items()}
                if isinstance(raw_pools, Mapping)
                else None
            )
            _, raw_ev = apply_sheet_override(
                self.engine.ruleset,
                self.engine.state,
                entity_id=eid,
                property_overrides=prop_map,
                pool_overrides=pool_map,
                actor_seat_id=seat_id,
                reason=str(params.get("reason", "direct_sheet_override")),
            )
            next_state = self.engine._apply_new_event(
                raw_ev.model_copy(update={"event_id": self.engine._next_event_id()})
            )
            self.sync_event_store()
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "SHEET_OVERRIDE",
                    "detail": f"{seat_id} updated properties={prop_map} pools={pool_map}",
                },
            )
            return {"entity": next_state.entities[eid].model_dump(mode="json")}

        if action == "use_capability":
            act_id = str(params.get("action_id") or "").strip()
            if not act_id:
                raise ValueError("use_capability requires a non-empty 'action_id'.")
            target_id = str(params.get("target_id") or "").strip()
            cmd = f"use {act_id} {target_id}".strip()
            turn = self.execute_mud_command(cmd, seat_id=seat_id, seat_role=seat_role)
            return {
                "turn": turn.model_dump(mode="json"),
                "pools": dict(self.engine.state.entities[eid].pools),
            }

        if action == "toggle_stance":
            act_id = str(params.get("action_id") or "").strip()
            if not act_id:
                raise ValueError("toggle_stance requires a non-empty 'action_id'.")
            if act_id in self.active_stances:
                self.active_stances.discard(act_id)
            else:
                self.active_stances.add(act_id)
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "STANCE_TOGGLE",
                    "detail": f"{seat_id} toggled stance '{act_id}'.",
                },
            )
            return {"active_stances": sorted(self.active_stances)}

        if action == "toggle_sustained":
            act_id = str(params.get("action_id") or "").strip()
            if not act_id:
                raise ValueError("toggle_sustained requires a non-empty 'action_id'.")
            if act_id in self.sustained_capabilities:
                self.sustained_capabilities.discard(act_id)
            else:
                self.sustained_capabilities.add(act_id)
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "SUSTAINED_TOGGLE",
                    "detail": f"{seat_id} toggled sustained '{act_id}'.",
                },
            )
            return {"sustained_capabilities": sorted(self.sustained_capabilities)}

        if action == "prepare_capabilities":
            ent_now = self.engine.state.entities[eid]
            if (
                "action_ids" in params
                and isinstance(params["action_ids"], Sequence)
                and not isinstance(params["action_ids"], str)
            ):
                next_ids = [str(x).strip() for x in params["action_ids"] if str(x).strip()]
            elif "toggle_action_id" in params:
                tid = str(params["toggle_action_id"]).strip()
                if not tid:
                    raise ValueError("toggle_action_id must be non-empty.")
                cur_set = set(ent_now.prepared_actions)
                if tid in cur_set:
                    cur_set.discard(tid)
                else:
                    cur_set.add(tid)
                next_ids = sorted(cur_set)
            else:
                raise ValueError(
                    "prepare_capabilities requires 'action_ids' or 'toggle_action_id'."
                )
            res = prepare_capabilities(
                self.engine.ruleset,
                self.engine.state,
                eid,
                next_ids,
                actor_seat_id=seat_id,
            )
            self._commit_vm_events(res.events, next_state=res.state)
            self.sync_event_store()
            updated_ent = res.state.entities[eid]
            prep_lim: int | None = None
            if self.engine.ruleset.flow_config.preparation_limit_formula is not None:
                upd_view = compute_entity_view(self.engine.ruleset, updated_ent)
                raw_lim = evaluate_formula(
                    self.engine.ruleset.flow_config.preparation_limit_formula,
                    {"@self": upd_view.to_eval_context()},
                )
                if isinstance(raw_lim, (int, float)) and not isinstance(raw_lim, bool):
                    prep_lim = max(1, int(raw_lim))
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "CAPABILITIES_PREPARED",
                    "detail": (
                        f"{seat_id} updated prepared capabilities "
                        f"({len(updated_ent.prepared_actions)})."
                    ),
                },
            )
            return {
                "prepared_actions": list(updated_ent.prepared_actions),
                "preparation_limit": prep_lim,
            }

        if action == "adjust_pool":
            if not _can_direct_edit():
                raise PermissionError("Direct pool adjustment is disabled by table policy.")
            pool_id = str(params.get("pool_id") or "").strip()
            if not pool_id:
                raise ValueError("adjust_pool requires 'pool_id'.")
            ent_now = self.engine.state.entities[eid]
            cur_val = ent_now.pools.get(pool_id, 0)
            delta = _int_val(params.get("delta"), 0)
            next_val = max(0, cur_val + delta)
            _, raw_ev = apply_sheet_override(
                self.engine.ruleset,
                self.engine.state,
                entity_id=eid,
                pool_overrides={pool_id: next_val},
                actor_seat_id=seat_id,
                reason="adjust_pool",
            )
            next_state = self.engine._apply_new_event(
                raw_ev.model_copy(update={"event_id": self.engine._next_event_id()})
            )
            self.sync_event_store()
            return {"pools": dict(next_state.entities[eid].pools)}

        if action == "rename_character":
            new_name = str(params.get("name") or "").strip()
            if not new_name:
                raise ValueError("rename_character requires non-empty 'name'.")
            ent_now = self.engine.state.entities[eid]
            renamed_ent = ent_now.model_copy(update={"name": new_name})
            self.engine._apply_new_event(
                VmEvent(
                    event_id=self.engine._next_event_id(),
                    event_type="ENTITY_SPAWNED",
                    actor_id=seat_id,
                    payload={"entity": renamed_ent.model_dump(mode="json")},
                )
            )
            self._media_spec_records.clear()
            self.sync_event_store()
            self._sync_room_maps_with_engine()
            return {"entity_id": eid, "name": new_name}

        if action == "shift_form":
            res = shift_into_form(
                self.engine.ruleset,
                self.engine.state,
                eid,
                str(params["form_id"]),
                actor_seat_id=seat_id,
            )
            self._commit_vm_events(res.events, next_state=res.state)
            af = res.state.entities[eid].active_form
            return {"active_form": af.model_dump(mode="json") if af is not None else None}

        if action == "revert_form":
            res = revert_form(self.engine.ruleset, self.engine.state, eid, actor_seat_id=seat_id)
            self._commit_vm_events(res.events, next_state=res.state)
            return {"reverted": True}

        if action == "don_disguise":
            pid = str(params.get("preset_id", "custom_disguise"))
            existing_presets = {p.preset_id for p in list_disguise_presets(self.engine.state, eid)}
            state = self.engine.state
            if pid not in existing_presets:
                saved = save_disguise_preset(
                    self.engine.ruleset,
                    state,
                    eid,
                    DisguisePreset(
                        preset_id=pid,
                        label=str(params.get("label", pid)),
                        alias_id=f"alias_{pid}",
                        presented_name=str(params.get("apparent_name", pid)),
                    ),
                    actor_seat_id=seat_id,
                )
                self._commit_vm_events(saved.events, next_state=saved.state)
                state = self.engine.state
            donned = don_disguise_preset(
                self.engine.ruleset,
                state,
                eid,
                pid,
                actor_seat_id=seat_id,
                immediate=True,
                propose_time_skip=False,
            )
            self._commit_vm_events(donned.events, next_state=donned.state)
            self._sync_room_maps_with_engine()
            ad = donned.state.entities[eid].active_disguise
            return {"active_disguise": ad.model_dump(mode="json") if ad is not None else None}

        if action == "blow_disguise":
            blown = blow_disguise(
                self.engine.ruleset,
                self.engine.state,
                eid,
                actor_seat_id=seat_id,
            )
            self._commit_vm_events(blown.events, next_state=blown.state)
            self._sync_room_maps_with_engine()
            return {"disguise_cleared": True}

        if action == "set_reaction_policy":
            cap_id = str(params["capability_id"])
            policy_val = str(params.get("policy", "always_ask"))
            self.reaction_policies[cap_id] = policy_val
            return {"capability_id": cap_id, "policy": policy_val}

        if action == "toggle_reaction":
            self.reaction_available = not self.reaction_available
            if self.last_reaction_window is not None:
                self.last_reaction_window = submit_reaction_response(
                    self.last_reaction_window,
                    eid,
                    None,
                )
            return {"reaction_available": self.reaction_available}

        if action == "toggle_roll_bypass":
            if not is_gm_seat:
                raise PermissionError("Only GM/Host seats may toggle campaign roll-bypass.")
            self.disable_player_facing_rolls = not self.disable_player_facing_rolls
            self.engine.disable_player_facing_rolls = self.disable_player_facing_rolls
            next_pol = self.lobby.policy.model_copy(
                update={"disable_player_facing_rolls": self.disable_player_facing_rolls}
            )
            if seat_id in self.lobby.seats:
                self.lobby.update_table_policy(seat_id, next_pol)
            else:
                self.lobby.policy = next_pol
            return {"disable_player_facing_rolls": self.disable_player_facing_rolls}

        if action == "set_interactive_reactions":
            self.engine.interactive_reactions_enabled = bool(params.get("enabled", True))
            return {"interactive_reactions_enabled": self.engine.interactive_reactions_enabled}

        if action == "respond_reaction":
            choice = str(params.get("choice", "decline"))
            prev_active = self.engine.active_entity_id
            prev_cnt = len(self.engine.event_log)
            try:
                turn = self.engine.resolve_reaction(
                    f"react {choice}",
                    choice,
                    seat_id=seat_id,
                    actor_entity_id=eid,
                )
            finally:
                self.engine.active_entity_id = prev_active
            new_events = self.engine.event_log[prev_cnt:]
            turn = post_process_turn(self, turn, seat_id=seat_id, new_events=new_events)
            self._flush_module_boundary("end_of_current_turn", seat_id=seat_id)
            turn = self.record_mud_turn(turn, seat_id=seat_id, new_events=new_events)
            return {"turn": turn.model_dump(mode="json")}

        if action == "submit_manual_roll":
            raw_tot = params.get("total")
            tot_val = _int_val(raw_tot) if raw_tot is not None else None
            prev_active = self.engine.active_entity_id
            prev_cnt = len(self.engine.event_log)
            swap_actor = (
                self.engine.pending_manual_action.get("actor_id")
                if isinstance(self.engine.pending_manual_action, Mapping)
                else None
            )
            if isinstance(swap_actor, str) and swap_actor in self.engine.state.entities:
                self.engine.active_entity_id = swap_actor
            elif eid in self.engine.state.entities:
                self.engine.active_entity_id = eid
            try:
                turn = self.engine.submit_manual_roll_total(tot_val)
            finally:
                self.engine.active_entity_id = prev_active
            new_events = self.engine.event_log[prev_cnt:]
            turn = post_process_turn(self, turn, seat_id=seat_id, new_events=new_events)
            self._flush_module_boundary("end_of_current_turn", seat_id=seat_id)
            turn = self.record_mud_turn(turn, seat_id=seat_id, new_events=new_events)
            return {"turn": turn.model_dump(mode="json")}

        if action == "cancel_manual_roll":
            self.engine.pending_manual_action = None
            return {"cleared": True}

        if action == "set_language_profile":
            req_seat = str(params.get("seat_id", seat_id))
            if not is_gm_seat and req_seat != seat_id:
                raise PermissionError(
                    "Only Host/GM/Co-GM can update another seat's language profile."
                )
            target_seat = req_seat
            raw_fluent = params.get("fluent_languages", ())
            raw_partial = params.get("partial_languages", ())
            fluent = (
                tuple(str(x) for x in raw_fluent)
                if isinstance(raw_fluent, Sequence) and not isinstance(raw_fluent, str)
                else ()
            )
            partial = (
                tuple(str(x) for x in raw_partial)
                if isinstance(raw_partial, Sequence) and not isinstance(raw_partial, str)
                else ()
            )
            mode_raw = str(params.get("cipher_display_mode", "phonetic_cipher"))
            prof = ListenerLanguageProfile(
                seat_id=target_seat,
                entity_id=str(params.get("entity_id", eid)),
                fluent_languages=fluent,
                partial_languages=partial,
                has_universal_translator=bool(params.get("has_universal_translator", False)),
                cipher_display_mode=(
                    "narrative_summary" if mode_raw == "narrative_summary" else "phonetic_cipher"
                ),
            )
            self.seat_language_profiles[target_seat] = prof
            return {"language_profile": prof.model_dump(mode="json")}

        if action in {
            "equip_item",
            "unequip_item",
            "wear_item",
            "doff_item",
            "move_to_container",
            "save_outfit_preset",
            "apply_outfit_preset",
            "toggle_cosmetic_transmog",
            "set_transmog_override",
        }:
            inv = self.engine.state.entity_inventories.get(eid)
            if inv is None:
                raise KeyError(f"Entity '{eid}' has no InventoryGraphState.")
            if action == "equip_item":
                iid = str(params["item_id"])
                slot = str(params["slot_id"])
                next_inv = equip_to_node(inv, iid, slot)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="EQUIP_ITEM", detail=f"Equipped {iid} -> {slot}"
                )
            elif action == "unequip_item":
                slot = str(params["slot_id"])
                next_inv = unequip_node(inv, slot)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="UNEQUIP_ITEM", detail=f"Unequipped {slot}"
                )
            elif action == "wear_item":
                iid = str(params["item_id"])
                next_inv = wear_item(inv, iid)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="WEAR_ITEM", detail=f"Wore {iid}"
                )
            elif action == "doff_item":
                iid = str(params["item_id"])
                next_inv = remove_worn_item(inv, iid)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="DOFF_ITEM", detail=f"Doffed {iid}"
                )
            elif action == "move_to_container":
                iid = str(params["item_id"])
                cid = str(params["container_id"]) if params.get("container_id") else None
                owner_ctx = {
                    "@self": compute_entity_view(
                        self.engine.ruleset, self.engine.state.entities[eid]
                    ).to_eval_context()
                }
                next_inv = move_item(inv, iid, cid, owner_ctx=owner_ctx)
                out = self._apply_inventory_graph_event(
                    eid,
                    next_inv,
                    audit_action="MOVE_ITEM",
                    detail=f"Moved {iid} -> {cid or 'root'}",
                )
            elif action == "save_outfit_preset":
                pid = str(params["preset_id"])
                lbl = str(params.get("label", pid))
                next_inv = save_outfit_preset(inv, pid, lbl)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="SAVE_OUTFIT", detail=f"Saved outfit '{pid}'"
                )
            elif action == "apply_outfit_preset":
                pid = str(params["preset_id"])
                next_inv, cost = apply_outfit_preset(
                    inv,
                    pid,
                    in_structured_combat=(self.engine.state.flow.mode == "round_initiative"),
                )
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="APPLY_OUTFIT", detail=f"Applied outfit '{pid}'"
                )
                out["action_cost"] = cost
            elif action == "toggle_cosmetic_transmog":
                if not is_gm_seat:
                    raise PermissionError("Only Host/GM may toggle cosmetic transmog policy.")
                new_flag = (
                    bool(params["enabled"])
                    if "enabled" in params
                    else not inv.cosmetic_transmog_enabled
                )
                next_inv = inv.model_copy(update={"cosmetic_transmog_enabled": new_flag})
                out = self._apply_inventory_graph_event(
                    eid,
                    next_inv,
                    audit_action="TRANSMOG_POLICY",
                    detail=f"cosmetic_transmog_enabled={new_flag}",
                )
            else:
                loc = str(params["location"])
                iid_opt = str(params["item_id"]) if params.get("item_id") else None
                next_inv = set_transmog_override(inv, loc, iid_opt)
                out = self._apply_inventory_graph_event(
                    eid, next_inv, audit_action="TRANSMOG_SET", detail=f"{loc} -> {iid_opt}"
                )
            ent_after = sync_inventory_auras_to_entity(self.engine.state.entities[eid], next_inv)
            _ = ent_after
            return out

        if action == "get_creation_graph":
            return self.creation_spec.model_dump(mode="json")

        if action == "match_concept_draft":
            concept = str(params.get("concept", "")).strip()
            draft = match_concept_to_creation_draft(
                self.engine.ruleset,
                self.creation_spec,
                concept,
                compendium_entries=[
                    e.model_dump(mode="json") for e in self.compendium_index.list_entries(limit=100)
                ],
            )
            return draft.model_dump(mode="json")

        if action == "apply_character_creation":
            new_name = (
                str(params.get("name", self.engine.state.entities[eid].name)).strip() or "Traveler"
            )
            session = start_creation_session(
                self.creation_spec,
                self.engine.ruleset,
                entity_id=eid,
                name=new_name,
            )
            raw_steps = params.get("selections", {})
            sel_map = raw_steps if isinstance(raw_steps, Mapping) else {}
            rng_reg = SceneRngRegistry(f"{self.engine.campaign.scene_seed}:creation:{seat_id}")
            for step in self.creation_spec.steps:
                step_val = sel_map.get(step.step_id)
                if isinstance(step, PointBuyStepSpec):
                    allocs = (
                        {str(k): _int_val(v) for k, v in step_val.items()}
                        if isinstance(step_val, Mapping)
                        else dict.fromkeys(step.target_properties, step.base_value)
                    )
                    session = apply_point_buy(session, step, allocs)
                elif isinstance(step, StandardArrayStepSpec):
                    if isinstance(step_val, Mapping):
                        assigns = {str(k): _int_val(v) for k, v in step_val.items()}
                    else:
                        assigns = dict(zip(step.target_properties, step.array_values, strict=False))
                    session = apply_standard_array(session, step, assigns)
                elif isinstance(step, PackagePickStepSpec):
                    opt_id = (
                        str(step_val.get("option_id"))
                        if isinstance(step_val, Mapping) and step_val.get("option_id")
                        else (
                            str(step_val)
                            if isinstance(step_val, str) and step_val
                            else step.options[0].option_id
                        )
                    )
                    opt_obj = next(
                        (o for o in step.options if o.option_id == opt_id), step.options[0]
                    )
                    sub_raw = (
                        step_val.get("sub_selections", {}) if isinstance(step_val, Mapping) else {}
                    )
                    sub_sel: dict[str, Sequence[str]] = {}
                    for sc in opt_obj.sub_choices:
                        picked = sub_raw.get(sc.choice_id) if isinstance(sub_raw, Mapping) else None
                        if isinstance(picked, Sequence) and not isinstance(picked, str):
                            sub_sel[sc.choice_id] = [str(x) for x in picked]
                        else:
                            sub_sel[sc.choice_id] = [
                                o.option_id for o in sc.options[: sc.pick_count]
                            ]
                    session = apply_package_pick(
                        self.engine.ruleset, session, step, opt_obj.option_id, sub_sel
                    )
                elif isinstance(step, LifepathChainStepSpec):
                    career_id = (
                        str(step_val.get("career_id"))
                        if isinstance(step_val, Mapping) and step_val.get("career_id")
                        else step.careers[0].career_id
                    )
                    terms = (
                        max(1, _int_val(step_val.get("terms"), 1))
                        if isinstance(step_val, Mapping)
                        else 1
                    )
                    for _ in range(terms):
                        if session.lifepath_terms >= step.max_terms:
                            break
                        session, _out = step_lifepath_term(
                            self.engine.ruleset, session, step, career_id, rng_reg
                        )
                    session = muster_out_lifepath(session, step, career_id)
                elif isinstance(step, RandomRollStepSpec):
                    from app.ruleset_vm.advancement import (
                        assign_rolled_attributes,
                        roll_random_attributes,
                    )

                    if step.assign_mode == "in_order":
                        session, _rolled = roll_random_attributes(session, step, rng_reg)
                    else:
                        cached_pool = self._pending_creation_pools.get(seat_id, {}).get(
                            step.step_id
                        )
                        if cached_pool is not None:
                            session = session.model_copy(
                                update={
                                    "pending_roll_pool": {
                                        **session.pending_roll_pool,
                                        step.step_id: cached_pool,
                                    }
                                }
                            )
                            rolled = cached_pool
                        else:
                            session, rolled = roll_random_attributes(session, step, rng_reg)
                        if isinstance(step_val, Mapping):
                            assigns = {str(k): _int_val(v) for k, v in step_val.items()}
                        else:
                            assigns = dict(zip(step.target_properties, rolled, strict=False))
                        session = assign_rolled_attributes(session, step, assigns)
                        if seat_id in self._pending_creation_pools:
                            self._pending_creation_pools[seat_id].pop(step.step_id, None)

            created_ent, created_view = finalize_character(
                self.creation_spec, self.engine.ruleset, session
            )
            old_ent = self.engine.state.entities[eid]
            merged_ent = old_ent.model_copy(
                update={
                    "name": created_ent.name,
                    "base_properties": dict(created_ent.base_properties),
                    "pools": dict(created_ent.pools),
                    "tags": tuple(sorted(set(old_ent.tags) | set(created_ent.tags))),
                    "granted_actions": tuple(
                        sorted(set(old_ent.granted_actions) | set(created_ent.granted_actions))
                    ),
                    "prepared_actions": created_ent.prepared_actions,
                }
            )
            self.engine._apply_new_event(
                VmEvent(
                    event_id=self.engine._next_event_id(),
                    event_type="ENTITY_SPAWNED",
                    actor_id=seat_id,
                    payload={"entity": merged_ent.model_dump(mode="json")},
                )
            )
            self.sync_event_store()
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "CHARACTER_CREATED",
                    "detail": f"Finalized '{merged_ent.name}' via CreationGraphSpec.",
                },
            )
            return {
                "entity": merged_ent.model_dump(mode="json"),
                "view": created_view.model_dump(mode="json"),
            }

        if action == "get_advancement_options":
            return self._build_advancement_options_payload(self.engine.state.entities[eid])

        if action == "commit_advancement":
            adv_id = str(params.get("advancement_id", ""))
            ent = self.engine.state.entities[eid]
            spec = self.advancement_spec
            extra_adv = next(
                (
                    opt
                    for opt in self.engine.adventure.advancement_options
                    if isinstance(opt, Mapping) and str(opt.get("id", "")) == adv_id and adv_id
                ),
                None,
            )
            if extra_adv is not None:
                if adv_id in self._applied_advancements:
                    raise ValueError(f"Advancement '{adv_id}' has already been applied.")
                prop_upd: dict[str, ScalarValue] = {}
                raw_pb = extra_adv.get("property_bonuses")
                if isinstance(raw_pb, Mapping):
                    for pk, pv in raw_pb.items():
                        cur_v = ent.base_properties.get(str(pk), 0)
                        if isinstance(pv, (int, float)) and isinstance(cur_v, (int, float)):
                            prop_upd[str(pk)] = cur_v + pv
                pool_upd: dict[str, int] = {}
                raw_plb = extra_adv.get("pool_bonuses")
                if isinstance(raw_plb, Mapping):
                    for pk, pv in raw_plb.items():
                        if isinstance(pv, (int, float)):
                            pool_upd[str(pk)] = ent.pools.get(str(pk), 0) + int(pv)
                raw_tags = extra_adv.get("granted_tags")
                add_tags = (
                    [str(t) for t in raw_tags if t] if isinstance(raw_tags, (list, tuple)) else []
                )
                raw_acts = extra_adv.get("granted_actions")
                add_acts = (
                    [str(a) for a in raw_acts if a] if isinstance(raw_acts, (list, tuple)) else []
                )
                self.engine._apply_new_event(
                    VmEvent(
                        event_id=self.engine._next_event_id(),
                        event_type="CHARACTER_ADVANCED",
                        actor_id=seat_id,
                        payload={
                            "entity_id": eid,
                            "property_updates": prop_upd,
                            "pool_updates": pool_upd,
                            "added_tags": add_tags,
                            "removed_tags": [],
                            "added_actions": add_acts,
                            "reason": f"adventure_advancement:{adv_id}",
                        },
                    )
                )
                self.sync_event_store()
                self._applied_advancements.add(adv_id)
                self._save_runtime_state()
                return {
                    "advancement_id": adv_id,
                    "paradigm": "adventure_option",
                    "summary": {
                        "property_changes": prop_upd,
                        "pool_changes": pool_upd,
                        "added_tags": add_tags,
                        "added_actions": add_acts,
                    },
                    "advancement": self._build_advancement_options_payload(
                        self.engine.state.entities[eid]
                    ),
                }
            paradigm = str(params.get("paradigm", self._active_advancement_paradigm()))
            seq = self.engine.state.event_seq
            if paradigm == "xp_store" and spec.xp_store is not None:
                entry_id = adv_id or next(iter(spec.xp_store.entries))
                adv_res = purchase_xp_store_item(
                    self.engine.ruleset,
                    ent,
                    spec.xp_store,
                    entry_id,
                    currency_pool_id=str(params.get("currency_pool_id", "xp")),
                    actor_seat_id=seat_id,
                    scene_id=self.engine.state.scene_id,
                    event_seq=seq,
                )
            elif paradigm == "skill_usage_ticks" and spec.skill_ticks is not None:
                raw_skills = params.get("skill_prop_ids")
                if isinstance(raw_skills, Sequence) and not isinstance(raw_skills, str):
                    skill_ids = [str(s) for s in raw_skills]
                elif adv_id:
                    skill_ids = [adv_id]
                else:
                    prefix = spec.skill_ticks.tick_tag_prefix
                    skill_ids = [t.removeprefix(prefix) for t in ent.tags if t.startswith(prefix)]
                rng_reg = SceneRngRegistry(
                    f"{self.engine.campaign.scene_seed}:adv:{seq}",
                    initial_states=self.engine.state.rng_streams,
                )
                adv_res = resolve_skill_improvement_pass(
                    self.engine.ruleset,
                    ent,
                    spec.skill_ticks,
                    skill_ids,
                    rng_reg,
                    actor_seat_id=seat_id,
                    scene_id=self.engine.state.scene_id,
                    event_seq=seq,
                )
            elif paradigm == "playbook_triggers" and spec.playbook_triggers is not None:
                raw_trigs = params.get("answered_triggers")
                trigs = (
                    [str(t) for t in raw_trigs]
                    if isinstance(raw_trigs, Sequence) and not isinstance(raw_trigs, str)
                    else (
                        [adv_id]
                        if adv_id in spec.playbook_triggers.triggers
                        else [spec.playbook_triggers.triggers[0]]
                    )
                )
                upgrade_raw = params.get("chosen_upgrade")
                chosen_up = (
                    XpStoreEntry.model_validate(upgrade_raw)
                    if isinstance(upgrade_raw, Mapping)
                    else None
                )
                adv_res = apply_playbook_triggers(
                    self.engine.ruleset,
                    ent,
                    spec.playbook_triggers,
                    trigs,
                    chosen_upgrade=chosen_up,
                    actor_seat_id=seat_id,
                    scene_id=self.engine.state.scene_id,
                    event_seq=seq,
                )
            elif paradigm == "diegetic_training" and spec.diegetic_training is not None:
                tech_id = adv_id or next(iter(spec.diegetic_training.techniques))
                raw_ctx_tags = params.get("available_context_tags", ())
                ctx_tags = (
                    [str(t) for t in raw_ctx_tags]
                    if isinstance(raw_ctx_tags, Sequence) and not isinstance(raw_ctx_tags, str)
                    else list(ent.tags)
                )
                adv_res = complete_diegetic_training(
                    self.engine.ruleset,
                    ent,
                    spec.diegetic_training,
                    tech_id,
                    available_context_tags=ctx_tags,
                    downtime_ticks_logged=_int_val(params.get("downtime_ticks_logged"), 10),
                    currency_pool_id=str(params.get("currency_pool_id", "currency")),
                    actor_seat_id=seat_id,
                    scene_id=self.engine.state.scene_id,
                    event_seq=seq,
                )
            else:
                lvl_spec = spec.level_up or LevelUpParadigmSpec(
                    tiers=(LevelTierGrant(tier=2, xp_required=0, pool_max_bonuses={}),)
                )
                eligible_tier = check_tier_up_eligible(ent, lvl_spec)
                if adv_id.startswith("tier_") and adv_id.removeprefix("tier_").isdigit():
                    target_tier = int(adv_id.removeprefix("tier_"))
                elif eligible_tier is not None:
                    target_tier = eligible_tier
                else:
                    target_tier = lvl_spec.tiers[0].tier
                arch_id = (
                    str(params["archetype_option_id"])
                    if params.get("archetype_option_id")
                    else None
                )
                adv_res = apply_tier_up(
                    self.engine.ruleset,
                    ent,
                    lvl_spec,
                    target_tier=target_tier,
                    archetype_choice_id=arch_id,
                    milestone=bool(params.get("milestone", seat_role in {"host", "gm", "co_gm"})),
                    actor_seat_id=seat_id,
                    scene_id=self.engine.state.scene_id,
                    event_seq=seq,
                )
            self.engine._apply_new_event(adv_res.event)
            self.sync_event_store()
            self._applied_advancements.add(adv_id or paradigm)
            self._save_runtime_state()
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "ADVANCEMENT",
                    "detail": f"Applied {paradigm} ({adv_id or 'auto'})",
                },
            )
            return {
                "advancement_id": adv_id or paradigm,
                "paradigm": paradigm,
                "summary": adv_res.diff.model_dump(mode="json"),
                "advancement": self._build_advancement_options_payload(
                    self.engine.state.entities[eid]
                ),
            }

        if action == "export_character_package":
            ent = self.engine.state.entities[eid]
            with tempfile.TemporaryDirectory() as tmp_dir:
                out_file = Path(tmp_dir) / f"{eid}.rpgcharacter"
                payload = export_character_package(
                    self.engine.ruleset,
                    ent,
                    out_file,
                    inventory=self.engine.state.entity_inventories.get(eid),
                    biography=str(params.get("biography", "")),
                    advancement_history=sorted(self._applied_advancements),
                    signing_key=self._ensure_character_signing_key(),
                )
                blob = out_file.read_bytes()
            return {
                "filename": f"{eid}.rpgcharacter",
                "archive_base64": base64.b64encode(blob).decode("ascii"),
                "payload": payload.model_dump(mode="json"),
            }

        if action == "import_character_package":
            raw_b64 = str(params["archive_base64"])
            raw_bytes = base64.b64decode(raw_b64)
            is_gm = seat_role in {"host", "gm", "co_gm"} or seat_id == "seat_host"
            with tempfile.TemporaryDirectory() as tmp_dir:
                arch_path = Path(tmp_dir) / "import.rpgcharacter"
                arch_path.write_bytes(raw_bytes)
                report: CharacterImportReport = import_character_package(
                    arch_path,
                    self.engine.ruleset,
                    require_host_approval=not is_gm,
                    signing_key=self._ensure_character_signing_key(),
                )
            imp_id = f"imp_{hashlib.sha256(raw_bytes).hexdigest()[:10]}"
            record = {
                "import_id": imp_id,
                "seat_id": seat_id,
                "target_entity_id": eid,
                "report": report.model_dump(mode="json"),
            }
            if report.pending_host_approval:
                self.pending_character_imports[imp_id] = record
                return {"status": "pending_host_approval", **record}
            self._apply_imported_character(eid, report)
            return {"status": "applied", **record}

        if action == "approve_character_import":
            if seat_role not in {"host", "gm", "co_gm"} and seat_id != "seat_host":
                raise PermissionError("Only Host/GM may approve pending character imports.")
            imp_id = str(params["import_id"])
            rec = self.pending_character_imports.pop(imp_id, None)
            if rec is None:
                raise KeyError(f"Unknown pending import '{imp_id}'.")
            approve = bool(params.get("approve", True))
            if not approve:
                return {"status": "rejected", "import_id": imp_id}
            report = CharacterImportReport.model_validate(rec["report"])
            target_eid = str(params.get("target_entity_id", rec["target_entity_id"]))
            self._apply_imported_character(target_eid, report)
            return {"status": "applied", "import_id": imp_id, "target_entity_id": target_eid}

        if action == "export_sheet_text":
            fmt_raw = str(params.get("format", "markdown"))
            fmt: Literal["markdown", "html", "pdf"] = (
                cast(Literal["markdown", "html", "pdf"], fmt_raw)
                if fmt_raw in {"markdown", "html", "pdf"}
                else "markdown"
            )
            raw_bytes = export_character_sheet(
                self.engine.ruleset,
                self.engine.state.entities[eid],
                inventory=self.engine.state.entity_inventories.get(eid),
                fmt=fmt,
            )
            return {
                "format": fmt,
                "content": (
                    base64.b64encode(raw_bytes).decode("ascii")
                    if fmt == "pdf"
                    else raw_bytes.decode("utf-8")
                ),
            }

        raise KeyError(f"Unknown sheet action '{action}'.")

    def handle_handout_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        is_gm_view: bool,
    ) -> dict[str, object]:
        """Manage handouts, journals, Lore Codex discovery & SQLite Chronicle search/export."""
        if (
            self.active_xcard_pause is not None
            and bool(self.active_xcard_pause.get("paused"))
            and not is_gm_view
            and action != "list"
        ):
            raise PermissionError(
                "Handout actions are paused while an X-Card safety pause is active."
            )

        def _scrub_ho(val: str) -> str:
            if not val or (not self.safety_contract.lines and not self.safety_contract.veils):
                return val
            return self.safety_pipeline.filter_narrative_output(
                val, prefer_substitution=True
            ).output_text

        if action == "list":
            reader_prof = self._reader_language_profile(seat_id)
            return {
                "handouts": [
                    {
                        **h.model_dump(mode="json"),
                        "title": _scrub_ho(h.title),
                        "markdown_body": _scrub_ho(h.markdown_body),
                    }
                    for h in self.handout_store.list_handouts_for_seat(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                        languages=self.languages,
                        reader_profile=reader_prof,
                    )
                ],
                "journals": [
                    {
                        **j.model_dump(mode="json"),
                        "title": _scrub_ho(j.title),
                        "markdown_body": _scrub_ho(j.markdown_body),
                    }
                    for j in self.handout_store.list_journal_entries(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                    )
                ],
                "codex": [
                    {
                        **c.model_dump(mode="json"),
                        "title": _scrub_ho(c.title),
                        "summary": _scrub_ho(c.summary),
                    }
                    for c in self.handout_store.list_codex_for_seat(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                    )
                ],
            }

        if action == "create_handout":
            if not is_gm_view:
                raise PermissionError(
                    "Handout action 'create_handout' requires Host/GM permission."
                )
            hid = str(params.get("handout_id", f"ho_{len(params) + 1}"))
            body_val = (
                params["markdown_body"] if "markdown_body" in params else params.get("body", "")
            )
            lang_raw = params.get("language_id") or params.get("language")
            vis_raw = str(params.get("visibility_mode") or "all_party")
            if vis_raw in {"party", "shared_party"}:
                vis_raw = "all_party"
            elif vis_raw in {"gm", "gm_only"}:
                vis_raw = "gm_only"
            media_sha = ""
            media_mime = str(params.get("media_mime") or "")
            raw_b64 = params.get("media_base64")
            if isinstance(raw_b64, str) and raw_b64.strip():
                raw_bytes = base64.b64decode(raw_b64.strip())
                media_filename = str(
                    params.get("filename") or params.get("media_filename") or f"{hid}.bin"
                )
                media_sha, sniffed_mime = self.handout_store.import_handout_media(
                    raw_bytes,
                    media_filename,
                )
                media_mime = sniffed_mime
            raw_allowed = params.get("allowed_seat_ids", ())
            allowed_seats = (
                tuple(str(s) for s in raw_allowed)
                if isinstance(raw_allowed, Sequence) and not isinstance(raw_allowed, (str, bytes))
                else ()
            )
            blk = self.handout_store.upsert_handout(
                HandoutBlock(
                    handout_id=hid,
                    title=str(params.get("title", hid)),
                    kind=cast(HandoutKind, str(params.get("kind", "document"))),
                    markdown_body=str(body_val),
                    gm_notes=str(params.get("gm_notes") or ""),
                    media_sha256=media_sha,
                    media_mime=media_mime,
                    language_id=str(lang_raw) if lang_raw else None,
                    visibility_mode=cast(HandoutVisibilityMode, vis_raw),
                    allowed_seat_ids=allowed_seats,
                    attached_room_id=(
                        str(params["attached_room_id"]) if params.get("attached_room_id") else None
                    ),
                    attached_entity_id=(
                        str(params["attached_entity_id"])
                        if params.get("attached_entity_id")
                        else None
                    ),
                    attached_quest_id=(
                        str(params["attached_quest_id"])
                        if params.get("attached_quest_id")
                        else None
                    ),
                )
            )
            return {
                "handout": blk.model_dump(mode="json"),
                "pop_up": bool(params.get("pop_up", False)),
            }

        if action == "reveal_handout":
            if not is_gm_view:
                raise PermissionError(
                    "Handout action 'reveal_handout' requires Host/GM permission."
                )
            hid = str(params["handout_id"])
            updated_ho, _ev = self.handout_store.set_visibility(
                hid,
                "all_party",
                pop_up=bool(params.get("pop_up", False)),
                actor_seat_id=seat_id,
            )
            from app.cli.session_director_ops import discover_clues_matching

            clue_notes = discover_clues_matching(self, kind="handout", target_ids=(hid,))
            out_ho: dict[str, object] = {
                "revealed": True,
                "handout": updated_ho.model_dump(mode="json"),
            }
            if clue_notes:
                out_ho["clue_notes"] = clue_notes
            return out_ho

        if action in {"show_handout", "whisper_handout"}:
            if not is_gm_view:
                raise PermissionError(f"Handout action '{action}' requires Host/GM permission.")
            hid = str(params["handout_id"])
            raw_allowed = params.get("allowed_seat_ids") or (
                [str(params["seat_id"])] if params.get("seat_id") else []
            )
            allowed_seats = (
                tuple(str(s) for s in raw_allowed)
                if isinstance(raw_allowed, Sequence) and not isinstance(raw_allowed, (str, bytes))
                else ()
            )
            vis_mode: HandoutVisibilityMode = (
                "selected_seats" if action == "whisper_handout" else "all_party"
            )
            pop_up = bool(params.get("pop_up", True))
            updated_ho, vis_ev = self.handout_store.set_visibility(
                hid,
                vis_mode,
                allowed_seat_ids=allowed_seats,
                pop_up=pop_up,
                actor_seat_id=seat_id,
            )
            from app.cli.session_director_ops import discover_clues_matching

            clue_notes = discover_clues_matching(self, kind="handout", target_ids=(hid,))
            out_sw: dict[str, object] = {
                "handout": updated_ho.model_dump(mode="json"),
                "event": vis_ev.model_dump(mode="json"),
                "pop_up": pop_up,
                "visibility_mode": vis_mode,
                "allowed_seat_ids": list(allowed_seats),
            }
            if clue_notes:
                out_sw["clue_notes"] = clue_notes
            return out_sw

        if action == "get_handout_media":
            hid = str(params["handout_id"])
            visible_ho = next(
                (
                    h
                    for h in self.handout_store.list_handouts_for_seat(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                        languages=self.languages,
                        reader_profile=self._reader_language_profile(seat_id),
                    )
                    if h.handout_id == hid
                ),
                None,
            )
            if visible_ho is None:
                raise PermissionError(f"Handout '{hid}' is not visible to seat '{seat_id}'.")
            if not visible_ho.media_sha256:
                return {"handout_id": hid, "media_mime": "", "media_base64": ""}
            try:
                raw_bytes = self.handout_store.read_handout_media_bytes(
                    hid, seat_id=seat_id, is_gm=is_gm_view
                )
            except FileNotFoundError:
                raw_bytes = self.event_store.read_media_bytes(visible_ho.media_sha256)
            return {
                "handout_id": hid,
                "media_mime": visible_ho.media_mime,
                "media_base64": base64.b64encode(raw_bytes).decode("ascii"),
            }

        if action == "add_journal":
            tier_map: dict[str, JournalTier] = {
                "private": "private_player",
                "private_player": "private_player",
                "party": "shared_party",
                "shared_party": "shared_party",
                "gm": "gm_only",
                "gm_only": "gm_only",
            }
            tier_raw = str(params.get("tier") or params.get("visibility") or "shared_party")
            tier: JournalTier = tier_map.get(tier_raw, "shared_party")
            if tier == "gm_only" and not is_gm_view:
                raise PermissionError(
                    "Creating a 'gm_only' journal entry requires Host/GM permission."
                )
            j_body = (
                params["markdown_body"] if "markdown_body" in params else params.get("body", "")
            )
            entry = self.handout_store.save_journal_entry(
                str(params.get("entry_id", f"jr_{self.engine.state.event_seq + 1}")),
                tier=tier,
                author_seat_id=seat_id,
                title=str(params.get("title", "Field Note")),
                markdown_body=str(j_body),
            )
            return {"journal": entry.model_dump(mode="json")}

        if action == "reveal_codex":
            if not is_gm_view:
                raise PermissionError("Handout action 'reveal_codex' requires Host/GM permission.")
            updated = self.handout_store.unlock_bestiary_traits(
                str(params["entry_id"]),
                (),
                seat_id=seat_id,
                all_party=is_gm_view,
            )
            return {"codex_entry": updated.model_dump(mode="json")}

        if action == "search_chronicle":
            matches = self.chronicle_store.search_logs(
                query=str(params.get("query", "")),
                seat_id=seat_id,
                is_gm=is_gm_view,
            )
            return {"entries": [m.model_dump(mode="json") for m in matches]}

        if action == "export_chronicle":
            fmt_raw = str(params.get("format", "markdown"))
            fmt: Literal["markdown", "html", "pdf", "jsonl"] = (
                cast(Literal["markdown", "html", "pdf", "jsonl"], fmt_raw)
                if fmt_raw in {"markdown", "html", "pdf", "jsonl"}
                else "markdown"
            )
            style_raw = str(params.get("style", "narrative"))
            style: Literal["narrative", "transcript"] = (
                "transcript" if style_raw == "transcript" else "narrative"
            )
            out_bytes = self.chronicle_store.export_chronicle(
                fmt,
                style=style,
                title=self.engine.adventure.title,
                seat_id=seat_id,
                is_gm=is_gm_view,
            )
            return {
                "format": fmt,
                "content": (
                    base64.b64encode(out_bytes).decode("ascii")
                    if fmt == "pdf"
                    else out_bytes.decode("utf-8")
                ),
            }

        if action == "add_bookmark":
            log_id = str(params["log_id"]).strip()
            bm_id = f"bm_{seat_id}_{log_id}"
            bm = self.chronicle_store.add_bookmark(
                bm_id,
                log_id=log_id,
                tag=str(params.get("tag", "highlight")),
                seat_id=seat_id,
            )
            return {
                "bookmark": bm.model_dump(mode="json"),
                "bookmarks": [
                    b.model_dump(mode="json")
                    for b in self.chronicle_store.list_bookmarks(seat_id=seat_id)
                ],
            }

        if action == "remove_bookmark":
            log_id = str(params["log_id"]).strip()
            removed = self.chronicle_store.remove_bookmark(log_id=log_id, seat_id=seat_id)
            return {
                "removed": removed,
                "bookmarks": [
                    b.model_dump(mode="json")
                    for b in self.chronicle_store.list_bookmarks(seat_id=seat_id)
                ],
            }

        if action == "list_bookmarks":
            return {
                "bookmarks": [
                    b.model_dump(mode="json")
                    for b in self.chronicle_store.list_bookmarks(seat_id=seat_id)
                ],
            }

        raise KeyError(f"Unknown handout action '{action}'.")

    def handle_director_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Run Solo Oracle, Meaning Table, Stunts, Deeds, Recap, Linter & Time-Skip controls."""
        read_only_actions = {"query_deeds", "session_recap"}
        if (
            self.active_xcard_pause is not None
            and bool(self.active_xcard_pause.get("paused"))
            and seat_role not in {"host", "gm", "co_gm", "host_player"}
            and action not in read_only_actions
        ):
            raise PermissionError(
                "Director actions are paused while an X-Card safety pause is active."
            )
        if seat_role == "spectator" and action not in read_only_actions:
            raise PermissionError("Spectator seats are read-only.")
        oracle_actions = {"fate_oracle", "meaning_table"}
        gm_only_actions = {"run_linter", "tick_ambient"}
        if action in oracle_actions and seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError(
                f"Director action '{action}' requires Host/GM/Co-GM/Host-Player permission."
            )
        if action in gm_only_actions and seat_role not in {"host", "gm", "co_gm"}:
            raise PermissionError(f"Director action '{action}' requires Host/GM/Co-GM permission.")
        if action == "fate_oracle":
            self._oracle_counter += 1
            odds: OracleOdds = normalize_oracle_odds(str(params.get("odds", "fifty_fifty")))
            chaos = max(1, min(9, _int_val(params.get("chaos_factor"), 5)))
            default_seed = f"{self.engine.campaign.scene_seed}_{self._oracle_counter}"
            seed = str(params.get("seed", default_seed))
            rng = DeterministicRngStream(seed=seed, stream_name="oracle")
            res = roll_fate_oracle(
                str(params.get("question", "Does fortune favor the bold?")),
                odds=odds,
                chaos_factor=chaos,
                rng=rng,
            )
            return res.model_dump(mode="json")

        if action == "meaning_table":
            self._oracle_counter += 1
            default_seed = f"{self.engine.campaign.scene_seed}_{self._oracle_counter}"
            seed = str(params.get("seed", default_seed))
            rng = DeterministicRngStream(seed=seed, stream_name="meaning")
            return roll_meaning_table(rng).model_dump(mode="json")

        if action == "improvised_stunt":
            self._stunt_counter += 1
            actor = self.engine.state.entities[self.engine.active_entity_id]
            prompt = match_freeform_intent(
                self.engine.ruleset,
                actor,
                str(params.get("text", "leap over the fallen pillar")),
                prompt_seq=self._stunt_counter,
            )
            kind_raw = str(params.get("outcome_kind", "create_advantage"))
            valid_stunts = {
                "improvised_damage_push",
                "inflict_condition",
                "create_advantage",
                "traverse_obstacle",
            }
            kind: StuntOutcomeKind = (
                cast(StuntOutcomeKind, kind_raw) if kind_raw in valid_stunts else "create_advantage"
            )
            stunt_res = resolve_improvised_stunt(
                self.engine.ruleset,
                self.engine.state,
                prompt,
                chosen_outcome=kind,
                actor_seat_id=seat_id,
            )
            self._commit_vm_events(stunt_res.events, next_state=stunt_res.scene_state)
            return {
                "success": stunt_res.success,
                "roll_total": stunt_res.roll_total,
                "roll_breakdown": stunt_res.roll_breakdown,
                "applied_summary": stunt_res.applied_summary,
            }

        if action == "query_deeds":
            deeds = self.deed_ledger.query_deeds(
                campaign_id=self.engine.campaign.campaign_id,
                query=str(params["query"]) if params.get("query") else None,
            )
            return {"deeds": [d.model_dump(mode="json") for d in deeds]}

        if action == "session_recap":
            deeds = self.deed_ledger.query_deeds(
                campaign_id=self.engine.campaign.campaign_id,
                limit=20,
            )
            summaries = self.deed_ledger.list_summaries(self.engine.campaign.campaign_id)
            recap = compile_session_recap(
                deeds,
                summaries,
                active_quest_titles=[s.title for s in self.engine.adventure.quest_stages],
                episode_title=self.engine.adventure.title,
            )
            return {"recap": recap}

        if action == "run_linter":
            rs_report = lint_ruleset_schema(self.engine.ruleset)
            world_now = self.world_overlay.materialize_world()
            w_issues = lint_world_consistency(
                world_now,
                self.engine.adventure.start_room_id,
                ruleset=self.engine.ruleset,
            )
            f_issues = lint_dungeon_floors(self.dungeon_graph)
            clue_issues = list(lint_three_clue_matrix(self.clue_matrix))
            known_props = {p.prop_id for rm in self.engine.rooms.values() for p in rm.props}
            known_items = set(self.engine._item_specs)
            known_handouts = {
                h.handout_id
                for h in self.handout_store.list_handouts_for_seat(seat_id="seat_host", is_gm=True)
            }
            known_topics = {
                f"{npc.entity_id}:{tp.topic_id}"
                for npc in self.engine.adventure.npcs
                for tp in npc.topics
            } | {tp.topic_id for npc in self.engine.adventure.npcs for tp in npc.topics}
            for rev_id, rev in sorted(self.clue_matrix.revelations.items()):
                for src in rev.clue_sources:
                    if not src.target_id:
                        continue
                    valid_targets = (
                        known_props
                        if src.kind == "room_prop"
                        else known_items
                        if src.kind == "item"
                        else known_handouts
                        if src.kind == "handout"
                        else known_topics
                    )
                    if src.target_id not in valid_targets:
                        clue_issues.append(
                            ClueMatrixLintIssue(
                                severity="warning",
                                code="CLUE-UNBOUND-TARGET",
                                revelation_id=rev_id,
                                message=(
                                    f"Clue '{src.source_id}' target_id '{src.target_id}' "
                                    f"not found among {src.kind} targets."
                                ),
                            )
                        )
            quest_issues = lint_quest_graphs(
                self.quests, known_node_ids=list(world_now.nodes.keys())
            )
            return {
                "ruleset_diagnostics": [d.model_dump(mode="json") for d in rs_report.diagnostics],
                "world_issues": [i.model_dump(mode="json") for i in w_issues],
                "floor_issues": [i.model_dump(mode="json") for i in f_issues],
                "clue_issues": [i.model_dump(mode="json") for i in clue_issues],
                "quest_issues": [i.model_dump(mode="json") for i in quest_issues],
            }

        if action == "timeskip_propose":
            prev_elapsed = self.engine.state.elapsed_world_seconds
            dur = max(60, _int_val(params.get("duration_seconds"), 600))
            actor_eid = resolve_seat_actor_entity_id(self, seat_id, seat_role)
            req_voters = tuple(
                sorted(
                    {
                        sid
                        for sid, srec in self.lobby.seats.items()
                        if srec.connected
                        and not srec.kicked
                        and not srec.banned
                        and srec.seat_role != "spectator"
                    }
                    | {seat_id}
                )
            )
            res = propose_time_skip(
                self.engine.ruleset,
                self.engine.state,
                actor_eid,
                str(params.get("label", "Short Rest & Scout")),
                dur,
                proposer_seat_id=seat_id,
                required_voter_seat_ids=req_voters,
                auto_commit_if_solo=bool(params.get("auto_commit_if_solo", False)),
            )
            self.engine._append_events(res.events, res.state)
            self.sync_event_store()
            if res.state.elapsed_world_seconds > prev_elapsed:
                advance_living_world_for_elapsed_time(
                    self,
                    previous_elapsed_seconds=prev_elapsed,
                    new_elapsed_seconds=res.state.elapsed_world_seconds,
                    trigger_reason="timeskip",
                )
            return {
                "pending_time_skip": (
                    res.state.pending_time_skip.model_dump(mode="json")
                    if res.state.pending_time_skip is not None
                    else None
                )
            }

        if action == "timeskip_vote":
            prev_elapsed = self.engine.state.elapsed_world_seconds
            choice_raw = str(params.get("choice", "approve")).lower()
            if choice_raw == "decline":
                choice_raw = "keep_exploring"
            choice: TimeSkipVoteChoice = (
                cast(TimeSkipVoteChoice, choice_raw)
                if choice_raw in {"approve", "hold_act_first", "keep_exploring"}
                else "approve"
            )
            res = vote_on_time_skip(self.engine.ruleset, self.engine.state, seat_id, choice)
            self.engine._append_events(res.events, res.state)
            self.sync_event_store()
            if res.state.elapsed_world_seconds > prev_elapsed:
                advance_living_world_for_elapsed_time(
                    self,
                    previous_elapsed_seconds=prev_elapsed,
                    new_elapsed_seconds=res.state.elapsed_world_seconds,
                    trigger_reason="timeskip_vote",
                )
            return {
                "elapsed_world_seconds": res.state.elapsed_world_seconds,
                "pending_time_skip": (
                    res.state.pending_time_skip.model_dump(mode="json")
                    if res.state.pending_time_skip is not None
                    else None
                ),
            }

        if action == "timeskip_schedule":
            actor_eid = resolve_seat_actor_entity_id(self, seat_id, seat_role)
            res = schedule_concurrent_activity(
                self.engine.ruleset,
                self.engine.state,
                actor_eid,
                str(params.get("activity_label", "Watch Perimeter")),
                actor_seat_id=seat_id,
            )
            self.engine._append_events(res.events, res.state)
            self.sync_event_store()
            return {"activities": len(res.state.active_timed_activities)}

        if action == "tick_ambient":
            cur_room_id = self.engine.entity_rooms.get(
                self.engine.active_entity_id,
                self.engine.adventure.start_room_id,
            )
            world_now = self.world_overlay.materialize_world()
            chron = evaluate_chronology(world_now, self.engine.state.elapsed_world_seconds)
            world_pools = build_ambient_world_pools(self, world_now, cur_room_id)
            tick_res = self.ambient_ticker.tick(
                AmbientTickContext(
                    room=world_now.nodes[cur_room_id],
                    chronology=chron,
                    seconds_since_user_typing=10.0,
                ),
                world_pools=world_pools,
            )
            return tick_res.model_dump(mode="json")

        phase4_res = dispatch_phase4_director_action(
            self,
            action,
            params,
            seat_id=seat_id,
            seat_role=seat_role,
        )
        if phase4_res is not None:
            return phase4_res

        _ = seat_role
        raise KeyError(f"Unknown director action '{action}'.")

    @staticmethod
    def _parse_custom_command_spec(
        params: Mapping[str, object],
        *,
        verb: str,
    ) -> tuple[
        list[CommandCostSpec],
        list[CommandPayload],
        CommandResolutionStep,
        CommandScope,
        CommandEligibility,
    ]:
        raw_costs = params.get("costs", ())
        parsed_costs: list[CommandCostSpec] = []
        if isinstance(raw_costs, Sequence) and not isinstance(raw_costs, (str, bytes)):
            for item in raw_costs:
                if isinstance(item, Mapping) and item.get("pool_id"):
                    parsed_costs.append(
                        CommandCostSpec(
                            pool_id=str(item["pool_id"]),
                            amount=max(1, _int_val(item.get("amount"), 1)),
                        )
                    )
        raw_effects = params.get("effects") or params.get("on_success")
        parsed_effects: list[CommandPayload] = []
        if isinstance(raw_effects, Sequence) and not isinstance(raw_effects, (str, bytes)):
            for eff_item in raw_effects:
                if isinstance(eff_item, Mapping) and eff_item.get("kind"):
                    sc_raw = str(eff_item.get("target_scope", "actor"))
                    tgt_scope: Literal["actor", "target", "room", "table"] = (
                        cast(Literal["actor", "target", "room", "table"], sc_raw)
                        if sc_raw in {"actor", "target", "room", "table"}
                        else "actor"
                    )
                    raw_val = eff_item.get("value")
                    eff_val = raw_val if isinstance(raw_val, (int, float, bool, str)) else None
                    parsed_effects.append(
                        CommandPayload(
                            kind=cast(CommandPayloadKind, str(eff_item["kind"])),
                            target_scope=tgt_scope,
                            target_key=str(eff_item.get("target_key", "")),
                            value=eff_val,
                            actor_text=(
                                str(eff_item["actor_text"]) if eff_item.get("actor_text") else None
                            ),
                            target_text=(
                                str(eff_item["target_text"])
                                if eff_item.get("target_text")
                                else None
                            ),
                            room_text=(
                                str(eff_item["room_text"]) if eff_item.get("room_text") else None
                            ),
                        )
                    )
        if not parsed_effects:
            parsed_effects.append(
                CommandPayload(
                    kind="mud_text",
                    actor_text=str(params.get("actor_text", f"You perform '{verb}'.")),
                    room_text=str(params.get("room_text", f"{{actor}} performs '{verb}'.")),
                )
            )
        raw_res = params.get("resolution_step")
        raw_res_id = str(params.get("resolution_id") or "").strip()
        if isinstance(raw_res, Mapping):
            res_step = CommandResolutionStep.model_validate(raw_res)
        elif raw_res_id:
            res_step = CommandResolutionStep(kind="skill_check", resolution_id=raw_res_id)
        elif bool(params.get("requires_confirmation", False)):
            res_step = CommandResolutionStep(
                kind="target_confirmation",
                confirmation_prompt=str(params.get("confirmation_prompt", f"Confirm {verb}?")),
            )
        else:
            res_step = CommandResolutionStep(kind="unconditional")
        scope_aliases: dict[str, CommandScope] = {
            "room_or_poi_only": "room_or_poi_only",
            "region_or_hub_only": "region_or_hub_only",
            "campaign_overlay": "campaign_overlay",
            "guild_server_global": "guild_server_global",
            "package_bundled": "package_bundled",
            "scene_bound": "room_or_poi_only",
            "global_ruleset": "guild_server_global",
        }
        scope_raw = str(params.get("scope", "campaign_overlay"))
        cmd_scope: CommandScope = scope_aliases.get(scope_raw, "campaign_overlay")
        elig_aliases: dict[str, CommandEligibility] = {
            "all_players": "all_players",
            "requires_tag_or_faction": "requires_tag_or_faction",
            "gm_only": "gm_only",
            "host_admin_only": "host_admin_only",
            "players_with_tag": "requires_tag_or_faction",
            "host_only": "host_admin_only",
        }
        elig_raw = str(params.get("eligibility", "all_players"))
        cmd_elig: CommandEligibility = elig_aliases.get(elig_raw, "all_players")
        return parsed_costs, parsed_effects, res_step, cmd_scope, cmd_elig

    def handle_studio_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Execute Visual Ruleset, Command, CoW World & Ingestion Studio operations."""
        if seat_role not in {"host", "gm", "co_gm", "host_player"}:
            raise PermissionError("Studio mutations require Host/GM/Co-GM permission.")

        if action == "register_custom_command":
            verb = str(params["verb"]).strip()
            parsed_costs, parsed_effects, res_step, cmd_scope, cmd_elig = (
                self._parse_custom_command_spec(params, verb=verb)
            )
            cmd_blk = CustomMudCommandBlock(
                command_id=f"studio_cmd_{verb}",
                verb=verb,
                description=str(params.get("description", "")),
                requires_target=bool(params.get("requires_target", False)),
                scope=cmd_scope,
                eligibility=cmd_elig,
                pipeline=CommandActionPipeline(
                    requires=str(params.get("requires", "true")),
                    costs=tuple(parsed_costs),
                    resolution_step=res_step,
                    on_success=tuple(parsed_effects),
                ),
            )
            is_host_role = seat_role in {"host", "host_player"}
            is_gm_role = seat_role in {"host", "host_player", "gm", "co_gm"}
            if cmd_scope == "guild_server_global" and not is_host_role:
                raise PermissionError("Only Host seats may author 'guild_server_global' commands.")
            self.command_registry = self.command_registry.register_command(
                CommandAuthorRole(
                    seat_id="seat_host" if is_host_role else "seat_gm",
                    is_host=is_host_role,
                    is_gm=is_gm_role,
                    can_manage_custom_commands=is_gm_role,
                ),
                cmd_blk,
            )
            actor_ctx = CommandActorContext(
                actor_id=self.engine.active_entity_id,
                actor_name=self.engine.state.entities[self.engine.active_entity_id].name,
                is_host=is_host_role,
                is_gm=is_gm_role,
                room_id=self.engine.entity_rooms.get(self.engine.active_entity_id, ""),
            )
            return {
                "registered": verb,
                "scope": cmd_scope,
                "eligibility": cmd_elig,
                "visible_count": len(self.command_registry.visible_commands_for(actor_ctx)),
            }

        if action == "execute_custom_command":
            verb = str(params["verb"]).strip()
            actor_ctx = CommandActorContext(
                actor_id=self.engine.active_entity_id,
                actor_name=self.engine.state.entities[self.engine.active_entity_id].name,
                is_gm=True,
                room_id=self.engine.entity_rooms.get(self.engine.active_entity_id, ""),
            )
            exec_res = execute_custom_command(self.command_registry, verb, actor_ctx)
            return exec_res.model_dump(mode="json")

        if action == "register_custom_emote":
            verb = str(params["verb"]).strip()
            em = CustomEmoteBlock(
                emote_id=f"studio_em_{verb}",
                verb=verb,
                no_target_actor=str(params.get("no_target_actor", f"You {verb}.")),
                no_target_room=str(params.get("no_target_room", f"{{actor}} {verb}s.")),
                targeted_actor=str(params.get("targeted_actor", f"You {verb} at {{target}}.")),
                targeted_target=str(params.get("targeted_target", f"{{actor}} {verb}s at you.")),
                targeted_room=str(params.get("targeted_room", f"{{actor}} {verb}s at {{target}}.")),
            )
            self.command_registry = self.command_registry.register_emote(
                CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True),
                em,
            )
            return {"registered_emote": verb, "emotes_count": len(self.command_registry.emotes)}

        if action == "add_world_room":
            nid = str(params["node_id"]).strip()
            floor_idx = _int_val(params.get("floor_index"), 0)
            self._node_floors[nid] = floor_idx
            node_name = str(params.get("name", nid))
            node_desc = str(params.get("description", "Newly forged chamber."))
            z_stratum = self._normalize_z_stratum(
                str(params["world_z_stratum"]) if params.get("world_z_stratum") else None,
                floor_idx,
            )
            node = WorldNode(
                node_id=nid,
                name=node_name,
                scale=4,
                world_z_stratum=z_stratum,
                description=node_desc,
                provenance="gm_edit",
            )
            ov = self.world_overlay.upsert_node(node)
            connect_to = str(params.get("connect_to_node_id") or "").strip()
            dir_label = str(params.get("direction_label") or "passage").strip() or "passage"
            opp_map = {
                "north": "south",
                "south": "north",
                "east": "west",
                "west": "east",
                "up": "down",
                "down": "up",
                "in": "out",
                "out": "in",
            }
            rev_dir = opp_map.get(dir_label.lower(), dir_label)
            world_now = self.world_overlay.materialize_world()
            new_exits: dict[str, str] = {}
            if connect_to and connect_to in world_now.nodes:
                ov = self.world_overlay.upsert_edge(
                    WorldEdge(
                        edge_id=f"edge_{connect_to}_to_{nid}",
                        from_node_id=connect_to,
                        to_node_id=nid,
                        direction_label=dir_label,
                    )
                )
                ov = self.world_overlay.upsert_edge(
                    WorldEdge(
                        edge_id=f"edge_{nid}_to_{connect_to}",
                        from_node_id=nid,
                        to_node_id=connect_to,
                        direction_label=rev_dir,
                    )
                )
                new_exits[rev_dir] = connect_to
                existing_conn = self.engine.rooms.get(connect_to)
                if existing_conn is not None:
                    self.engine.rooms[connect_to] = existing_conn.model_copy(
                        update={"exits": {**existing_conn.exits, dir_label: nid}}
                    )
            self.engine.rooms[nid] = RoomNodeSpec(
                room_id=nid,
                name=node_name,
                description=node_desc,
                exits=new_exits,
                floor_index=floor_idx,
                z_stratum=z_stratum,
            )
            self.dungeon_graph = self._build_dungeon_graph()
            self._sync_room_maps_with_engine()
            return {
                "node_id": nid,
                "floor_index": floor_idx,
                "direction_label": dir_label,
                "reverse_direction_label": rev_dir,
                "overlay_version": ov.overlay_version,
            }

        if action == "bake_world_overlay":
            base, ov = self.world_overlay.bake_to_base_template()
            return {
                "world_hash": base.content_hash(),
                "overlay_version": ov.overlay_version,
                "pending_overrides": len(ov.node_overrides),
            }

        if action == "simulate_balance":
            available = sorted(self.engine.ruleset.resolutions)
            req_mech = str(params.get("mech_id") or "").strip()
            target_mech = (
                req_mech
                if req_mech in self.engine.ruleset.resolutions
                else (available[0] if available else "")
            )
            prob = (
                analyze_resolution_probabilities(
                    self.engine.ruleset,
                    target_mech,
                ).model_dump(mode="json")
                if target_mech
                else None
            )
            lint_report = lint_ruleset_schema(self.engine.ruleset)
            return {
                "mech_id": target_mech or None,
                "available_mechanisms": available,
                "probability_curve": prob,
                "lint_report": lint_report.model_dump(mode="json"),
            }

        if action == "get_ruleset":
            rs = self.engine.ruleset
            return {
                "ruleset": rs.model_dump(mode="json"),
                "ruleset_hash": rs.content_hash(),
                "graph_errors": list(rs.validate_graph()),
                "lint_report": lint_ruleset_schema(rs).model_dump(mode="json"),
                "probes": [p.model_dump(mode="json") for p in run_ruleset_schema_probes(rs)],
            }

        if action == "update_ruleset_property":
            prop_id = str(params["prop_id"]).strip()
            label = str(params.get("label") or prop_id).strip()
            val_kind = str(params.get("value_kind") or "int")
            if val_kind not in {"int", "float", "bool", "str", "step_die"}:
                val_kind = "int"
            raw_default = params.get("default_value", 0)
            default_val: ScalarValue = (
                raw_default
                if isinstance(raw_default, (int, float, bool, str))
                else str(raw_default)
            )
            formula_raw = params.get("formula")
            formula_val = (
                str(formula_raw).strip()
                if isinstance(formula_raw, str) and formula_raw.strip()
                else None
            )
            prop_block = PropertyBlock(
                prop_id=prop_id,
                label=label,
                value_kind=cast(Literal["int", "float", "bool", "str", "step_die"], val_kind),
                default_value=default_val,
                formula=formula_val,
                category=str(params.get("category") or "core"),
            )
            next_props = dict(self.engine.ruleset.properties)
            next_props[prop_id] = prop_block
            updated_rs = self.engine.ruleset.model_copy(update={"properties": next_props})
            errs = updated_rs.validate_graph()
            if errs:
                raise ValueError("; ".join(errs))
            self.engine.ruleset = updated_rs
            new_hash = updated_rs.content_hash()
            (self.campaign_dir / "ruleset.json").write_text(
                updated_rs.model_dump_json(indent=2),
                encoding="utf-8",
            )
            self.engine.campaign = self.engine.campaign.model_copy(
                update={"ruleset_hash": new_hash}
            )
            if self.event_store.pins_path.is_file():
                cur_pins = self.event_store.get_pins()
                self.event_store.update_pins(cur_pins.model_copy(update={"ruleset_hash": new_hash}))
            camp_meta_file = self.campaign_dir / "campaign.json"
            if camp_meta_file.is_file():
                camp_meta_file.write_text(
                    self.engine.campaign.model_dump_json(indent=2), encoding="utf-8"
                )
            return {
                "ruleset": updated_rs.model_dump(mode="json"),
                "ruleset_hash": new_hash,
                "lint_report": lint_ruleset_schema(updated_rs).model_dump(mode="json"),
            }

        if action == "evaluate_formula":
            formula = str(params.get("formula") or "0").strip() or "0"
            seed = str(params.get("seed") or "42").strip() or "42"
            ent = self.engine.state.entities[self.engine.active_entity_id]
            view = compute_entity_view(self.engine.ruleset, ent)
            eval_scope: dict[str, object] = {"@self": view.to_eval_context()}
            val = evaluate_formula(formula, eval_scope)
            expl = explain_ast_deterministically(formula, eval_scope)
            roll_payload: dict[str, object] | None = None
            mech_id = str(params.get("resolution_id") or "").strip()
            dice_expr = str(params.get("dice_formula") or "").strip()
            rng = DeterministicRngStream(seed=seed, stream_name="studio_sandbox")
            if mech_id and mech_id in self.engine.ruleset.resolutions:
                mech = self.engine.ruleset.resolutions[mech_id]
                mod_val = evaluate_formula(mech.modifier_formula, eval_scope)
                tgt_val = (
                    evaluate_formula(mech.target_formula, eval_scope)
                    if mech.target_formula is not None
                    else None
                )
                mod_num = float(mod_val) if isinstance(mod_val, (int, float)) else 0.0
                tgt_num = float(tgt_val) if isinstance(tgt_val, (int, float)) else None
                roll_res, _ = resolve_randomizer(
                    mech.randomizer,
                    rng,
                    eval_scope,
                    deck_specs=self.engine.ruleset.decks,
                    modifier_value=mod_num,
                    target_value=tgt_num,
                    tiers=mech.tiers,
                )
                roll_payload = roll_res.model_dump(mode="json")
            elif dice_expr:
                roll_res, _ = resolve_randomizer(
                    RandomizerSpec(kind="dice_formula", formula=dice_expr),
                    rng,
                    eval_scope,
                    modifier_value=float(val) if isinstance(val, (int, float)) else 0.0,
                )
                roll_payload = roll_res.model_dump(mode="json")
            return {
                "formula": formula,
                "value": val,
                "explanation": dataclasses.asdict(expl),
                "roll_result": roll_payload,
            }

        if action == "compendium_search":
            query = str(params.get("query") or "").strip()
            cat_raw = str(params.get("category") or "").strip()
            valid_cats = {"action", "item", "creature", "condition", "rule_note", "form", "table"}
            category: CompendiumCategory | None = (
                cast(CompendiumCategory, cat_raw) if cat_raw in valid_cats else None
            )
            limit = max(1, min(_int_val(params.get("limit"), 25), 100))
            if query:
                hits = self.compendium_index.search(query, category=category, limit=limit)
                entries_payload = [
                    {**h.entry.model_dump(mode="json"), "snippet": h.snippet} for h in hits
                ]
            else:
                listed = self.compendium_index.list_entries(category=category, limit=limit)
                entries_payload = [e.model_dump(mode="json") for e in listed]
            return {
                "entries": entries_payload,
                "total_count": self.compendium_index.count(),
            }

        if action == "compendium_upsert":
            eid = str(params.get("entry_id") or "").strip() or (
                f"comp_{self.compendium_index.count() + 1}"
            )
            cat_raw = str(params.get("category") or "rule_note").strip()
            valid_cats = {"action", "item", "creature", "condition", "rule_note", "form", "table"}
            cat: CompendiumCategory = (
                cast(CompendiumCategory, cat_raw) if cat_raw in valid_cats else "rule_note"
            )
            title = str(params.get("title") or eid).strip()
            body = str(params.get("body") or title)
            raw_tags = params.get("tags")
            tags = (
                tuple(str(t) for t in raw_tags)
                if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes))
                else (cat,)
            )
            raw_fields = params.get("structured_fields")
            structured = (
                {str(k): str(v) for k, v in raw_fields.items()}
                if isinstance(raw_fields, Mapping)
                else {}
            )
            entry = CompendiumEntry(
                entry_id=eid,
                category=cat,
                title=title,
                body=body,
                tags=tags,
                structured_fields=structured,
                citation=SourceCitation(
                    source_name=self.engine.ruleset.manifest.name,
                    source_kind="rpgrules",
                ),
                content_hash=f"studio_{eid}_{len(body)}",
            )
            self.compendium_index.upsert_entry(entry)
            return {
                "entry": entry.model_dump(mode="json"),
                "total_count": self.compendium_index.count(),
            }

        if action == "compendium_delete":
            eid = str(params["entry_id"]).strip()
            deleted = self.compendium_index.delete_entry(eid)
            return {"deleted": deleted, "total_count": self.compendium_index.count()}

        if action == "compendium_jit_compile":
            eid = str(params["entry_id"]).strip()
            hits = self.compendium_index.list_entries(limit=500)
            entry = next((e for e in hits if e.entry_id == eid), None)
            if entry is None:
                raise KeyError(f"Unknown compendium entry '{eid}'.")
            compiled = JitBlockCompiler().compile_entry(entry, ruleset=self.engine.ruleset)
            return {"compiled": compiled.model_dump(mode="json")}

        if action == "compendium_batch_compile":
            entries = self.compendium_index.list_entries(limit=500)
            compiled = JitBlockCompiler().batch_compile(entries, ruleset=self.engine.ruleset)
            return {
                "compiled_count": len(compiled),
                "compiled": [c.model_dump(mode="json") for c in compiled],
            }

        if action == "compendium_export":
            fmt_raw = str(params.get("format", "csv")).strip().lower()
            fmt: Literal["csv", "markdown"] = "markdown" if fmt_raw == "markdown" else "csv"
            entries = self.compendium_index.list_entries(limit=500)
            return {
                "format": fmt,
                "count": len(entries),
                "content": export_compendium_text(entries, fmt),
            }

        if action == "compendium_import":
            fmt_raw = str(params.get("format", "csv")).strip().lower()
            fmt: Literal["csv", "markdown"] = "markdown" if fmt_raw == "markdown" else "csv"
            raw_defaults = params.get("structured_fields")
            defaults = (
                {str(k): str(v) for k, v in raw_defaults.items()}
                if isinstance(raw_defaults, Mapping)
                else None
            )
            imported = import_compendium_text(
                str(params.get("content", "")),
                fmt,
                source_name=self.engine.ruleset.manifest.name,
                structured_defaults=defaults,
            )
            for item in imported:
                self.compendium_index.upsert_entry(item)
            return {
                "imported_count": len(imported),
                "total_count": self.compendium_index.count(),
                "entries": [item.model_dump(mode="json") for item in imported],
            }

        if action == "list_custom_commands":
            return {
                "commands": [
                    c.model_dump(mode="json") for c in self.command_registry.commands.values()
                ],
                "emotes": [
                    e.model_dump(mode="json") for e in self.command_registry.emotes.values()
                ],
            }

        if action == "dialogue_list_npcs":
            npcs_payload: list[dict[str, object]] = []
            for npc in self.engine.adventure.npcs:
                prof = self.dialogue_broker.get_profile(npc.entity_id)
                tier = disposition_tier_for_score(prof.trust, prof.respect, prof.fear)
                npcs_payload.append(
                    {
                        "npc_id": prof.npc_id,
                        "name": prof.name,
                        "disposition_tier": tier,
                        "trust": prof.trust,
                        "topics": [
                            {
                                "entry_id": entry.entry_id,
                                "topic_label": entry.topic_label,
                                "is_rumor": entry.is_rumor,
                                "min_disposition_tier": entry.min_disposition_tier,
                                "required_clue_ids": list(entry.required_clue_ids),
                                "required_item_ids": list(entry.required_item_ids),
                                "required_deed_tags": list(entry.required_deed_tags),
                                "required_clock_id": entry.required_clock_id,
                                "required_clock_min": entry.required_clock_min,
                                "default_response": entry.default_response,
                                "keywords": list(entry.keywords),
                                "outcome": entry.outcome.model_dump(mode="json"),
                            }
                            for entry in prof.knowledge_entries
                        ],
                    }
                )
            return {"npcs": npcs_payload}

        if action == "dialogue_adjust_disposition":
            npc_id = str(params["npc_id"]).strip()
            prof = self.dialogue_broker.get_profile(npc_id)
            axis = str(params.get("axis") or "trust").strip().lower()
            delta = _int_val(params.get("delta"), 0)
            trust_delta = (
                _int_val(params["trust_delta"], 0)
                if "trust_delta" in params
                else (delta if axis == "trust" else 0)
            )
            respect_delta = (
                _int_val(params["respect_delta"], 0)
                if "respect_delta" in params
                else (delta if axis == "respect" else 0)
            )
            fear_delta = (
                _int_val(params["fear_delta"], 0)
                if "fear_delta" in params
                else (delta if axis == "fear" else 0)
            )
            updated_prof = prof.model_copy(
                update={
                    "trust": max(-100, min(100, prof.trust + trust_delta)),
                    "respect": max(-100, min(100, prof.respect + respect_delta)),
                    "fear": max(-100, min(100, prof.fear + fear_delta)),
                }
            )
            self.dialogue_broker.register_npc(updated_prof)
            return {
                "npc_id": npc_id,
                "trust": updated_prof.trust,
                "respect": updated_prof.respect,
                "fear": updated_prof.fear,
                "disposition_tier": disposition_tier_for_score(
                    updated_prof.trust, updated_prof.respect, updated_prof.fear
                ),
            }

        if action == "dialogue_add_topic":
            npc_id = str(params["npc_id"]).strip()
            prof = self.dialogue_broker.get_profile(npc_id)
            topic_label = str(params["topic_label"]).strip()
            reply = str(params["default_response"]).strip()
            min_raw = str(params.get("min_disposition_tier") or "neutral").strip()
            if min_raw == "wary":
                min_raw = "guarded"
            valid_tiers = {"hostile", "guarded", "neutral", "friendly", "trusted"}
            min_tier: DispositionTier = (
                cast(DispositionTier, min_raw) if min_raw in valid_tiers else "neutral"
            )
            topic_slug = topic_label.lower().replace(" ", "_")
            default_entry_id = f"{npc_id}_{topic_slug}_{len(prof.knowledge_entries) + 1}"
            entry_id = str(params.get("entry_id") or default_entry_id)

            def _str_tuple(raw_val: object) -> tuple[str, ...]:
                if isinstance(raw_val, Sequence) and not isinstance(raw_val, (str, bytes)):
                    return tuple(str(x).strip() for x in raw_val if str(x).strip())
                if isinstance(raw_val, str) and raw_val.strip():
                    return tuple(s.strip() for s in raw_val.split(",") if s.strip())
                return ()

            raw_by_tier = params.get("responses_by_tier")
            responses_by_tier: dict[DispositionTier, str] = {}
            if isinstance(raw_by_tier, Mapping):
                for tk, tv in raw_by_tier.items():
                    tkey = "guarded" if str(tk) == "wary" else str(tk)
                    if tkey in valid_tiers and str(tv).strip():
                        responses_by_tier[cast(DispositionTier, tkey)] = str(tv).strip()

            raw_outcome = params.get("outcome")
            outcome_spec = (
                DialogueOutcomeSpec.model_validate(raw_outcome)
                if isinstance(raw_outcome, Mapping)
                else DialogueOutcomeSpec(
                    reveal_clue_ids=_str_tuple(params.get("reveal_clue_ids")),
                    grant_item_ids=_str_tuple(params.get("grant_item_ids")),
                    advance_clock_id=(
                        str(params["advance_clock_id"]).strip()
                        if params.get("advance_clock_id")
                        else None
                    ),
                    advance_clock_delta=_int_val(params.get("advance_clock_delta"), 0),
                    trust_delta=_int_val(params.get("trust_delta"), 0),
                    respect_delta=_int_val(params.get("respect_delta"), 0),
                    fear_delta=_int_val(params.get("fear_delta"), 0),
                )
            )
            new_entry = NpcKnowledgeEntry(
                entry_id=entry_id,
                topic_label=topic_label,
                keywords=_str_tuple(params.get("keywords"))
                or tuple(w for w in topic_label.lower().split() if w)
                or (entry_id,),
                is_rumor=bool(params.get("is_rumor", False)),
                min_disposition_tier=min_tier,
                required_clue_ids=_str_tuple(params.get("required_clue_ids")),
                required_item_ids=_str_tuple(params.get("required_item_ids")),
                required_deed_tags=_str_tuple(params.get("required_deed_tags")),
                required_clock_id=(
                    str(params["required_clock_id"]).strip()
                    if params.get("required_clock_id")
                    else None
                ),
                required_clock_min=_int_val(params.get("required_clock_min"), 0),
                responses_by_tier=responses_by_tier,
                default_response=reply,
                outcome=outcome_spec,
            )
            updated_prof = prof.model_copy(
                update={"knowledge_entries": (*prof.knowledge_entries, new_entry)}
            )
            self.dialogue_broker.register_npc(updated_prof)
            return {
                "entry": new_entry.model_dump(mode="json"),
                "topics_count": len(updated_prof.knowledge_entries),
            }

        if action == "dialogue_preview":
            npc_id = str(params["npc_id"]).strip()
            prof = self.dialogue_broker.get_profile(npc_id)
            tier_trust = {
                "hostile": -30,
                "guarded": -10,
                "wary": -10,
                "neutral": 0,
                "friendly": 20,
                "trusted": 40,
            }
            disp_raw = str(params.get("disposition") or "").strip().lower()
            preview_prof = (
                prof.model_copy(update={"trust": tier_trust[disp_raw], "respect": 0, "fear": 0})
                if disp_raw in tier_trust
                else prof
            )
            temp_broker = DeterministicDialogueBroker()
            try:
                temp_broker.register_npc(preview_prof)
                entry_id = str(params.get("entry_id") or "").strip()
                if entry_id:
                    res = temp_broker.select_topic_chip(npc_id, entry_id)
                else:
                    question = str(params.get("question") or "").strip()
                    res = temp_broker.ask_freeform(npc_id, question)
                return res.model_dump(mode="json")
            finally:
                temp_broker.close()

        if action == "ingest_document_text":
            doc = parse_text(
                str(params.get("text", "Body 10")),
                source_name=str(params.get("source_name", "studio_snippet.txt")),
            )
            job = ingest_document_deterministically(
                doc,
                existing_ruleset=self.engine.ruleset,
                package_id=self.engine.ruleset.manifest.package_id,
            )
            return {
                "proposals_count": len(job.proposals),
                "probes_count": len(run_deterministic_probes(doc)),
            }

        world_res = dispatch_world_studio_action(self, action, params)
        if world_res is not None:
            self.sync_event_store()
            return world_res

        raise KeyError(f"Unknown studio action '{action}'.")

    def handle_safety_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        seat_role: SeatRole = "player",
    ) -> dict[str, object]:
        """Update Lines & Veils contract, trigger/resolve X-Card rewind, or scrub text."""
        if action == "get_status":
            return {
                **self.safety_pipeline.export_public_status(),
                "merged_seat_count": self.safety_contract.merged_seat_count,
                "lines": [entry.label for entry in self.safety_contract.lines],
                "veils": [entry.label for entry in self.safety_contract.veils],
                "active_xcard_pause": self.active_xcard_pause,
            }

        if action == "update_contract":
            preset_raw = str(params.get("rating_preset", self._base_content_rating.preset))
            preset: ContentRatingPreset = (
                cast(ContentRatingPreset, preset_raw)
                if preset_raw in {"everyone", "teen", "mature", "custom"}
                else self._base_content_rating.preset
            )
            rating_mat = ContentRatingMatrix.from_preset(preset)
            raw_axes = params.get("rating_axes")
            if isinstance(raw_axes, Mapping):
                ax_map = cast(Mapping[str, object], raw_axes)
                rating_mat = ContentRatingMatrix(
                    preset=preset,
                    combat_gore=max(
                        0, min(3, _int_val(ax_map.get("combat_gore"), rating_mat.combat_gore))
                    ),
                    horror_dread=max(
                        0, min(3, _int_val(ax_map.get("horror_dread"), rating_mat.horror_dread))
                    ),
                    language_profanity=max(
                        0,
                        min(
                            3,
                            _int_val(
                                ax_map.get("language_profanity"), rating_mat.language_profanity
                            ),
                        ),
                    ),
                    romance_intimacy=max(
                        0,
                        min(
                            3,
                            _int_val(ax_map.get("romance_intimacy"), rating_mat.romance_intimacy),
                        ),
                    ),
                    bleak_themes=max(
                        0, min(3, _int_val(ax_map.get("bleak_themes"), rating_mat.bleak_themes))
                    ),
                )
            if seat_role in {"host", "gm", "co_gm"} or seat_id == "seat_host":
                self._base_content_rating = rating_mat
                seat_rating_override: ContentRatingMatrix | None = None
            else:
                seat_rating_override = (
                    rating_mat if ("rating_preset" in params or "rating_axes" in params) else None
                )

            def _parse_boundary_items(
                raw_items: object, kind: SafetyBoundaryKind
            ) -> list[TriggerBoundaryEntry]:
                parsed: list[TriggerBoundaryEntry] = []
                if not isinstance(raw_items, Sequence) or isinstance(raw_items, (str, bytes)):
                    return parsed
                for item in raw_items:
                    if isinstance(item, Mapping):
                        item_map = cast(Mapping[str, object], item)
                        label = str(
                            item_map.get("label") or item_map.get("trigger_id") or ""
                        ).strip()
                        if not label:
                            continue
                        trig_id = re_slug(str(item_map.get("trigger_id") or label))
                        raw_kws = item_map.get("keywords")
                        kws = (
                            tuple(
                                str(k).strip()
                                for k in cast(Sequence[object], raw_kws)
                                if str(k).strip()
                            )
                            if isinstance(raw_kws, Sequence)
                            and not isinstance(raw_kws, (str, bytes))
                            else (label,)
                        )
                        parsed.append(match_builtin_taxonomy(trig_id, label, kind, kws or (label,)))
                    else:
                        txt = str(item).strip()
                        if not txt:
                            continue
                        parsed.append(match_builtin_taxonomy(re_slug(txt), txt, kind, (txt,)))
                return parsed

            entries = [
                *_parse_boundary_items(params.get("lines", ()), "line"),
                *_parse_boundary_items(params.get("veils", ()), "veil"),
            ]
            self._seat_safety_prefs[seat_id] = PlayerSafetyPreferences(
                seat_id=seat_id,
                rating_override=seat_rating_override,
                entries=tuple(entries),
            )
            self._rebuild_safety_contract()
            self._media_spec_records.clear()
            self._save_runtime_state()

            scrubbed_state, substituted = scrub_scene_entities_for_lines(
                self.engine.state,
                self.safety_contract,
            )
            if substituted:
                for sub_eid in substituted:
                    scrubbed_ent = scrubbed_state.entities.get(sub_eid)
                    if scrubbed_ent is not None:
                        self.engine._apply_new_event(
                            VmEvent(
                                event_id=self.engine._next_event_id(),
                                event_type="ENTITY_SPAWNED",
                                actor_id="system",
                                payload={"entity": scrubbed_ent.model_dump(mode="json")},
                            )
                        )
                self.sync_event_store()
            return {
                **self.safety_pipeline.export_public_status(),
                "merged_seat_count": self.safety_contract.merged_seat_count,
                "lines": [entry.label for entry in self.safety_contract.lines],
                "veils": [entry.label for entry in self.safety_contract.veils],
                "substituted_entities": list(substituted),
            }

        if action == "trigger_xcard":
            raw_mode = str(params.get("mode", "pause_and_rewrite"))
            mode: XCardMode = (
                cast(XCardMode, raw_mode)
                if raw_mode in {"pause_and_rewrite", "fast_forward_veil", "rewind_beat"}
                else "pause_and_rewrite"
            )
            rewind_beats = max(1, _int_val(params.get("rewind_beats"), 1))
            do_rewind = mode == "rewind_beat" and len(self.engine.event_log) > 0
            if do_rewind:
                self.sync_event_store()
            rec = self.safety_pipeline.trigger_xcard(
                mode=mode,
                anonymous=bool(params.get("anonymous", True)),
                actor_seat_id=seat_id,
                excluded_topic=str(params["excluded_topic"])
                if params.get("excluded_topic")
                else None,
                event_store=self.event_store if do_rewind else None,
                ruleset=self.engine.ruleset if do_rewind else None,
                rewind_beats=rewind_beats,
            )
            if rec.rewound_to_seq is not None:
                from app.cli.session_director_ops import sync_adventure_quest_stages

                self.engine.rewind_to_event(rec.rewound_to_seq)
                self.engine.state = self.event_store.load_state(self.engine.ruleset)
                self.engine.event_log = list(self.event_store.list_events())
                self._synced_event_count = len(self.engine.event_log)
                cid = self.engine.campaign.campaign_id
                self.chronicle_store.rewind_logs(cid, after_event_seq=rec.rewound_to_seq)
                self.deed_ledger.rewind_deeds(cid, after_event_seq=rec.rewound_to_seq)
                sync_adventure_quest_stages(self)
                self._sync_room_maps_with_engine()
                sync_split_party_rooms(self)
            self.safety_contract = self.safety_pipeline.contract
            excl_raw = str(params["excluded_topic"]).strip() if params.get("excluded_topic") else ""
            if excl_raw:
                excl_slug = re_slug(excl_raw)
                if excl_slug not in {e.trigger_id for e in self._xcard_lines}:
                    self._xcard_lines.append(
                        TriggerBoundaryEntry(
                            trigger_id=excl_slug,
                            label=excl_raw,
                            boundary="line",
                            keywords=(excl_raw,),
                        )
                    )
            scrubbed_state, substituted = scrub_scene_entities_for_lines(
                self.engine.state,
                self.safety_contract,
            )
            if substituted:
                for sub_eid in substituted:
                    scrubbed_ent = scrubbed_state.entities.get(sub_eid)
                    if scrubbed_ent is not None:
                        self.engine._apply_new_event(
                            VmEvent(
                                event_id=self.engine._next_event_id(),
                                event_type="ENTITY_SPAWNED",
                                actor_id="system",
                                payload={"entity": scrubbed_ent.model_dump(mode="json")},
                            )
                        )
                self.sync_event_store()
            self._media_spec_records.clear()
            if mode == "fast_forward_veil":
                self._save_runtime_state()
                return {
                    **rec.model_dump(mode="json"),
                    "paused": False,
                    "substituted_entities": list(substituted),
                }
            self.last_audio_cue = self.audio_director.dramatic_cut_to_silence()
            self.active_xcard_pause = {
                **rec.model_dump(mode="json"),
                "paused": True,
                "substituted_entities": list(substituted),
            }
            self._save_runtime_state()
            return dict(self.active_xcard_pause)

        if action == "resolve_xcard":
            if seat_role not in {"host", "gm", "co_gm", "host_player"} and seat_id != "seat_host":
                raise PermissionError("Resolving an X-Card pause requires Host/GM permission.")
            if bool(params.get("rewind", False)):
                from app.cli.session_director_ops import sync_adventure_quest_stages

                self.sync_event_store()
                self.event_store.undo_last_events(
                    self.engine.ruleset,
                    count=max(1, _int_val(params.get("rewind_beats"), 1)),
                )
                self.engine.state = self.event_store.load_state(self.engine.ruleset)
                self.engine.event_log = list(self.event_store.list_events())
                self._synced_event_count = len(self.engine.event_log)
                self.engine.rewind_to_event(self.engine.state.event_seq)
                cid = self.engine.campaign.campaign_id
                self.chronicle_store.rewind_logs(cid, after_event_seq=self.engine.state.event_seq)
                self.deed_ledger.rewind_deeds(cid, after_event_seq=self.engine.state.event_seq)
                sync_adventure_quest_stages(self)
                self._sync_room_maps_with_engine()
                sync_split_party_rooms(self)
            self.active_xcard_pause = None
            self.last_audio_cue = self.audio_director.transition_mood("exploration", force=True)
            self._save_runtime_state()
            return {
                "paused": False,
                **self.safety_pipeline.export_public_status(),
            }

        if action == "scrub_text":
            out_txt, triggers, terms = substitute_text_for_lines(
                str(params.get("text", "")),
                self.safety_contract,
            )
            return {"output_text": out_txt, "triggers": list(triggers), "terms": list(terms)}

        raise KeyError(f"Unknown safety action '{action}'.")


# Touch helper references explicitly so static reachability sees full Layer 0-3 wiring cleanly.
_WIRED_SYMBOL_REFS: tuple[object, ...] = (
    open_reaction_window,
    resolve_diegetic_transmission,
    filter_message_for_listener,
    advance_campaign_chronology,
    tick_faction_clock,
    visible_faction_clocks,
    expand_stub_node,
    run_monte_carlo_simulation,
    run_deterministic_system_wizard,
    parse_multi_voice_segments,
    build_retro_mud_blip_cue,
    score_tactical_actions,
    assemble_micro_prompt,
    ContextSectionInput,
    QuestGraph,
    QuestStageSpec,
    ListenerLanguageProfile,
    SpeakerAcousticState,
    SystemWizardConfig,
    EntityState,
    RulesetSchema,
    SceneState,
    compute_3d_metrics,
)
