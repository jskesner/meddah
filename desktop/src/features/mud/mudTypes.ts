export type MudChannelFilter = "all" | "ic" | "combat" | "comms" | "ooc" | "bookmarks";
export type MudEntryChannel = "ic" | "combat" | "comms" | "ooc";
export type CommsChannelId = string;

export interface MudLogEntry {
  id: string;
  seq: number;
  channel: MudEntryChannel;
  speaker: string;
  text: string;
  language?: string;
  roomId: string;
  bookmarked: boolean;
  bookmarkTag?: string;
  timestampLabel: string;
  rollBreakdown?: string;
  prosody?: "whisper" | "shout" | "normal";
}

export interface HotbarSlot {
  slotNumber: number;
  label: string;
  command: string;
  costLabel?: string;
}

export type TimeSkipVote = "approve" | "hold_act_first" | "keep_exploring";

export interface ConcurrentActivityEntry {
  actor: string;
  activity: string;
}

export interface TimeSkipProposalState {
  proposalId: string;
  label: string;
  durationSeconds: number;
  proposer: string;
  status: "pending" | "committed" | "held" | "exploring";
  votes: Record<string, TimeSkipVote>;
  concurrentActivities: ConcurrentActivityEntry[];
}

export type ChronicleFormat = "markdown" | "html" | "jsonl" | "pdf";
export type ChronicleMode = "clean_narrative" | "full_transcript";
