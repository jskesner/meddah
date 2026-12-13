export type WorkspacePresetId =
  | "balanced_split"
  | "mud_reader_focus"
  | "tactical_vtt_focus"
  | "gm_dual_pane";

export const WORKSPACE_PRESETS: readonly {
  id: WorkspacePresetId;
  label: string;
  description: string;
}[] = [
  { id: "balanced_split", label: "Balanced Split", description: "MUD terminal + side telemetry" },
  { id: "mud_reader_focus", label: "MUD Reader Focus", description: "Expanded narrative pane" },
  { id: "tactical_vtt_focus", label: "Tactical VTT Focus", description: "Emphasizes spatial canvas" },
  { id: "gm_dual_pane", label: "GM Dual-Pane Director", description: "Director dock + dual log" },
];

export interface KeybindingEntry {
  actionId: string;
  label: string;
  shortcut: string;
}

export const DEFAULT_KEYBINDINGS: readonly KeybindingEntry[] = [
  { actionId: "focus_mud", label: "Focus MUD Command Input", shortcut: "/" },
  { actionId: "cycle_channel", label: "Cycle Comms Channel", shortcut: "Alt+C" },
  { actionId: "open_search", label: "Search Chronicle & Logs", shortcut: "Ctrl+F" },
  { actionId: "open_handouts", label: "Open Handouts & Codex", shortcut: "Ctrl+J" },
  { actionId: "open_onboarding", label: "Open Campaign Setup Wizard", shortcut: "Ctrl+N" },
  { actionId: "trigger_xcard", label: "X-Card Safety Pause", shortcut: "Alt+X" },
  { actionId: "hotbar_1", label: "Trigger Hotbar Slot 1", shortcut: "1" },
];

export function detectKeybindingConflicts(
  bindings: readonly KeybindingEntry[],
): Record<string, string[]> {
  const grouped: Record<string, string[]> = {};
  for (const b of bindings) {
    const norm = b.shortcut.trim().toLowerCase();
    if (!norm) continue;
    grouped[norm] = [...(grouped[norm] ?? []), b.actionId];
  }
  const conflicts: Record<string, string[]> = {};
  for (const [key, ids] of Object.entries(grouped)) {
    if (ids.length >= 2) {
      conflicts[key] = ids;
    }
  }
  return conflicts;
}
