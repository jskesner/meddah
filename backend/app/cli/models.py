"""Pydantic schemas and headless secret resolution for the Phase 2.5 CLI & Server."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ServerMode = Literal["table", "guild-server"]
AiProviderChoice = Literal["none", "ollama", "openai", "anthropic", "gemini"]
HeadlessSeatRole = Literal["host", "gm", "co_gm", "host_player", "player", "spectator"]
SeatStatus = Literal["pending", "approved", "kicked", "revoked"]


class ExitGateSpec(BaseModel):
    """Declarative lock or barrier gating movement along a room exit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    required_item_id: str | None = None
    required_flag: str | None = None
    required_defeated_npc_id: str | None = None
    required_clock_key: str | None = None
    required_clock_min: int = Field(default=0, ge=0)
    locked_description: str = "The way forward is blocked."
    unlock_description: str = "You clear the way forward."


class RoomPropSpec(BaseModel):
    """Interactive object or landmark in a room supporting examine, search & VM checks."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prop_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    aliases: tuple[str, ...] = ()
    short_description: str = Field(min_length=1)
    examine_text: str = Field(min_length=1)
    search_text: str = ""
    check_action_id: str | None = None
    success_tier_ids: tuple[str, ...] = ()
    success_text: str = ""
    failure_text: str = ""
    grants_flag: str | None = None
    reveals_item_id: str | None = None
    reveals_clue_id: str | None = None
    required_item_id: str | None = None
    required_flag: str | None = None
    missing_requirement_text: str = ""
    one_time: bool = True


class ActionUnlockSpec(BaseModel):
    """Declarative prerequisite unlocking an existing Ruleset ActionBlock in an adventure."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    required_flag: str | None = None
    required_item_id: str | None = None
    locked_description: str = "You have not yet learned how to perform this action."
    unlock_hint: str = ""


class RoomNodeSpec(BaseModel):
    """Data-driven exploration room with exits, gates, props & atmospheric cues."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    room_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    floor_index: int = 0
    exits: dict[str, str] = Field(default_factory=dict)
    npc_ids: tuple[str, ...] = ()
    prop_notes: tuple[str, ...] = ()
    ambient_entry_text: str = ""
    exit_gates: dict[str, ExitGateSpec] = Field(default_factory=dict)
    props: tuple[RoomPropSpec, ...] = ()
    entry_hazard_action_id: str | None = None
    entry_hazard_flag: str | None = None
    entry_hazard_text: str = ""
    vtt_map: dict[str, object] | None = None
    ambient_cues: tuple[str, ...] = ()
    exposure_type: str = "outdoor"
    z_stratum: str = "Z0"


class RoomItemSpec(BaseModel):
    """Declarative portable item specification backing scene pickups & consumables."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    item_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    room_id: str | None = None
    hidden: bool = False
    concealable: bool = False
    dropped_by_npc_id: str | None = None
    use_text: str = ""
    use_pool_deltas: dict[str, int] = Field(default_factory=dict)
    use_remove_conditions: tuple[str, ...] = ()
    use_grants_flag: str | None = None
    reveals_clue_id: str | None = None
    consumable: bool = False
    tags: tuple[str, ...] = ()
    weight: float = Field(default=1.0, ge=0.0)
    apparel_layer: str | None = None
    container_id: str | None = None
    provenance: str = "starter"
    item_stats: dict[str, int | float | str | bool] = Field(default_factory=dict)
    passive_aura_modifiers: dict[str, int | float] = Field(default_factory=dict)
    attachable_nodes: tuple[str, ...] = ()
    wearable_slot: str | None = None
    wearable_layer: str | None = None
    mitigation_value: int | float = 0
    granted_actions: tuple[str, ...] = ()
    load_cost: int = Field(default=0, ge=0)
    slot_accessibility: Literal["open", "pouched", "worn_secure", "concealed"] | None = None


