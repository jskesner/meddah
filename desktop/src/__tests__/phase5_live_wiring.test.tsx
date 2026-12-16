import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { MediaAudioBar } from "../features/workspace/MediaAudioBar.tsx";
import { SafetyContractDrawer } from "../features/workspace/SafetyContractDrawer.tsx";
import { XCardPauseModal } from "../features/workspace/XCardPauseModal.tsx";
import { MeddahApiClient } from "../services/meddahClient.ts";
import type { SessionSnapshot } from "../services/types.ts";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

function buildCharSnapshot(): NonNullable<SessionSnapshot["character"]> {
  return {
    entity_id: "pc_lead",
    name: "Rowan",
    true_name: "Rowan",
    properties: { might: 14 },
    pools: { hp: 12 },
    pool_maxes: { hp: 14 },
    conditions: [],
    tags: [],
    active_form_id: null,
    available_forms: [],
    active_disguise: null,
    disguise_presets: [],
    inventory: { items: [], body_locations: [], attachment_nodes: [] },
    appearance: null,
    capabilities: [],
    advancement: {
      paradigm: "xp_store",
      spec: {},
      options: [],
      ticked_skills: [],
      applied_ids: [],
    },
    reaction_available: true,
    reaction_policies: {},
    disable_player_facing_rolls: false,
    audit_log: [],
    portrait_svg:
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><circle cx="64" cy="64" r="40"/></svg>',
  };
}

describe("Phase 5 Live Wiring: WS Push, Portrait SVG, Safety Contract, X-Card & Audio/Media", () => {
  it("renders CharacterWorkspace SVG portrait from snapshot.character.portrait_svg with 0 WCAG violations", async () => {
    const { container } = render(
      <AccessibilityProvider>
        <CharacterWorkspace liveCharacter={buildCharSnapshot()} seatRole="gm" />
      </AccessibilityProvider>,
    );

    const img = screen.getByRole("img", { name: /Portrait of/i });
    expect(img.getAttribute("src")).toContain("data:image/svg+xml;utf8,");
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("submits anonymous Lines & Veils + rating axes via SafetyContractDrawer with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const safetyCalls: Array<{ action: string; params?: Record<string, unknown> }> = [];
    const onSafetyAction = vi.fn(async (action: string, params?: Record<string, unknown>) => {
      safetyCalls.push({ action, params });
      return { merged_seat_count: 2, line_count: 2, veil_count: 1 };
    });

    const { container } = render(
      <SafetyContractDrawer
        open={true}
        safety={{
          rating: { preset: "teen", combat_gore: 1, horror_dread: 1 },
          line_count: 1,
          veil_count: 0,
          merged_seat_count: 1,
          lines: ["spiders"],
          veils: [],
        }}
        onSafetyAction={onSafetyAction}
        onRefreshSnapshot={vi.fn(async () => undefined)}
        onClose={vi.fn()}
      />,
    );

    const linesInput = screen.getByLabelText(/Hard Lines/i);
    await user.clear(linesInput);
    await user.type(linesInput, "spiders, body_horror");

    const veilsInput = screen.getByLabelText(/Veils \(Fade to Black/i);
    await user.clear(veilsInput);
    await user.type(veilsInput, "torture");

    await user.click(screen.getByRole("button", { name: "Submit Anonymous Safety Preferences" }));
    expect(safetyCalls.some((c) => c.action === "update_contract")).toBe(true);
    const updateCall = safetyCalls.find((c) => c.action === "update_contract");
    expect(updateCall?.params?.lines).toEqual(["spiders", "body_horror"]);
    expect(updateCall?.params?.veils).toEqual(["torture"]);
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("renders XCardPauseModal when paused and dispatches GM resolve_xcard rewind with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const onSafetyAction = vi.fn(async () => ({ paused: false }));

    const { container } = render(
      <XCardPauseModal
        safety={{
          active_xcard_pause: {
            xcard_id: "xcard_000001",
            mode: "pause_and_rewrite",
            anonymous: true,
            paused: true,
            rewound_to_seq: 4,
          },
        }}
        seatRole="gm"
        onSafetyAction={onSafetyAction}
        onRefreshSnapshot={vi.fn(async () => undefined)}
      />,
    );

    expect(screen.getByRole("alertdialog", { name: "X-Card Safety Pause" })).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Rewind Beat & Resume" }));
    expect(onSafetyAction).toHaveBeenCalledWith("resolve_xcard", { rewind: true, rewind_beats: 1 });
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("operates MediaAudioBar TTS mode, playback & GM mood controls with 0 WCAG violations", async () => {
    const user = userEvent.setup();
    const onCallRpc = vi.fn(async () => ({}));

    const { container } = render(
      <MediaAudioBar
        media={{
          scene_card_svg: "",
          gpu_plan: { hardware_tier: "tier_b", default_tts_backend: "piper_cpu" },
          audio_cue: { mood: "exploration" },
          last_tts: {
            backend_used: "retro_mud_blip",
            active_speaker_ids: ["narrator"],
            audio_cues: [{ kind: "retro_mud_blip", frequency_hz: 320 }],
            segments: [{ speaker_id: "narrator", text: "The brass gate hums.", is_dialogue: false }],
            safety_blocked: false,
          },
          cache_stats: { asset_count: 3, bytes_written: 1024, cost_spent_usd: 0 },
        }}
        seatRole="gm"
        onCallRpc={onCallRpc as unknown as <T = Record<string, unknown>>(method: string, params?: Record<string, unknown>) => Promise<T>}
        onRefreshSnapshot={vi.fn(async () => undefined)}
      />,
    );

    await user.selectOptions(screen.getByLabelText("TTS Mode"), "silent_subtitle");
    expect(onCallRpc).toHaveBeenCalledWith("media.action", {
      action: "set_tts_mode",
      backend: "silent_subtitle",
      silent_subtitles: true,
    });

    await user.selectOptions(screen.getByLabelText("GM Audio Mood"), "combat_boss");
    expect(onCallRpc).toHaveBeenCalledWith("media.action", {
      action: "transition_mood",
      mood: "combat_boss",
    });

    await user.click(screen.getByRole("button", { name: "Play Narration" }));
    expect(screen.getByRole("status").textContent).toContain("The brass gate hums.");
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("dispatches snapshot_updated and xcard_paused WebSocket push frames in MeddahApiClient", () => {
    class FakeWebSocket {
      onopen: (() => void) | null = null;
      onmessage: ((evt: { data: string }) => void) | null = null;
      onerror: (() => void) | null = null;
      onclose: (() => void) | null = null;
      close() {}
    }

    const origWs = globalThis.WebSocket;
    globalThis.WebSocket = FakeWebSocket as unknown as typeof WebSocket;
    try {
      const client = new MeddahApiClient("http://127.0.0.1:8765", "tok_123");
      const onSnapshotUpdated = vi.fn();
      const onSafetyAlert = vi.fn();
      const ws = client.openMudSocket({
        onTurn: vi.fn(),
        onSnapshotUpdated,
        onSafetyAlert,
      }) as unknown as FakeWebSocket;

      ws.onmessage?.({ data: JSON.stringify({ type: "snapshot_updated", method: "vtt.action" }) });
      ws.onmessage?.({ data: JSON.stringify({ type: "xcard_paused", room_id: null }) });

      expect(onSnapshotUpdated).toHaveBeenCalledWith({
        type: "snapshot_updated",
        method: "vtt.action",
      });
      expect(onSafetyAlert).toHaveBeenCalledWith({
        type: "xcard_paused",
        room_id: null,
      });
    } finally {
      globalThis.WebSocket = origWs;
    }
  });
});
