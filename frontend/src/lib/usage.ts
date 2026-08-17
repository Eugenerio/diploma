import type { TokenUsage, TurnUsage } from "./types";

/**
 * Formatting for token usage.
 *
 * One rule runs through all of it: **a count the provider did not report is
 * shown as "not reported", never as 0.** Zero is a measurement; a blank is not,
 * and a reviewer reading "0 tokens" off the screen would conclude the call was
 * free. The backend is careful about this distinction and the UI has to be too.
 */

const NOT_REPORTED = "tokens not reported";

function n(value: number): string {
  return value.toLocaleString("en-US");
}

/**
 * Money, at four decimals because a single call costs a fraction of a cent and
 * rounding to two would show most of them as $0.00 — the very reading this code
 * is careful to avoid.
 */
export function formatMoney(
  cost: number | null | undefined,
  currency: string | null | undefined,
): string | null {
  if (cost == null) return null;
  const amount = cost.toFixed(4);
  return currency === "USD" || !currency ? `$${amount}` : `${amount} ${currency}`;
}

/** `1,240 in · 180 out` for one call, or the not-reported note. */
export function formatCallUsage(usage: TokenUsage): string {
  if (!usage.reported) return NOT_REPORTED;

  const parts: string[] = [];
  if (usage.input_tokens != null) parts.push(`${n(usage.input_tokens)} in`);
  if (usage.output_tokens != null) parts.push(`${n(usage.output_tokens)} out`);
  if (!parts.length) return NOT_REPORTED;

  let text = parts.join(" · ");
  // Thinking tokens are already inside `out` — labelled "of which" so nobody
  // adds them on top.
  if (usage.reasoning_tokens) {
    text += ` (${n(usage.reasoning_tokens)} thinking)`;
  }
  if (usage.attempts > 1) {
    text += ` · ${usage.attempts} attempts`;
  }
  const money = formatMoney(usage.cost, usage.currency);
  if (money) text += ` · ${money}`;
  return text;
}

/** The long form, for a tooltip: everything recorded about the call. */
export function describeCallUsage(usage: TokenUsage): string {
  const lines = [
    `${usage.agent}${usage.node ? ` · ${usage.node}` : ""}`,
    usage.round_kind === "tool_call" ? "tool-calling round" : "final answer",
    usage.model ? `model ${usage.model}` : "model not reported",
    `${usage.duration_ms} ms`,
  ];

  if (!usage.reported) {
    lines.push("The provider returned no usage metadata for this call, so its");
    lines.push("token counts are unknown — not zero.");
  } else {
    if (usage.input_tokens != null) lines.push(`input ${n(usage.input_tokens)}`);
    if (usage.output_tokens != null) {
      lines.push(
        `output ${n(usage.output_tokens)}` +
        (usage.reasoning_tokens
          ? ` (includes ${n(usage.reasoning_tokens)} thinking tokens)`
          : ""),
      );
    }
    if (usage.cached_input_tokens) {
      lines.push(`of the input, ${n(usage.cached_input_tokens)} was read from cache`);
    }
    if (usage.attempts > 1) {
      lines.push(
        `${usage.attempts} attempts were made after a rate limit; this is their total`,
      );
    }
    const money = formatMoney(usage.cost, usage.currency);
    lines.push(
      money
        ? `cost ${money} at the configured rate`
        : "cost unknown: this model has no configured price",
    );
  }
  return lines.join("\n");
}

/** `19 calls · 24,102 in · 3,180 out` for a whole turn. */
export function formatTurnUsage(turn: TurnUsage): string {
  const calls = `${n(turn.calls)} call${turn.calls === 1 ? "" : "s"}`;
  const measured = turn.calls - turn.calls_missing_usage;
  if (measured <= 0) return `${calls} · ${NOT_REPORTED}`;

  let text = `${calls} · ${n(turn.input_tokens)} in · ${n(turn.output_tokens)} out`;
  if (turn.reasoning_tokens) text += ` (${n(turn.reasoning_tokens)} thinking)`;
  const money = formatMoney(turn.cost, turn.currency);
  if (money) text += ` · ${money}`;
  // Say so when the total rests on only some of the calls: it is a lower bound.
  if (turn.calls_missing_usage > 0) {
    text += ` · ${n(turn.calls_missing_usage)} of ${n(turn.calls)} unmeasured`;
  }
  return text;
}

/** The tooltip for a turn total: the per-agent split, biggest first. */
export function describeTurnUsage(turn: TurnUsage): string {
  const lines: string[] = [];
  if (turn.calls_missing_usage === turn.calls) {
    lines.push(
      "No call in this turn reported usage metadata, so the token totals are",
      "unknown rather than zero.",
      "",
    );
  } else if (turn.calls_missing_usage > 0) {
    lines.push(
      `${turn.calls_missing_usage} of ${turn.calls} calls reported no usage, so`,
      "these totals are a lower bound.",
      "",
    );
  }
  lines.push("Per agent (input · output):");
  for (const agent of [...turn.by_agent].sort((a, b) => b.input_tokens - a.input_tokens)) {
    const measured = agent.calls - agent.calls_missing_usage;
    // "0 · 0" would read as "this agent was free". Say what is true instead.
    const money = formatMoney(agent.cost, turn.currency);
    const figures = measured > 0
      ? `${n(agent.input_tokens)} · ${n(agent.output_tokens)}` + (money ? `, ${money}` : "")
      : "not reported";
    lines.push(
      `  ${agent.agent}: ${agent.calls} call${agent.calls === 1 ? "" : "s"}, ${figures}`,
    );
  }
  if (turn.unpriced_models?.length) {
    lines.push(
      "",
      `No configured price for: ${turn.unpriced_models.join(", ")} — the money`,
      "figures leave those calls out.",
    );
  }
  lines.push("", "Output includes thinking tokens, as the provider bills them.");
  return lines.join("\n");
}

/** Total tokens across a set of artefacts, for an agent-level subtotal. */
export function sumArtifactUsage(
  usages: (TokenUsage | null | undefined)[],
): { input: number; output: number; measured: number; total: number } {
  let input = 0;
  let output = 0;
  let measured = 0;
  let total = 0;
  for (const usage of usages) {
    if (!usage) continue;
    total += 1;
    if (!usage.reported) continue;
    measured += 1;
    input += usage.input_tokens ?? 0;
    output += usage.output_tokens ?? 0;
  }
  return { input, output, measured, total };
}