class DialogueTopicSpec(BaseModel):
    """Topic-gated deterministic dialogue node exposed by an adventure NPC."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    topic_id: str = Field(min_length=1)
    keywords: tuple[str, ...] = ()
    response: str = Field(min_length=1)
    required_flag: str | None = None
    required_clue_ids: tuple[str, ...] = ()
    required_item_ids: tuple[str, ...] = ()
    grants_flag: str | None = None
    gives_item_id: str | None = None
    reveals_clue_id: str | None = None
    is_rumor: bool = False
    min_disposition_tier: Literal["hostile", "guarded", "neutral", "friendly", "trusted"] = (
        "hostile"
    )


class AdventureNpcSpec(BaseModel):
    """Narrative & mechanical actor profile instantiated dynamically for a showcase module."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    room_id: str = Field(min_length=1)
    role: Literal["companion", "neutral", "hostile", "boss"] = "neutral"
    description: str = Field(min_length=1)
    greeting: str = Field(min_length=1)
    defeated_description: str = ""
    stat_offset: int = 0
    pool_overrides: dict[str, int] = Field(default_factory=dict)
    counter_action_id: str | None = None
    counter_narrative: str = ""
    defeat_pool_id: str | None = None
    defeat_clock_key: str | None = None
    defeat_clock_threshold: int = Field(default=0, ge=0)
    defeat_narrative: str = ""
    defeat_grants_flag: str | None = None
    vulnerable_only_if_actor_condition: str | None = None
    invulnerable_narrative: str = ""
    topics: tuple[DialogueTopicSpec, ...] = ()
    carried_item_ids: tuple[str, ...] = ()
    initial_disposition: int = 0
    safety_tags: tuple[str, ...] = ()
    awareness_state: str | None = None
    disguise_alias: str | None = None
    archetype_id: str | None = None
    loadout: tuple[dict[str, object], ...] = ()
    combat_action_id: str | None = None
    retaliates_on_attack: bool = False


class QuestStageSpec(BaseModel):
    """Single objective stage in a showcase adventure's deterministic questline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stage_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    hint: str = Field(min_length=1)
    complete_if_flags: tuple[str, ...] = ()
    complete_if_items: tuple[str, ...] = ()
    complete_if_visited_rooms: tuple[str, ...] = ()
    complete_if_defeated_npcs: tuple[str, ...] = ()
    complete_if_clocks: dict[str, int] = Field(default_factory=dict)
    completion_narrative: str = ""


class AdventureModuleSpec(BaseModel):
    """Complete declarative playable adventure module bound to any RulesetSchema."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    module_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    subtitle: str = ""
    ruleset_id: str = Field(min_length=1)
    opening_briefing: tuple[str, ...] = ()
    victory_epilogue: tuple[str, ...] = ()
    defeat_epilogue: tuple[str, ...] = ()
    defeat_pool_id: str | None = None
    defeat_clock_key: str | None = None
    defeat_clock_threshold: int = Field(default=0, ge=0)
    start_room_id: str = Field(min_length=1)
    rooms: tuple[RoomNodeSpec, ...] = Field(min_length=1)
    npcs: tuple[AdventureNpcSpec, ...] = ()
    items: tuple[RoomItemSpec, ...] = ()
    starter_item_ids: tuple[str, ...] = ()
    quest_stages: tuple[QuestStageSpec, ...] = ()
    quest_graphs: tuple[dict[str, object], ...] = ()
    clue_matrix: dict[str, object] | None = None
    fronts: tuple[dict[str, object], ...] = ()
    episodes: tuple[dict[str, object], ...] = ()
    campaign_structure_mode: Literal[
        "serialized_acts", "episodic_series", "open_sandbox_west_marches"
    ] = "serialized_acts"
    act_titles: tuple[str, ...] = ()
    action_narratives: dict[str, dict[str, str]] = Field(default_factory=dict)
    action_unlock_requirements: dict[str, ActionUnlockSpec] = Field(default_factory=dict)
    recommended_theme: str = "obsidian_grimdark"
    default_time_of_day: str = "dusk"
    world_clock_start_seconds: int = Field(default=0, ge=0)
    flow_mode: Literal["freeform", "round_initiative", "popcorn_spotlight"] = "round_initiative"
    handouts: tuple[dict[str, object], ...] = ()
    codex_entries: tuple[dict[str, object], ...] = ()
    custom_commands: tuple[dict[str, object], ...] = ()
    custom_emotes: tuple[dict[str, object], ...] = ()
    disguise_presets: tuple[dict[str, object], ...] = ()
    advancement_options: tuple[dict[str, object], ...] = ()
    endings: tuple[dict[str, object], ...] = ()
    languages: tuple[dict[str, object], ...] = ()
    comms_channels: tuple[dict[str, object], ...] = ()
    pc_name: str | None = None
    pc_background: str = ""
    pc_motivation: str = ""
    pc_biography: str = ""
    pc_archetype_id: str | None = None
    pc_loadout: tuple[dict[str, object], ...] = ()
    pc_starting_pools: dict[str, int] = Field(default_factory=dict)


