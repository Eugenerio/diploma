import type { Person } from "@/lib/types";

// Shared Gantt layout constants — single source of truth for GanttArtifact
// and the GanttDiff overlay, which must agree pixel-for-pixel.
export const ROW_H = 32;
export const BAR_H = 18;
export const BAR_Y = (ROW_H - BAR_H) / 2;
export const LABEL_W = 170;
export const HEADER_H = 26;
export const PAD = 12;

/** Fit-to-width day scale: the whole project always fits the container. */
export function pxPerDayFor(containerWidth: number, projectDuration: number): number {
  return containerWidth > 0 && projectDuration > 0
    ? (containerWidth - LABEL_W - PAD) / projectDuration
    : 2;
}

/** x coordinate of a given day in the Gantt coordinate space. */
export function xPosFor(day: number, pxPerDay: number): number {
  return LABEL_W + day * pxPerDay;
}

export function totalWidthFor(projectDuration: number, pxPerDay: number): number {
  return LABEL_W + projectDuration * pxPerDay + PAD;
}

export function totalHeightFor(taskCount: number): number {
  return taskCount * ROW_H + HEADER_H;
}

export function buildPersonNameMap(people: Person[]): Map<string, string> {
  const map = new Map<string, string>();
  for (const p of people) map.set(p.id, p.name);
  return map;
}
