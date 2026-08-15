"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "@/context/AppContext";
import { generateSuggestions } from "@/lib/api";
import { CHAT_COL, EYEBROW } from "@/lib/ui";
import { AssistantMessage } from "./AssistantMessage";
import { SuggestionChips } from "./SuggestionChips";
import type { ScheduleResult } from "@/lib/types";

export function MessageList({
  onApproveSubmit, onPick, onOpenProvenance,
}: {
  onApproveSubmit: () => void;
  onPick: (text: string) => void;
  onOpenProvenance?: (chainText: string) => void;
}) {
  const {
    messages, tasks, schedule, resourceCapacities, risks, isStreaming, awaitingApproval,
  } = useApp();
  const [aiSuggestions, setAiSuggestions] = useState<{ key: string; values: string[] } | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Keep the end of the conversation in view. When the graph pauses, scroll to
  // the TOP of the approval gate rather than the bottom of the page: scrolling
  // to the bottom lands on the last proposal card and pushes the "Awaiting your
  // approval" heading off-screen, which is the exact failure this task exists
  // to fix.
  useEffect(() => {
    const gate = awaitingApproval
      ? document.getElementById("approval-gate")
      : null;
    if (gate) {
      gate.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages.length, awaitingApproval]);

  const showChips =
    schedule != null && !isStreaming && !awaitingApproval && messages.length > 0;
  const fallback = useMemo(
    () => fallbackSuggestions(schedule, resourceCapacities),
    [resourceCapacities, schedule],
  );
  const suggestionKey = useMemo(() => {
    const last = messages[messages.length - 1]?.content ?? "";
    return [
      schedule?.project_duration ?? "none",
      schedule?.critical_path.join(",") ?? "",
      risks.length,
      messages.length,
      last.slice(0, 80),
    ].join("|");
  }, [messages, risks.length, schedule]);
  const suggestions =
    aiSuggestions?.key === suggestionKey && aiSuggestions.values.length > 0
      ? aiSuggestions.values
      : fallback;

  useEffect(() => {
    if (!showChips) return;

    let cancelled = false;

    void generateSuggestions({
      tasks,
      schedule,
      resource_capacities: resourceCapacities,
      risks,
      history_tail: messages.slice(-6).map(m => `${m.role}: ${m.content}`),
      count: 7,
    })
      .then(next => {
        if (!cancelled && next.length > 0) {
          setAiSuggestions({ key: suggestionKey, values: next });
        }
      })
      .catch(() => {
        // Keep grounded local suggestions when the model is unavailable.
      });

    return () => {
      cancelled = true;
    };
  }, [
    showChips,
    suggestionKey,
    tasks,
    schedule,
    resourceCapacities,
    risks,
    messages,
  ]);

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="py-8">
        {messages.map((m, i) => (
          <div key={i} className={`${CHAT_COL} mx-auto px-6`}>
            {m.role === "user" ? (
              <div
                className="flex justify-end mb-5 animate-msg-in"
                style={{ animationDelay: `${Math.min(i * 30, 150)}ms` }}
              >
                <div className="bg-surface-2 rounded-2xl rounded-br-md px-4 py-2.5 max-w-[80%] text-[14px] leading-[1.6] text-ink-0 whitespace-pre-wrap break-words">
                  {m.content}
                </div>
              </div>
            ) : (
              <div className="flex justify-start mb-5">
                <div className="w-full max-w-[92%]">
                  <AssistantMessage
                    message={m}
                    isLatest={i === messages.length - 1}
                    onApproveSubmit={onApproveSubmit}
                    onOpenProvenance={onOpenProvenance}
                  />
                </div>
              </div>
            )}
          </div>
        ))}
        <div ref={bottomRef} />
        {showChips && (
          <div className={`${CHAT_COL} mx-auto px-6 mb-4`}>
            <div className={`${EYEBROW} mb-2`}>
              Continue with
            </div>
            <SuggestionChips suggestions={suggestions} onPick={onPick} />
          </div>
        )}
      </div>
    </div>
  );
}

function fallbackSuggestions(
  schedule: ScheduleResult | null,
  resourceCapacities: Record<string, number> | null,
) {
  if (!schedule) return [];
  const critical = new Set(schedule.critical_path);
  const criticalTasks = schedule.tasks
    .filter(t => critical.has(t.id))
    .sort((a, b) => b.duration - a.duration);
  const slackTasks = schedule.tasks
    .filter(t => t.slack > 0)
    .sort((a, b) => b.slack - a.slack);

  const out = [
    "Where are the biggest risks?",
    "What's on the critical path and why?",
    ...criticalTasks.slice(0, 2).map(t => `Why is ${t.id} on the critical path?`),
    ...slackTasks.slice(0, 2).map(t => `Why does ${t.id} have ${t.slack}d slack?`),
    "Which tasks have the most slack?",
  ];

  if (resourceCapacities && Object.keys(resourceCapacities).length > 0) {
    out.splice(2, 0, "Reassign resources to smooth the workload.");
  }

  return Array.from(new Set(out)).slice(0, 7);
}