class CampaignMetadata(BaseModel):
    """Persistent campaign descriptor stored inside the headless multi-campaign library."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    campaign_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    ruleset_id: str = Field(min_length=1)
    ruleset_hash: str = Field(min_length=1)
    ruleset_path: str = ""
    adventure_id: str = ""
    adventure_path: str = ""
    scene_seed: str = Field(min_length=1)
    description: str = ""
    created_order: int = 0


class SeatRecord(BaseModel):
    """Registered player, GM, host, or spectator seat with hashed bearer credential."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seat_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    role: HeadlessSeatRole = "player"
    status: SeatStatus = "pending"
    token_hash: str = Field(min_length=1)
    entity_id: str | None = None


class CheckpointSummary(BaseModel):
    """Saved deterministic checkpoint metadata enabling rewind and atomic backup."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    checkpoint_id: str = Field(min_length=1)
    campaign_id: str = Field(min_length=1)
    event_seq: int = Field(ge=0)
    state_hash: str = Field(min_length=1)
    label: str = Field(min_length=1)


class SessionStatusSnapshot(BaseModel):
    """Live runtime status summary for the hot-swappable active campaign session."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    active_campaign_id: str | None = None
    active_campaign_name: str | None = None
    ruleset_id: str | None = None
    ruleset_hash: str | None = None
    running: bool = False
    event_seq: int = 0
    elapsed_world_seconds: int = 0
    current_room_id: str | None = None
    manual_roll_mode: bool = False
    ai_provider: AiProviderChoice = "none"
    server_mode: ServerMode = "table"
    connected_seats: int = 0
    active_entities: tuple[str, ...] = ()


class MudTurnResult(BaseModel):
    """Structured result emitted for every Terminal CLI MUD or WebSocket turn."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    command_raw: str
    category: str
    output_lines: tuple[str, ...]
    state_hash: str
    event_seq: int = Field(ge=0)
    elapsed_world_seconds: int = Field(ge=0)
    current_room_id: str = Field(min_length=1)
    pending_manual_roll: dict[str, object] | None = None
    pending_time_skip: dict[str, object] | None = None
    active_quest_title: str | None = None
    adventure_outcome: Literal["active", "victory", "defeat"] = "active"
    error: str | None = None


class GpuProbeReport(BaseModel):
    """Hardware & container runtime probe report produced by `meddah gpu-check`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    vendor: Literal["nvidia", "amd", "intel", "cpu_only"]
    gpu_names: tuple[str, ...] = ()
    vram_gb_estimate: float | None = None
    rocm_kfd_present: bool = False
    dri_present: bool = False
    user_in_video_group: bool = False
    user_in_render_group: bool = False
    recommended_hsa_override: str | None = None
    recommended_compose_profile: str
    recommended_ollama_model: str
    setup_commands: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def resolve_headless_secret(
    env_var: str,
    *,
    secrets_dir: Path | None = None,
    config_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve a server secret cleanly without touching campaign files or SQLite logs.

    Priority order:
    1. Docker Secrets / mounted path via `<env_var>_FILE` or `<secrets_dir>/<env_var.lower()>`.
    2. Standard environment variable `<env_var>`.
    3. Local server config secret file `<config_dir>/<env_var.lower()>.secret`.
    """
    env_map = os.environ if env is None else env

    file_env_key = f"{env_var}_FILE"
    explicit_file = env_map.get(file_env_key)
    if explicit_file:
        secret_path = Path(explicit_file)
        if secret_path.is_file():
            val = secret_path.read_text(encoding="utf-8").strip()
            if val:
                return val

    if secrets_dir is not None:
        mount_path = secrets_dir / env_var.lower()
        if mount_path.is_file():
            val = mount_path.read_text(encoding="utf-8").strip()
            if val:
                return val

    direct = env_map.get(env_var)
    if direct is not None and direct.strip():
        return direct.strip()

    if config_dir is not None:
        cfg_path = config_dir / f"{env_var.lower()}.secret"
        if cfg_path.is_file():
            val = cfg_path.read_text(encoding="utf-8").strip()
            if val:
                return val
        enc_path = config_dir / "secrets.enc"
        if enc_path.is_file():
            from app.cli.secrets_store import HeadlessSecretsStore

            try:
                vault = HeadlessSecretsStore(config_dir)
                val = vault.get_secret(env_var)
                if not val:
                    val = vault.get_secret(env_var.lower())
                if val and val.strip():
                    return val.strip()
            except (ValueError, OSError):
                pass

    return None
