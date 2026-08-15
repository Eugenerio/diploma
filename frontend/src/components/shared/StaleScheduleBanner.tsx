"use client";

import { BTN_PRIMARY } from "@/lib/ui";
import { cn } from "@/lib/utils";

/**
 * "Schedule is stale" banner — the single source for the block previously
 * copy-pasted between InlineTaskTable and ResourcesView. Same markup,
 * tokenized. Outer spacing (e.g. mb-2) comes from `className`.
 */
export function StaleScheduleBanner({
  message,
  onReplan,
  className,
}: {
  message: string;
  onReplan: () => void;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex items-center justify-between rounded-lg border border-hairline-2 bg-surface-3 px-3 py-2",
        className,
      )}
    >
      <span className="text-[11px] text-ink-1">{message}</span>
      <button type="button" onClick={onReplan} className={BTN_PRIMARY}>
        Re-plan with agents
      </button>
    </div>
  );
}
