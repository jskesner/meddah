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
  ruleset_hash: string;
  description: string;
  created_order?: number;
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
  seat_role: SeatRoleId;
  status: "pending" | "approved" | "rejected";
}

export interface LobbySeat {
  seat_id: string;
  display_name: string;
  role: SeatRoleId;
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
}

export interface GpuCheckResult {
  gpu_report: {
    gpu_names?: string[];
    vram_gb_estimate?: number | null;
    rocm_available?: boolean;
    cuda_available?: boolean;
    recommended_tier?: string;
  };
  allocation_plan: {
    hardware_tier: string;
    default_image_backend: string;
    default_tts_backend: string;
    notes?: string;
  };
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
  };
  mud: {
    logs: Array<{
      entry_id?: string;
      seq?: number;
      speaker?: string;
      channel?: string;
      text: string;
      language?: string;
      room_id?: string;
      timestamp_label?: string;
    }>;
    current_room: {
      room_id: string;
      name: string;
      description?: string;
    };
    custom_commands: Array<{ command_id: string; verb: string; description?: string }>;
    channels: Array<Record<string, unknown>>;
  };
  timepiece: {
    elapsed_world_seconds: number;
    chronology: Record<string, unknown>;
    pending_time_skip: {
      proposal_id: string;
      label: string;
      duration_seconds: number;
      proposer_seat_id?: string;
      status: string;
      votes?: Record<string, string>;
      concurrent_activities?: Array<{ seat_id?: string; actor?: string; activity: string }>;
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
    pools: Record<string, number>;
    pool_maxes: Record<string, number>;
    conditions: string[];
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
      slots?: Array<Record<string, unknown>>;
      items?: Array<Record<string, unknown>>;
    } | null;
    capabilities: Array<{
      action_id: string;
      name: string;
      category?: string;
      description?: string;
    }>;
    reaction_available: boolean;
    reaction_policies: Record<string, string>;
    disable_player_facing_rolls: boolean;
    audit_log: Array<{ action: string; detail: string }>;
    portrait_svg: string;
  };
  handouts: {
    handouts: Array<{
      handout_id: string;
      title: string;
      language?: string;
      body: string;
      revealed_to_seats?: string[];
    }>;
    journals: Array<{
      entry_id: string;
      visibility: "private" | "party" | "gm_only";
      title: string;
      body: string;
    }>;
    codex: Array<{
      entry_id: string;
      title: string;
      category: string;
      discovered?: boolean;
      summary: string;
    }>;
  };
  quests: {
    stages: Array<{ stage_id?: string; title?: string; description?: string }>;
    completed_stages: string[];
    clocks: Record<string, number>;
    deeds_count: number;
  };
  safety: {
    rating?: Record<string, unknown>;
    line_count?: number;
    veil_count?: number;
    xcard_count?: number;
    accessibility?: Record<string, unknown>;
  };
  media: {
    scene_card_svg: string;
    gpu_plan: Record<string, unknown>;
    audio_cue: Record<string, unknown>;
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
  };
  comms?: {
    channels: Array<{ id: string; label: string; frequency_or_address?: string }>;
    languages: Array<{ id: string; label: string }>;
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
  pickDirectory?: () => Promise<string | null>;
  pickFile?: (filters?: FileDialogFilter[]) => Promise<string | null>;
}

declare global {
  interface Window {
    meddahDesktop?: ElectronDesktopBridge;
  }
}
