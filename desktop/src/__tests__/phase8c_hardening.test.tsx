import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AccessibilityProvider } from "../accessibility/AccessibilityContext.tsx";
import { CharacterWorkspace } from "../features/character/CharacterWorkspace.tsx";
import { exportChronicle, parseHypertextSegments } from "../features/mud/hypertextParser.ts";
import { MudTerminal } from "../features/mud/MudTerminal.tsx";
import { CampaignSetupWizard } from "../features/onboarding/CampaignSetupWizard.tsx";
import { RulesetAndCompendiumStudio } from "../features/studios/RulesetAndCompendiumStudio.tsx";
import { UrlSubpageAndCaptchaModal } from "../features/studios/UrlSubpageAndCaptchaModal.tsx";
import { WorldAndDirectorStudio } from "../features/studios/WorldAndDirectorStudio.tsx";
import { TacticalVttStage } from "../features/vtt/TacticalVttStage.tsx";
import { CampaignOpsDrawer } from "../features/workspace/CampaignOpsDrawer.tsx";
import { TimepieceWidget } from "../features/workspace/TimepieceWidget.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("PR 8C PixiJS VTT, MUD, Timepiece, Onboarding, Sheets & Electron Hardening", () => {
  it("TacticalVttStage wires move_token, trace_path, evaluate_aoe, evaluate_cover, zoom, draw & exposure LUT", async () => {
    const onVttAction = vi.fn(async (action: string) => {
      if (action === "trace_path") return { total_distance: 15, blocked: false, distance_unit: "ft" };
      if (action === "evaluate_aoe") return { hit_token_ids: ["npc_sentinel"] };
      if (action === "evaluate_cover") return { cover_grade: "half" };
      return {};
    });

    const { container } = render(
      <AccessibilityProvider>
        <TacticalVttStage
          timeOfDay="day"
          highContrast={false}
          dualEncoding
          lutTintColor="#fbbf24"
          onVttAction={onVttAction}
        />
      </AccessibilityProvider>,
    );

    // Zoom controls
    expect(screen.getByTestId("vtt-camera-readout").textContent).toContain("100%");
    fireEvent.click(screen.getByRole("button", { name: "Zoom +" }));
    expect(screen.getByTestId("vtt-camera-readout").textContent).toContain("125%");
    fireEvent.click(screen.getByRole("button", { name: "Reset Camera" }));
    expect(screen.getByTestId("vtt-camera-readout").textContent).toContain("100%");

    // Exposure LUT selector
    fireEvent.change(screen.getByLabelText("Exposure LUT"), { target: { value: "deep_indoor" } });
    expect(screen.getByText(/Neutral Masked/)).toBeTruthy();

    // Move token & Evaluate Cover
    fireEvent.click(screen.getByRole("button", { name: "Move Token Here" }));
    await waitFor(() => {
      expect(onVttAction).toHaveBeenCalledWith("move_token", expect.objectContaining({ x: 1, y: 2 }));
    });
    fireEvent.click(screen.getByRole("button", { name: "Evaluate Cover" }));
    await waitFor(() => {
      expect(screen.getByTestId("vtt-cover-badge").textContent).toContain("half");
    });

    // AoE server evaluation
    fireEvent.click(screen.getByRole("button", { name: "AoE Stencil" }));
    fireEvent.click(screen.getByRole("button", { name: "Evaluate AoE" }));
    await waitFor(() => {
      expect(screen.getByTestId("vtt-aoe-badge").textContent).toContain("npc_sentinel");
    });

    // Ruler trace_path
    fireEvent.click(screen.getByRole("button", { name: "Ruler" }));
    const cells = screen.getAllByRole("gridcell");
    fireEvent.click(cells[0]);
    fireEvent.click(cells[3]);
    await waitFor(() => {
      expect(screen.getByTestId("vtt-path-badge").textContent).toContain("15 ft");
    });

    // Draw tool (arrow)
    fireEvent.click(screen.getByRole("button", { name: "Draw" }));
    fireEvent.change(screen.getByLabelText("Stroke Kind"), { target: { value: "arrow" } });
    fireEvent.click(cells[1]);
    fireEvent.click(cells[4]);
    expect(screen.getByTestId("vtt-draw-count").textContent).toContain("1");

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("MudTerminal & hypertextParser support capability chips, roll cards, prosody, hotbar reorder, autocomplete & PDF export", async () => {
    const segs = parseHypertextSegments("Cast [[capability:ward_shield|Ward Shield]] now.");
    expect(segs.some((s) => s.kind === "link" && s.linkType === "capability")).toBe(true);

    const pdfHtml = exportChronicle(
      [
        {
          id: "e1",
          seq: 1,
          channel: "ic",
          speaker: "GM",
          text: "Rain lashes the stones.",
          roomId: "r1",
          bookmarked: false,
          timestampLabel: "00:01",
        },
      ],
      "pdf",
      "clean_narrative",
    );
    expect(pdfHtml).toContain("@media print");

    const onSubmitCommand = vi.fn();
    const onReorderHotbar = vi.fn();
    const printSpy = vi.fn();
    vi.stubGlobal("print", printSpy);

    const { container } = render(
      <AccessibilityProvider>
        <MudTerminal
          entries={[
            {
              id: "m1",
              seq: 1,
              channel: "combat",
              speaker: "Engine",
              text: "Roll: 1d20+4 = 19 [[capability:strike|Power Strike]]",
              roomId: "r1",
              bookmarked: false,
              timestampLabel: "00:02",
              rollBreakdown: "d20(15) + 4 = 19 vs DC 12",
            },
            {
              id: "m2",
              seq: 2,
              channel: "comms",
              speaker: "Sera",
              text: "Sera whispers: keep low.",
              roomId: "r1",
              bookmarked: false,
              timestampLabel: "00:03",
            },
          ]}
          hotbarSlots={[
            { slotNumber: 1, label: "Look", command: "look" },
            { slotNumber: 2, label: "Strike", command: "strike" },
          ]}
          timeSkip={null}
          capabilities={[{ action_id: "ward_shield", label: "Ward Shield" }]}
          onReorderHotbar={onReorderHotbar}
          onSubmitCommand={onSubmitCommand}
          onToggleBookmark={() => {}}
          onVoteTimeSkip={() => {}}
          onScheduleConcurrent={() => {}}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByText("Roll Breakdown")).toBeTruthy();
    expect(screen.getByText(/d20\(15\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Power Strike" }));
    expect(onSubmitCommand).toHaveBeenCalledWith("use strike", "say", "Common");

    expect(container.querySelector('[data-prosody="whisper"]')).not.toBeNull();

    // Hotbar reorder via keyboard button
    fireEvent.click(screen.getByRole("button", { name: "Shift slot 1 right" }));
    expect(onReorderHotbar).toHaveBeenCalledWith([
      { slotNumber: 1, label: "Strike", command: "strike" },
      { slotNumber: 2, label: "Look", command: "look" },
    ]);

    // PDF chronicle export triggers print
    fireEvent.change(screen.getByLabelText("Format"), { target: { value: "pdf" } });
    fireEvent.click(screen.getByRole("button", { name: "Export Chronicle" }));
    await waitFor(() => {
      expect(printSpy).toHaveBeenCalled();
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("TimepieceWidget masks underground time and opens Calendar modal", async () => {
    const { container } = render(
      <AccessibilityProvider>
        <TimepieceWidget
          skin="pocket_watch"
          elapsedWorldSeconds={7200}
          timeOfDay="deep_indoor"
          highContrast={false}
          chronology={{
            timepiece_masked: true,
            season_name: "Winter",
            moon_phases: { Luna: "Waxing" },
          }}
          onProposeQuickSkip={() => {}}
        />
      </AccessibilityProvider>,
    );

    expect(screen.getByTestId("timepiece-masked-badge").textContent).toContain("Timepiece Masked");
    fireEvent.click(screen.getByRole("button", { name: "Calendar" }));
    expect(screen.getByRole("dialog", { name: "World Calendar and Cycles" })).toBeTruthy();
    expect(screen.getByText("Winter")).toBeTruthy();

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("CampaignSetupWizard recommends Ollama model by VRAM, pings provider & shows tutorial", async () => {
    const onOpenCharacterBuilder = vi.fn();
    const { container } = render(
      <AccessibilityProvider>
        <CampaignSetupWizard
          open
          gpuInfo={{
            gpu_report: { total_vram_gb: 16, gpu_names: ["RX 7800 XT"] },
            allocation_plan: {
              hardware_tier: "tier_b_local",
              default_image_backend: "local",
              default_tts_backend: "local",
            },
          } as never}
          onOpenCharacterBuilder={onOpenCharacterBuilder}
          onComplete={() => {}}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    expect(screen.getByTestId("ollama-model-recommendation").textContent).toContain("qwen2.5:14b");
    fireEvent.click(screen.getByRole("button", { name: "Test Provider Ping" }));
    expect(screen.getByTestId("provider-ping-status")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Next Step" }));
    fireEvent.click(screen.getByRole("button", { name: "Open Character Builder" }));
    expect(onOpenCharacterBuilder).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Interactive Quick-Start Tutorial" }));
    expect(screen.getByRole("list", { name: "Quick-Start Tutorial Checklist" })).toBeTruthy();

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });

  it("CharacterWorkspace, CampaignOpsDrawer, Studios & CAPTCHA Option A bridge work cleanly", async () => {
    const onSheetAction = vi.fn(async () => ({ content: "<h1>Hero</h1>" }));
    const openCaptchaWindow = vi.fn(async () => ({
      html: "<html><body>Verified</body></html>",
      url: "https://example.com/srd",
    }));
    const onResumeBrowserCapture = vi.fn();
    vi.stubGlobal("meddahDesktop", {
      shellKind: "electron",
      platform: "linux",
      openCaptchaWindow,
    });

    const { container } = render(
      <AccessibilityProvider>
        <CharacterWorkspace onSheetAction={onSheetAction} />
        <CampaignOpsDrawer
          open
          lifecycle={{
            reports: [{ session_id: "sess_1", checkpoint_id: "cp_001" }],
          }}
          onClose={() => {}}
        />
        <WorldAndDirectorStudio onStudioAction={vi.fn(async () => ({ npcs: [] }))} />
        <RulesetAndCompendiumStudio />
        <UrlSubpageAndCaptchaModal
          candidates={[]}
          pausedJob={{
            job_id: "j_cap",
            source_name: "srd",
            status: "paused_captcha",
            captcha_pause: {
              paused_url: "https://example.com/srd",
              challenge_vendor: "cloudflare",
              reason: "challenge",
            },
          }}
          onToggleCandidate={() => {}}
          onIngestSelected={() => {}}
          onResumeBrowserCapture={onResumeBrowserCapture}
          onSubmitManualContent={() => {}}
          onSkipSubpage={() => {}}
          onClose={() => {}}
        />
      </AccessibilityProvider>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Export HTML Sheet" }));
    await waitFor(() => {
      expect(onSheetAction).toHaveBeenCalledWith("export_sheet_text", { format: "html" });
    });

    expect(screen.getByText("sess_1")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: "Open Browser Verification Window (Option A)" }),
    );
    await waitFor(() => {
      expect(openCaptchaWindow).toHaveBeenCalledWith("https://example.com/srd");
      expect(onResumeBrowserCapture).toHaveBeenCalledWith(
        "https://example.com/srd",
        "<html><body>Verified</body></html>",
      );
    });

    const violations = await runWcagAudit(container);
    expect(violations).toEqual([]);
  });
});
