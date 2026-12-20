import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SafetyContractDrawer } from "../features/workspace/SafetyContractDrawer.tsx";
import { XCardPauseModal } from "../features/workspace/XCardPauseModal.tsx";
import { runWcagAudit } from "./wcagHelper.ts";

afterEach(() => {
  cleanup();
});

describe("PR 8E Frontend Safety Isolation & host_player X-Card Resolution", () => {
  it("XCardPauseModal allows host_player to resolve an X-Card pause while blocking player", async () => {
    const pauseState = {
      active_xcard_pause: {
        xcard_id: "xc_1",
        mode: "pause_and_rewrite",
        anonymous: true,
        paused: true,
      },
    };

    const { container, rerender } = render(
      <XCardPauseModal safety={pauseState} seatRole="host_player" />,
    );
    expect(screen.getByRole("button", { name: "Rewind Beat & Resume" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Resume Scene" })).toBeTruthy();
    await runWcagAudit(container);

    rerender(<XCardPauseModal safety={pauseState} seatRole="player" />);
    expect(screen.queryByRole("button", { name: "Resume Scene" })).toBeNull();
    expect(
      screen.getByText("Waiting for Host / GM to adjust the scene and resume."),
    ).toBeTruthy();
  });

  it("SafetyContractDrawer initializes inputs from seat_lines/seat_veils and shows merged table badges", async () => {
    const { container } = render(
      <SafetyContractDrawer
        open
        safety={{
          lines: ["spiders", "body_horror"],
          veils: ["torture", "public_humiliation"],
          seat_lines: ["body_horror"],
          seat_veils: [],
          line_count: 2,
          veil_count: 2,
        }}
        onClose={() => {}}
      />,
    );

    const linesInput = screen.getByLabelText(
      /Hard Lines/i,
    ) as HTMLInputElement;
    const veilsInput = screen.getByLabelText(
      /^Veils \(/i,
    ) as HTMLInputElement;

    expect(linesInput.value).toBe("body_horror");
    expect(veilsInput.value).toBe("");
    expect(screen.getByText("Table Line: spiders")).toBeTruthy();
    expect(screen.getByText("Table Veil: torture")).toBeTruthy();
    await runWcagAudit(container);
  });
});
