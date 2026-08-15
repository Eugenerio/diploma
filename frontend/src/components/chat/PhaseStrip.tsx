"use client";

import { useApp } from "@/context/AppContext";
import type { GraphPhase } from "@/lib/types";

/**
 * The turn's status strip: what the system is doing right now, and — the whole
 * point of it — an unmistakable stop when it is waiting for the user.
 *
 * The supervisor's complaint was that nothing on screen said the graph had
 * paused. So `awaiting_approval` is styled differently from every working
 * phase, says so in words, and persists until a decision is submitted instead
 * of passing by like the others.
 */

const ORDER: GraphPhase[] = [
  "planning", "modelling", "scheduling", "auditing", "proposing", "done",
];

const SHORT: Record<GraphPhase, string> = {
  planning: "Plan",
  modelling: "Model",
  scheduling: "Schedule",
  auditing: "Risks",
  proposing: "Proposals",
  awaiting_approval: "Your decision",
  done: "Answer",
};

export function PhaseStrip() {
  const { phase, isStreaming, awaitingApproval } = useApp();

  // Visible while a turn is running and for as long as the gate is open.
  if (!awaitingApproval && (!isStreaming || !phase)) return null;

  const waiting = awaitingApproval || phase?.phase === "awaiting_approval";
  const activeIndex = phase ? ORDER.indexOf(phase.phase) : -1;

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="phase-strip"
      className={
        "flex items-center gap-3 border-b px-6 py-2 " +
        (waiting
          ? "border-ok/40 bg-[#12241a]"
          : "border-hairline bg-surface-1")
      }
    >
      <span
        className={
          "inline-block h-[7px] w-[7px] shrink-0 rounded-full " +
          (waiting ? "bg-ok" : "bg-agent-planner animate-pulse")
        }
      />
      <span
        className={
          "text-[12px] font-medium " + (waiting ? "text-ok-soft" : "text-ink-1")
        }
        data-testid="phase-label"
      >
        {waiting ? "Paused — awaiting your approval" : phase?.label}
      </span>

      {waiting ? (
        <span className="text-[11px] text-ink-2">
          The schedule will not change until you decide.
        </span>
      ) : (
        <span className="ml-auto hidden items-center gap-1.5 md:flex">
          {ORDER.map((p, i) => (
            <span
              key={p}
              className={
                "text-[10px] uppercase tracking-[0.1em] " +
                (i === activeIndex
                  ? "text-ink-0"
                  : i < activeIndex
                    ? "text-ink-3"
                    : "text-ink-4")
              }
            >
              {i > 0 && <span className="mr-1.5 text-ink-4">·</span>}
              {SHORT[p]}
            </span>
          ))}
        </span>
      )}
    </div>
  );
}
