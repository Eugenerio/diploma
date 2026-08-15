import { describe, expect, it } from "vitest";

import { impactLine } from "./impact";

const base = { duration_delta: 0, cost_delta: 0, critical_path_changed: false };

describe("impactLine", () => {
  it("renders the spec's example verbatim", () => {
    expect(impactLine({ ...base, duration_delta: -4, cost_delta: 120000 }))
      .toBe("−4 days, +120,000 PLN");
  });

  it("says plainly when nothing changes", () => {
    expect(impactLine(base)).toBe("no change to the finish date, no extra cost");
  });

  it("uses the singular for one day", () => {
    expect(impactLine({ ...base, duration_delta: -1 }))
      .toBe("−1 day, no extra cost");
  });

  it("marks a longer schedule with a plus", () => {
    expect(impactLine({ ...base, duration_delta: 3 }))
      .toBe("+3 days, no extra cost");
  });

  it("reports a saving as a negative cost", () => {
    expect(impactLine({ ...base, cost_delta: -5000 }))
      .toBe("no change to the finish date, −5,000 PLN");
  });

  it("flags a critical-path change", () => {
    expect(impactLine({ ...base, duration_delta: -2, critical_path_changed: true }))
      .toBe("−2 days, no extra cost, critical path changes");
  });
});
