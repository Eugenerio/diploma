import type { ImpactStats } from "@/lib/types";

/**
 * One line stating what accepting a proposal does, in the units a project
 * manager cares about: days off the finish date, and money.
 *
 * Uses the typographic minus (U+2212) so "−4 days" reads as a quantity rather
 * than a hyphenated word.
 */
export function impactLine(impact: ImpactStats): string {
  const parts = [durationPart(impact.duration_delta), costPart(impact.cost_delta)];
  if (impact.critical_path_changed) parts.push("critical path changes");
  return parts.join(", ");
}

function durationPart(days: number): string {
  if (days === 0) return "no change to the finish date";
  const magnitude = Math.abs(days);
  const unit = magnitude === 1 ? "day" : "days";
  return days < 0 ? `−${magnitude} ${unit}` : `+${magnitude} ${unit}`;
}

function costPart(pln: number): string {
  if (pln === 0) return "no extra cost";
  const magnitude = Math.abs(Math.round(pln)).toLocaleString("en-US");
  return pln < 0 ? `−${magnitude} PLN` : `+${magnitude} PLN`;
}
