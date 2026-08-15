"use client";

import { useEffect, useRef, useState } from "react";
import { useApp } from "@/context/AppContext";
import type { Proposal, ScheduledTask } from "@/lib/types";
import {
  ROW_H, BAR_H, BAR_Y, HEADER_H,
  pxPerDayFor, xPosFor, totalWidthFor, totalHeightFor,
} from "./ganttScale";

/**
 * Ghost outlines for a previewed proposal. Positions itself on top of the
 * responsive Gantt by measuring its own container width and computing the
 * same pxPerDay as GanttArtifact. Placed as an absolute overlay — the parent
 * must be position:relative.
 */
export function GanttDiff() {
  const { previewProposalId, proposals, schedule } = useApp();
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(0);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    setContainerWidth(el.clientWidth);
    const ro = new ResizeObserver(entries => {
      for (const e of entries) setContainerWidth(e.contentRect.width);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  if (!previewProposalId || !schedule) {
    return <div ref={containerRef} className="absolute inset-0 pointer-events-none" />;
  }

  const proposal: Proposal | undefined = proposals.find(p => p.id === previewProposalId);
  if (!proposal?.diff.after) {
    return <div ref={containerRef} className="absolute inset-0 pointer-events-none" />;
  }

  const projectDuration = Math.max(
    schedule.project_duration || 0,
    proposal.diff.after.project_duration || 0,
  );
  const scheduledTasks = schedule.tasks;

  const pxPerDay = pxPerDayFor(containerWidth, projectDuration);

  const afterMap = new Map<string, ScheduledTask>(
    proposal.diff.after.tasks.map(t => [t.id, t]),
  );

  const totalW = totalWidthFor(projectDuration, pxPerDay);
  const totalH = totalHeightFor(scheduledTasks.length);

  return (
    <div
      ref={containerRef}
      className="absolute inset-0 pointer-events-none"
    >
      {containerWidth > 0 && (
        <svg
          viewBox={`0 0 ${totalW} ${totalH + 16}`}
          width="100%"
          height={totalH + 16}
          preserveAspectRatio="none"
          className="block"
          style={{ padding: "8px 0" }}
        >
          {scheduledTasks.map((t, i) => {
            const previewTasks = previewTasksForRow(t, afterMap, proposal);
            if (previewTasks.length === 0) return null;
            const y = HEADER_H + i * ROW_H;
            const laneGap = previewTasks.length > 1 ? 2 : 0;
            const laneH = previewTasks.length > 1
              ? Math.max(5, (BAR_H - laneGap * (previewTasks.length - 1)) / previewTasks.length)
              : BAR_H;
            return (
              <g key={t.id}>
                {previewTasks.map((after, idx) => {
                  const xStart = xPosFor(after.early_start, pxPerDay);
                  const width = Math.max(4, (after.early_finish - after.early_start) * pxPerDay);
                  const yOffset = previewTasks.length > 1
                    ? y + BAR_Y + idx * (laneH + laneGap)
                    : y + BAR_Y;
                  return (
                    <rect
                      key={after.id}
                      x={xStart}
                      y={yOffset}
                      width={width}
                      height={laneH}
                      fill="rgba(89,184,157,0.08)"
                      stroke="#59b89d"
                      strokeWidth={1.5}
                      strokeDasharray="4 3"
                      rx={3}
                    />
                  );
                })}
              </g>
            );
          })}
          <text
            x={totalW - 8}
            y={14}
            textAnchor="end"
            fontSize={10}
            fill="#59b89d"
            fontFamily="var(--font-sans), system-ui, sans-serif"
          >
            Previewing {proposal.id}
          </text>
        </svg>
      )}
    </div>
  );
}

function previewTasksForRow(
  task: ScheduledTask,
  afterMap: Map<string, ScheduledTask>,
  proposal: Proposal,
): ScheduledTask[] {
  const direct = afterMap.get(task.id);
  if (direct && proposal.diff.tasks_changed.includes(task.id)) {
    return [direct];
  }

  const split = proposal.mutations.find(
    m => m.op === "split" && m.task_id === task.id,
  );
  if (!split) return [];

  const prefix = `${task.id}_`;
  return Array.from(afterMap.values())
    .filter(t => t.id.startsWith(prefix))
    .sort((a, b) => a.id.localeCompare(b.id));
}
