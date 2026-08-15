"use client";

import type { WhatIfPayload } from "@/lib/blackboard";
import { SUBLABEL_MONO } from "@/lib/ui";

function fmtDays(value: unknown, empty = "-") {
  return typeof value === "number" && Number.isFinite(value)
    ? `${Math.round(value)}d`
    : empty;
}

function signed(value: unknown) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "-";
  const rounded = Math.round(value);
  return `${rounded > 0 ? "+" : ""}${rounded}`;
}

function signedDays(value: unknown) {
  const valueText = signed(value);
  return valueText === "-" ? valueText : `${valueText}d`;
}

function severityTone(severity: string) {
  if (severity === "high") return "text-danger";
  if (severity === "medium") return "text-warn";
  return "text-ok";
}

export function WhatIfResult({
  result,
  compact = false,
}: {
  result: WhatIfPayload;
  compact?: boolean;
}) {
  if (result.error) {
    const choices = result.matches?.length
      ? result.matches
      : result.available_task_ids;
    return (
      <section className="border border-[#2a1b1b] bg-[#120808] rounded p-3 text-[12px] text-danger-soft">
        <div className="font-mono text-[10px] uppercase tracking-[0.16em] text-danger">
          what-if failed
        </div>
        <div className="mt-2">{result.error}</div>
        {choices && choices.length > 0 && (
          <div className="mt-2 font-mono text-[10px] text-[#7d6a6a]">
            available: {choices.slice(0, 8).join(", ")}
          </div>
        )}
      </section>
    );
  }

  const risk = result.risk_delta ?? {};
  const severityDelta = risk.delta_by_severity ?? {};
  const changedTasks = result.tasks_changed ?? [];

  return (
    <section className="border border-hairline-2 bg-surface-0 rounded p-3 text-ink-1">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="font-mono text-[10px] uppercase tracking-[0.16em] text-ok">
            what-if simulation
          </div>
          <div className="mt-1 text-[13px] text-ink-0">
            {result.task_id ? (
              <span className="font-mono">{result.task_id}</span>
            ) : (
              "Counterfactual"
            )}
          </div>
        </div>
        <div className="font-mono text-[10px] text-ink-3 text-right">
          {result.committed_schedule_mutated === false ? "no state mutation" : "state unknown"}
        </div>
      </div>

      <div className={`grid ${compact ? "grid-cols-3" : "grid-cols-4"} gap-2 mt-3`}>
        <Metric label="committed" value={fmtDays(result.before_project_duration)} />
        <Metric label="projected" value={fmtDays(result.after_project_duration)} strong />
        <Metric
          label="delta"
          value={signedDays(result.duration_delta)}
          tone={
            typeof result.duration_delta === "number" && result.duration_delta > 0
              ? "text-warn"
              : "text-ok-soft"
          }
        />
        {!compact && (
          <Metric
            label="task"
            value={`${fmtDays(result.before_task_duration)} -> ${fmtDays(result.after_task_duration)}`}
          />
        )}
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 text-[11px]">
        <div className="border-t border-hairline pt-2">
          <div className={SUBLABEL_MONO}>
            risk total
          </div>
          <div className="mt-1 flex items-baseline gap-1.5 text-ink-0">
            <span>{risk.before_total ?? "-"}</span>
            <span className="font-mono text-[10px] text-ink-3">to</span>
            <span>{risk.after_total ?? "-"}</span>
            <span className="ml-2 font-mono text-ink-2">
              ({signed(risk.total_delta)})
            </span>
          </div>
        </div>
        <div className="border-t border-hairline pt-2">
          <div className={SUBLABEL_MONO}>
            critical path
          </div>
          <div className={result.critical_changed ? "mt-1 text-warn" : "mt-1 text-ok-soft"}>
            {result.critical_changed ? "changed" : "unchanged"}
          </div>
        </div>
      </div>

      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 font-mono text-[10px]">
        {(["high", "medium", "low"] as const).map((severity) => (
          <span key={severity} className={severityTone(severity)}>
            {severity}: {signed(severityDelta[severity] ?? 0)}
          </span>
        ))}
      </div>

      {!compact && changedTasks.length > 0 && (
        <div className="mt-3 border-t border-hairline pt-2">
          <div className={SUBLABEL_MONO}>
            changed tasks
          </div>
          <div className="mt-1 font-mono text-[10px] text-ink-2 leading-5">
            {changedTasks.slice(0, 12).join(", ")}
            {changedTasks.length > 12 ? ` +${changedTasks.length - 12}` : ""}
          </div>
        </div>
      )}
    </section>
  );
}

function Metric({
  label,
  value,
  strong,
  tone = "text-ink-0",
}: {
  label: string;
  value: string;
  strong?: boolean;
  tone?: string;
}) {
  return (
    <div className="border border-hairline rounded bg-surface-1 px-2 py-2">
      <div className={SUBLABEL_MONO}>
        {label}
      </div>
      <div className={`mt-1 tabular-nums ${strong ? "text-[16px]" : "text-[13px]"} ${tone}`}>
        {value}
      </div>
    </div>
  );
}
