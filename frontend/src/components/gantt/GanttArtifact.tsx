"use client";

import { useMemo, useState, useCallback, useRef, useEffect } from "react";
import { useApp } from "@/context/AppContext";
import type { ScheduledTask } from "@/lib/types";
import GanttTooltip from "./GanttTooltip";
import GanttDefs from "./GanttDefs";
import DependencyArrows from "./DependencyArrows";
import { GanttDiff } from "./GanttDiff";
import {
  ROW_H, BAR_H, BAR_Y, LABEL_W, HEADER_H,
  pxPerDayFor, xPosFor, totalWidthFor, totalHeightFor, buildPersonNameMap,
} from "./ganttScale";

const EMPTY_SCHEDULED_TASKS: ScheduledTask[] = [];

// Vivid, distinct colors for person assignment — easy to tell apart.
const PERSON_COLORS = [
  "#5b8def", "#e8845a", "#59b89d", "#c674d4", "#d4c44e",
  "#e06b8a", "#5ac9e8", "#8bc44e", "#d49b5a", "#8a8ae0",
];

export function GanttArtifact() {
  const { schedule, people, previewProposalId, proposals } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(0);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [mousePos, setMousePos] = useState({ x: 0, y: 0 });

  const scheduledTasks = schedule?.tasks ?? EMPTY_SCHEDULED_TASKS;
  const previewProposal = previewProposalId
    ? proposals.find(p => p.id === previewProposalId)
    : undefined;
  const projectDuration = Math.max(
    schedule?.project_duration ?? 0,
    previewProposal?.diff.after?.project_duration ?? 0,
  );

  const personColorMap = useMemo(() => {
    const map = new Map<string, string>();
    people.forEach((p, i) => map.set(p.id, PERSON_COLORS[i % PERSON_COLORS.length]));
    return map;
  }, [people]);

  const personNameMap = useMemo(() => buildPersonNameMap(people), [people]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    setContainerWidth(el.clientWidth);
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) setContainerWidth(e.contentRect.width);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Always fit horizontally — never scroll. For very long projects, bars
  // may get thin but the whole chart is visible at a glance.
  const pxPerDay = pxPerDayFor(containerWidth, projectDuration);

  const markers = useMemo(() => {
    if (projectDuration <= 0) return [0];
    // Pick the smallest "nice" step whose pixel width is at least MIN_PX,
    // so axis labels never collide regardless of container width.
    const MIN_PX = 44;
    const minStep = pxPerDay > 0 ? Math.max(1, Math.ceil(MIN_PX / pxPerDay)) : 5;
    const nice = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000];
    const step = nice.find(s => s >= minStep) ?? nice[nice.length - 1];
    const m: number[] = [];
    for (let d = 0; d <= projectDuration; d += step) m.push(d);
    // Only append the final-duration tick when it's far enough from the
    // previous one to not crash into its label.
    if (m.length === 0 || (projectDuration - m[m.length - 1]) * pxPerDay >= MIN_PX) {
      if (m[m.length - 1] !== projectDuration) m.push(projectDuration);
    }
    return m;
  }, [projectDuration, pxPerDay]);

  const xPos = useCallback((day: number) => xPosFor(day, pxPerDay), [pxPerDay]);

  const totalW = totalWidthFor(projectDuration, pxPerDay);
  const totalH = totalHeightFor(scheduledTasks.length);

  const rowIdx = useMemo(() => {
    const m = new Map<string, number>();
    scheduledTasks.forEach((t, i) => m.set(t.id, i));
    return m;
  }, [scheduledTasks]);

  const { predecessors, successors } = useMemo(() => {
    const preds = new Map<string, Set<string>>();
    const succs = new Map<string, Set<string>>();
    for (const t of scheduledTasks) {
      if (!preds.has(t.id)) preds.set(t.id, new Set());
      if (!succs.has(t.id)) succs.set(t.id, new Set());
      for (const dep of t.dependencies) {
        preds.get(t.id)!.add(dep);
        if (!succs.has(dep)) succs.set(dep, new Set());
        succs.get(dep)!.add(t.id);
      }
    }
    return { predecessors: preds, successors: succs };
  }, [scheduledTasks]);

  // Highlight chain when hovering a task (ancestors + descendants).
  const highlightedIds = useMemo(() => {
    if (!hoveredId) return null;
    const ids = new Set<string>([hoveredId]);
    const q1 = [hoveredId];
    while (q1.length) {
      const id = q1.pop()!;
      for (const pred of predecessors.get(id) ?? []) {
        if (!ids.has(pred)) { ids.add(pred); q1.push(pred); }
      }
    }
    const q2 = [hoveredId];
    while (q2.length) {
      const id = q2.pop()!;
      for (const succ of successors.get(id) ?? []) {
        if (!ids.has(succ)) { ids.add(succ); q2.push(succ); }
      }
    }
    return ids;
  }, [hoveredId, predecessors, successors]);

  if (scheduledTasks.length === 0) {
    return <div ref={containerRef} className="w-full" />;
  }

  if (containerWidth === 0) {
    return <div ref={containerRef} className="w-full" style={{ minHeight: totalH + 24 }} />;
  }

  const hoveredTask = hoveredId ? scheduledTasks.find(s => s.id === hoveredId) ?? null : null;

  return (
    <div
      ref={containerRef}
      className="relative w-full"
      style={{ overflow: "hidden" }}
    >
      {people.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 mb-2 text-[11px]">
          <span className="text-ink-3 uppercase tracking-wide text-[10px]">Team</span>
          {people.map(p => (
            <span key={p.id} className="flex items-center gap-1.5 text-ink-1">
              <span
                className="inline-block w-[8px] h-[8px] rounded-[2px]"
                style={{ background: personColorMap.get(p.id) ?? "#555" }}
              />
              {p.name}
              {p.skills.length > 0 && (
                <span className="text-ink-3 text-[10px]">
                  {p.skills.slice(0, 3).join(" · ")}
                </span>
              )}
            </span>
          ))}
        </div>
      )}
      <div className="relative">
        <svg
          viewBox={`0 0 ${totalW} ${totalH + 16}`}
          width="100%"
          height={totalH + 16}
          preserveAspectRatio="none"
          className="block select-none"
          style={{ padding: "8px 0" }}
        >
          {/* Grid */}
          {markers.map(d => (
            <g key={`g-${d}`}>
              <line x1={xPos(d)} y1={HEADER_H} x2={xPos(d)} y2={totalH} stroke="#181818" strokeWidth={1} />
              <text
                x={xPos(d)} y={18}
                textAnchor="middle" fill="#444" fontSize={10}
                fontFamily="var(--font-sans), system-ui, sans-serif"
              >
                {d}d
              </text>
            </g>
          ))}

          {/* Row backgrounds */}
          {scheduledTasks.map((_, i) => (
            <rect
              key={`row-${i}`}
              x={0} y={HEADER_H + i * ROW_H} width={totalW} height={ROW_H}
              fill={i % 2 === 1 ? "rgba(255,255,255,0.015)" : "none"}
            />
          ))}

          <line x1={0} y1={HEADER_H} x2={totalW} y2={HEADER_H} stroke="#222" strokeWidth={1} />
          <line x1={LABEL_W} y1={0} x2={LABEL_W} y2={totalH} stroke="#1a1a1a" strokeWidth={1} />

          <DependencyArrows
            scheduledTasks={scheduledTasks}
            rowIdx={rowIdx}
            highlightedIds={highlightedIds}
            xPos={xPos}
            headerH={HEADER_H}
            rowH={ROW_H}
          />

          <GanttDefs scheduledTasks={scheduledTasks} personColorMap={personColorMap} />

          {scheduledTasks.map((t, i) => {
            const y = HEADER_H + i * ROW_H;
            const bx = xPos(t.early_start);
            const bw = Math.max(6, xPos(t.early_finish) - bx);
            const crit = t.is_critical;
            const hovered = hoveredId === t.id;
            const assignees = t.assigned_to ?? [];
            const personColor = assignees.length === 1 ? personColorMap.get(assignees[0]) ?? null : null;
            const multiGrad = assignees.length >= 2 ? `url(#grad-${t.id})` : null;
            const barFill = multiGrad ?? personColor ?? (crit ? "#c45555" : "#222");
            const inPath = !highlightedIds || highlightedIds.has(t.id);
            const dimmed = highlightedIds && !inPath;
            const barOpacity = dimmed ? 0.15 : crit ? 0.9 : 0.5;

            return (
              <g key={t.id} data-task-id={t.id} style={{ transition: "opacity 0.15s ease-out" }}>
                <text
                  x={12} y={y + ROW_H / 2 + 1}
                  dominantBaseline="middle"
                  fill={crit ? "#ddd" : "#555"}
                  fontSize={11}
                  fontWeight={crit ? 600 : 400}
                  opacity={dimmed ? 0.25 : crit ? 1 : 0.7}
                  fontFamily="var(--font-sans), system-ui, sans-serif"
                >
                  {t.name.length > 32 ? t.name.slice(0, 30) + "…" : t.name}
                </text>

                <g
                  className="gantt-bar"
                  onMouseEnter={(e: React.MouseEvent) => { setHoveredId(t.id); setMousePos({ x: e.clientX, y: e.clientY }); }}
                  onMouseMove={(e: React.MouseEvent) => setMousePos({ x: e.clientX, y: e.clientY })}
                  onMouseLeave={() => setHoveredId(null)}
                >
                  <rect x={bx} y={y + 2} width={bw} height={ROW_H - 4} fill="transparent" />
                  <rect
                    x={bx} y={y + BAR_Y} width={bw} height={BAR_H}
                    rx={4} ry={4}
                    fill={barFill}
                    stroke={hovered ? "#fff" : crit && (personColor || multiGrad) ? "#c45555" : "none"}
                    strokeWidth={hovered ? 1 : crit && (personColor || multiGrad) ? 1.5 : 0}
                    opacity={hovered ? 1 : barOpacity}
                  />
                  {crit && (personColor || multiGrad) && (
                    <circle cx={bx + 6} cy={y + BAR_Y + 5} r={2.5} fill="#c45555" />
                  )}
                  {bw > 32 && (() => {
                    const initials = assignees
                      .map(id => {
                        const nm = personNameMap.get(id) ?? id;
                        return (nm.trim()[0] || "").toUpperCase();
                      })
                      .filter(Boolean)
                      .join("");
                    const label = initials && bw > 60
                      ? `${initials} · ${t.duration}d`
                      : `${t.duration}d`;
                    return (
                      <text
                        x={bx + bw / 2} y={y + ROW_H / 2 + 1}
                        textAnchor="middle" dominantBaseline="middle"
                        fill="rgba(255,255,255,0.95)"
                        fontSize={10} fontWeight={500}
                        fontFamily="var(--font-sans), system-ui, sans-serif"
                      >
                        {label}
                      </text>
                    );
                  })()}
                </g>
              </g>
            );
          })}
        </svg>
        <GanttDiff />
      </div>

      {hoveredTask && (
        <GanttTooltip
          task={hoveredTask}
          mousePos={mousePos}
          personColorMap={personColorMap}
          personNameMap={personNameMap}
        />
      )}
    </div>
  );
}
