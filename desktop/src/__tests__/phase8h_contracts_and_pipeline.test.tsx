import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { App } from "../App.tsx";
import { HandoutsDrawer } from "../features/handouts/HandoutsDrawer.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { CampaignSetupWizard } from "../features/onboarding/CampaignSetupWizard.tsx";
import { MediaAudioBar } from "../features/workspace/MediaAudioBar.tsx";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("PR 8H Frontend Contracts, Empty-State Hydration & Epilogue Wiring", () => {
  it("hydrates MediaAudioBar from snapshot media prefs and invokes synthesize_tts RPC", async () => {
    const onCallRpc = vi.fn(async () => ({
      backend_used: "retro_mud_blip",
      segments: [{ speaker_id: "narrator", text: "Echoes stir below.", is_dialogue: false }],
    })) as unknown as <T = Record<string, unknown>>(
      method: string,
      params?: Record<string, unknown>,
    ) => Promise<T>;

    render(
      <MediaAudioBar
        seatRole="gm"
        media={{
          scene_card_svg: "",
          gpu_plan: { hardware_tier: "tier_a" },
          audio_cue: { mood: "mystery" },
          tts_backend: "silent_subtitle",
          silent_subtitles: true,
          bus_prefs: { music: { muted: true } },
          last_tts: null,
        }}
        onCallRpc={onCallRpc}
      />,
    );

    const ttsSelect = screen.getByLabelText("TTS Mode") as HTMLSelectElement;
    expect(ttsSelect.value).toBe("silent_subtitle");
    expect(screen.getByRole("button", { name: "Unmute Audio" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Unmute Audio" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("media.action", {
        action: "set_audio_bus",
        bus: "music",
        muted: false,
      });
    });

    fireEvent.click(screen.getByRole("button", { name: "Play Narration" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith(
        "media.action",
        expect.objectContaining({ action: "synthesize_tts" }),
      );
    });
  });

  it("renders HandoutsDrawer empty live arrays without leaking hardcoded mock samples", () => {
    render(
      <AccessibilityProvider>
        <HandoutsDrawer
          open={true}
          onClose={() => undefined}
          seatRole="player"
          liveHandouts={{ handouts: [], journals: [], codex: [] }}
        />
      </AccessibilityProvider>,
    );

    expect(screen.queryByText(/Ciphered Tablet/i)).toBeNull();
    expect(screen.queryByText(/Personal Observation/i)).toBeNull();
  });

  it("renders FTS5 speaker_name/created_at_iso and toggles remove_bookmark in MudTerminal", async () => {
    const onHandoutAction = vi.fn(async (action: string) => {
      if (action === "search_chronicle") {
        return {
          entries: [
            {
              log_id: "fts_1",
              speaker_name: "Archivist",
              created_at_iso: "2026-12-20T12:00:00Z",
              channel: "ic_narrative",
              text: "The brass key rests inside the satchel.",
            },
          ],
        };
      }
      return {};
    });

    render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[
            {
              id: "log_saved",
              seq: 1,
              channel: "ic",
              speaker: "Narrator",
              text: "Torchlight flickers.",
              language: "Common",
              roomId: "entry",
              bookmarked: true,
              timestampLabel: "12:00",
            },
          ]}
          hotbarSlots={[]}
          timeSkip={null}
          serverBookmarks={[
            { bookmark_id: "bm_1", log_id: "log_saved", tag: "highlight", seat_id: "seat_host" },
          ]}
          onHandoutAction={onHandoutAction}
          onSubmitCommand={() => undefined}
          onToggleBookmark={() => undefined}
          onVoteTimeSkip={() => undefined}
          onScheduleConcurrent={() => undefined}
        />
      </AccessibilityProvider>,
    );

    fireEvent.change(screen.getByLabelText("Search Log"), { target: { value: "brass" } });
    fireEvent.click(screen.getByRole("button", { name: "Search FTS5 Chronicle" }));

    await waitFor(() => {
      expect(screen.getByText(/Archivist/)).toBeTruthy();
      expect(screen.getByText(/2026-12-20T12:00:00Z/)).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText("Search Log"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Bookmark entry from Narrator" }));
    await waitFor(() => {
      expect(onHandoutAction).toHaveBeenCalledWith("remove_bookmark", { log_id: "log_saved" });
    });
  });

  it("reads vram_gb_estimate and recommended_ollama_model in CampaignSetupWizard", () => {
    render(
      <AccessibilityProvider>
        <CampaignSetupWizard
          open={true}
          onClose={() => undefined}
          onComplete={() => undefined}
          isConnected={true}
          gpuInfo={{
            gpu_report: {
              vram_gb_estimate: 12,
              recommended_ollama_model: "qwen2.5:7b",
            },
            allocation_plan: {
              hardware_tier: "tier_b",
              default_image_backend: "svg",
              default_tts_backend: "retro_mud_blip",
            },
          }}
        />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: /Next/i }));
    expect(screen.getByText(/qwen2\.5:7b/i)).toBeTruthy();
  });

  it("renders Adventure Epilogue banner when snapshot campaign reports victory + matched_ending", async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(JSON.stringify({ status: "ok", mode: "table", ai_provider: "none" }), {
          status: 200,
        });
      }
      if (url.endsWith("/api/rpc")) {
        const body = JSON.parse(String(init?.body ?? "{}")) as { method: string };
        if (body.method === "mud.attach_info") {
          return new Response(JSON.stringify({ ok: true, result: { active_campaign_id: "camp_1" } }));
        }
        if (body.method === "campaign.list" || body.method === "ruleset.list") {
          return new Response(JSON.stringify({ ok: true, result: [] }));
        }
        if (body.method === "lobby.status") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: { connection: {}, policy: {}, seats: [], invites: [], waiting_room: [] },
            }),
          );
        }
        if (body.method === "system.gpu_check") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: { gpu_report: {}, allocation_plan: { hardware_tier: "tier_a" } },
            }),
          );
        }
        if (body.method === "session.snapshot") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                campaign: {
                  campaign_id: "camp_1",
                  name: "Clockwork Vault",
                  ruleset: "test_rs",
                  ai_provider: "none",
                  active_room_id: "entry",
                  active_room_name: "Entry Hall",
                  adventure_outcome: "victory",
                  matched_ending: {
                    ending_id: "clean_victory",
                    title: "Vault Secured",
                    epilogue: "The scroll is safely archived.",
                  },
                },
                mud: { logs: [], current_room: { room_id: "entry", name: "Entry Hall", exits: {} } },
                timepiece: { elapsed_world_seconds: 60, pending_time_skip: null },
                vtt: { scene_map: {}, fow_states: {}, annotations: [], flow_state: {} },
                character: {
                  entity_id: "pc_lead",
                  name: "Rowan",
                  properties: {},
                  property_defs: [],
                  pools: {},
                  pool_maxes: {},
                  pool_defs: [],
                  conditions: [],
                  tags: [],
                  capabilities: [],
                },
                handouts: { handouts: [], journals: [], codex: [] },
                quests: { stages: [], completed_stages: [], clocks: {} },
                safety: { lines: [], veils: [], active_xcard_pause: null },
                media: { scene_card_svg: "", gpu_plan: {}, audio_cue: {} },
                studios: {
                  ruleset_id: "test_rs",
                  ruleset_name: "Test RS",
                  compendium_count: 0,
                  custom_commands_count: 0,
                  custom_emotes_count: 0,
                  world_nodes: [],
                  overlay_version: 0,
                  npcs: [],
                },
              },
            }),
          );
        }
      }
      return origFetch(input, init);
    }) as typeof fetch;

    try {
      render(<App />);
      fireEvent.click(screen.getByRole("button", { name: /library & server/i }));
      fireEvent.click(screen.getByRole("button", { name: /connect with token/i }));

      await waitFor(() => {
        expect(screen.getByRole("button", { name: /play table/i })).toBeTruthy();
      });
      fireEvent.click(screen.getByRole("button", { name: /play table/i }));

      await waitFor(() => {
        expect(screen.getByRole("region", { name: "Adventure Epilogue" })).toBeTruthy();
        expect(screen.getByText("Vault Secured")).toBeTruthy();
        expect(screen.getByText("The scroll is safely archived.")).toBeTruthy();
      });
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
