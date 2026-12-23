import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { MeddahApiClient } from "../services/meddahClient.ts";
import { MeddahSessionProvider, useMeddahSession } from "../services/MeddahSessionContext.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

function SyncProbe() {
  const { connectRemote, rulesetSyncStatus } = useMeddahSession();
  return (
    <div>
      <button
        type="button"
        onClick={() => void connectRemote("http://127.0.0.1:8765", "tok_test", "remote_server")}
      >
        Connect Test
      </button>
      <div data-testid="mismatch">{String(rulesetSyncStatus?.ruleset_mismatch ?? "none")}</div>
      <div data-testid="reason">{rulesetSyncStatus?.reason ?? ""}</div>
    </div>
  );
}

describe("PR 8L NPC Freeform Dialogue, Ruleset Sync Verification & A11y", () => {
  it("dispatches dialogue_ask_freeform from MudTerminal Ask <NPC> form and passes axe-core", async () => {
    const onDirectorAction = vi.fn(async () => ({
      reply_text: "The ledger sits behind the west grate.",
    }));

    const { container } = render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[]}
          hotbarSlots={[]}
          timeSkip={null}
          dialogueNpcs={[
            {
              npc_id: "npc_vera",
              name: "Archivist Vera",
              disposition_tier: "neutral",
              chips: [],
            },
          ]}
          onDirectorAction={onDirectorAction}
          onSubmitCommand={() => undefined}
          onToggleBookmark={() => undefined}
          onVoteTimeSkip={() => undefined}
          onScheduleConcurrent={() => undefined}
        />
      </AccessibilityProvider>,
    );

    const input = screen.getByLabelText("Ask Archivist Vera");
    fireEvent.change(input, { target: { value: "Where is the ledger?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask Archivist Vera" }));

    await waitFor(() => {
      expect(onDirectorAction).toHaveBeenCalledWith("dialogue_ask_freeform", {
        npc_id: "npc_vera",
        question: "Where is the ledger?",
      });
    });
    expect(
      await screen.findByText(/The ledger sits behind the west grate\./i),
    ).toBeTruthy();
    expect(await runWcagAudit(container)).toEqual([]);
  });

  it("keeps ruleset_mismatch true on empty archive download and clears it with byte count on valid download", async () => {
    let capturedOnHandshakeAck: ((msg: Record<string, unknown>) => void) | null = null;
    vi.spyOn(MeddahApiClient.prototype, "openMudSocket").mockImplementation((handlers) => {
      capturedOnHandshakeAck = handlers.onHandshakeAck ?? null;
      handlers.onOpen?.();
      return { close: () => undefined, send: () => undefined } as unknown as WebSocket;
    });
    vi.spyOn(MeddahApiClient.prototype, "health").mockResolvedValue({
      status: "ok",
      version: "0.6.0",
      mode: "server",
      ai_provider: "deterministic",
    });
    vi.spyOn(MeddahApiClient.prototype, "rpc").mockImplementation(async (method) => {
      if (method === "session.status") {
        return { active_campaign_id: null, ruleset_hash: "srv_hash_1" };
      }
      if (method === "campaign.list") return [];
      if (method === "ruleset.list") return [];
      if (method === "lobby.status") return { seats: [], invites: [], waiting_room: [] };
      return {};
    });

    const downloadSpy = vi
      .spyOn(MeddahApiClient.prototype, "downloadActiveRulesetArchive")
      .mockResolvedValueOnce(new Blob([], { type: "application/zip" }))
      .mockResolvedValueOnce(new Blob(["PK\x03\x04valid"], { type: "application/zip" }));

    render(
      <MeddahSessionProvider>
        <SyncProbe />
      </MeddahSessionProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Connect Test" }));
    await waitFor(() => {
      expect(capturedOnHandshakeAck).not.toBeNull();
    });

    const emitAck = (msg: Record<string, unknown>) => {
      if (capturedOnHandshakeAck) capturedOnHandshakeAck(msg);
    };
    emitAck({
      compatible: true,
      ruleset_mismatch: true,
      ruleset_hash: "srv_hash_1",
      reason: "hash mismatch",
    });
    await waitFor(() => {
      expect(downloadSpy).toHaveBeenCalledTimes(1);
      expect(screen.getByTestId("mismatch").textContent).toBe("true");
      expect(screen.getByTestId("reason").textContent).toContain("empty");
    });

    emitAck({
      compatible: true,
      ruleset_mismatch: true,
      ruleset_hash: "srv_hash_2",
      reason: "hash mismatch",
    });
    await waitFor(() => {
      expect(downloadSpy).toHaveBeenCalledTimes(2);
      expect(screen.getByTestId("mismatch").textContent).toBe("false");
      expect(screen.getByTestId("reason").textContent).toContain("bytes");
    });
  });
});
