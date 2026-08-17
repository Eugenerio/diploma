"use client";

import { useState } from "react";
import type { Artifact } from "@/lib/types";
import { payloadAs, type ToolCallPayload, type ToolResultPayload } from "@/lib/blackboard";
import { UsageBadge } from "./UsageBadge";

export function ToolCallRow({ step }: { step: Artifact }) {
  const [expanded, setExpanded] = useState(false);

  // ToolCall carries { tool, args? }; ToolResult carries { tool, result?, error? }.
  const tool = step.kind === "ToolResult"
    ? payloadAs<ToolResultPayload>(step).tool
    : payloadAs<ToolCallPayload>(step).tool;

  const args = step.kind === "ToolCall"
    ? payloadAs<ToolCallPayload>(step).args
    : undefined;

  const result = step.kind === "ToolResult"
    ? payloadAs<ToolResultPayload>(step).result
    : undefined;

  const error = step.kind === "ToolResult"
    ? payloadAs<ToolResultPayload>(step).error
    : undefined;

  const summary = result
    ? Object.entries(result).slice(0, 3).map(([k, v]) => `${k}:${formatVal(v)}`).join(" · ")
    : args
    ? Object.entries(args).slice(0, 2).map(([k, v]) => `${k}=${formatVal(v)}`).join(" ")
    : "";

  const icon = step.kind === "ToolCall" ? "→" : "←";

  return (
    <div
      className="font-mono text-[11px] leading-5 cursor-pointer hover:bg-surface-1"
      onClick={() => setExpanded(!expanded)}
    >
      <div className="flex justify-between gap-2">
        <span className="text-ink-3">
          {icon} <span className="text-ink-2">{tool}</span>
          {summary && <span className="text-ink-3"> · {summary}</span>}
          {error && <span className="text-danger-soft"> · error: {formatVal(error)}</span>}
        </span>
        <span className="flex items-baseline gap-2 shrink-0">
          {step.usage && <UsageBadge usage={step.usage} />}
          <span className="text-ink-3">{step.elapsed_ms}ms</span>
        </span>
      </div>
      {expanded && (result || args || error) && (
        <pre className="mt-1 p-2 bg-surface-0 text-ink-2 text-[10px] overflow-x-auto">
          {JSON.stringify(result ?? args ?? { error }, null, 2)}
        </pre>
      )}
    </div>
  );
}

function formatVal(v: unknown): string {
  if (Array.isArray(v)) return `[${v.length}]`;
  if (typeof v === "object" && v !== null) return "{…}";
  if (typeof v === "string" && v.length > 20) return v.slice(0, 20) + "…";
  return String(v);
}
