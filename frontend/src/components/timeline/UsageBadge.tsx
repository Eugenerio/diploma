"use client";

import type { TokenUsage, TurnUsage } from "@/lib/types";
import {
  describeCallUsage,
  describeTurnUsage,
  formatCallUsage,
  formatTurnUsage,
} from "@/lib/usage";

/**
 * What one model call cost, shown next to the step that made it.
 *
 * Deliberately quiet: the trace is read to follow the reasoning, and the cost is
 * a footnote to that, not the headline. An unmeasured call is dimmer still and
 * says so in words — never "0".
 */
export function UsageBadge({ usage }: { usage: TokenUsage }) {
  return (
    <span
      data-testid="usage-badge"
      title={describeCallUsage(usage)}
      className={
        "font-mono text-[10px] whitespace-nowrap " +
        (usage.reported ? "text-ink-3" : "text-ink-4 italic")
      }
    >
      {formatCallUsage(usage)}
    </span>
  );
}

/** The turn's total, for the end of a completed turn. */
export function TurnUsageLine({ usage }: { usage: TurnUsage }) {
  const measured = usage.calls - usage.calls_missing_usage;
  return (
    <span
      data-testid="turn-usage"
      title={describeTurnUsage(usage)}
      className={
        "font-mono text-[10px] " + (measured > 0 ? "text-ink-3" : "text-ink-4 italic")
      }
    >
      {formatTurnUsage(usage)}
    </span>
  );
}
