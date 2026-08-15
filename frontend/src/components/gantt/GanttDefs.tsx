import { ScheduledTask } from "@/lib/types";

interface GanttDefsProps {
  scheduledTasks: ScheduledTask[];
  personColorMap: Map<string, string>;
}

export default function GanttDefs({ scheduledTasks, personColorMap }: GanttDefsProps) {
  return (
    <defs>
      <marker id="arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
        <path d="M0,0 L6,3 L0,6 Z" fill="#444" opacity="0.5" />
      </marker>
      {/* Gradients for multi-person bars */}
      {scheduledTasks.map((t) => {
        const assignees = t.assigned_to ?? [];
        if (assignees.length < 2) return null;
        const colors = assignees.map((id) => personColorMap.get(id) ?? "#555");
        return (
          <linearGradient key={`grad-${t.id}`} id={`grad-${t.id}`} x1="0" y1="0" x2="1" y2="0">
            {colors.map((c, ci) => (
              <stop key={ci} offset={`${(ci / (colors.length - 1)) * 100}%`} stopColor={c} />
            ))}
          </linearGradient>
        );
      })}
    </defs>
  );
}
