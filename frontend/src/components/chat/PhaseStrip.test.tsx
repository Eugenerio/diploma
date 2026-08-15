/**
 * Task A2 — the status strip must always say what the system is doing, and must
 * make a pause read differently from work in progress.
 */

import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PhaseStrip } from "./PhaseStrip";
import type { GraphPhase } from "@/lib/types";

const state: { current: Record<string, unknown> } = { current: {} };

vi.mock("@/context/AppContext", () => ({
  useApp: () => state.current,
}));

function phase(p: GraphPhase, label: string, node: string = p) {
  return { phase: p, node, label, is_terminal: p === "done" };
}

function renderStrip(overrides: Record<string, unknown>) {
  state.current = {
    phase: null, isStreaming: false, awaitingApproval: false, ...overrides,
  };
  return render(<PhaseStrip />);
}

beforeEach(() => {
  state.current = {};
});

describe("while a turn is running", () => {
  it("shows the current phase's label", () => {
    renderStrip({
      isStreaming: true,
      phase: phase("scheduling", "Computing the schedule"),
    });
    expect(screen.getByTestId("phase-label")).toHaveTextContent(
      "Computing the schedule",
    );
  });

  it("never shows an internal node name", () => {
    renderStrip({
      isStreaming: true,
      phase: phase("auditing", "Checking risks", "quality_a"),
    });
    const strip = screen.getByTestId("phase-strip");
    expect(strip.textContent).not.toContain("quality_a");
    expect(strip).toHaveTextContent("Checking risks");
  });

  it("is hidden when no turn is in flight", () => {
    renderStrip({ isStreaming: false, phase: null });
    expect(screen.queryByTestId("phase-strip")).toBeNull();
  });
});

describe("at the approval gate", () => {
  it("says the system is paused and waiting for the user", () => {
    renderStrip({
      awaitingApproval: true,
      phase: phase("awaiting_approval", "Awaiting your approval", "await_approval"),
    });
    const strip = screen.getByTestId("phase-strip");
    expect(strip).toHaveTextContent("Paused — awaiting your approval");
    expect(strip).toHaveTextContent("The schedule will not change until you decide.");
  });

  it("persists after the stream ends, unlike every working phase", () => {
    // isStreaming is false once `awaiting_approval` arrives, yet the strip must
    // stay on screen — that persistence is the whole point of the gate.
    renderStrip({ awaitingApproval: true, isStreaming: false, phase: null });
    expect(screen.getByTestId("phase-strip")).toHaveTextContent(
      "Paused — awaiting your approval",
    );
  });

  it("is styled differently from a working phase", () => {
    renderStrip({
      isStreaming: true,
      phase: phase("scheduling", "Computing the schedule"),
    });
    const working = screen.getByTestId("phase-strip").className;
    cleanupRender();

    renderStrip({ awaitingApproval: true, phase: null });
    const waiting = screen.getByTestId("phase-strip").className;

    expect(waiting).not.toEqual(working);
  });
});

/** The global afterEach cleanup runs between tests, not inside one. */
function cleanupRender() {
  document.body.innerHTML = "";
}
