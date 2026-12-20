import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { App } from "../App.tsx";
import { LibraryAndServerHub } from "../features/hub/LibraryAndServerHub.tsx";
import { QuestJournalDrawer } from "../features/quests/QuestJournalDrawer.tsx";
import { MeddahSessionProvider, useMeddahSession } from "../services/MeddahSessionContext.tsx";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

describe("PR 8G Runtime, Electron, Guest Join, Time-Skip & RBAC Wiring", () => {
  it("normalizes dict-shaped pending_time_skip.concurrent_activities and clears banner on null", async () => {
    let returnSkip = true;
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
          return new Response(
            JSON.stringify({ ok: true, result: { active_campaign_id: "camp_ts" } }),
            { status: 200 },
          );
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
        if (body.method === "session.snapshot") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                campaign: {
                  campaign_id: "camp_ts",
                  name: "TimeSkip Test",
                  active_room_id: "r_1",
                  room_name: "Hall",
                },
                mud: {
                  current_room: { room_id: "r_1", name: "Hall", description: "Quiet." },
                  logs: [],
                  dialogue_npcs: [],
                  pending_roll_prompts: [],
                },
                timepiece: {
                  elapsed_world_seconds: 120,
                  chronology: {},
                  pending_time_skip: returnSkip
                    ? {
                        proposal_id: "ts_1",
                        label: "Short Rest",
                        duration_seconds: 600,
                        proposer_seat_id: "seat_host",
                        status: "open",
                        votes: {},
                        concurrent_activities: {
                          pc_lead: { entity_id: "pc_lead", activity_label: "Keep watch" },
                        },
                      }
                    : null,
                },
                vtt: {
                  scene_map: {},
                  fow_states: {},
                  annotations: [],
                  aoe_preview: {},
                  flow_state: {},
                },
                quests: {
                  completed_stages: [],
                  stages: [],
                  quests: [],
                  pending_abandonments: [],
                },
                media: {
                  scene_card_svg: "",
                },
                modules: { modules: [], pending_overrides: [], can_toggle_campaign_modules: true },
              },
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ ok: true, result: [] }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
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
        expect(screen.getByText(/keep watch/i)).toBeTruthy();
      });

      // Resolve pending_time_skip to null and refresh -> banner clears cleanly
      returnSkip = false;
      fireEvent.click(screen.getByRole("button", { name: /library & server/i }));
      fireEvent.click(screen.getByRole("button", { name: /refresh state/i }));
      await waitFor(() => {
        expect(screen.queryByRole("region", { name: /time-skip proposal bar/i })).toBeNull();
      });
      fireEvent.click(screen.getByRole("button", { name: /play table/i }));
      expect(screen.queryByText(/keep watch/i)).toBeNull();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("hides GM-only quest_abandon_confrontation buttons for non-GM seats", () => {
    render(
      <AccessibilityProvider>
        <QuestJournalDrawer
          open
          seatRole="player"
          quests={
            {
              quests: [
                {
                  quest_id: "q1",
                  title: "Lost Relic",
                  status: "active",
                  stages: [],
                },
              ],
              pending_abandonments: [
                {
                  proposal_id: "abd_1",
                  quest_id: "q1",
                  status: "pending_confrontation",
                },
              ],
            } as never
          }
          onClose={() => undefined}
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByRole("button", { name: /insist & part ways/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /yield to companion/i })).toBeNull();
  });

  it("rejects accepted=false lobby handshakes instead of entering waiting_room", async () => {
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
        if (body.method === "lobby.handshake") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                handshake: {
                  accepted: false,
                  status: "rejected",
                  reason: "Invite expired.",
                },
              },
            }),
            { status: 200 },
          );
        }
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    function JoinHarness() {
      const ctx = useMeddahSession();
      return (
        <div>
          <span data-testid="conn-state">{ctx.connectionState}</span>
          <span data-testid="err-msg">{ctx.errorMessage ?? ""}</span>
          <button
            type="button"
            onClick={() => {
              void ctx
                .joinViaInvite("http://127.0.0.1:9999", "BAD-CODE", "Guest")
                .catch(() => undefined);
            }}
          >
            Join Bad
          </button>
        </div>
      );
    }

    try {
      render(
        <MeddahSessionProvider>
          <JoinHarness />
        </MeddahSessionProvider>,
      );
      fireEvent.click(screen.getByRole("button", { name: "Join Bad" }));
      await waitFor(() => {
        expect(screen.getByTestId("conn-state").textContent).toBe("error");
        expect(screen.getByTestId("err-msg").textContent).toContain("Invite expired.");
      });
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("syncs remoteUrl in LibraryAndServerHub when session.serverUrl is detected", async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/health")) {
        return new Response(JSON.stringify({ status: "ok", mode: "table", ai_provider: "none" }), {
          status: 200,
        });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;
    try {
      render(
        <AccessibilityProvider>
          <MeddahSessionProvider>
            <LibraryAndServerHub />
          </MeddahSessionProvider>
        </AccessibilityProvider>,
      );
      const urlInput = screen.getByLabelText(/server url/i) as HTMLInputElement;
      expect(urlInput.value).toBe("http://127.0.0.1:8765");
      fireEvent.change(urlInput, { target: { value: "http://192.168.1.42:8765" } });
      expect(urlInput.value).toBe("http://192.168.1.42:8765");
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
