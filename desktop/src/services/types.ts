export type * from "./generated_schemas.ts";

export type ConnectionState =
  | "offline"
  | "connecting"
  | "connected"
  | "waiting_room"
  | "error";

export type LaunchMode =
  | "offline"
  | "solo"
  | "host_multiplayer"
  | "remote_server"
  | "invite_guest";

export type ServerMode = "table" | "guild-server";

export type SeatRoleId =
  | "host"
  | "gm"
  | "co_gm"
  | "host_player"
  | "player"
  | "spectator";

export interface SavedGuestSession {
  serverUrl: string;
  deviceToken: string;
  displayName: string;
  inviteCode?: string;
  savedAtIso: string;
}

export interface HandoutPopupPayload {
  handout_id: string;
  title: string;
  markdown_body?: string;
  body?: string;
  language_id?: string | null;
  media_sha256?: string;
  media_mime?: string;
}

export interface RulesetSyncStatus {
  compatible: boolean;
  ruleset_mismatch: boolean;
  ruleset_hash: string | null;
  reason?: string;
}

export interface HealthResponse {
  status: string;
  version: string;
  mode: string;
  ai_provider: string;
}

export interface BootstrapResponse {
  protocol_version: string;
  server_mode: string;
  ai_provider: string;
  active_campaign_id: string | null;
  themes: readonly string[];
  default_theme: string;
  hardware_tier: string;
  default_image_backend: string;
  default_tts_backend: string;
  accessibility: Record<string, unknown>;
}

export interface CampaignSummary {
  campaign_id: string;
  name: string;
  ruleset: string;
  ruleset_id?: string;
  ruleset_hash: string;
  adventure_id?: string;
  description: string;
  created_order?: number;
}

export interface AdventureSummary {
  module_id: string;
  title: string;
  subtitle: string;
  ruleset_id: string;
  source: "user" | "showcase" | "sandbox" | "active_session";
  room_count: number;
  npc_count: number;
  item_count: number;
  quest_count: number;
  path: string;
}

export interface AdventureLintDiagnostic {
  severity: "error" | "warning";
  code: string;
  target: string;
  message: string;
}

export interface AdventureLintReport {
  valid: boolean;
  diagnostics: AdventureLintDiagnostic[];
  summary: {
    rooms: number;
    reachable_rooms: number;
    npcs: number;
    items: number;
    revelations: number;
  };
}

export interface AdventureRulesetContext {
  ruleset_id: string;
  ruleset_name: string;
  actions: Array<{
    action_id: string;
    label: string;
    category: string;
    resolution_id: string | null;
    tiers: string[];
  }>;
  resource_pools: Array<{ pool_id: string; label: string }>;
  conditions: Array<{ condition_id: string; label: string }>;
  archetypes: Array<{ step_id: string; option_id: string; label: string }>;
  compendium_entries: Array<{
    entry_id: string;
    name: string;
    category: string;
    summary: string;
    structured_data: Record<string, unknown>;
  }>;
}

export interface RulesetSummary {
  package_id: string;
  name: string;
  version: string;
  ruleset_hash: string;
  path: string;
}

export interface RulesetValidationResult {
  package_id: string;
  ruleset_hash: string;
  valid: boolean;
  graph_errors: string[];
  lint_diagnostics: Array<{
    severity: string;
    code: string;
    message: string;
    block_key?: string;
  }>;
  import_warnings: string[];
}

export interface SessionStatus {
  active_campaign_id: string | null;
  active_ruleset: string | null;
  ruleset_hash: string | null;
  server_mode: string;
  ai_provider: string;
  checkpoint_count: number;
  event_seq: number;
}

export interface MudTurnResult {
  command: string;
  accepted: boolean;
  output_lines: string[];
  current_room_id: string;
  current_room_name?: string;
  event_seq?: number;
  adventure_outcome?: string | null;
}

export interface LobbyInvite {
  invite_code: string;
  seat_role: SeatRoleId;
  single_use: boolean;
  max_uses: number | null;
  uses: number;
  revoked: boolean;
  spectator_audience?: string;
}

