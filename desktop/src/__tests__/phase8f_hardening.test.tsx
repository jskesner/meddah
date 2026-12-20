import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { normalizeApparelLayer } from "../features/character/characterTypes.ts";
import { HandoutsDrawer } from "../features/handouts/HandoutsDrawer.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { QuestAndCampaignPlannerPanel } from "../features/studios/QuestAndCampaignPlannerPanel.tsx";
import { RulesetAndCompendiumStudio } from "../features/studios/RulesetAndCompendiumStudio.tsx";
import { VTT_CELL_PX } from "../features/vtt/PixiCanvasOverlay.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import { TimepieceWidget } from "../features/workspace/TimepieceWidget.tsx";
import { STORAGE_KEYS } from "../features/workspace/workspaceStorage.ts";
import { MeddahSessionProvider, useMeddahSession } from "../services/MeddahSessionContext.tsx";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  delete (window as { meddahDesktop?: unknown }).meddahDesktop;
});

describe("PR 8F VTT, Studio, Character, MUD, Media & Session Hardening", () => {
  it("normalizes all 6 backend DEFAULT_WEARABLE_LAYERS 1-to-1", () => {
    expect(normalizeApparelLayer("base_undergarment")).toBe("underlayer");
    expect(normalizeApparelLayer("inner_clothing")).toBe("base_clothing");
    expect(normalizeApparelLayer("mid_layer")).toBe("mid_layer_vest");
    expect(normalizeApparelLayer("protective_armor")).toBe("outer_armor_coat");
    expect(normalizeApparelLayer("outer_garment")).toBe("cloak_accessories");
    expect(normalizeApparelLayer("accessory_and_cosmetic")).toBe("skin_tattoo");
  });

  it("renders shared .vtt-stage-transform, zero-gap 56px grid, single LUT, and Pan controls", () => {
    const { container } = render(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding={false}
          lutTintColor="transparent"
        />
      </AccessibilityProvider>,
    );
    expect(VTT_CELL_PX).toBe(56);
    const stageTransform = container.querySelector(".vtt-stage-transform");
    expect(stageTransform).toBeTruthy();
    expect(stageTransform?.querySelector(".vtt-grid")).toBeTruthy();
    // Duplicate .vtt-lut-overlay removed
    expect(container.querySelectorAll(".vtt-lut-overlay").length).toBe(0);

    const panRight = screen.getByRole("button", { name: /pan right/i });
    fireEvent.click(panRight);
    expect((stageTransform as HTMLElement).style.transform).toContain("translate(");
  });

  it("uses exact WizardParadigm & CommandScope options and sends resolution_id + effects", async () => {
    const onStudioAction = vi.fn(async () => ({ ok: true }));
    render(
      <AccessibilityProvider>
        <RulesetAndCompendiumStudio onStudioAction={onStudioAction} />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("tab", { name: /system wizard/i }));
    const paradigmSelect = screen.getByLabelText(/resolution paradigm/i) as HTMLSelectElement;
    const paradigmValues = Array.from(paradigmSelect.options).map((o) => o.value);
    expect(paradigmValues).toEqual([
      "roll_over",
      "roll_under",
      "tiered_2d6",
      "dice_pool",
      "step_dice",
      "card_draw",
      "coin_flip",
      "diceless",
    ]);

    fireEvent.click(screen.getByRole("tab", { name: /custom command & emote studio/i }));
    const scopeSelect = screen.getByLabelText(/^scope$/i) as HTMLSelectElement;
    const scopeValues = Array.from(scopeSelect.options).map((o) => o.value);
    expect(scopeValues).toEqual([
      "room_or_poi_only",
      "region_or_hub_only",
      "campaign_overlay",
      "guild_server_global",
      "package_bundled",
    ]);

    fireEvent.click(screen.getByRole("button", { name: /register custom command/i }));
    await waitFor(() => {
      expect(onStudioAction).toHaveBeenCalledWith(
        "register_custom_command",
        expect.objectContaining({
          scope: "campaign_overlay",
          resolution_id: "Religion DC 13",
          effects: expect.any(Array),
        }),
      );
    });
  });

  it("sends set_campaign_paradigm (not episode_upsert) from QuestAndCampaignPlannerPanel", async () => {
    const onDirectorAction = vi.fn(async () => ({ ok: true }));
    render(
      <AccessibilityProvider>
        <QuestAndCampaignPlannerPanel onDirectorAction={onDirectorAction} />
      </AccessibilityProvider>,
    );
    const select = screen.getByLabelText(/campaign structure mode/i);
    fireEvent.change(select, { target: { value: "episodic_series" } });
    await waitFor(() => {
      expect(onDirectorAction).toHaveBeenCalledWith("set_campaign_paradigm", {
        structure_mode: "episodic_series",
      });
    });
  });

  it("gates forms/disguise by module state, formats Timepiece chronology, and hides Reveal Discovery for players", () => {
    const { rerender } = render(
      <AccessibilityProvider>
        <CharacterWorkspace
          moduleStates={
            [
              { module_id: "polymorph_and_forms", state: "dormant" },
              { module_id: "covert_ops", state: "dormant" },
            ] as never
          }
          liveCharacter={
            {
              entity_id: "pc_1",
              name: "Lyra",
              true_name: "Lyra",
              properties: { strength: 12 },
              pools: { hp: 10 },
              pool_maxes: { hp: 12 },
              conditions: [],
              active_form_id: "base",
              available_forms: [],
              active_disguise: null,
              disguise_presets: [],
              audit_log: [],
              capabilities: [],
              reaction_policies: {},
              reaction_available: true,
              disable_player_facing_rolls: false,
              portrait_svg: "",
              inventory: {
                items: {},
                attachments: {},
                worn_items: [],
                parent_container: {},
              },
              advancement: {
                paradigm: "xp",
                spec: {},
                options: [],
                ticked_skills: [],
                applied_ids: [],
                xp: 250,
              },
            } as never
          }
        />
      </AccessibilityProvider>,
    );
    expect(screen.queryByRole("heading", { name: /form switcher/i })).toBeNull();
    expect(screen.queryByRole("heading", { name: /disguise wardrobe/i })).toBeNull();

    rerender(
      <AccessibilityProvider>
        <TimepieceWidget
          skin="sundial"
          elapsedWorldSeconds={0}
          timeOfDay="dawn"
          highContrast={false}
          chronology={{
            hour: 6,
            minute: 15,
            day_of_month: 9,
            season: "Autumn",
            weekday: "Moonday",
          }}
          onProposeQuickSkip={() => undefined}
        />
      </AccessibilityProvider>,
    );
    expect(screen.getByText(/06:15/i)).toBeTruthy();
    expect(screen.getByText(/day 9/i)).toBeTruthy();

    render(
      <AccessibilityProvider>
        <HandoutsDrawer
          open
          seatRole="player"
          liveHandouts={{
            handouts: [
              {
                handout_id: "h1",
                title: "Sealed Letter",
                markdown_body: "Secret note",
              },
            ],
            journals: [],
            codex: [
              {
                entry_id: "c1",
                title: "Hidden Vault",
                category: "Lore",
                discovered: false,
                summary: "Secret lore",
              },
            ],
          }}
          onClose={() => undefined}
        />
      </AccessibilityProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /codex/i }));
    expect(screen.queryByRole("button", { name: /reveal discovery/i })).toBeNull();
  });

  it("renders FTS5 hits, exports PDF via server first, merges server bookmarks, and cycles channel", async () => {
    const printSpy = vi.spyOn(window, "print").mockImplementation(() => undefined);
    const onHandoutAction = vi.fn(async (action: string) => {
      if (action === "search_chronicle") {
        return {
          entries: [
            { log_id: "l_99", speaker: "Archivist", text: "Old bell rang twice.", channel: "ic" },
          ],
        };
      }
      if (action === "export_chronicle") {
        return { content: "# Server PDF Chronicle" };
      }
      return {};
    });

    render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[
            {
              id: "m_1",
              seq: 1,
              channel: "ic",
              speaker: "Narrator",
              text: "Rain taps the glass.",
              roomId: "r_1",
              bookmarked: false,
              timestampLabel: "19:00",
            },
          ]}
          hotbarSlots={[]}
          timeSkip={null}
          serverBookmarks={[{ bookmark_id: "bm_1", log_id: "m_1", tag: "clue", seat_id: "s1" }]}
          onHandoutAction={onHandoutAction}
          onSubmitCommand={() => undefined}
          onToggleBookmark={() => undefined}
          onVoteTimeSkip={() => undefined}
          onScheduleConcurrent={() => undefined}
        />
      </AccessibilityProvider>,
    );

    // Server bookmark appears in Bookmarks filter tab
    fireEvent.click(screen.getByRole("button", { name: /^bookmarks$/i }));
    expect(screen.getByText(/rain taps the glass/i)).toBeTruthy();

    // FTS5 search renders hit list
    fireEvent.change(screen.getByLabelText(/search log/i), { target: { value: "bell" } });
    fireEvent.click(screen.getByRole("button", { name: /search fts5 chronicle/i }));
    await waitFor(() => {
      expect(screen.getByText(/old bell rang twice/i)).toBeTruthy();
    });

    // PDF export invokes backend export_chronicle before print
    fireEvent.change(screen.getByLabelText(/^format$/i), { target: { value: "pdf" } });
    fireEvent.click(screen.getByRole("button", { name: /export chronicle/i }));
    await waitFor(() => {
      expect(onHandoutAction).toHaveBeenCalledWith("export_chronicle", {
        format: "pdf",
        style: "narrative",
      });
    });
    expect(screen.getByText(/server pdf chronicle/i)).toBeTruthy();
    expect(printSpy).toHaveBeenCalled();

    // Custom channel-cycle event updates channel select
    const channelSelect = screen.getByLabelText(/^channel$/i) as HTMLSelectElement;
    expect(channelSelect.value).toBe("say");
    fireEvent(window, new CustomEvent("meddah:cycle-mud-channel"));
    await waitFor(() => {
      expect(channelSelect.value).toBe("whisper");
    });
    printSpy.mockRestore();
  });

  it("sends cached ruleset_hash (not echoed server hash) on WS handshake and uses safeStorage secrets", async () => {
    const sentHandshakes: Array<Record<string, unknown>> = [];
    const secretSet = vi.fn(async () => ({ key: "guest_device_token", stored: true }));
    const secretGet = vi.fn(async () => null);
    const secretDelete = vi.fn(async () => true);

    (window as { meddahDesktop?: unknown }).meddahDesktop = {
      shellKind: "electron",
      platform: "linux",
      secrets: {
        set: secretSet,
        get: secretGet,
        delete: secretDelete,
        list: async () => [],
      },
    };

    const origWs = globalThis.WebSocket;
    class MockWebSocket {
      onopen: (() => void) | null = null;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onerror: (() => void) | null = null;
      onclose: (() => void) | null = null;
      constructor() {
        setTimeout(() => this.onopen?.(), 0);
      }
      send(raw: string) {
        sentHandshakes.push(JSON.parse(raw) as Record<string, unknown>);
      }
      close() {
        this.onclose?.();
      }
    }
    globalThis.WebSocket = MockWebSocket as unknown as typeof WebSocket;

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
                handshake: { status: "approved" },
                seat_token: "mdh_seat_abc",
                device_token: "dev_secret_xyz",
              },
            }),
            { status: 200 },
          );
        }
        if (body.method === "mud.attach_info") {
          return new Response(
            JSON.stringify({
              ok: true,
              result: {
                active_campaign_id: "camp_1",
                ruleset_hash: "server_hash_v2",
              },
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify({ ok: true, result: {} }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    }) as typeof fetch;

    function JoinHarness() {
      const ctx = useMeddahSession();
      return (
        <button
          type="button"
          onClick={() =>
            void ctx.joinViaInvite("http://127.0.0.1:9999", "RPG-1234", "Guest", {
              rememberDevice: true,
            })
          }
        >
          Trigger Join
        </button>
      );
    }

    try {
      window.localStorage.setItem(
        STORAGE_KEYS.cachedRulesetHashes,
        JSON.stringify({ "http://127.0.0.1:9999::camp_1": "cached_hash_v1" }),
      );
      render(
        <MeddahSessionProvider>
          <JoinHarness />
        </MeddahSessionProvider>,
      );
      fireEvent.click(screen.getByRole("button", { name: "Trigger Join" }));

      await waitFor(() => {
        expect(secretSet).toHaveBeenCalledWith("guest_device_token", "dev_secret_xyz");
        expect(sentHandshakes.length).toBeGreaterThan(0);
      });
      expect(sentHandshakes[0].ruleset_hash).toBe("cached_hash_v1");
      const rawGuest = window.localStorage.getItem(STORAGE_KEYS.guestSession) ?? "";
      expect(rawGuest).not.toContain("dev_secret_xyz");
    } finally {
      globalThis.WebSocket = origWs;
      globalThis.fetch = origFetch;
    }
  });
});
