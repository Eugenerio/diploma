"use client";

import { useEffect, useState } from "react";
import type { LLMErrorEvent } from "@/lib/types";
import { EYEBROW } from "@/lib/ui";

/**
 * A model-provider failure, rendered as a framed notice rather than as an
 * ordinary assistant message — the point is that this is *not* the system
 * answering. `message` comes from the backend already written for a project
 * manager; the frontend adds the countdown and the node attribution.
 */
export function LLMErrorCard({ error }: { error: LLMErrorEvent }) {
  const transient = error.is_transient;
  const accent = transient ? "warn" : "danger";

  return (
    <div
      role="alert"
      aria-live="polite"
      data-testid="llm-error-card"
      className={
        "mt-3 rounded-lg border-l-2 px-3.5 py-3 " +
        (transient
          ? "border-l-warn border border-hairline-2 bg-surface-3"
          : "border-l-danger border border-hairline-2 bg-surface-3")
      }
    >
      <div className="flex items-baseline justify-between gap-3">
        <span
          className={
            "text-[10px] uppercase tracking-[0.1em] " +
            (transient ? "text-warn-soft" : "text-danger-soft")
          }
        >
          {HEADINGS[error.kind]}
        </span>
        <span className={EYEBROW}>{stageLabel(error.failed_at_node)}</span>
      </div>

      <p className="mt-1.5 text-[13px] leading-[1.6] text-ink-1">
        {error.message}
      </p>

      {transient && error.retry_after_seconds != null && (
        // Keyed on the value so a new error restarts the countdown by
        // remounting, instead of resetting state from inside an effect.
        <RetryCountdown
          key={error.retry_after_seconds}
          seconds={error.retry_after_seconds}
          accent={accent}
        />
      )}

      {error.attempts > 1 && (
        <p className="mt-1.5 text-[10px] text-ink-3">
          {error.attempts} attempts made automatically.
        </p>
      )}
    </div>
  );
}

const HEADINGS: Record<LLMErrorEvent["kind"], string> = {
  rate_limit: "Usage limit reached",
  auth: "Not configured",
  unavailable: "Model service unavailable",
  unknown: "Could not complete the turn",
};

/** Internal node names are implementation detail; show the user-facing stage. */
const STAGE_LABELS: Record<string, string> = {
  planner: "while drafting the work breakdown",
  modeler: "while choosing the scheduling model",
  scheduler: "while computing the schedule",
  quality_a: "while checking risks",
  quality_b: "while checking risks",
  sprint_coach: "while preparing proposals",
  coach_revise: "while preparing proposals",
  explainer: "while writing the answer",
};

function stageLabel(node: string): string {
  return STAGE_LABELS[node] ?? "during this turn";
}

function RetryCountdown({
  seconds, accent,
}: { seconds: number; accent: "warn" | "danger" }) {
  const [left, setLeft] = useState(seconds);

  useEffect(() => {
    if (seconds <= 0) return;
    const id = setInterval(() => {
      setLeft(prev => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => clearInterval(id);
  }, [seconds]);

  return (
    <p
      className={
        "mt-2 font-mono text-[11px] " +
        (accent === "warn" ? "text-warn-soft" : "text-danger-soft")
      }
      data-testid="llm-error-countdown"
    >
      {left > 0
        ? `Limit should clear in ${left}s — the message you sent was not lost.`
        : "You can send the message again now."}
    </p>
  );
}
