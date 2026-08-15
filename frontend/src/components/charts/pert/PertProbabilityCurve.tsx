"use client";

import { useMemo, useState } from "react";
import type { StochasticResultPayload } from "@/lib/blackboard";
import { EmptyState } from "@/components/shared/EmptyState";
import { EYEBROW_MONO } from "@/lib/ui";

interface Props {
  result: StochasticResultPayload;
  width?: number;
  height?: number;
}

export function PertProbabilityCurve({ result, width = 560, height = 220 }: Props) {
  const entries = useMemo(() => {
    return Object.entries(result.p_by_day)
      .map(([d, p]) => ({ day: Number(d), p: Number(p) }))
      .sort((a, b) => a.day - b.day);
  }, [result.p_by_day]);

  const [targetDay, setTargetDay] = useState<number>(
    Math.round(result.expected_project_duration),
  );

  if (entries.length === 0) {
    return <EmptyState title="No probability data." className="p-4" />;
  }

  const minDay = entries[0].day;
  const maxDay = entries[entries.length - 1].day;
  const padX = 36;
  const padY = 20;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const xFor = (d: number) => padX + ((d - minDay) / Math.max(1, maxDay - minDay)) * innerW;
  const yFor = (p: number) => padY + (1 - p) * innerH;

  const cdfPath = entries
    .map((e, i) => `${i === 0 ? "M" : "L"}${xFor(e.day).toFixed(1)},${yFor(e.p).toFixed(1)}`)
    .join(" ");

  // Clamp the typed/stale target into the current distribution's range so the
  // marker and probability stay meaningful when a new result arrives.
  const clampedDay = Math.min(maxDay, Math.max(minDay, targetDay || minDay));

  const pTarget = entries.find((e) => e.day === clampedDay)?.p
    ?? entries.reduce((best, e) => (e.day <= clampedDay && e.p > best ? e.p : best), 0);
  const quantileDay = (targetP: number) => {
    return entries.find((e) => e.p >= targetP)?.day ?? entries[entries.length - 1].day;
  };
  const markers = [
    { label: "P50", day: quantileDay(0.5), color: "#7db7a5" },
    { label: "P90", day: quantileDay(0.9), color: "#d2a45f" },
    { label: "P95", day: quantileDay(0.95), color: "#d06b6b" },
  ];

  return (
    <div className="border border-hairline-2 bg-surface-0 p-4">
      <h3 className={`${EYEBROW_MONO} mb-3`}>
        § PERT — finish-date distribution
      </h3>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        height={height}
        preserveAspectRatio="xMinYMin meet"
        className="block"
      >
        <line x1={padX} y1={height - padY} x2={width - padX} y2={height - padY} stroke="#444" />
        <line x1={padX} y1={padY} x2={padX} y2={height - padY} stroke="#444" />
        <path d={cdfPath} fill="none" stroke="#ddd" strokeWidth={1.5} />
        {markers.map((m, i) => (
          <g key={m.label}>
            <line
              x1={xFor(m.day)}
              y1={padY}
              x2={xFor(m.day)}
              y2={height - padY}
              stroke={m.color}
              strokeDasharray="4 4"
              opacity={0.85}
            />
            <text
              x={xFor(m.day) + 4}
              y={padY + 12 + i * 13}
              fill={m.color}
              fontSize="10"
              fontFamily="monospace"
            >
              {m.label} d{m.day}
            </text>
          </g>
        ))}
        <line
          x1={xFor(result.expected_project_duration)}
          y1={padY}
          x2={xFor(result.expected_project_duration)}
          y2={height - padY}
          stroke="#888"
          strokeDasharray="3 3"
        />
        <line
          x1={xFor(clampedDay)}
          y1={padY}
          x2={xFor(clampedDay)}
          y2={height - padY}
          stroke="#f2b134"
          strokeDasharray="1 2"
        />
        <text x={padX} y={height - 4} fill="#888" fontSize="10" fontFamily="monospace">
          day {minDay}
        </text>
        <text x={width - padX - 28} y={height - 4} fill="#888" fontSize="10" fontFamily="monospace">
          day {maxDay}
        </text>
        <text x={4} y={padY + 6} fill="#888" fontSize="10" fontFamily="monospace">1.0</text>
        <text x={4} y={height - padY} fill="#888" fontSize="10" fontFamily="monospace">0.0</text>
      </svg>
      <div className="mt-3 font-mono text-[11px] text-ink-0 flex items-center gap-3">
        <span className="text-ink-2">P(finish by day</span>
        <input
          type="number"
          value={targetDay}
          min={minDay}
          max={maxDay}
          onChange={(e) => setTargetDay(Number(e.target.value))}
          className="w-16 bg-surface-3 border border-hairline-2 px-2 py-1 text-ink-0"
        />
        <span className="text-ink-2">)</span>
        <span className="text-[#f2b134]">= {(pTarget * 100).toFixed(1)}%</span>
        <span className="ml-auto text-[10px] text-ink-3">
          μ {result.expected_project_duration.toFixed(1)} · σ {result.std_dev.toFixed(2)}
        </span>
      </div>
      <div className="mt-2 flex gap-3 font-mono text-[10px]">
        {markers.map((m) => (
          <span key={m.label} style={{ color: m.color }}>
            {m.label} day {m.day}
          </span>
        ))}
      </div>
    </div>
  );
}
