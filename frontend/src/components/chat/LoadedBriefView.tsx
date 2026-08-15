"use client";

import { useApp } from "@/context/AppContext";
import { EYEBROW } from "@/lib/ui";
import { SuggestionChips } from "./SuggestionChips";

const ONBOARDING_CHIPS = [
  "Build me a schedule and flag the risks.",
  "Plan this and highlight the critical path.",
  "Assign people to tasks, then schedule.",
];

// Demo fixture IDs look like "a_walls" — a short (<= MAX) prefix before "_"
// identifies a building block. Heuristic only; non-demo IDs yield 0 and the
// card falls back to "—".
const BLOCK_PREFIX_MAX_LEN = 3;

function countBlocks(tasks: { id: string }[]): number {
  return new Set(
    tasks.map(t => t.id.split("_")[0]).filter(p => p.length <= BLOCK_PREFIX_MAX_LEN),
  ).size;
}

export function LoadedBriefView({ onPick }: { onPick: (text: string) => void }) {
  const { tasks, resourceCapacities, brief } = useApp();

  const blockCount = countBlocks(tasks);

  const resPairs = resourceCapacities
    ? Object.entries(resourceCapacities).map(([k, v]) => ({ k, v }))
    : [];

  return (
    <div className="flex-1 overflow-y-auto animate-fade-in">
      <div className="mx-auto max-w-[840px] px-6 pt-10 pb-8">

        <div className="mb-8">
          <div className={`${EYEBROW} mb-2`}>
            {brief ? "Brief uploaded" : "Demo loaded"}
          </div>
          <div className="text-[22px] tracking-[-0.01em] text-ink-0 font-light">
            {brief
              ? <>Ready to plan from <span className="text-ink-1">{brief.filename}</span></>
              : <>Construction project — ready to schedule</>}
          </div>
          <p className="text-[13px] text-ink-3 mt-2 max-w-[560px] leading-relaxed">
            Ask for a schedule, an analysis, or say what you want to change.
            Nothing has run yet — the Planner will start when you send.
          </p>
        </div>

        <div className="grid grid-cols-3 gap-3 mb-8">
          <div className="soft-card px-4 py-3.5">
            <div className={`${EYEBROW} mb-1`}>Tasks</div>
            <div className="text-[22px] text-ink-0 font-light leading-none tabular-nums">{tasks.length}</div>
          </div>
          <div className="soft-card px-4 py-3.5">
            <div className={`${EYEBROW} mb-1`}>Blocks</div>
            <div className="text-[22px] text-ink-0 font-light leading-none tabular-nums">
              {blockCount > 1 ? blockCount : "—"}
            </div>
          </div>
          <div className="soft-card px-4 py-3.5">
            <div className={`${EYEBROW} mb-1`}>Resources</div>
            <div className="flex flex-wrap gap-x-3 gap-y-0.5 pt-1">
              {resPairs.length === 0 ? (
                <span className="text-[12px] text-ink-3">—</span>
              ) : (
                resPairs.map(({ k, v }) => (
                  <div key={k} className="text-[12px] text-ink-2 tabular-nums">
                    {k} <span className="text-ink-0 font-medium">{v}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        {tasks.length > 0 && (
          <div className="mb-8">
            <div className="flex items-baseline justify-between mb-2">
              <div className={EYEBROW}>
                Work breakdown
              </div>
              {tasks.length > 12 && (
                <div className="text-[11px] text-ink-4">
                  showing 12 of {tasks.length}
                </div>
              )}
            </div>
            <div className="soft-card overflow-hidden">
              {tasks.slice(0, 12).map((t, i) => (
                <div
                  key={t.id}
                  className={
                    "flex items-baseline gap-4 px-4 py-2.5 text-[13px] task-row " +
                    (i === 0 ? "" : "border-t border-hairline")
                  }
                >
                  <span className="font-mono text-[11px] text-ink-4 w-[14ch] shrink-0 truncate">
                    {t.id}
                  </span>
                  <span className="text-[13px] text-ink-1 flex-1 truncate">
                    {t.name}
                  </span>
                  <span className="text-[11px] text-ink-3 shrink-0 tabular-nums">
                    {t.duration}d
                  </span>
                  <span className="text-[11px] text-ink-4 w-[22ch] text-right truncate font-mono">
                    {t.dependencies.length === 0
                      ? "no deps"
                      : `↳ ${t.dependencies.join(", ")}`}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div>
          <div className={`${EYEBROW} mb-2`}>
            What do you want to do?
          </div>
          <SuggestionChips suggestions={ONBOARDING_CHIPS} onPick={onPick} />
        </div>

      </div>
    </div>
  );
}