export interface WaitingRoomRequest {
  request_id: string;
  display_name: string;
  invite_code: string;
  requested_role?: SeatRoleId;
  seat_role?: SeatRoleId;
  status: "pending" | "approved" | "rejected" | "kicked" | "banned";
}

export interface LobbySeat {
  seat_id: string;
  display_name: string;
  seat_role?: SeatRoleId;
  role?: SeatRoleId;
  kicked?: boolean;
  banned?: boolean;
  permissions?: {
    can_toggle_campaign_modules?: boolean;
    can_direct_edit_sheet?: boolean;
    spoiler_peek_enabled?: boolean;
  };
}

export interface LobbyStatus {
  connection: {
    tier: string;
    bind_host: string;
    port: number;
    tls_enabled: boolean;
    tunnel_provider: string;
    public_url: string | null;
    require_waiting_room: boolean;
    spectator_cap: number;
    spectator_delay_seconds: number;
  };
  policy: {
    disable_player_facing_rolls: boolean;
    allow_player_sheet_override: boolean;
    pvp_covert_policy: string;
    spectator_can_view_sheets: boolean;
  };
  invites: LobbyInvite[];
  seats: LobbySeat[];
  waiting_room: WaitingRoomRequest[];
  tunnel?: {
    status: string;
    provider: string;
    public_url: string | null;
    pid: number | null;
    error: string | null;
  };
}

export interface GpuCheckResult {
  gpu_report: {
    gpu_names?: string[];
    vram_gb_estimate?: number | null;
    rocm_available?: boolean;
    cuda_available?: boolean;
    recommended_tier?: string;
    recommended_ollama_model?: string;
  };
  allocation_plan: {
    hardware_tier: string;
    default_image_backend: string;
    default_tts_backend: string;
    notes?: string;
  };
}

export interface ModuleStatusItem {
  module_id: string;
  label: string;
  spec_section: string;
  scope: "campaign" | "session" | "player_local";
  state: "dormant" | "available" | "active";
  enabled_requested: boolean;
  missing_primitives: string[];
  missing_modules: string[];
  sub_options: Record<string, string | boolean | number>;
  provides: {
    commands?: string[];
    ui_panels?: string[];
    event_hooks?: string[];
    schema_blocks?: string[];
    studio_editors?: string[];
  };
}

export interface WorldStudioStateView {
  world_id: string;
  world_name: string;
  timepiece_style?: string;
  overlay_version: number;
  default_ontology?: Record<string, unknown>;
  nodes: Array<{
    node_id: string;
    name: string;
    scale: number;
    parent_node_id?: string | null;
    world_z_stratum: string;
    exposure_type: string;
    is_stub: boolean;
    provenance: string;
  }>;
  edges: Array<{
    edge_id: string;
    from_node_id: string;
    to_node_id: string;
    direction_label: string;
    locked: boolean;
    key_item_id?: string | null;
  }>;
  stub_node_ids: string[];
  faction_clocks: Array<{
    clock_id: string;
    faction_id: string;
    label: string;
    segments: number;
    current_value: number;
    completed: boolean;
  }>;
  faction_dispositions?: Record<string, Record<string, string>>;
  floor_count?: number;
  dungeon_floors?: Array<{
    floor_index: number;
    label: string;
    room_ids: string[];
  }>;
}

