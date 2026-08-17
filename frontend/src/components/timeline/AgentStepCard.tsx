"use client";

import { useMemo, useState } from "react";
import type { Artifact } from "@/lib/types";
import {
  payloadAs,
  type MessagePayload,
  type ErrorPayload,
  type WarningPayload,
  type ApplyResultPayload,
  type ConcernPayload,
  type RebuttalPayload,
} from "@/lib/blackboard";
import { ToolCallRow } from "./ToolCallRow";
import { UsageBadge } from "./UsageBadge";
import { agentInfo } from "@/lib/agents";
import { sumArtifactUsage } from "@/lib/usage";

/** Extract the prose text from an artifact that carries a text/message field. */
function proseText(s: Artifact): string | undefined {
  switch (s.kind) {
    case "Message":
    case "Reply":
      return payloadAs<MessagePayload>(s).text;
    case "Error":
      return payloadAs<ErrorPayload>(s).message ?? payloadAs<MessagePayload>(s).text;
    case "Warning":
      return payloadAs<WarningPayload>(s).message;
    case "ApplyResult": {
      const p = payloadAs<ApplyResultPayload>(s);
      const applied = p.applied.length ? `applied ${p.applied.join(", ")}` : "nothing applied";
      const rejected = p.rejected.length ? ` · rejected ${p.rejected.join(", ")}` : "";
      const warnings = p.warnings.length ? ` · ${p.warnings.length} warning(s)` : "";
      return `${applied}${rejected}${warnings}`;
    }
    case "Concern": {
      const p = payloadAs<ConcernPayload>(s);
      const badge = p.round >= 1 ? ` [debate r${p.round}]` : "";
      return `${p.severity.toUpperCase()}: ${p.message}${badge}`;
    }
    case "Rebuttal": {
      const p = payloadAs<RebuttalPayload>(s);
      return `defends ${p.proposal_id}: ${p.argument}`;
    }
    default:
      return undefined;
  }
}

function isProse(kind: Artifact["kind"]): boolean {
  return (
    kind === "Message" ||
    kind === "Reply" ||
    kind === "Error" ||
    kind === "Warning" ||
    kind === "ApplyResult" ||
    kind === "Concern" ||
    kind === "Rebuttal"
  );
}

export function AgentStepCard({ agent, steps }: { agent: string; steps: Artifact[] }) {
  const [open, setOpen] = useState(true);

  const totalMs = useMemo(
    () => steps.reduce((s, x) => s + (x.elapsed_ms || 0), 0),
    [steps],
  );

  // What this agent's model calls cost, so the expensive agent is visible
  // without expanding every row.
  const tokens = useMemo(
    () => sumArtifactUsage(steps.map(s => s.usage)),
    [steps],
  );

  const info = agentInfo(agent);

  return (
    <div className="border border-hairline rounded p-3 mb-2 bg-surface-0">
      <button
        className="w-full text-left text-[12px] font-mono flex justify-between"
        style={{ color: info.color }}
        onClick={() => setOpen(!open)}
      >
        <span>{info.label}</span>
        <span className="flex items-baseline gap-2">
          {tokens.total > 0 && (
            <span
              className={tokens.measured > 0 ? "text-ink-3" : "text-ink-4 italic"}
              title={
                tokens.measured > 0
                  ? `${tokens.total} model call(s) by this agent: `
                    + `${tokens.input.toLocaleString("en-US")} input, `
                    + `${tokens.output.toLocaleString("en-US")} output tokens`
                  : `${tokens.total} model call(s) by this agent; the provider `
                    + "reported no token counts for them"
              }
            >
              {tokens.measured > 0
                ? `${tokens.input.toLocaleString("en-US")} in · `
                  + `${tokens.output.toLocaleString("en-US")} out`
                : "tokens n/r"}
            </span>
          )}
          <span className="text-ink-3">{totalMs}ms</span>
        </span>
      </button>
      {open && (
        <div className="mt-2 space-y-1">
          {(() => {
            // Collapse runs of the same silent-kind artifact into a single
            // "Artifact: Risk × 20" counter so the panel doesn't drown under
            // 20 identical "Artifact: Risk" rows when analyze_risks fires.
            // Also dedupe consecutive prose rows with identical text — the
            // Explainer posts a `Message` (from call_agent's final-text) AND
            // a `Reply` (with provenance), both carrying the same prose.
            const out: React.ReactNode[] = [];
            let lastProseText: string | null = null;
            let i = 0;
            while (i < steps.length) {
              const s = steps[i];
              if (s.kind === "ToolCall" || s.kind === "ToolResult") {
                out.push(<ToolCallRow key={s.step_id} step={s} />);
                lastProseText = null;
                i++;
                continue;
              }
              if (isProse(s.kind)) {
                const text = proseText(s);
                if (text && text !== lastProseText) {
                  out.push(
                    <div key={s.step_id} className="mt-2">
                      <div
                        className={`text-[12px] ${s.kind === "Error" ? "text-danger-soft" : s.kind === "Warning" ? "text-warn-soft" : "text-ink-2"}`}
                      >
                        {text}
                      </div>
                      {s.usage && (
                        <div className="mt-0.5">
                          <UsageBadge usage={s.usage} />
                        </div>
                      )}
                    </div>,
                  );
                  lastProseText = text;
                }
                i++;
                continue;
              }
              // Silent kind — count consecutive runs of the same kind.
              let runEnd = i;
              while (
                runEnd < steps.length &&
                steps[runEnd].kind === s.kind &&
                steps[runEnd].kind !== "ToolCall" &&
                steps[runEnd].kind !== "ToolResult" &&
                !isProse(steps[runEnd].kind)
              ) {
                runEnd++;
              }
              const count = runEnd - i;
              out.push(
                <div key={`${s.step_id}-run`} className="text-[11px] text-ink-3 font-mono">
                  Artifact: {s.kind}{count > 1 ? ` × ${count}` : ""}
                </div>,
              );
              lastProseText = null;
              i = runEnd;
            }
            return out;
          })()}
        </div>
      )}
    </div>
  );
}
