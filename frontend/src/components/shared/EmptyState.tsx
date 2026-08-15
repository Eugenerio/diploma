import { cn } from "@/lib/utils";

/**
 * The single empty-state treatment ("nothing here yet").
 *
 * - `bare` (default): one quiet sans line for list panes and chart areas
 *   without chrome (SidePanel tabs, ResourcesView, ChartTabs fallback, …).
 * - `framed`: the mono card with title + detail, for chart slots that need
 *   to hold their footprint (cost–time / PERT placeholders).
 *
 * Padding/margins come from the parent (or `className`) — the component
 * itself adds no outer inset in `bare` mode.
 */
export function EmptyState({
  title,
  detail,
  variant = "bare",
  className,
}: {
  title: string;
  detail?: string;
  variant?: "bare" | "framed";
  className?: string;
}) {
  if (variant === "framed") {
    return (
      <div className={cn("border border-hairline bg-surface-0 p-4 font-mono", className)}>
        <div className="text-[10px] uppercase tracking-[0.16em] text-ink-2">{title}</div>
        {detail && <div className="mt-2 text-[11px] leading-5 text-ink-3">{detail}</div>}
      </div>
    );
  }
  return <div className={cn("text-[12px] text-ink-3", className)}>{title}</div>;
}