export interface SessionSnapshot {
  campaign: {
    campaign_id: string;
    name: string;
    ruleset: string;
    recommended_theme?: string | null;
    default_time_of_day?: string | null;
    flow_mode?: string;
    ai_provider: string;
    active_room_id: string;
    active_room_name: string;
    adventure_outcome?: string | null;
    matched_ending?: Record<string, unknown> | null;
  };
  modules?: {
    modules: ModuleStatusItem[];
    active_provides: {
      commands?: string[];
      ui_panels?: string[];
      event_hooks?: string[];
      schema_blocks?: string[];
      studio_editors?: string[];
    };
    pending_overrides: Array<Record<string, unknown>>;
    delegated_seats: string[];
    override_history?: Array<Record<string, unknown>>;
    can_toggle_campaign_modules?: boolean;
  };
  mud: {
    logs: Array<{
      log_id?: string;
      entry_id?: string;
      event_seq?: number;
      seq?: number;
      speaker_name?: string;
      speaker?: string;
      channel?: string;
      text: string;
      language?: string;
      room_id?: string;
      created_at_iso?: string;
      timestamp_label?: string;
    }>;
    current_room: {
      room_id: string;
      name: string;
      description?: string;
    };
    custom_commands: Array<{ command_id: string; verb: string; description?: string }>;
    custom_emotes?: Array<{ emote_id: string; verb: string }>;
    channels: Array<Record<string, unknown>>;
    aliases?: Record<string, string>;
    bookmarks?: Array<{ bookmark_id: string; log_id: string; tag: string; seat_id: string }>;
    last_ambient_cue?: string;
    interactive_reactions_enabled?: boolean;
    pending_reaction?: {
      window_id: string;
      pending_action_id: string;
      actor_id: string;
      target_id?: string | null;
      status: string;
      prompts: Array<{
        target_id: string;
        eligible_reaction_ids: string[];
        responded: boolean;
        chosen_reaction_id?: string | null;
      }>;
    } | null;
    manual_roll_mode?: boolean;
    pending_manual_roll?: {
      action_id: string;
      target_id?: string | null;
      resolution_id?: string | null;
      formula?: string;
      modifier_formula?: string;
      target_formula?: string;
    } | null;
  };
  timepiece: {
    elapsed_world_seconds: number;
    timepiece_style?: string;
    chronology: Record<string, unknown>;
    pending_time_skip: {
      proposal_id: string;
      label: string;
      duration_seconds: number;
      proposer_seat_id?: string;
      status: string;
      votes?: Record<string, string>;
      concurrent_activities?:
        | Array<{
            seat_id?: string;
            entity_id?: string;
            actor?: string;
            activity?: string;
            activity_label?: string;
          }>
        | Record<
            string,
            {
              seat_id?: string;
              entity_id?: string;
              actor?: string;
              activity?: string;
              activity_label?: string;
            }
          >;
    } | null;
  };
  vtt: {
    scene_map: Record<string, unknown>;
    fow_states: Record<string, string>;
    annotations: Array<{
      annotation_id?: string;
      x: number;
      y: number;
      label: string;
      gm_only?: boolean;
    }>;
    aoe_preview: Record<string, unknown>;
    flow_state: Record<string, unknown>;
  };
  character: {
    entity_id: string;
    name: string;
    true_name: string;
    properties: Record<string, number | string | boolean>;
    property_defs?: Array<{
      prop_id: string;
      label: string;
      value_kind: string;
      category?: string;
      formula?: string | null;
    }>;
    pools: Record<string, number>;
    pool_maxes: Record<string, number>;
    pool_defs?: Array<{
      pool_id: string;
      label: string;
      min_value?: number;
      track_segments?: number | null;
    }>;
    conditions: string[];
    tags?: string[];
    active_form_id: string | null;
    available_forms: Array<{
      form_id: string;
      label: string;
      portrait_desc?: string;
      token_desc?: string;
    }>;
    active_disguise: {
      preset_id: string;
      presented_name: string;
    } | null;
    disguise_presets: Array<{
      preset_id: string;
      label: string;
      presented_name: string;
    }>;
    inventory: {
      layering_mode?: string;
      body_locations?: string[];
      attachment_nodes?: string[];
      cosmetic_transmog_enabled?: boolean;
      items?: Record<string, Record<string, unknown>> | Array<Record<string, unknown>>;
      parent_container?: Record<string, string | null>;
      attachments?: Record<string, string>;
      worn_items?: string[];
      transmog_overrides?: Record<string, string>;
      outfit_presets?: Record<string, { preset_id: string; label: string }>;
      slots?: Array<Record<string, unknown>>;
    } | null;
    appearance?: {
      visible_by_location: Record<string, string>;
      concealed_item_ids: string[];
      active_appearance_tags: string[];
      active_climate_tags: string[];
      location_mitigation: Record<string, number>;
    } | null;
    capabilities: Array<{
      action_id: string;
      name?: string;
      label?: string;
      category?: string;
      description?: string;
      pool_costs?: Record<string, string>;
      preparable?: boolean;
      prepared?: boolean;
      unlocked?: boolean;
      lock_reason?: string | null;
      unlock_hint?: string | null;
    }>;
    creation_graph?: Record<string, unknown> | null;
    advancement?: {
      paradigm: string;
      spec: Record<string, unknown>;
      options: Array<Record<string, unknown>>;
      ticked_skills: string[];
      applied_ids: string[];
    } | null;
    pending_character_imports?: Array<{
      import_id: string;
      seat_id: string;
      target_entity_id: string;
      report: {
        character_id: string;
        name: string;
        hash_match: string;
        stripped_quest_items: string[];
      };
    }>;
    reaction_available: boolean;
    reaction_policies: Record<string, string>;
    disable_player_facing_rolls: boolean;
    active_stances?: string[];
    sustained_capabilities?: string[];
    prepared_actions?: string[];
    preparation_limit?: number | null;
    can_edit_sheet?: boolean;
    table_policy?: {
      allow_player_sheet_override: boolean;
      disable_player_facing_rolls: boolean;
    };
    audit_log: Array<{ action: string; detail: string }>;
    portrait_svg: string;
  };
  handouts: {
    handouts: Array<{
      handout_id: string;
      title: string;
      language_id?: string | null;
      language?: string;
      markdown_body?: string;
      body?: string;
      visibility_mode?: string;
      revealed_to_seats?: string[];
      media_sha256?: string;
      media_mime?: string;
      attached_room_id?: string | null;
      attached_entity_id?: string | null;
      attached_quest_id?: string | null;
      allowed_seat_ids?: string[];
    }>;
    journals: Array<{
      entry_id: string;
      tier?: "private_player" | "shared_party" | "gm_only";
      visibility?: "private" | "party" | "gm_only";
      title: string;
      markdown_body?: string;
      body?: string;
    }>;
    codex: Array<{
      entry_id: string;
      title: string;
      category: string;
      discovered_all_party?: boolean;
      discovered?: boolean;
      summary: string;
    }>;
  };
  quests: {
    stages: Array<{ stage_id?: string; title?: string; description?: string; objective?: string; hint?: string }>;
    completed_stages: string[];
    clocks: Record<string, number>;
    deeds_count: number;
    quest_graphs?: Array<Record<string, unknown>>;
    tracked_quest_id?: string | null;
    pending_quest_proposals?: Array<Record<string, unknown>>;
    pending_abandonments?: Array<Record<string, unknown>>;
    discovered_clues?: {
      matrix_id: string;
      title: string;
      discovered_clues: Array<{
        source_id: string;
        kind: string;
        label: string;
        location_id?: string | null;
        revelation_id: string;
      }>;
      revealed_revelations: Array<{
        revelation_id: string;
        title: string;
        secret_summary?: string;
        discovered_count: number;
        total_sources: number;
      }>;
    };
  };
  director?: {
    ai_status: {
      circuit_state?: string;
      status_badge?: string;
      consecutive_failures?: number;
      provider?: string;
      tier?: string;
    };
    provider_config?: {
      tier?: string;
      provider?: string;
      model?: string;
      base_url?: string;
    };
    has_api_key?: boolean;
    ollama_base_url?: string;
    ollama_model?: string;
    pending_llm_jobs?: Array<{
      job_id: string;
      prompt_id?: string;
      label: string;
      scene_id?: string;
      coalesced_count?: number;
      status?: string;
    }>;
    cogm_domains?: Record<string, "off" | "suggest_whisper" | "auto_execute">;
    pending_whispers?: Array<{
      whisper_id: string;
      domain: string;
      seat_id: string;
      summary: string;
      narration_preview: string;
      suggested_action?: string;
      status: string;
    }>;
    pending_roll_prompts?: Array<{
      prompt_id: string;
      actor_id: string;
      action_summary: string;
      matched_action_id?: string | null;
      matched_property_id?: string | null;
      difficulty_target: number;
      stakes_summary: string;
      is_improvised_stunt: boolean;
      suggested_condition_id?: string | null;
      target_entity_id?: string | null;
    }>;
    pending_blunder_warning?: {
      warning_id: string;
      command_raw: string;
      warning_message: string;
      suggested_safer_action?: string;
    } | null;
    gm_preset_id?: string;
    difficulty_config?: {
      preset_id: string;
      encounter_scaling: string;
      roll_fudging_policy: string;
      fudge_rolls: boolean;
      allow_boss_fudging?: boolean;
      hint_policy: string;
      enemy_ruthlessness: string;
      anti_tpk_policy: string;
      anti_tpk_override: boolean;
    };
    blunder_warning_enabled?: boolean;
    last_mercy_decision?: Record<string, unknown> | null;
    hint_stage?: number;
    custom_tables?: Array<{
      table_id: string;
      title: string;
      kind: string;
      entry_count: number;
      entries: Array<{ entry_id: string; text: string; weight: number; tags?: string[] }>;
    }>;
    prompt_templates?: Array<{
      prompt_id: string;
      version: string;
      output_schema_name?: string;
      max_tokens?: number;
      has_override?: boolean;
    }>;
    clue_matrix?: {
      matrix_id: string;
      title: string;
      revelations: Record<
        string,
        {
          revelation_id: string;
          title: string;
          clue_sources: Array<{
            source_id: string;
            kind: string;
            label: string;
            discovered: boolean;
          }>;
        }
      >;
    } | null;
    campaign_plan?: {
      plan_id: string;
      title: string;
      structure_mode: string;
      act_titles?: string[];
      front_threats: Record<
        string,
        {
          front_id: string;
          title: string;
          impending_doom: string;
          clock_id: string;
          segments: number;
          current_value: number;
          resolved: boolean;
        }
      >;
      episodes: Record<
        string,
        {
          episode_id: string;
          title: string;
          current_beat: string;
          turns_elapsed: number;
          target_turns: number;
          scene_cards?: Array<{ scene_id: string; title: string; room_id?: string | null; summary?: string }>;
        }
      >;
    } | null;
  };
  dialogue?: {
    npcs: Array<{
      npc_id: string;
      name: string;
      disposition_tier: string;
      trust: number;
      respect: number;
      fear: number;
      chips: Array<{
        entry_id: string;
        label: string;
        is_rumor: boolean;
        unlocked: boolean;
        lock_reason: string;
        social_action?: string | null;
      }>;
    }>;
  };
  safety: {
    rating?: Record<string, unknown>;
    line_count?: number;
    veil_count?: number;
    xcard_count?: number;
    merged_seat_count?: number;
    lines?: string[];
    veils?: string[];
    seat_lines?: string[];
    seat_veils?: string[];
    active_xcard_pause?: {
      xcard_id: string;
      mode: string;
      anonymous: boolean;
      paused: boolean;
      rewound_to_seq?: number | null;
      fade_text?: string;
    } | null;
    accessibility?: Record<string, unknown>;
  };
  media: {
    scene_card_svg: string;
    heraldry_svgs?: Record<string, string>;
    gpu_plan: Record<string, unknown>;
    gpu_inventory?: Record<string, unknown>;
    audio_cue: Record<string, unknown>;
    tts_backend?: string;
    silent_subtitles?: boolean;
    bus_prefs?: Record<string, { muted?: boolean; volume?: number }>;
    last_tts?: {
      backend_used: string;
      active_speaker_ids: string[];
      audio_cues: Array<Record<string, unknown>>;
      segments: Array<{
        speaker_id: string;
        text: string;
        is_dialogue: boolean;
        tone?: string | null;
      }>;
      safety_blocked: boolean;
    } | null;
    cache_stats?: {
      asset_count: number;
      bytes_written: number;
      cost_spent_usd: number;
      portrait_sha256?: string;
      scene_card_sha256?: string;
    };
  };
  multiplayer?: {
    seat_entity_id?: string;
    spectator_buffering?: boolean;
    spectator_delay_seconds?: number;
    spectator_pending_frames?: number;
    split_party_rooms?: Record<
      string,
      { room_id: string; entity_ids: string[]; seat_ids: string[]; log_count: number }
    >;
    handoffs?: Array<Record<string, unknown>>;
  };
  studios: {
    gm_access?: boolean;
    ruleset_id: string;
    ruleset_name: string;
    compendium_count: number;
    custom_commands_count: number;
    custom_emotes_count: number;
    custom_commands?: Array<{
      command_id?: string;
      verb: string;
      description?: string;
      pipeline?: Record<string, unknown>;
    }>;
    custom_emotes?: Array<{
      emote_id?: string;
      verb: string;
      no_target_room?: string;
    }>;
    world_nodes: Array<{
      node_id: string;
      name: string;
      scale?: number;
      z_stratum?: string;
      world_z_stratum?: string;
      floor_index?: number;
      exits?: string[];
      description?: string;
    }>;
    overlay_version: number;
    npcs?: Array<{ npc_id: string; name: string }>;
    world_state?: WorldStudioStateView;
  };
  comms?: {
    channels: Array<{ id: string; label: string; frequency_or_address?: string }>;
    languages: Array<{ id: string; label: string }>;
  };
  timeline?: {
    active_branch_id: string;
    branches?: Array<{ branch_id: string; label: string; head_event_seq: number }>;
    recovery_report?: { verified: boolean; repaired: boolean; detail: string } | null;
  };
  lifecycle?: {
    sessions?: Array<{ session_id: string; phase: string }>;
    interrupted_sessions?: Array<{ session_id: string; phase: string }>;
    reports?: Array<{ session_id: string; checkpoint_id: string }>;
    last_wrap_up_recap?: string;
  };
  usage?: {
    summary?: {
      total_calls: number;
      total_prompt_tokens: number;
      total_completion_tokens: number;
      total_cost_usd: number;
    } | null;
    budget?: Record<string, unknown>;
  };
  filtered_seat_view: {
    seat_id: string;
    seat_role: SeatRoleId;
    spoiler_shielded: boolean;
  };
}

