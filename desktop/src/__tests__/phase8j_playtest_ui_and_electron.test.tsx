import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { AdvancementDrawer } from "../features/character/AdvancementDrawer.tsx";
import { HandoutsDrawer } from "../features/handouts/HandoutsDrawer.tsx";
import { LibraryAndServerHub } from "../features/hub/LibraryAndServerHub.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import { MediaAudioBar } from "../features/workspace/MediaAudioBar.tsx";
import { MeddahSessionProvider, useMeddahSession } from "../services/MeddahSessionContext.tsx";
import type { SessionSnapshot } from "../services/types.ts";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("PR 8J Playtest VTT CSP, Electron Packaging, MUD & UI Wiring", () => {
  it("shows empty state in AdvancementDrawer when live options are empty and hides Ashfall toggle when liveHandouts is set", () => {
    const { rerender } = render(
      <AdvancementDrawer
        open
        level={1}
        xp={0}
        advancements={[
          {
            id: "adv_mock",
            name: "Mock Rowan Boon",
            kind: "feat",
            xpCost: 50,
            prerequisite: "None",
            summary: "Should not leak when live",
            applied: false,
          },
        ]}
        liveAdvancement={{
          paradigm: "milestone",
          options: [],
          ticked_skills: [],
          applied_ids: [],
        }}
        onCommitAdvancement={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(screen.getByText(/No eligible advancements available yet/i)).toBeTruthy();
    expect(screen.queryByText(/Mock Rowan Boon/i)).toBeNull();

    rerender(
      <AccessibilityProvider>
        <HandoutsDrawer
          open
          seatRole="gm"
          liveHandouts={{ handouts: [], journals: [], codex: [] }}
          onClose={() => undefined}
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByLabelText(/High Ashfall Cipher/i)).toBeNull();
  });

  it("reads res.tts.segments in MediaAudioBar and handles hotbar channel + PDF base64 + stunt outcome in MudTerminal", async () => {
    const rpcMock = vi.fn(async () => ({
      tts: { segments: [{ text: "Rain taps against the brass skylight." }] },
    }));
    const mediaPayload: SessionSnapshot["media"] = {
      scene_card_svg: "",
      gpu_plan: { hardware_tier: "tier_a" },
      audio_cue: { mood: "calm" },
      tts_backend: "silent_subtitle",
    };
    render(
      <MediaAudioBar
        media={mediaPayload}
        seatRole="player"
        onCallRpc={
          rpcMock as unknown as <T = Record<string, unknown>>(
            method: string,
            params?: Record<string, unknown>,
          ) => Promise<T>
        }
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Play Narration" }));
    await waitFor(() => {
      expect(screen.getByText(/Rain taps against the brass skylight/i)).toBeTruthy();
    });

    const submitted: Array<{ cmd: string; ch: string; lang: string }> = [];
    const onDirectorAction = vi.fn(async () => ({
      outcome: {
        success: true,
        roll_breakdown: "1d20+3=18 vs DC 12",
        applied_summary: "Gained Advantage",
      },
    }));
    const onHandoutAction = vi.fn(async () => ({
      encoding: "base64",
      mime_type: "application/pdf",
      content: btoa("%PDF-1.4\n%test"),
    }));
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => "blob:mock-pdf");
    URL.revokeObjectURL = vi.fn();
    try {
      render(
        <AccessibilityProvider>
          <MudTerminal
            entries={[]}
            hotbarSlots={[{ slotNumber: 1, label: "Look", command: "look" }]}
            timeSkip={null}
            languages={[{ id: "high_cipher", label: "High Cipher" }]}
            pendingRollPrompts={[
              {
                prompt_id: "stunt_1",
                action_summary: "Swing from lantern",
                difficulty_target: 12,
                stakes_summary: "Slip to floor",
                is_improvised_stunt: true,
              },
            ]}
            onDirectorAction={onDirectorAction}
            onHandoutAction={onHandoutAction}
            onSubmitCommand={(cmd, ch, lang) => submitted.push({ cmd, ch, lang })}
            onToggleBookmark={() => undefined}
            onVoteTimeSkip={() => undefined}
            onScheduleConcurrent={() => undefined}
          />
        </AccessibilityProvider>,
      );

      // Select OOC channel, then click hotbar — hotbar must still dispatch on "say"
      fireEvent.change(screen.getByLabelText("Channel"), { target: { value: "ooc" } });
      fireEvent.click(screen.getByRole("button", { name: /\[1\]\s*Look/i }));
      expect(submitted[0]).toEqual({ cmd: "look", ch: "say", lang: "high_cipher" });

      // Stunt resolve prints outcome summary
      fireEvent.click(screen.getByRole("button", { name: "Create Advantage" }));
      await waitFor(() => {
        expect(
          screen.getAllByText(/Success · 1d20\+3=18 vs DC 12 · Gained Advantage/i).length,
        ).toBeGreaterThan(0);
      });

      // PDF export triggers Blob download message rather than dumping raw base64
      fireEvent.change(screen.getByLabelText("Format"), { target: { value: "pdf" } });
      fireEvent.click(screen.getByRole("button", { name: "Export Chronicle" }));
      await waitFor(() => {
        expect(screen.getAllByText(/Downloaded PDF chronicle/i).length).toBeGreaterThan(0);
      });
      expect(screen.queryByText(/JVBERi0/)).toBeNull();
    } finally {
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
    }
  });

  it("resets stale TacticalVttStage room state on room switch and hydrates remote pings", () => {
    const baseVtt = (
      roomId: string,
      pings: Array<Record<string, unknown>>,
    ): SessionSnapshot["vtt"] => ({
      scene_map: {
        scene_id: "sc_1",
        room_id: roomId,
        floor_id: "floor_0",
        scale: { width_cells: 6, height_cells: 6, cell_distance: 5, distance_unit: "ft" },
        tokens: {
          pc_hero: {
            entity_id: "pc_hero",
            perceived_name: "Aria",
            x: 1,
            y: 1,
            faction_disposition: "ally",
          },
        },
        walls: [],
        lights: [],
        pings,
      },
      annotations: [],
      aoe_preview: {},
      fow_states: { "0,0": "unexplored", "1,1": "visible" },
      flow_state: { mode: "freeform", round_number: 1, turn_order: [] },
    });

    const { rerender } = render(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={false}
          lutTintColor="transparent"
          liveVtt={baseVtt("room_a", [
            {
              ping_id: "p1",
              author_seat_id: "seat_2",
              display_name: "Sol",
              x: 2,
              y: 2,
              camera_pull: false,
            },
          ])}
          seatRole="player"
        />
      </AccessibilityProvider>,
    );
    expect(screen.getByText(/Ping by Sol at \(2, 2\)/i)).toBeTruthy();

    rerender(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={false}
          lutTintColor="transparent"
          liveVtt={baseVtt("room_b", [])}
          seatRole="player"
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByText(/Ping by Sol at \(2, 2\)/i)).toBeNull();
  });

  it("resets LibraryAndServerHub bindHost to 127.0.0.1 when switching back to Solo", async () => {
    const startSpy = vi.fn(async (opts: Record<string, unknown>) => ({
      running: true,
      url: "http://127.0.0.1:8765",
      bindHost: String(opts.host ?? "127.0.0.1"),
      port: 8765,
      adminToken: "mdh_adm_test",
      pid: 123,
      launchMode: String(opts.launchMode ?? "solo"),
      serverMode: "table",
      aiProvider: "none",
      dataDir: "./data",
      logs: [],
    }));
    const w = window as unknown as { meddahDesktop?: Record<string, unknown> };
    const prevDesktop = w.meddahDesktop;
    w.meddahDesktop = {
      shellKind: "electron",
      sidecar: {
        start: startSpy,
        stop: vi.fn(async () => ({ running: false, logs: [] })),
        status: vi.fn(async () => ({ running: false, logs: [] })),
      },
    };
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(JSON.stringify({ status: "ok", mode: "table", ai_provider: "none" }), {
          status: 200,
        });
      }
      const body = JSON.parse(String(init?.body ?? "{}")) as { method: string };
      if (body.method === "lobby.status") {
        return new Response(
          JSON.stringify({
            ok: true,
            result: {
              connection: { tier: "lan_direct" },
              policy: { pvp_covert_policy: "disabled" },
              seats: [],
              invites: [],
              waiting_room: [],
            },
          }),
          { status: 200 },
        );
      }
      if (body.method === "system.gpu_check") {
        return new Response(
          JSON.stringify({
            ok: true,
            result: {
              gpu_report: { gpu_names: [] },
              allocation_plan: {
                hardware_tier: "tier_a_none",
                default_image_backend: "svg",
                default_tts_backend: "retro_mud_blip",
              },
            },
          }),
          { status: 200 },
        );
      }
      if (body.method === "campaign.list" || body.method === "ruleset.list") {
        return new Response(JSON.stringify({ ok: true, result: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({ ok: true, result: { active_campaign_id: null } }), {
        status: 200,
      });
    });
    try {
      render(
        <AccessibilityProvider>
          <MeddahSessionProvider>
            <LibraryAndServerHub />
          </MeddahSessionProvider>
        </AccessibilityProvider>,
      );
      fireEvent.click(screen.getByRole("button", { name: /Launch Host Multiplayer/i }));
      await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(1));
      expect((startSpy.mock.calls[0][0] as { host?: string }).host).toBe("0.0.0.0");

      fireEvent.click(screen.getByRole("button", { name: /Launch Solo Mode/i }));
      await waitFor(() => expect(startSpy).toHaveBeenCalledTimes(2));
      expect((startSpy.mock.calls[1][0] as { host?: string }).host).toBe("127.0.0.1");
    } finally {
      w.meddahDesktop = prevDesktop;
      globalThis.fetch = origFetch;
    }
  });

  it("clears stale rulesets/campaigns on disconnect in MeddahSessionContext", async () => {
    function Probe() {
      const s = useMeddahSession();
      return (
        <div>
          <span data-testid="camp-count">{s.campaigns.length}</span>
          <span data-testid="token-len">{s.token.length}</span>
          <button
            type="button"
            onClick={() => void s.connectRemote("http://127.0.0.1:8765", "mdh_adm_x")}
          >
            Connect
          </button>
          <button type="button" onClick={() => s.disconnect()}>
            Disconnect
          </button>
        </div>
      );
    }
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(JSON.stringify({ status: "ok", mode: "table", ai_provider: "none" }), {
          status: 200,
        });
      }
      const body = JSON.parse(String(init?.body ?? "{}")) as { method: string };
      if (body.method === "mud.attach_info") {
        return new Response(JSON.stringify({ ok: true, result: { active_campaign_id: null } }), {
          status: 200,
        });
      }
      if (body.method === "campaign.list") {
        return new Response(
          JSON.stringify({ ok: true, result: [{ campaign_id: "c1", name: "C1", ruleset: "r1" }] }),
          { status: 200 },
        );
      }
      if (body.method === "ruleset.list") {
        return new Response(JSON.stringify({ ok: true, result: [] }), { status: 200 });
      }
      if (body.method === "lobby.status") {
        return new Response(
          JSON.stringify({
            ok: true,
            result: {
              connection: { tier: "lan_direct" },
              policy: {},
              seats: [],
              invites: [],
              waiting_room: [],
            },
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
    });
    try {
      render(
        <MeddahSessionProvider>
          <Probe />
        </MeddahSessionProvider>,
      );
      fireEvent.click(screen.getByRole("button", { name: "Connect" }));
      await waitFor(() => expect(screen.getByTestId("camp-count").textContent).toBe("1"));
      fireEvent.click(screen.getByRole("button", { name: "Disconnect" }));
      expect(screen.getByTestId("camp-count").textContent).toBe("0");
      expect(screen.getByTestId("token-len").textContent).toBe("0");
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
