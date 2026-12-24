export interface EditableExitGate {
  required_item_id?: string | null;
  required_flag?: string | null;
  locked_description: string;
  unlock_description: string;
}

export interface EditableProp {
  prop_id: string;
  name: string;
  short_description: string;
  examine_text: string;
  search_text?: string;
  check_action_id?: string | null;
  success_tier_ids?: string[];
  reveals_item_id?: string | null;
  grants_flag?: string | null;
  one_time?: boolean;
}

export interface EditableVttMap {
  scene_id: string;
  room_id: string;
  floor_id: string;
  scale: {
    topology: "square" | "hex_pointy" | "hex_flat" | "gridless_euclidean";
    diagonal_metric?: "chebyshev" | "alternating_diagonal" | "manhattan" | "euclidean";
    cell_distance?: number;
    distance_unit?: string;
    scale_preset?: "skirmish" | "battlefield" | "fleet" | "abstract_zones";
    width_cells: number;
    height_cells: number;
  };
  cell_elevations?: Record<string, number>;
  difficult_cells?: string[];
  walls: Array<{
    wall_id: string;
    x1: number;
    y1: number;
    x2: number;
    y2: number;
    movement_block?: "none" | "normal" | "ethereal";
    sight_block?: "none" | "normal" | "one_way" | "terrain_ledge";
    light_block?: boolean;
    z_bottom?: number;
    z_top?: number;
    door_state?: "none" | "open" | "closed" | "locked";
    cover_grade?: "none" | "half" | "three_quarters" | "total";
  }>;
  lights: Array<{
    light_id: string;
    x: number;
    y: number;
    z?: number;
    bright_radius_cells: number;
    dim_radius_cells: number;
    color_tint?: string;
    enabled?: boolean;
  }>;
}

export interface EditableRoom {
  room_id: string;
  name: string;
  description: string;
  floor_index: number;
  z_stratum: string;
  exposure_type: string;
  ambient_entry_text?: string;
  entry_hazard_action_id?: string | null;
  exits: Record<string, string>;
  exit_gates: Record<string, EditableExitGate>;
  props: EditableProp[];
  npc_ids?: string[];
  vtt_map?: EditableVttMap | null;
}

export interface EditableItem {
  item_id: string;
  name: string;
  description: string;
  room_id?: string | null;
  hidden?: boolean;
  consumable?: boolean;
  attachable_nodes?: string[];
  wearable_layer?: string | null;
  item_stats?: Record<string, string | number | boolean>;
  weight?: number;
}

export interface EditableDialogueTopic {
  topic_id: string;
  keywords: string[];
  min_disposition_tier: "hostile" | "guarded" | "neutral" | "friendly" | "trusted";
  required_flag?: string | null;
  grants_flag?: string | null;
  gives_item_id?: string | null;
  response: string;
}

export interface EditableNpc {
  entity_id: string;
  name: string;
  room_id: string;
  role: "companion" | "neutral" | "hostile" | "boss";
  description: string;
  greeting: string;
  archetype_id?: string | null;
  stat_offset?: number;
  pool_overrides?: Record<string, number>;
  combat_action_id?: string | null;
  counter_action_id?: string | null;
  retaliates_on_attack?: boolean;
  carried_item_ids?: string[];
  safety_tags?: string[];
  topics: EditableDialogueTopic[];
}

export interface EditableQuestStage {
  stage_id: string;
  title: string;
  player_summary?: string;
  next_stage_id?: string | null;
  fail_forward_stage_id?: string | null;
  objectives: Array<{
    objective_id: string;
    description: string;
    trigger_kind: "kill" | "item" | "room" | "clock" | "rp_milestone";
    trigger_target: string;
    target_poi_node_id?: string | null;
    branch_next_stage_id?: string | null;
  }>;
}

export interface EditableQuestGraph {
  quest_id: string;
  title: string;
  current_stage_id: string;
  stages: Record<string, EditableQuestStage>;
}

export interface EditableClueSource {
  source_id: string;
  kind: "npc_dialogue" | "room_prop" | "handout" | "item" | "rumor";
  label: string;
  target_id?: string | null;
  grants_flag?: string | null;
}

export interface EditableRevelation {
  revelation_id: string;
  title: string;
  grants_flag?: string | null;
  clue_sources: EditableClueSource[];
}

export interface EditableAdventureDoc {
  module_id: string;
  title: string;
  subtitle: string;
  ruleset_id: string;
  opening_briefing: string[];
  victory_epilogue: string[];
  defeat_epilogue: string[];
  defeat_pool_id?: string | null;
  start_room_id: string;
  flow_mode: "freeform" | "round_initiative" | "popcorn_spotlight";
  campaign_structure_mode: "serialized_acts" | "episodic_series" | "open_sandbox_west_marches";
  pc_name?: string | null;
  pc_archetype_id?: string | null;
  pc_background: string;
  pc_motivation: string;
  pc_biography: string;
  starter_item_ids: string[];
  rooms: EditableRoom[];
  npcs: EditableNpc[];
  items: EditableItem[];
  quest_graphs: EditableQuestGraph[];
  clue_matrix: {
    matrix_id: string;
    title: string;
    revelations: Record<string, EditableRevelation>;
  } | null;
  fronts: Array<{
    front_id: string;
    title: string;
    segments: number;
    impending_doom: string;
  }>;
  episodes: Array<{
    episode_id: string;
    title: string;
    target_turns: number;
  }>;
  handouts: Array<{
    handout_id: string;
    title: string;
    markdown_body: string;
    language_id?: string;
    discovered_all_party?: boolean;
  }>;
  languages: Array<{
    language_id: string;
    label: string;
    script_family?: string;
  }>;
  comms_channels: Array<{
    preset_id: string;
    label: string;
    frequency_or_address: string;
  }>;
  endings: Array<{
    ending_id: string;
    title: string;
    required_flags: string[];
    epilogue: string;
  }>;
}

export function createBlankAdventure(rulesetId: string): EditableAdventureDoc {
  return {
    module_id: "custom_adventure",
    title: "Untitled Adventure",
    subtitle: "User-Authored Module",
    ruleset_id: rulesetId || "generic_ruleset",
    opening_briefing: ["Your expedition begins at the threshold of an uncharted site."],
    victory_epilogue: ["You completed the adventure objective."],
    defeat_epilogue: ["The expedition has fallen."],
    defeat_pool_id: null,
    start_room_id: "starting_chamber",
    flow_mode: "round_initiative",
    campaign_structure_mode: "serialized_acts",
    pc_name: "",
    pc_archetype_id: null,
    pc_background: "",
    pc_motivation: "",
    pc_biography: "",
    starter_item_ids: [],
    rooms: [
      {
        room_id: "starting_chamber",
        name: "Starting Chamber",
        description: "A stone entry chamber with exits leading further inside.",
        floor_index: 0,
        z_stratum: "Z0",
        exposure_type: "outdoor",
        ambient_entry_text: "",
        entry_hazard_action_id: null,
        exits: {},
        exit_gates: {},
        props: [],
        npc_ids: [],
        vtt_map: null,
      },
    ],
    npcs: [],
    items: [],
    quest_graphs: [],
    clue_matrix: {
      matrix_id: "main_matrix",
      title: "Investigation Matrix",
      revelations: {},
    },
    fronts: [],
    episodes: [],
    handouts: [],
    languages: [],
    comms_channels: [],
    endings: [],
  };
}
