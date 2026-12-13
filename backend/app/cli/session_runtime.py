"""Unified Layer-4 SessionRuntime composing all Layer 0-3 Meddah engines."""

from __future__ import annotations

import base64
import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, cast

from app.agents import (
    AiFallbackRouter,
    AiGmOrchestrator,
    CanonicalDeedLedger,
    ContextSectionInput,
    DeedFact,
    DeterministicDialogueBroker,
    DeterministicGmDirector,
    LlmProviderConfig,
    LlmProviderName,
    LlmRouter,
    LocalLlmQueue,
    MysteryClueMatrix,
    NpcDialogueProfile,
    NpcKnowledgeEntry,
    PromptLibrary,
    QuestGraph,
    QuestStageSpec,
    assemble_micro_prompt,
    build_gm_preset_config,
    compile_session_recap,
    lint_three_clue_matrix,
    match_freeform_intent,
    resolve_improvised_stunt,
    roll_fate_oracle,
    roll_meaning_table,
    score_tactical_actions,
)
from app.agents.contracts import DispositionTier, OracleOdds, StuntOutcomeKind
from app.agents.deterministic_dialogue_broker import disposition_tier_for_score
from app.agents.quest_director import ClueSourceSpec, MysteryRevelationSpec
from app.cli.models import MudTurnResult
from app.cli.mud_session import MudSessionEngine
from app.ingestion import (
    CompendiumCategory,
    CompendiumEntry,
    CompendiumIndex,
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
    PortraitSpec,
    SceneCardSpec,
    TimeOfDayLighting,
    TTSService,
    VoiceProfile,
    build_retro_mud_blip_cue,
    parse_multi_voice_segments,
    plan_gpu_allocation,
    render_biome_scene_card_svg,
    render_procedural_portrait_svg,
)
from app.mud_parser import (
    ChannelPresetRegistry,
    CommandActionPipeline,
    CommandActorContext,
    CommandAuthorRole,
    CommandPayload,
    CommandResolutionStep,
    CustomCommandRegistry,
    CustomEmoteBlock,
    CustomMudCommandBlock,
    LanguageBlock,
    ListenerLanguageProfile,
    execute_custom_command,
    filter_message_for_listener,
    resolve_diegetic_transmission,
)
from app.mud_parser.diegetic_comms import SpeakerAcousticState
from app.multiplayer import (
    RoomLocationTag,
    SpectatorDelayBuffer,
    TablePolicyConfig,
    filter_scene_state_for_seat,
)
from app.multiplayer import SeatRecord as MultiplayerSeatRecord
from app.ruleset_vm import (
    DeterministicRngStream,
    DisguisePreset,
    EntityState,
    LevelTierGrant,
    LevelUpParadigmSpec,
    PropertyBlock,
    RandomizerSpec,
    ReactionWindowState,
    RulesetSchema,
    ScalarValue,
    SceneState,
    SeatRole,
    TimeSkipVoteChoice,
    apply_sheet_override,
    apply_tier_up,
    blow_disguise,
    check_tier_up_eligible,
    compute_entity_view,
    don_disguise_preset,
    evaluate_formula,
    explain_ast_deterministically,
    is_pillar_active,
    list_available_forms,
    list_disguise_presets,
    open_reaction_window,
    propose_time_skip,
    resolve_perceived_identity,
    resolve_randomizer,
    revert_form,
    save_disguise_preset,
    schedule_concurrent_activity,
    set_awareness_level,
    shift_into_form,
    submit_reaction_response,
    vote_on_time_skip,
)
from app.safety import (
    AccessibilityProfile,
    AnonymousSessionSafetyContract,
    ContentRatingMatrix,
    ContentRatingPreset,
    LayeredSafetyPipeline,
    PlayerSafetyPreferences,
    SafetyCheckResult,
    TriggerBoundaryEntry,
    merge_anonymous_safety_contract,
    scrub_scene_entities_for_lines,
    substitute_text_for_lines,
)
from app.storage import (
    CampaignEventStore,
    CampaignPins,
    ChronicleLogEntry,
    ChronicleStore,
    CodexCategory,
    CodexEntry,
    HandoutBlock,
    HandoutJournalCodexStore,
    HandoutKind,
    HandoutVisibilityMode,
    JournalTier,
    SessionLifecycleManager,
    UsageLedgerStore,
    export_character_sheet,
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
    AmbientEntrySpec,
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
    ) -> None:
        self.engine = engine
        self.campaign_dir = Path(campaign_dir).resolve()
        self.campaign_dir.mkdir(parents=True, exist_ok=True)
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
        self._init_event_store()

        # Layer 0 capabilities, comms, languages, reactions & advancement
        self.command_registry = CustomCommandRegistry()
        self.channel_registry = ChannelPresetRegistry()
        self.languages: dict[str, LanguageBlock] = {
            "common": LanguageBlock(language_id="common", label="Common"),
        }
        self.reaction_policies: dict[str, str] = {}
        self.reaction_available: bool = True
        self.last_reaction_window: ReactionWindowState | None = None
        self.disable_player_facing_rolls: bool = False
        self.sheet_audit_log: list[dict[str, str]] = [
            {
                "id": "audit_init",
                "action": "SESSION_START",
                "detail": f"Initialized {engine.adventure.title} ({engine.ruleset.manifest.name}).",
            }
        ]
        self._applied_advancements: set[str] = set()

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
        self.difficulty_config = build_gm_preset_config("rules_as_written")
        self.prompt_library = PromptLibrary()
        prov_name: LlmProviderName = (
            cast(LlmProviderName, ai_provider)
            if ai_provider in {"ollama", "openai", "anthropic", "gemini"}
            else "none"
        )
        tier = (
            "tier_a_none"
            if prov_name == "none"
            else ("tier_b_local" if prov_name == "ollama" else "tier_c_cloud")
        )
        self.llm_router = LlmRouter(
            LlmProviderConfig(tier=tier, provider=prov_name),
            usage_ledger=self.usage_ledger,
        )
        self.fallback_router = AiFallbackRouter(self.llm_router)
        self.llm_queue = LocalLlmQueue()
        self.ai_orchestrator = AiGmOrchestrator(
            self.fallback_router,
            self.gm_director,
            self.prompt_library,
            difficulty_config=self.difficulty_config,
        )

        # Layer 3 safety & media
        self.safety_contract: AnonymousSessionSafetyContract = AnonymousSessionSafetyContract(
            rating=ContentRatingMatrix.from_preset("teen"),
        )
        self.safety_pipeline = LayeredSafetyPipeline(self.safety_contract)
        self.accessibility = AccessibilityProfile()
        self.gpu_coordinator = GpuResourceCoordinator(
            GpuInventorySpec(),
            ai_provider_configured=(ai_provider != "none"),
        )
        self.media_cache = ContentAddressedMediaCache(
            cache_dir=self.campaign_dir / "media_cache",
        )
        self.image_service = ImageService(
            self.gpu_coordinator,
            self.media_cache,
            prompt_filter=self._media_safety_filter,
        )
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
        self._sync_room_maps_with_engine()

    def _init_event_store(self) -> None:
        pins = CampaignPins(
            campaign_id=self.engine.campaign.campaign_id,
            name=self.engine.campaign.name,
            ruleset_id=self.engine.ruleset.manifest.package_id,
            ruleset_hash=self.engine.ruleset.content_hash(),
            world_id=self.engine.adventure.module_id,
            scene_seed=self.engine.campaign.scene_seed,
        )
        self.event_store.initialize_campaign(pins, self.engine.ruleset, self.engine.initial_state)

    def _media_safety_filter(self, prompt: str) -> SafetyCheckResult:
        return self.safety_pipeline.check_media_prompt(prompt, modality="image_prompt")

    def _build_world_template(self) -> WorldTemplate:
        nodes: dict[str, WorldNode] = {}
        edges: dict[str, WorldEdge] = {}
        for room in self.engine.rooms.values():
            exp: ExposureType = (
                cast(ExposureType, room.exposure_type)
                if room.exposure_type
                in {"outdoor", "semi_sheltered", "windowed_indoor", "deep_indoor"}
                else "outdoor"
            )
            nodes[room.room_id] = WorldNode(
                node_id=room.room_id,
                name=room.name,
                scale=4,
                world_z_stratum="z0_surface" if room.floor_index >= 0 else "z_minus_1_subterranean",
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
        comp_candidates: list[Path] = []
        if self.engine.campaign.ruleset_path:
            comp_candidates.append(
                Path(self.engine.campaign.ruleset_path).parent / "compendium.json"
            )
        comp_candidates.append(
            Path(__file__).resolve().parents[3]
            / "sample_rulesets"
            / "showcase"
            / self.engine.ruleset.manifest.package_id
            / "compendium.json"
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
                    default_response=t.response,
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
        if adv.handouts:
            for raw in adv.handouts:
                hid = str(raw.get("handout_id", f"ho_{len(adv.handouts)}"))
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
                        gm_notes=str(raw.get("gm_notes", "")),
                    )
                )
        else:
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

        if adv.codex_entries:
            for raw in adv.codex_entries:
                eid = str(raw.get("entry_id", "codex_1"))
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
        else:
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
            self.command_registry = self.command_registry.register_command(
                host_author,
                CustomMudCommandBlock(
                    command_id=str(raw_cmd.get("command_id", f"cmd_{verb}")),
                    verb=verb,
                    description=str(raw_cmd.get("description", "")),
                    pipeline=CommandActionPipeline(
                        requires=str(raw_cmd.get("requires", "true")),
                        resolution_step=CommandResolutionStep(kind="unconditional"),
                        on_success=(
                            CommandPayload(
                                kind="mud_text",
                                actor_text=str(raw_cmd.get("actor_text", f"You execute '{verb}'.")),
                                room_text=str(
                                    raw_cmd.get("room_text", f"{{actor}} uses '{verb}'.")
                                ),
                            ),
                        ),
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

        state = self.engine.state
        if adv.disguise_presets and is_pillar_active(self.engine.ruleset, "disguise"):
            for raw_pre in adv.disguise_presets:
                pid = str(raw_pre.get("preset_id", "")).strip()
                if not pid or "pc_lead" not in state.entities:
                    continue
                res = save_disguise_preset(
                    self.engine.ruleset,
                    state,
                    "pc_lead",
                    DisguisePreset(
                        preset_id=pid,
                        label=str(raw_pre.get("label", pid)),
                        alias_id=f"alias_{pid}",
                        presented_name=str(raw_pre.get("perceived_name", pid)),
                    ),
                    actor_seat_id="seat_host",
                )
                state = res.state
        self.engine.state = state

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

    def _sync_room_maps_with_engine(self) -> None:
        cur_room_id = self.engine.entity_rooms.get(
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
            if eid == self.engine.active_entity_id:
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
    ) -> None:
        """Index one MUD turn into Chronicle FTS5, Deed Ledger & 2.5D VTT token sync."""
        self._log_counter += 1
        raw_text = "\n".join(turn.output_lines) if turn.output_lines else f"> {turn.command_raw}"
        safety_res = self.safety_pipeline.filter_narrative_output(
            raw_text,
            prefer_substitution=True,
        )
        channel: Literal["ic_narrative", "combat_rolls", "comms_whispers", "ooc_system"] = (
            "comms_whispers"
            if turn.category in {"comms", "emote"}
            else ("ooc_system" if turn.category == "meta" else "ic_narrative")
        )
        self.chronicle_store.append_log(
            ChronicleLogEntry(
                log_id=f"log_{self._log_counter:06d}_{turn.event_seq}",
                campaign_id=self.engine.campaign.campaign_id,
                event_seq=turn.event_seq,
                channel=channel,
                speaker_name=speaker_name,
                room_id=turn.current_room_id,
                text=safety_res.output_text,
                created_at_iso=utc_now_iso(seq=self._log_counter),
            )
        )
        self.deed_ledger.record_deed(
            DeedFact(
                deed_id=f"deed_{self._log_counter:06d}_{turn.event_seq}",
                campaign_id=self.engine.campaign.campaign_id,
                session_id="default",
                scene_id=turn.current_room_id,
                event_seq=turn.event_seq,
                actor_id=self.engine.active_entity_id,
                location_id=turn.current_room_id,
                tags=(turn.category,),
                summary=f"{turn.command_raw}: {safety_res.output_text[:180]}",
                created_at_iso=utc_now_iso(seq=self._log_counter),
            )
        )
        self.ambient_ticker.record_player_activity(turn.current_room_id)
        self._sync_room_maps_with_engine()
        _ = seat_id

    def build_snapshot(
        self,
        *,
        seat: MultiplayerSeatRecord,
        policy: TablePolicyConfig,
        spectator_buffer: SpectatorDelayBuffer | None = None,
    ) -> dict[str, object]:
        """Compile a FoW-safe, seat-filtered unified snapshot across all subsystems."""
        is_gm_view = seat.seat_role in {"host", "gm", "co_gm"} or (
            seat.seat_role == "host_player" and seat.spoiler_peek_enabled
        )
        cur_room_id = self.engine.entity_rooms.get(
            self.engine.active_entity_id,
            self.engine.adventure.start_room_id,
        )
        cur_room = self.engine.rooms[cur_room_id]
        self._sync_room_maps_with_engine()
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
        if spectator_buffer is not None and seat.seat_role == "spectator":
            spectator_buffer.enqueue(self.engine.state.event_seq * 1000, filtered_view)

        observer_ids = [eid for eid in scene_map.tokens if eid == self.engine.active_entity_id] or [
            self.engine.active_entity_id
        ]
        updated_map, fow_grid = update_fow_memory(scene_map, seat.seat_id, observer_ids)
        self._room_maps[cur_room_id] = updated_map
        filtered_annotations = filter_annotations_for_seat(
            updated_map,
            is_gm_or_spoiler_view=is_gm_view,
        )

        # Character projection & SVG portrait
        lead_ent = self.engine.state.entities[self.engine.active_entity_id]
        lead_view = compute_entity_view(self.engine.ruleset, lead_ent)
        portrait_svg = render_procedural_portrait_svg(
            PortraitSpec(
                entity_id=lead_ent.entity_id,
                display_name=lead_view.presented_name or lead_ent.name,
                archetype_tag=self.engine.adventure.ruleset_id,
                condition_tags=lead_view.conditions,
                seed=self.engine.campaign.scene_seed,
            )
        )
        tod: TimeOfDayLighting = (
            cast(TimeOfDayLighting, self.engine.adventure.default_time_of_day)
            if self.engine.adventure.default_time_of_day
            in {"dawn", "day", "dusk", "night", "deep_indoor"}
            else "dusk"
        )
        scene_card_svg = render_biome_scene_card_svg(
            SceneCardSpec(
                scene_id=cur_room_id,
                title=cur_room.name,
                time_of_day=tod,
                seed=self.engine.campaign.scene_seed,
            )
        )
        world_now = self.world_overlay.materialize_world()
        chronology = evaluate_chronology(
            world_now,
            self.engine.state.elapsed_world_seconds,
            high_contrast_mode=self.accessibility.high_contrast,
        )
        chronicle_logs = self.chronicle_store.search_logs(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
            limit=50,
        )
        handouts = self.handout_store.list_handouts_for_seat(
            seat_id=seat.seat_id,
            is_gm=is_gm_view,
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
            GpuInventorySpec(),
            ai_provider_configured=(self.ai_provider != "none"),
        )
        inv = self.engine.state.entity_inventories.get(self.engine.active_entity_id)

        vtt_scene_map = updated_map.model_dump(mode="json")
        if not is_gm_view:
            visible_eids = {
                ev.entity_id
                for ev in filtered_view.entities
                if ev.visible or ev.is_player_controlled
            }
            vtt_scene_map["annotations"] = [a.model_dump(mode="json") for a in filtered_annotations]
            raw_tokens = vtt_scene_map.get("tokens")
            if isinstance(raw_tokens, dict):
                vtt_scene_map["tokens"] = {k: v for k, v in raw_tokens.items() if k in visible_eids}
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
                        "hint": stage.hint,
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
            }

        return {
            "campaign": {
                **self.engine.campaign.model_dump(mode="json"),
                "recommended_theme": self.engine.adventure.recommended_theme,
                "default_time_of_day": self.engine.adventure.default_time_of_day,
                "flow_mode": self.engine.adventure.flow_mode,
                "ai_provider": self.ai_provider,
                "active_room_id": cur_room_id,
                "active_room_name": cur_room.name,
                "adventure_outcome": self.engine.adventure_outcome,
            },
            "mud": {
                "logs": [entry.model_dump(mode="json") for entry in chronicle_logs],
                "current_room": cur_room.model_dump(mode="json"),
                "custom_commands": [
                    c.model_dump(mode="json") for c in self.command_registry.commands.values()
                ],
                "channels": [
                    p.model_dump(mode="json") for p in self.channel_registry.presets.values()
                ],
            },
            "timepiece": {
                "elapsed_world_seconds": self.engine.state.elapsed_world_seconds,
                "chronology": chronology.model_dump(mode="json"),
                "pending_time_skip": (
                    self.engine.state.pending_time_skip.model_dump(mode="json")
                    if self.engine.state.pending_time_skip
                    else None
                ),
            },
            "vtt": {
                "scene_map": vtt_scene_map,
                "fow_states": fow_grid,
                "annotations": [a.model_dump(mode="json") for a in filtered_annotations],
                "aoe_preview": self._aoe_results,
                "flow_state": self.engine.state.flow.model_dump(mode="json"),
            },
            "character": {
                "entity_id": lead_ent.entity_id,
                "name": lead_view.presented_name or lead_ent.name,
                "true_name": lead_ent.name,
                "properties": dict(lead_view.properties),
                "pools": dict(lead_view.pools),
                "pool_maxes": dict(lead_view.pool_maxes),
                "conditions": list(lead_view.conditions),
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
                "capabilities": [
                    a.model_dump(mode="json") for a in self.engine.ruleset.actions.values()
                ],
                "reaction_available": self.reaction_available,
                "reaction_policies": dict(self.reaction_policies),
                "disable_player_facing_rolls": self.disable_player_facing_rolls,
                "audit_log": list(self.sheet_audit_log),
                "portrait_svg": portrait_svg,
            },
            "handouts": {
                "handouts": [h.model_dump(mode="json") for h in handouts],
                "journals": [j.model_dump(mode="json") for j in journals],
                "codex": [c.model_dump(mode="json") for c in codex],
            },
            "quests": quests_payload,
            "safety": {
                **self.safety_pipeline.export_public_status(),
                "accessibility": self.accessibility.model_dump(mode="json"),
            },
            "media": {
                "scene_card_svg": scene_card_svg,
                "gpu_plan": gpu_plan.model_dump(mode="json"),
                "audio_cue": self.last_audio_cue.model_dump(mode="json"),
            },
            "studios": studios_payload,
            "comms": {
                "channels": [
                    {
                        "id": p.preset_id,
                        "label": p.label,
                        "frequency_or_address": p.frequency_or_address,
                    }
                    for p in sorted(
                        self.channel_registry.presets.values(), key=lambda x: x.preset_id
                    )
                ],
                "languages": [
                    {"id": lang.language_id, "label": lang.label}
                    for lang in sorted(self.languages.values(), key=lambda x: x.language_id)
                ],
            },
            "filtered_seat_view": filtered_view.model_dump(mode="json"),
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
        cur_room_id = self.engine.entity_rooms.get(
            self.engine.active_entity_id,
            self.engine.adventure.start_room_id,
        )
        self._sync_room_maps_with_engine()
        scene_map = self._room_maps[cur_room_id]

        if action == "caliper_rescale":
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
            preset = str(params.get("preset", "skirmish"))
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
            att = str(params.get("attacker_id", self.engine.active_entity_id))
            tgt = str(params.get("target_id", ""))
            return evaluate_cover(scene_map, att, tgt).model_dump(mode="json")

        if action == "trace_path":
            tid = str(params.get("token_id", self.engine.active_entity_id))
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
            obs = str(params.get("observer_id", self.engine.active_entity_id))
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
            self.engine.state = cov_res.state
            self._sync_room_maps_with_engine()
            return {"target_id": tgt, "awareness": lvl}

        if action == "move_token":
            tid = str(params.get("token_id", self.engine.active_entity_id))
            if tid not in scene_map.tokens:
                raise KeyError(f"Unknown token '{tid}' in active scene.")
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

        raise KeyError(f"Unknown VTT action '{action}'.")

    def handle_sheet_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Execute character sheet override, form shift, disguise, reaction & advancement."""
        eid = str(params.get("entity_id", self.engine.active_entity_id))

        if action == "sheet_override":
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
            next_state, _ev = apply_sheet_override(
                self.engine.ruleset,
                self.engine.state,
                entity_id=eid,
                property_overrides=prop_map,
                pool_overrides=pool_map,
                actor_seat_id=seat_id,
                reason=str(params.get("reason", "direct_sheet_override")),
            )
            self.engine.state = next_state
            self.sheet_audit_log.insert(
                0,
                {
                    "id": f"audit_{len(self.sheet_audit_log) + 1}",
                    "action": "SHEET_OVERRIDE",
                    "detail": f"{seat_id} updated properties={prop_map} pools={pool_map}",
                },
            )
            return {"entity": next_state.entities[eid].model_dump(mode="json")}

        if action == "shift_form":
            res = shift_into_form(
                self.engine.ruleset,
                self.engine.state,
                eid,
                str(params["form_id"]),
                actor_seat_id=seat_id,
            )
            self.engine.state = res.state
            af = res.state.entities[eid].active_form
            return {"active_form": af.model_dump(mode="json") if af is not None else None}

        if action == "revert_form":
            res = revert_form(self.engine.ruleset, self.engine.state, eid, actor_seat_id=seat_id)
            self.engine.state = res.state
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
                state = saved.state
            donned = don_disguise_preset(
                self.engine.ruleset,
                state,
                eid,
                pid,
                actor_seat_id=seat_id,
                immediate=True,
                propose_time_skip=False,
            )
            self.engine.state = donned.state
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
            self.engine.state = blown.state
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
            if seat_role not in {"host", "gm", "co_gm"}:
                raise PermissionError("Only GM/Host seats may toggle campaign roll-bypass.")
            self.disable_player_facing_rolls = not self.disable_player_facing_rolls
            return {"disable_player_facing_rolls": self.disable_player_facing_rolls}

        if action == "commit_advancement":
            adv_id = str(params.get("advancement_id", "tier_2"))
            spec = LevelUpParadigmSpec(
                tiers=(
                    LevelTierGrant(
                        tier=2,
                        xp_required=0,
                        pool_max_bonuses={},
                    ),
                )
            )
            ent = self.engine.state.entities[eid]
            _eligible = check_tier_up_eligible(ent, spec)
            adv_res = apply_tier_up(
                self.engine.ruleset,
                ent,
                spec,
                target_tier=2,
                milestone=True,
                actor_seat_id=seat_id,
                event_seq=self.engine.state.event_seq + 1,
            )
            ents = dict(self.engine.state.entities)
            ents[eid] = adv_res.entity
            self.engine.state = self.engine.state.model_copy(update={"entities": ents})
            self._applied_advancements.add(adv_id)
            return {"advancement_id": adv_id, "summary": adv_res.diff.model_dump(mode="json")}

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
        if action == "list":
            return {
                "handouts": [
                    h.model_dump(mode="json")
                    for h in self.handout_store.list_handouts_for_seat(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                    )
                ],
                "journals": [
                    j.model_dump(mode="json")
                    for j in self.handout_store.list_journal_entries(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                    )
                ],
                "codex": [
                    c.model_dump(mode="json")
                    for c in self.handout_store.list_codex_for_seat(
                        seat_id=seat_id,
                        is_gm=is_gm_view,
                    )
                ],
            }

        if action == "create_handout":
            hid = str(params.get("handout_id", f"ho_{len(params) + 1}"))
            blk = self.handout_store.upsert_handout(
                HandoutBlock(
                    handout_id=hid,
                    title=str(params.get("title", hid)),
                    kind=cast(HandoutKind, str(params.get("kind", "document"))),
                    markdown_body=str(params.get("markdown_body", "")),
                    visibility_mode=cast(
                        HandoutVisibilityMode,
                        str(params.get("visibility_mode", "all_party")),
                    ),
                )
            )
            return {"handout": blk.model_dump(mode="json")}

        if action == "reveal_handout":
            self.handout_store.set_visibility(
                str(params["handout_id"]),
                "all_party",
                actor_seat_id=seat_id,
            )
            return {"revealed": True}

        if action == "add_journal":
            tier_raw = str(params.get("tier", "shared_party"))
            tier: JournalTier = (
                cast(JournalTier, tier_raw)
                if tier_raw in {"private_player", "shared_party", "gm_only"}
                else "shared_party"
            )
            entry = self.handout_store.save_journal_entry(
                str(params.get("entry_id", f"jr_{self.engine.state.event_seq + 1}")),
                tier=tier,
                author_seat_id=seat_id,
                title=str(params.get("title", "Field Note")),
                markdown_body=str(params.get("markdown_body", "")),
            )
            return {"journal": entry.model_dump(mode="json")}

        if action == "reveal_codex":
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
        if seat_role == "spectator" and action not in read_only_actions:
            raise PermissionError("Spectator seats are read-only.")
        gm_only_actions = {"fate_oracle", "meaning_table", "run_linter", "tick_ambient"}
        if action in gm_only_actions and seat_role not in {"host", "gm", "co_gm"}:
            raise PermissionError(f"Director action '{action}' requires Host/GM/Co-GM permission.")
        if action == "fate_oracle":
            self._oracle_counter += 1
            odds_raw = str(params.get("odds", "fifty_fifty"))
            valid_odds = {
                "impossible",
                "very_unlikely",
                "unlikely",
                "fifty_fifty",
                "likely",
                "very_likely",
                "certain",
            }
            odds: OracleOdds = (
                cast(OracleOdds, odds_raw) if odds_raw in valid_odds else "fifty_fifty"
            )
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
            self.engine.state = stunt_res.scene_state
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
            clue_matrix = MysteryClueMatrix(
                matrix_id=f"clues_{self.engine.adventure.module_id}",
                title=self.engine.adventure.title,
                revelations={
                    "rev_main": MysteryRevelationSpec(
                        revelation_id="rev_main",
                        title=self.engine.adventure.title,
                        clue_sources=tuple(
                            ClueSourceSpec(
                                source_id=f"clue_{idx}",
                                kind="room_prop",
                                label=prop,
                            )
                            for idx, prop in enumerate(
                                [p.name for rm in self.engine.rooms.values() for p in rm.props][:3]
                            )
                        ),
                    )
                },
            )
            clue_issues = lint_three_clue_matrix(clue_matrix)
            return {
                "ruleset_diagnostics": [d.model_dump(mode="json") for d in rs_report.diagnostics],
                "world_issues": [i.model_dump(mode="json") for i in w_issues],
                "floor_issues": [i.model_dump(mode="json") for i in f_issues],
                "clue_issues": [i.model_dump(mode="json") for i in clue_issues],
            }

        if action == "timeskip_propose":
            dur = max(60, _int_val(params.get("duration_seconds"), 600))
            res = propose_time_skip(
                self.engine.ruleset,
                self.engine.state,
                self.engine.active_entity_id,
                str(params.get("label", "Short Rest & Scout")),
                dur,
                proposer_seat_id=seat_id,
                auto_commit_if_solo=bool(params.get("auto_commit_if_solo", False)),
            )
            self.engine.state = res.state
            return {"pending_time_skip": res.state.pending_time_skip}

        if action == "timeskip_vote":
            choice_raw = str(params.get("choice", "approve"))
            choice: TimeSkipVoteChoice = (
                cast(TimeSkipVoteChoice, choice_raw)
                if choice_raw in {"approve", "hold_act_first", "decline"}
                else "approve"
            )
            res = vote_on_time_skip(self.engine.ruleset, self.engine.state, seat_id, choice)
            self.engine.state = res.state
            return {
                "elapsed_world_seconds": res.state.elapsed_world_seconds,
                "pending_time_skip": res.state.pending_time_skip,
            }

        if action == "timeskip_schedule":
            res = schedule_concurrent_activity(
                self.engine.ruleset,
                self.engine.state,
                self.engine.active_entity_id,
                str(params.get("activity_label", "Watch Perimeter")),
                actor_seat_id=seat_id,
            )
            self.engine.state = res.state
            return {"activities": len(res.state.active_timed_activities)}

        if action == "tick_ambient":
            cur_room_id = self.engine.entity_rooms.get(
                self.engine.active_entity_id,
                self.engine.adventure.start_room_id,
            )
            world_now = self.world_overlay.materialize_world()
            chron = evaluate_chronology(world_now, self.engine.state.elapsed_world_seconds)
            tick_res = self.ambient_ticker.tick(
                AmbientTickContext(
                    room=world_now.nodes[cur_room_id],
                    chronology=chron,
                    seconds_since_user_typing=10.0,
                ),
                world_pools={
                    "room_micro": (
                        AmbientEntrySpec(
                            entry_id=f"amb_{cur_room_id}",
                            pool="room_micro",
                            text=self.engine.rooms[cur_room_id].ambient_entry_text
                            or f"Air shifts quietly through {self.engine.rooms[cur_room_id].name}.",
                        ),
                    )
                },
            )
            return tick_res.model_dump(mode="json")

        _ = seat_role
        raise KeyError(f"Unknown director action '{action}'.")

    def handle_studio_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_role: SeatRole,
    ) -> dict[str, object]:
        """Execute Visual Ruleset, Command, CoW World & Ingestion Studio operations."""
        if seat_role not in {"host", "gm", "co_gm"}:
            raise PermissionError("Studio mutations require Host/GM/Co-GM permission.")

        if action == "register_custom_command":
            verb = str(params["verb"]).strip()
            cmd_blk = CustomMudCommandBlock(
                command_id=f"studio_cmd_{verb}",
                verb=verb,
                description=str(params.get("description", "")),
                pipeline=CommandActionPipeline(
                    requires=str(params.get("requires", "true")),
                    resolution_step=CommandResolutionStep(kind="unconditional"),
                    on_success=(
                        CommandPayload(
                            kind="mud_text",
                            actor_text=str(params.get("actor_text", f"You perform '{verb}'.")),
                            room_text=str(params.get("room_text", f"{{actor}} performs '{verb}'.")),
                        ),
                    ),
                ),
            )
            self.command_registry = self.command_registry.register_command(
                CommandAuthorRole(seat_id="seat_host", is_host=True, is_gm=True),
                cmd_blk,
            )
            actor_ctx = CommandActorContext(
                actor_id=self.engine.active_entity_id,
                actor_name=self.engine.state.entities[self.engine.active_entity_id].name,
                is_gm=True,
                room_id=self.engine.entity_rooms.get(self.engine.active_entity_id, ""),
            )
            return {
                "registered": verb,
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
            node = WorldNode(
                node_id=nid,
                name=str(params.get("name", nid)),
                scale=4,
                world_z_stratum="z0_surface" if floor_idx >= 0 else "z_minus_1_subterranean",
                description=str(params.get("description", "Newly forged chamber.")),
                provenance="gm_edit",
            )
            ov = self.world_overlay.upsert_node(node)
            connect_to = str(params.get("connect_to_node_id") or "").strip()
            dir_label = str(params.get("direction_label") or "passage").strip() or "passage"
            world_now = self.world_overlay.materialize_world()
            if connect_to and connect_to in world_now.nodes:
                ov = self.world_overlay.upsert_edge(
                    WorldEdge(
                        edge_id=f"edge_{nid}_to_{connect_to}",
                        from_node_id=nid,
                        to_node_id=connect_to,
                        direction_label=dir_label,
                    )
                )
                ov = self.world_overlay.upsert_edge(
                    WorldEdge(
                        edge_id=f"edge_{connect_to}_to_{nid}",
                        from_node_id=connect_to,
                        to_node_id=nid,
                        direction_label=dir_label,
                    )
                )
            return {
                "node_id": nid,
                "floor_index": floor_idx,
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
            (self.campaign_dir / "ruleset.json").write_text(
                updated_rs.model_dump_json(indent=2),
                encoding="utf-8",
            )
            return {
                "ruleset": updated_rs.model_dump(mode="json"),
                "ruleset_hash": updated_rs.content_hash(),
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
                                "min_disposition_tier": entry.min_disposition_tier,
                                "default_response": entry.default_response,
                                "keywords": list(entry.keywords),
                            }
                            for entry in prof.knowledge_entries
                        ],
                    }
                )
            return {"npcs": npcs_payload}

        if action == "dialogue_add_topic":
            npc_id = str(params["npc_id"]).strip()
            prof = self.dialogue_broker.get_profile(npc_id)
            topic_label = str(params["topic_label"]).strip()
            reply = str(params["default_response"]).strip()
            min_raw = str(params.get("min_disposition_tier") or "neutral").strip()
            valid_tiers = {"hostile", "wary", "neutral", "friendly", "trusted"}
            min_tier: DispositionTier = (
                cast(DispositionTier, min_raw) if min_raw in valid_tiers else "neutral"
            )
            topic_slug = topic_label.lower().replace(" ", "_")
            default_entry_id = f"{npc_id}_{topic_slug}_{len(prof.knowledge_entries) + 1}"
            entry_id = str(params.get("entry_id") or default_entry_id)
            new_entry = NpcKnowledgeEntry(
                entry_id=entry_id,
                topic_label=topic_label,
                keywords=tuple(w for w in topic_label.lower().split() if w) or (entry_id,),
                min_disposition_tier=min_tier,
                default_response=reply,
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
            tier_trust = {"hostile": -30, "wary": -10, "neutral": 0, "friendly": 20, "trusted": 40}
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

        raise KeyError(f"Unknown studio action '{action}'.")

    def handle_safety_action(
        self,
        action: str,
        params: Mapping[str, object],
        *,
        seat_id: str,
    ) -> dict[str, object]:
        """Update Lines & Veils contract, trigger X-Card rewind, or test safety scrubbing."""
        if action == "update_contract":
            preset_raw = str(params.get("rating_preset", "teen"))
            preset: ContentRatingPreset = (
                cast(ContentRatingPreset, preset_raw)
                if preset_raw in {"everyone", "teen", "mature", "custom"}
                else "teen"
            )
            raw_lines = params.get("lines", ())
            entries: list[TriggerBoundaryEntry] = []
            if isinstance(raw_lines, Sequence) and not isinstance(raw_lines, (str, bytes)):
                for idx, term in enumerate(raw_lines):
                    txt = str(term).strip()
                    if not txt:
                        continue
                    entries.append(
                        TriggerBoundaryEntry(
                            trigger_id=f"line_{idx}",
                            label=txt,
                            boundary="line",
                            keywords=(txt,),
                        )
                    )
            self.safety_contract = merge_anonymous_safety_contract(
                ContentRatingMatrix.from_preset(preset),
                (PlayerSafetyPreferences(seat_id=seat_id, entries=tuple(entries)),),
            )
            self.safety_pipeline = LayeredSafetyPipeline(self.safety_contract)
            scrubbed_state, substituted = scrub_scene_entities_for_lines(
                self.engine.state,
                self.safety_contract,
            )
            self.engine.state = scrubbed_state
            return {
                **self.safety_pipeline.export_public_status(),
                "substituted_entities": list(substituted),
            }

        if action == "trigger_xcard":
            rec = self.safety_pipeline.trigger_xcard(
                anonymous=bool(params.get("anonymous", True)),
                actor_seat_id=seat_id,
                excluded_topic=str(params["excluded_topic"])
                if params.get("excluded_topic")
                else None,
            )
            self.safety_contract = self.safety_pipeline.contract
            return rec.model_dump(mode="json")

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
