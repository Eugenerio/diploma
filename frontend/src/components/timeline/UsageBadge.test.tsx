import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { TokenUsage, TurnUsage } from "@/lib/types";
import { TurnUsageLine, UsageBadge } from "./UsageBadge";

const usage: TokenUsage = {
  agent: "sprint_coach",
  node: "sprint_coach",
  model: "gemini-test-1.0",
  input_tokens: 29066,
  output_tokens: 240,
  reasoning_tokens: 60,
  cached_input_tokens: null,
  total_tokens: 29306,
  round_kind: "tool_call",
  duration_ms: 1400,
  attempts: 1,
  reported: true,
};

describe("UsageBadge", () => {
  it("shows what the call cost", () => {
    render(<UsageBadge usage={usage} />);
    expect(screen.getByTestId("usage-badge")).toHaveTextContent(
      "29,066 in · 240 out (60 thinking)",
    );
  });

  it("carries the detail in a tooltip", () => {
    render(<UsageBadge usage={usage} />);
    const title = screen.getByTestId("usage-badge").getAttribute("title") ?? "";
    expect(title).toContain("model gemini-test-1.0");
    expect(title).toContain("tool-calling round");
  });

  it("never renders a zero for a call the provider did not measure", () => {
    render(<UsageBadge usage={{
      ...usage, reported: false, input_tokens: null, output_tokens: null,
      reasoning_tokens: null, total_tokens: null,
    }} />);
    const badge = screen.getByTestId("usage-badge");
    expect(badge).toHaveTextContent("tokens not reported");
    expect(badge.textContent).not.toContain("0");
  });

  it("dims an unmeasured call so it reads differently from a measured one", () => {
    const { unmount } = render(<UsageBadge usage={usage} />);
    const measured = screen.getByTestId("usage-badge").className;
    unmount();

    render(<UsageBadge usage={{ ...usage, reported: false }} />);
    expect(screen.getByTestId("usage-badge").className).not.toEqual(measured);
  });
});

const turn: TurnUsage = {
  calls: 19,
  input_tokens: 144806,
  output_tokens: 4220,
  reasoning_tokens: 0,
  calls_missing_usage: 0,
  by_agent: [
    { agent: "sprint_coach", calls: 2, calls_missing_usage: 0, input_tokens: 58133, output_tokens: 380,
      reasoning_tokens: 0 },
  ],
};

describe("TurnUsageLine", () => {
  it("shows the turn total", () => {
    render(<TurnUsageLine usage={turn} />);
    expect(screen.getByTestId("turn-usage")).toHaveTextContent(
      "19 calls · 144,806 in · 4,220 out",
    );
  });

  it("lists the per-agent split in its tooltip", () => {
    render(<TurnUsageLine usage={turn} />);
    expect(screen.getByTestId("turn-usage").getAttribute("title"))
      .toContain("sprint_coach: 2 calls");
  });

  it("says nothing was measured rather than showing zeros", () => {
    render(<TurnUsageLine usage={{
      ...turn, calls_missing_usage: 19, input_tokens: 0, output_tokens: 0,
    }} />);
    expect(screen.getByTestId("turn-usage")).toHaveTextContent(
      "19 calls · tokens not reported",
    );
  });
});
