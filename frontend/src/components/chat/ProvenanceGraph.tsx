"use client";

import { EYEBROW_MONO } from "@/lib/ui";

interface Node {
  label: string;      // "Kind (agent)"
  agent?: string;
  kind?: string;
}

interface Props {
  open: boolean;
  onClose: () => void;
  chainText: string;   // same " ← " joined string as ProvenanceChain
}

export function ProvenanceGraph({ open, onClose, chainText }: Props) {
  if (!open) return null;

  const nodes: Node[] = chainText.split(" ← ").map((raw) => {
    const m = raw.match(/^(.*)\s+\((.*)\)$/);
    if (m) return { label: raw, kind: m[1], agent: m[2] };
    return { label: raw };
  });

  const nodeW = 160;
  const nodeH = 42;
  const gapY = 28;
  const width = 380;
  const height = nodes.length * (nodeH + gapY) + 60;

  return (
    <div
      className="fixed inset-0 bg-black/70 z-50 flex items-center justify-center"
      onClick={onClose}
    >
      <div
        className="bg-surface-1 border border-hairline-2 p-6"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between mb-4">
          <h2 className={EYEBROW_MONO}>
            § provenance graph
          </h2>
          <button
            onClick={onClose}
            className="font-mono text-[11px] text-ink-3 hover:text-ink-0"
          >
            close
          </button>
        </header>
        <svg width={width} height={height} className="block">
          {nodes.map((n, i) => {
            const x = (width - nodeW) / 2;
            const y = 20 + i * (nodeH + gapY);
            return (
              <g key={i}>
                <rect x={x} y={y} width={nodeW} height={nodeH}
                      fill="none" stroke="#555" strokeWidth={1} />
                <text x={x + 10} y={y + 18} fill="#ddd"
                      fontSize="11" fontFamily="monospace">
                  {n.kind ?? n.label}
                </text>
                {n.agent && (
                  <text x={x + 10} y={y + 32} fill="#888"
                        fontSize="10" fontFamily="monospace">
                    {n.agent}
                  </text>
                )}
                {i < nodes.length - 1 && (
                  <line
                    x1={width / 2}
                    y1={y + nodeH}
                    x2={width / 2}
                    y2={y + nodeH + gapY}
                    stroke="#555"
                    strokeDasharray="2 3"
                  />
                )}
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
