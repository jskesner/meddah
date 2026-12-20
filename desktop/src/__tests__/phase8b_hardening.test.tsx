import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { HandoutsDrawer } from "../features/handouts/HandoutsDrawer.tsx";
import { LibraryAndServerHub } from "../features/hub/LibraryAndServerHub.tsx";
import { CampaignOpsDrawer } from "../features/workspace/CampaignOpsDrawer.tsx";
import { MeddahApiClient } from "../services/meddahClient.ts";
import { MeddahSessionProvider } from "../services/MeddahSessionContext.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("PR 8B Frontend AI GM, Multiplayer, Handouts & Recovery Hardening", () => {
  it("CampaignOpsDrawer wires backups, resume interrupted, diagnostics, price table & package staging", async () => {
    const onCallRpc = vi.fn(async (method: string) => {
      if (method === "session.list_backups") {
        return {
          backups: [{ backup_path: "/tmp/roll_001.zip", name: "roll_001.zip", size_bytes: 1024 }],
        };
      }
      if (method === "system.diagnostics") {
        return { protocol_version: "1.0", campaign_id: "camp_p8b", event_count: 12 };
      }
      return { ok: true };
    });

    const { container } = render(
      <AccessibilityProvider>
        <CampaignOpsDrawer
          open
          campaignId="camp_p8b"
          rulesetId="test_p8b_rs"
          timeline={{ active_branch_id: "main", branches: [] }}
          lifecycle={{
            interrupted_sessions: [{ session_id: "sess_crash_1", phase: "active" }],
            reports: [],
          }}
          usage={{ summary: { total_calls: 1, total_prompt_tokens: 10, total_completion_tokens: 5, total_cost_usd: 0.01 } }}
          onCallRpc={onCallRpc as <T = Record<string, unknown>>(method: string, params?: Record<string, unknown>) => Promise<T>}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    // Resume interrupted session
    fireEvent.click(screen.getByRole("button", { name: "Resume Interrupted Session" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("session.resume_interrupted", {
        session_id: "sess_crash_1",
      });
    });

    // List and restore rolling backups
    fireEvent.click(screen.getByRole("button", { name: "Refresh Backups" }));
    await waitFor(() => {
      expect(screen.getByText("roll_001.zip")).toBeTruthy();
    });
    fireEvent.click(screen.getByRole("button", { name: "Restore Backup" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("session.restore_backup", {
        backup_path: "/tmp/roll_001.zip",
      });
    });

    // Price table editor
    fireEvent.change(screen.getByLabelText("Provider"), { target: { value: "openai" } });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "gpt-custom" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Model Price" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("usage.set_price", {
        provider: "openai",
        model: "gpt-custom",
        category: "llm",
        input_usd_per_1m_tokens: 0.5,
        output_usd_per_1m_tokens: 1.5,
      });
    });

    // Diagnostics bundle
    fireEvent.click(screen.getByRole("button", { name: "Export Sanitized Diagnostics" }));
    await waitFor(() => {
      const preview = screen.getByTestId("diagnostics-bundle-preview");
      expect(preview.textContent).toContain("camp_p8b");
    });

    // Stage .rpgrules & import .rpgworld
    fireEvent.change(screen.getByLabelText("Archive File Path (Optional Override)"), {
      target: { value: "/tmp/demo.rpgrules" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Stage .rpgrules into Diff Workbench" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("package.stage_import_ruleset", {
        archive_path: "/tmp/demo.rpgrules",
        target_ruleset_id: "test_p8b_rs",
      });
    });
    fireEvent.click(screen.getByRole("button", { name: "Import .rpgworld" }));
    await waitFor(() => {
      expect(onCallRpc).toHaveBeenCalledWith("package.import_world", {
        archive_path: "/tmp/demo.rpgrules",
      });
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("HandoutsDrawer supports GM creation with attachments, show/whisper pop-ups & media preview", async () => {
    const onHandoutAction = vi.fn(async (action: string) => {
      if (action === "get_handout_media") {
        return { media_mime: "image/png", media_base64: "RkFLRQ==" };
      }
      return {};
    });

    const { container } = render(
      <AccessibilityProvider>
        <HandoutsDrawer
          open
          seatRole="gm"
          liveHandouts={{
            handouts: [
              {
                handout_id: "ho_img",
                title: "Crypt Blueprint",
                language_id: "Common",
                markdown_body: "North door is trapped.",
                media_sha256: "abc123",
                media_mime: "image/png",
                attached_room_id: "room_hall",
                attached_entity_id: "npc_guard",
                attached_quest_id: "quest_main",
              },
            ],
            journals: [],
            codex: [],
          }}
          onHandoutAction={onHandoutAction}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByText(/Room: room_hall/)).toBeTruthy();

    // Load media preview
    fireEvent.click(screen.getByRole("button", { name: "Load Media Preview" }));
    await waitFor(() => {
      const img = screen.getByRole("img", { name: "Crypt Blueprint" });
      expect(img.getAttribute("src")).toContain("data:image/png;base64,RkFLRQ==");
    });

    // Show to Party & Whisper
    fireEvent.click(screen.getByRole("button", { name: "Show to Party (Pop-Up)" }));
    await waitFor(() => {
      expect(onHandoutAction).toHaveBeenCalledWith("show_handout", {
        handout_id: "ho_img",
        pop_up: true,
      });
    });

    fireEvent.change(screen.getByLabelText("Whisper Target Seat ID"), {
      target: { value: "seat_guest_2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Whisper to Seat" }));
    await waitFor(() => {
      expect(onHandoutAction).toHaveBeenCalledWith("whisper_handout", {
        handout_id: "ho_img",
        allowed_seat_ids: ["seat_guest_2"],
        pop_up: true,
      });
    });

    // Create handout with attachments
    fireEvent.change(screen.getByLabelText("Handout Title"), { target: { value: "Sealed Note" } });
    fireEvent.change(screen.getByLabelText("Handout Body (Markdown)"), {
      target: { value: "Meet at dusk." },
    });
    fireEvent.change(screen.getByLabelText("Attach Room ID"), { target: { value: "room_hall" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Handout" }));
    await waitFor(() => {
      expect(onHandoutAction).toHaveBeenCalledWith(
        "create_handout",
        expect.objectContaining({
          title: "Sealed Note",
          markdown_body: "Meet at dusk.",
          attached_room_id: "room_hall",
          visibility_mode: "gm_only",
        }),
      );
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("MeddahApiClient sends WS handshake on open, dispatches handshake_ack & handout_popup, and downloads ruleset archive", async () => {
    const sentFrames: string[] = [];
    let activeSocket: {
      onopen?: () => void;
      onmessage?: (evt: { data: string }) => void;
      send: (d: string) => void;
      close: () => void;
    } | null = null;

    class MockWebSocket {
      onopen?: () => void;
      onmessage?: (evt: { data: string }) => void;
      onerror?: () => void;
      onclose?: () => void;
      constructor(_url: string) {
        activeSocket = this;
      }
      send(data: string) {
        sentFrames.push(data);
      }
      close() {}
    }

    vi.stubGlobal("WebSocket", MockWebSocket as unknown as typeof WebSocket);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        expect(url).toBe("http://127.0.0.1:8765/api/v1/ruleset/active.rpgrules");
        return new Response(new Uint8Array([80, 75, 3, 4]), { status: 200 });
      }),
    );

    const onHandshakeAck = vi.fn();
    const onHandoutPopup = vi.fn();
    const client = new MeddahApiClient("http://127.0.0.1:8765", "tok_test");
    client.openMudSocket(
      {
        onTurn: () => {},
        onHandshakeAck,
        onHandoutPopup,
      },
      { protocol_version: "1.0", ruleset_hash: "hash_123" },
    );

    expect(activeSocket).not.toBeNull();
    activeSocket!.onopen?.();
    expect(JSON.parse(sentFrames[0])).toEqual({
      type: "handshake",
      protocol_version: "1.0",
      ruleset_hash: "hash_123",
    });

    activeSocket!.onmessage?.({
      data: JSON.stringify({
        type: "handshake_ack",
        compatible: true,
        ruleset_mismatch: false,
        ruleset_hash: "hash_123",
      }),
    });
    expect(onHandshakeAck).toHaveBeenCalledWith(
      expect.objectContaining({ type: "handshake_ack", compatible: true }),
    );

    activeSocket!.onmessage?.({
      data: JSON.stringify({
        type: "handout_popup",
        handout: { handout_id: "ho_pop", title: "Sudden Writ" },
      }),
    });
    expect(onHandoutPopup).toHaveBeenCalledWith({
      handout_id: "ho_pop",
      title: "Sudden Writ",
    });

    const blob = await client.downloadActiveRulesetArchive();
    expect(blob.size).toBe(4);
  });

  it("LibraryAndServerHub displays remember-device checkbox and saved guest reconnect/forget controls", () => {
    window.localStorage.setItem(
      "meddah.guestSession.v1",
      JSON.stringify({
        serverUrl: "http://127.0.0.1:8765",
        deviceToken: "dev_tok_123",
        displayName: "Mira",
        inviteCode: "RPG-1111-2222",
        savedAtIso: "2026-12-20T00:00:00.000Z",
      }),
    );

    render(
      <AccessibilityProvider>
        <MeddahSessionProvider>
          <LibraryAndServerHub />
        </MeddahSessionProvider>
      </AccessibilityProvider>,
    );

    const rememberBox = screen.getByLabelText("Remember this device for fast reconnect") as HTMLInputElement;
    expect(rememberBox.checked).toBe(true);
    expect(screen.getByRole("button", { name: "Reconnect Saved Guest Device" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Forget Device" }));
    expect(screen.queryByRole("button", { name: "Reconnect Saved Guest Device" })).toBeNull();
  });
});