export interface SidecarStartOptions {
  launchMode: "solo" | "host_multiplayer";
  dataDir?: string;
  host?: string;
  port?: number;
  serverMode?: ServerMode;
  aiProvider?: string;
  campaign?: string;
  ruleset?: string;
}

export interface SidecarStatus {
  running: boolean;
  url: string | null;
  bindHost: string | null;
  port: number | null;
  adminToken: string | null;
  pid: number | null;
  launchMode: string | null;
  serverMode: string | null;
  aiProvider: string | null;
  dataDir: string | null;
  logs: string[];
}

export interface FileDialogFilter {
  name: string;
  extensions: string[];
}

export interface ElectronDesktopBridge {
  shellKind: "electron";
  platform: string;
  sidecar?: {
    start: (options: SidecarStartOptions) => Promise<SidecarStatus>;
    stop: () => Promise<{ running: boolean; logs: string[] }>;
    status: () => Promise<SidecarStatus>;
  };
  secrets?: {
    set: (key: string, value: string) => Promise<{ key: string; stored: boolean }>;
    get: (key: string) => Promise<string | null>;
    delete: (key: string) => Promise<boolean>;
    list: () => Promise<string[]>;
  };
  pickDirectory?: () => Promise<string | null>;
  pickFile?: (filters?: FileDialogFilter[]) => Promise<string | null>;
  printToPDF?: (options?: {
    defaultFilename?: string;
    returnBase64?: boolean;
  }) => Promise<{ saved: boolean; path?: string | null; base64?: string }>;
  openCaptchaWindow?: (url: string) => Promise<{ html: string; url: string }>;
}

declare global {
  interface Window {
    meddahDesktop?: ElectronDesktopBridge;
  }
}
