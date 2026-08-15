"use client";

import type { CrashResultPayload } from "@/lib/blackboard";
import { EYEBROW_MONO } from "@/lib/ui";

interface Props {
  crashResult: CrashResultPayload;
  width?: number;
  height?: number;
}

export function CostTimeCurve({
  crashResult, width = 560, height = 220,
}: Props) {
  const { original, optimized, crashed, cost } = crashResult;

  // Coordinates: x = cost (PLN), y = duration (days). Include (0, original)
  // and (cost, optimized).
  const padL = 56;
  const padR = 20;
  const padT = 20;
  const padB = 32;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;

  const maxCost = Math.max(cost * 1.1, 1);
  const maxDur = Math.max(original * 1.05, 1);
  const minDur = Math.max(0, optimized - (original - optimized) * 0.5);

  const xFor = (c: number) => padL + (c / maxCost) * innerW;
  const yFor = (d: number) => padT + (1 - (d - minDur) / (maxDur - minDur)) * innerH;

  const saved = original - optimized;

  return (
    <div className="border border-hairline-2 bg-surface-0 p-4">
      <h3 className={`${EYEBROW_MONO} mb-3`}>
        § Cost–time — Pareto frontier
      </h3>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        height={height}
        preserveAspectRatio="xMinYMin meet"
        className="block"
      >
        {/* axes */}
        <line x1={padL} y1={height - padB} x2={width - padR} y2={height - padB} stroke="#444" />
        <line x1={padL} y1={padT} x2={padL} y2={height - padB} stroke="#444" />

        {/* original-duration baseline */}
        <line
          x1={padL}
          y1={yFor(original)}
          x2={width - padR}
          y2={yFor(original)}
          stroke="#555"
          strokeDasharray="3 3"
        />

        {/* segment from original to optimized */}
        <line
          x1={xFor(0)}
          y1={yFor(original)}
          x2={xFor(cost)}
          y2={yFor(optimized)}
          stroke="#ddd"
          strokeWidth={1.5}
        />

        {/* original point */}
        <circle cx={xFor(0)} cy={yFor(original)} r={3.5} fill="#888" />
        <text x={xFor(0) + 6} y={yFor(original) - 6} fill="#888"
              fontSize="10" fontFamily="monospace">
          original · {original}d
        </text>

        {/* optimized point */}
        <circle
          cx={xFor(cost)}
          cy={yFor(optimized)}
          r={5}
          fill="#f2b134"
        >
          <title>
            {`cost ${cost.toFixed(0)} PLN · ${optimized}d · saved ${saved}d`}
          </title>
        </circle>
        <text x={xFor(cost) + 8} y={yFor(optimized) + 4} fill="#f2b134"
              fontSize="10" fontFamily="monospace">
          optimized · {optimized}d
        </text>

        {/* axis labels */}
        <text x={padL} y={height - 8} fill="#666"
              fontSize="9" fontFamily="monospace">0</text>
        <text x={width - padR - 30} y={height - 8} fill="#666"
              fontSize="9" fontFamily="monospace">
          {maxCost.toFixed(0)} PLN
        </text>
        <text x={4} y={padT + 6} fill="#666"
              fontSize="9" fontFamily="monospace">
          {maxDur.toFixed(0)}d
        </text>
        <text x={4} y={height - padB} fill="#666"
              fontSize="9" fontFamily="monospace">
          {minDur.toFixed(0)}d
        </text>
      </svg>
      <div className="mt-3 font-mono text-[11px] text-ink-0">
        <span className="text-ink-2">saved</span> {saved}d{" "}
        <span className="text-ink-2">· cost</span> {cost.toFixed(0)} PLN{" "}
        <span className="text-ink-2">· crashed</span>{" "}
        {Object.entries(crashed).map(([k, v]) => `${k}:${v}`).join(", ") || "(none)"}
      </div>
    </div>
  );
}
