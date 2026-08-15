import { ScheduledTask } from "@/lib/types";

interface DependencyArrowsProps {
  scheduledTasks: ScheduledTask[];
  rowIdx: Map<string, number>;
  highlightedIds: Set<string> | null;
  xPos: (day: number) => number;
  headerH: number;
  rowH: number;
}

export default function DependencyArrows({
  scheduledTasks,
  rowIdx,
  highlightedIds,
  xPos,
  headerH,
  rowH,
}: DependencyArrowsProps) {
  return (
    <>
      {scheduledTasks.map((t, ti) =>
        t.dependencies.map((dep, di) => {
          const fi = rowIdx.get(dep);
          if (fi === undefined) return null;
          const from = scheduledTasks[fi];

          const fromX = xPos(from.early_finish);
          const fromY = headerH + fi * rowH + rowH / 2;
          const toX = xPos(t.early_start);
          const toY = headerH + ti * rowH + rowH / 2;

          // Simple routing: go right from source, drop down, go right to target
          // Offset the vertical segment slightly per dependency index to avoid stacking
          const midX = fromX + 8 + di * 6;

          const arrowInPath = !highlightedIds || (highlightedIds.has(dep) && highlightedIds.has(t.id));

          return (
            <path
              key={`arr-${dep}-${t.id}`}
              d={`M${fromX},${fromY} H${midX} V${toY} H${toX}`}
              fill="none"
              stroke={arrowInPath && highlightedIds ? "#888" : "#444"}
              strokeWidth={arrowInPath && highlightedIds ? 1.5 : 1}
              opacity={arrowInPath ? 0.6 : 0.1}
              style={{ transition: "opacity 0.15s ease-out, stroke 0.15s ease-out" }}
              markerEnd="url(#arrow)"
            />
          );
        })
      )}
    </>
  );
}
