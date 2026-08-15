"use client";

import type { ScheduleResult } from "@/lib/types";
import { EmptyState } from "@/components/shared/EmptyState";
import { EYEBROW_MONO } from "@/lib/ui";

interface Props {
  schedule: ScheduleResult;
  capacities: Record<string, number>;
  /** Intrinsic viewBox width. The SVG itself scales to 100% of container. */
  width?: number;
  /** Minimum intrinsic height; the chart grows beyond it for many resources. */
  height?: number;
}

function pickTickStep(maxDay: number): number {
  if (maxDay <= 30) return 5;
  if (maxDay <= 80) return 10;
  if (maxDay <= 200) return 20;
  if (maxDay <= 500) return 50;
  return 100;
}

const SHADES = {
  idle: "#1a1a1a",        // 0% used
  partial: "#555",        // < 100% (in use, headroom)
  full: "#bbb",           // exactly at capacity
  over: "#e88",           // demand > capacity (overage — bottleneck)
};

export function ResourceHistogram({
  schedule, capacities, width = 560, height: minHeight = 260,
}: Props) {
  const resources = Object.keys(capacities);
  if (resources.length === 0) {
    return <EmptyState title="No resource constraints — nothing to show." className="p-4" />;
  }

  const maxDay = schedule.project_duration || 1;

  const demand: Record<string, number[]> = Object.fromEntries(
    resources.map((r) => [r, Array(maxDay).fill(0)]),
  );
  for (const t of schedule.tasks) {
    if (!t.resources) continue;
    for (const [rk, rv] of Object.entries(t.resources)) {
      if (!(rk in demand)) continue;
      for (let d = t.early_start; d < t.early_finish && d < maxDay; d++) {
        demand[rk][d] += rv as number;
      }
    }
  }

  // Compute padL dynamically from the longest label so "concrete_mixer (2)"
  // doesn't overflow into the bars.
  const labels = resources.map((r) => `${r} (${capacities[r]})`);
  const longest = labels.reduce((m, s) => (s.length > m ? s.length : m), 0);
  const padL = Math.max(96, longest * 7 + 16);   // ~7px per mono char + margin
  const padR = 12;
  const padT = 44;                                // header + legend
  const padB = 28;
  const rowH = Math.max(28, (minHeight - padT - padB) / resources.length);
  const height = padT + padB + rowH * resources.length;
  const innerW = width - padL - padR;
  const cellW = innerW / maxDay;
  const tickStep = pickTickStep(maxDay);

  // Per-row stats (peak demand + overage day count) so the user can read it
  // at a glance without inspecting individual cells.
  const stats: Record<string, { peak: number; overDays: number }> = {};
  for (const r of resources) {
    const cap = capacities[r];
    let peak = 0;
    let overDays = 0;
    for (const d of demand[r]) {
      if (d > peak) peak = d;
      if (d > cap) overDays += 1;
    }
    stats[r] = { peak, overDays };
  }

  return (
    <div className="border border-hairline-2 bg-surface-0 p-4">
      <h3 className={`${EYEBROW_MONO} mb-2`}>
        § Resources — demand vs capacity
      </h3>
      {/* Legend — explains the four shades the cells use. */}
      <div className="flex items-center gap-3 mb-3 font-mono text-[10px] text-ink-2">
        <LegendSwatch fill={SHADES.idle}    label="idle" />
        <LegendSwatch fill={SHADES.partial} label="in use" />
        <LegendSwatch fill={SHADES.full}    label="at capacity" />
        <LegendSwatch fill={SHADES.over}    label="overage (bottleneck)" />
      </div>
      <div className="w-full overflow-hidden">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          width="100%"
          height={height}
          preserveAspectRatio="xMinYMin meet"
          className="block"
        >
          {resources.map((r, i) => {
            const y = padT + i * rowH;
            const cap = capacities[r];
            const { peak, overDays } = stats[r];
            return (
              <g key={r}>
                <text
                  x={8}
                  y={y + rowH / 2 - 4}
                  fontSize="11"
                  fontFamily="monospace"
                  fill="#ccc"
                >
                  {r} ({cap})
                </text>
                <text
                  x={8}
                  y={y + rowH / 2 + 10}
                  fontSize="9"
                  fontFamily="monospace"
                  fill={overDays > 0 ? "#e88" : "#666"}
                >
                  peak {peak}{overDays > 0 ? ` · ${overDays}d over` : ""}
                </text>
                {demand[r].map((d, day) => {
                  const util = d / cap;
                  const fill =
                    util === 0
                      ? SHADES.idle
                      : util < 1
                      ? SHADES.partial
                      : util === 1
                      ? SHADES.full
                      : SHADES.over;
                  return (
                    <rect
                      key={day}
                      x={padL + day * cellW}
                      y={y + 4}
                      width={Math.max(0.5, cellW)}
                      height={rowH - 10}
                      fill={fill}
                    >
                      <title>{`day ${day + 1} · ${d}/${cap}`}</title>
                    </rect>
                  );
                })}
                <line
                  x1={padL}
                  y1={y + 4}
                  x2={padL + innerW}
                  y2={y + 4}
                  stroke="#333"
                  strokeWidth={0.5}
                />
              </g>
            );
          })}
          {Array.from({ length: Math.floor(maxDay / tickStep) + 1 }).map((_, i) => {
            const d = i * tickStep;
            if (d > maxDay) return null;
            return (
              <text
                key={d}
                x={padL + d * cellW}
                y={height - 6}
                fontSize="9"
                fontFamily="monospace"
                fill="#666"
                textAnchor="middle"
              >
                {d}
              </text>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

function LegendSwatch({ fill, label }: { fill: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        className="inline-block"
        style={{ width: 10, height: 10, background: fill, border: "1px solid #2a2a2a" }}
      />
      <span>{label}</span>
    </span>
  );
}
