"use client";

import { useState } from "react";
import { useApp } from "@/context/AppContext";
import { BTN_MONO } from "@/lib/ui";

interface TopBarProps {
  onOpenBrief?: () => void;
}

function BudgetInput() {
  const { budgetPln, setBudgetPln } = useApp();

  // Draft-override pattern: `draft` is null when the user isn't editing —
  // the input then mirrors `budgetPln` (so agent-driven updates show up).
  // The moment the user types, draft becomes a string and takes precedence
  // until blur/Enter commit (or Escape revert) clears it back to null.
  const [draft, setDraft] = useState<string | null>(null);

  const displayed = draft !== null
    ? draft
    : (budgetPln && budgetPln > 0 ? String(budgetPln) : "");

  const commit = () => {
    if (draft === null) return;
    const n = Number(draft.replace(/[^0-9.]/g, ""));
    setBudgetPln(Number.isFinite(n) && n > 0 ? n : null);
    setDraft(null);
  };

  return (
    <label
      className="flex items-center gap-1.5 font-mono text-[11px] text-ink-3 border border-hairline-2 px-2 py-1 hover:border-ink-3 transition-colors"
      title="Crash budget in PLN. Sprint Coach uses this for crash proposals. Empty = no budget."
    >
      <span className="text-ink-3">budget</span>
      <input
        type="text"
        inputMode="numeric"
        placeholder="—"
        value={displayed}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") {
            setDraft(null);
            (e.target as HTMLInputElement).blur();
          }
        }}
        className="w-16 bg-transparent text-ink-0 outline-none text-right tabular-nums"
      />
      <span className="text-ink-3">PLN</span>
    </label>
  );
}

export function TopBar({ onOpenBrief }: TopBarProps) {
  const {
    resetAll, schedule, tasks, isStreaming, awaitingApproval,
  } = useApp();

  const status = awaitingApproval
    ? { cls: "bg-agent-quality animate-pulse", label: "awaiting approval" }
    : isStreaming
    ? { cls: "bg-ok animate-pulse", label: "agents working" }
    : schedule
    ? { cls: "bg-ok", label: `plan · ${schedule.project_duration}d` }
    : tasks.length > 0
    ? { cls: "bg-ink-3", label: `${tasks.length} tasks loaded` }
    : { cls: "bg-ink-4", label: "idle" };

  return (
    <div className="animate-bar-in shrink-0 flex items-center justify-between px-6 py-3 border-b border-hairline">
      <div className="flex items-center gap-1">
        <span className="text-[13px] tracking-[-0.01em] text-ink-0 font-medium">
          Scheduler
        </span>
        <span className="text-[10px] text-ink-4 mx-1">/</span>
        <span className="text-[11px] text-ink-3 tracking-wide">
          diploma build
        </span>
      </div>

      <div className="flex items-center gap-4">
        <span className="flex items-center gap-2 text-[11px] text-ink-3">
          <span className={`inline-block w-[6px] h-[6px] rounded-full ${status.cls}`} />
          {status.label}
        </span>
        <BudgetInput />
        {onOpenBrief && (
          <button
            onClick={onOpenBrief}
            className={BTN_MONO}
          >
            [ brief ▾ ]
          </button>
        )}
        <button
          type="button"
          onClick={resetAll}
          className="text-[11px] text-ink-4 hover:text-ink-2 transition-colors cursor-pointer tracking-wide"
        >
          new chat
        </button>
      </div>
    </div>
  );
}
