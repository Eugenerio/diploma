import { describe, expect, it } from "vitest";

import type { TokenUsage, TurnUsage } from "./types";
import {
  describeCallUsage,
  describeTurnUsage,
  formatCallUsage,
  formatMoney,
  formatTurnUsage,
  sumArtifactUsage,
} from "./usage";

function call(overrides: Partial<TokenUsage> = {}): TokenUsage {
  return {
    agent: "planner",
    node: "planner",
    model: "gemini-test-1.0",
    input_tokens: 1240,
    output_tokens: 180,
    reasoning_tokens: null,
    cached_input_tokens: null,
    total_tokens: 1420,
    round_kind: "final",
    duration_ms: 812,
    attempts: 1,
    reported: true,
    ...overrides,
  };
}

function turn(overrides: Partial<TurnUsage> = {}): TurnUsage {
  return {
    calls: 9,
    input_tokens: 24102,
    output_tokens: 3180,
    reasoning_tokens: 0,
    calls_missing_usage: 0,
    by_agent: [
      { agent: "planner", calls: 2, calls_missing_usage: 0, input_tokens: 4000, output_tokens: 500,
        reasoning_tokens: 0 },
      { agent: "sprint_coach", calls: 2, calls_missing_usage: 0, input_tokens: 18000, output_tokens: 900,
        reasoning_tokens: 0 },
    ],
    ...overrides,
  };
}

describe("formatCallUsage", () => {
  it("shows input and output with thousands separators", () => {
    expect(formatCallUsage(call())).toBe("1,240 in · 180 out");
  });

  it("labels thinking tokens as part of output, not an addition", () => {
    expect(formatCallUsage(call({ output_tokens: 180, reasoning_tokens: 40 })))
      .toBe("1,240 in · 180 out (40 thinking)");
  });

  it("says how many attempts a retried call took", () => {
    expect(formatCallUsage(call({ attempts: 3 })))
      .toBe("1,240 in · 180 out · 3 attempts");
  });

  it("says 'not reported' rather than 0 when the provider sent no metadata", () => {
    const text = formatCallUsage(call({
      reported: false, input_tokens: null, output_tokens: null, total_tokens: null,
    }));
    expect(text).toBe("tokens not reported");
    expect(text).not.toContain("0");
  });

  it("does not invent a figure when reported is true but the counts are absent", () => {
    expect(formatCallUsage(call({ input_tokens: null, output_tokens: null })))
      .toBe("tokens not reported");
  });
});

describe("describeCallUsage", () => {
  it("names the model, node and round kind", () => {
    const text = describeCallUsage(call({ round_kind: "tool_call" }));
    expect(text).toContain("planner");
    expect(text).toContain("tool-calling round");
    expect(text).toContain("model gemini-test-1.0");
    expect(text).toContain("812 ms");
  });

  it("spells out that an unmeasured call is unknown, not free", () => {
    const text = describeCallUsage(call({ reported: false, input_tokens: null }));
    expect(text).toContain("no usage metadata");
    expect(text).toContain("not zero");
  });

  it("explains that output already contains the thinking tokens", () => {
    expect(describeCallUsage(call({ reasoning_tokens: 40 })))
      .toContain("includes 40 thinking tokens");
  });

  it("mentions cache reads when there were any", () => {
    expect(describeCallUsage(call({ cached_input_tokens: 900 })))
      .toContain("read from cache");
  });

  it("explains that a retried call's figure is the total of its attempts", () => {
    expect(describeCallUsage(call({ attempts: 2 }))).toContain("their total");
  });
});

describe("formatTurnUsage", () => {
  it("totals the turn", () => {
    expect(formatTurnUsage(turn())).toBe("9 calls · 24,102 in · 3,180 out");
  });

  it("uses the singular for one call", () => {
    expect(formatTurnUsage(turn({ calls: 1 }))).toContain("1 call ·");
  });

  it("reports nothing measured rather than zeros", () => {
    const text = formatTurnUsage(turn({
      calls: 9, calls_missing_usage: 9, input_tokens: 0, output_tokens: 0,
    }));
    expect(text).toBe("9 calls · tokens not reported");
  });

  it("flags a partial total as resting on fewer calls", () => {
    expect(formatTurnUsage(turn({ calls_missing_usage: 2 })))
      .toContain("2 of 9 unmeasured");
  });
});

