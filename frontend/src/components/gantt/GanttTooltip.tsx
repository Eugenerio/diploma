"use client";

import { ScheduledTask } from "@/lib/types";

interface GanttTooltipProps {
  task: ScheduledTask;
  mousePos: { x: number; y: number };
  personColorMap: Map<string, string>;
  personNameMap: Map<string, string>;
}

export default function GanttTooltip({ task: t, mousePos, personColorMap, personNameMap }: GanttTooltipProps) {
  const tipW = 260;
  const tipLeft = Math.max(8, mousePos.x - tipW - 20);
  const nearTop = mousePos.y < 250;

  return (
    <div
      className="fixed z-[100] bg-surface-3 border border-hairline-2 rounded-lg px-3.5 py-2.5 text-[11px] leading-[1.7] pointer-events-none"
      style={{
        left: tipLeft,
        ...(nearTop ? { top: mousePos.y + 20 } : { bottom: window.innerHeight - mousePos.y + 16 }),
        width: tipW,
        filter: "drop-shadow(0 4px 16px rgba(0,0,0,0.6))",
      }}
    >
      <div className="text-ink-0 font-medium text-[12px] mb-1.5">{t.name}</div>
      <div className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-ink-2">
        <span>duration</span>      <span className="text-ink-1 text-right tabular-nums">{t.duration} days</span>
        <span>earliest start</span> <span className="text-ink-1 text-right tabular-nums">day {t.early_start}</span>
        <span>earliest finish</span><span className="text-ink-1 text-right tabular-nums">day {t.early_finish}</span>
        <span>latest start</span>   <span className="text-ink-1 text-right tabular-nums">day {t.late_start}</span>
        <span>latest finish</span>  <span className="text-ink-1 text-right tabular-nums">day {t.late_finish}</span>
        <span>slack</span>
        <span className={`text-right tabular-nums ${t.slack === 0 ? "text-danger" : "text-ok"}`}>
          {t.slack === 0 ? "none (critical)" : `${t.slack} days`}
        </span>
        {t.assigned_to && t.assigned_to.length > 0 && (
          <>
            <span>assigned to</span>
            <span className="text-right">
              {t.assigned_to.map((pid, ai) => {
                const color = personColorMap.get(pid) ?? "#bbb";
                const name = personNameMap.get(pid) ?? pid;
                return (
                  <span key={pid}>
                    {ai > 0 && <span className="text-ink-3">, </span>}
                    <span style={{ color }}>{name}</span>
                  </span>
                );
              })}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