describe("describeTurnUsage", () => {
  it("lists the per-agent split biggest first", () => {
    const text = describeTurnUsage(turn());
    expect(text.indexOf("sprint_coach")).toBeLessThan(text.indexOf("planner"));
  });

  it("warns when the totals are a lower bound", () => {
    expect(describeTurnUsage(turn({ calls_missing_usage: 3 })))
      .toContain("lower bound");
  });

  it("warns when nothing at all was measured", () => {
    expect(describeTurnUsage(turn({ calls_missing_usage: 9 })))
      .toContain("unknown rather than zero");
  });
});

describe("sumArtifactUsage", () => {
  it("adds up only the calls that were measured", () => {
    const summed = sumArtifactUsage([
      call({ input_tokens: 100, output_tokens: 10 }),
      call({ input_tokens: 200, output_tokens: 20 }),
      call({ reported: false, input_tokens: null, output_tokens: null }),
      null,
      undefined,
    ]);
    expect(summed).toEqual({ input: 300, output: 30, measured: 2, total: 3 });
  });

  it("reports zero measured when nothing was reported", () => {
    const summed = sumArtifactUsage([call({ reported: false, input_tokens: null })]);
    expect(summed.measured).toBe(0);
    expect(summed.total).toBe(1);
  });
});

describe("the never-zero rule, per agent", () => {
  it("says 'not reported' for an agent whose calls were all unmeasured", () => {
    const text = describeTurnUsage(turn({
      calls: 2, calls_missing_usage: 2, input_tokens: 0, output_tokens: 0,
      by_agent: [{ agent: "modeler", calls: 2, calls_missing_usage: 2,
                   input_tokens: 0, output_tokens: 0, reasoning_tokens: 0 }],
    }));
    expect(text).toContain("modeler: 2 calls, not reported");
    expect(text).not.toContain("0 · 0");
  });

  it("still shows a genuine zero when the call was measured", () => {
    const text = describeTurnUsage(turn({
      calls: 1, calls_missing_usage: 0, input_tokens: 0, output_tokens: 0,
      by_agent: [{ agent: "modeler", calls: 1, calls_missing_usage: 0,
                   input_tokens: 0, output_tokens: 0, reasoning_tokens: 0 }],
    }));
    expect(text).toContain("modeler: 1 call, 0 · 0");
  });
});

describe("money", () => {
  it("shows a per-call cost at four decimals, since a call costs a fraction of a cent", () => {
    expect(formatCallUsage(call({ cost: 0.000822, currency: "USD" })))
      .toBe("1,240 in · 180 out · $0.0008");
  });

  it("shows a turn cost", () => {
    expect(formatTurnUsage(turn({ cost: 0.013412, currency: "USD" })))
      .toContain("$0.0134");
  });

  it("omits money entirely when the call could not be costed", () => {
    const text = formatCallUsage(call({ cost: null, currency: null }));
    expect(text).toBe("1,240 in · 180 out");
    expect(text).not.toContain("$");
  });

  it("never renders $0.00 as a stand-in for an unknown cost", () => {
    const text = formatTurnUsage(turn({
      calls: 9, calls_missing_usage: 9, input_tokens: 0, output_tokens: 0,
      cost: null,
    }));
    expect(text).toBe("9 calls · tokens not reported");
    expect(text).not.toContain("$");
  });

  it("names a non-USD currency instead of assuming a dollar sign", () => {
    expect(formatMoney(1.5, "EUR")).toBe("1.5000 EUR");
    expect(formatMoney(1.5, "USD")).toBe("$1.5000");
    expect(formatMoney(null, "USD")).toBeNull();
  });

  it("says so in the tooltip when a model has no configured price", () => {
    expect(describeCallUsage(call({ cost: null })))
      .toContain("no configured price");
  });

  it("warns in the tooltip when some models were left out of the money total", () => {
    expect(describeTurnUsage(turn({ cost: 0.01, currency: "USD",
                                    unpriced_models: ["mystery-model"] })))
      .toContain("No configured price for: mystery-model");
  });
});
