"use client";

import { useMemo, useState } from "react";
import { useApp } from "@/context/AppContext";
import type { Task } from "@/lib/types";
import { WhatIfInput } from "@/components/chat/WhatIfInput";
import { buildPersonNameMap } from "./ganttScale";
import { StaleScheduleBanner } from "@/components/shared/StaleScheduleBanner";
import { TH } from "@/lib/ui";

/**
 * Editable task table. Click a cell to edit; × to delete; + row at the bottom
 * to add. Edits flow straight into AppContext.tasks; the "Re-plan" button
 * sends a structured follow-up message so the agent graph re-runs.
 */
export function InlineTaskTable({
  onRequestReplan,
  onSend,
}: {
  onRequestReplan?: () => void;
  onSend?: (text: string) => void;
}) {
  const { tasks, setTasks, noteTaskDeleted, deletedTaskIds, schedule, people } = useApp();
  const criticalPath = schedule?.critical_path ?? [];
  const scheduledTasks = schedule?.tasks ?? null;
  const hasPeople = people.length > 0;
  const [dirty, setDirty] = useState(false);

  const scheduledAssignMap = useMemo(() => {
    const m = new Map<string, string[]>();
    if (scheduledTasks) for (const st of scheduledTasks) m.set(st.id, st.assigned_to ?? []);
    return m;
  }, [scheduledTasks]);

  const personMap = useMemo(() => buildPersonNameMap(people), [people]);

  const nameToId = useMemo(() => {
    const m = new Map<string, string>();
    for (const p of people) {
      m.set(p.name.toLowerCase(), p.id);
      m.set(p.id.toLowerCase(), p.id);
    }
    return m;
  }, [people]);

  const getAssigneeIds = (t: Task) => {
    if (t.assigned_to && t.assigned_to.length > 0) return t.assigned_to;
    return scheduledAssignMap.get(t.id) ?? [];
  };

  const formatAssigneesDisplay = (ids: string[]) => {
    if (!ids.length) return "";
    return ids.map(id => personMap.get(id) ?? id).join(", ");
  };

  const parseAssignees = (raw: string): string[] => {
    return raw
      .split(",")
      .map(s => s.trim())
      .filter(Boolean)
      .map(s => nameToId.get(s.toLowerCase()) ?? s);
  };

  const crit = (id: string) => criticalPath.includes(id);

  const updateTask = (id: string, patch: Partial<Task>) => {
    setTasks(tasks.map(t => t.id === id ? { ...t, ...patch } : t));
    setDirty(true);
  };

  const deleteTask = (id: string) => {
    setTasks(
      tasks
        .filter(t => t.id !== id)
        .map(t => ({ ...t, dependencies: t.dependencies.filter(d => d !== id) })),
    );
    // Dropping it from this list is not enough: the next turn asks the Planner
    // for the full list back, and it re-authors that from a conversation that
    // still names this task. The deletion travels with the turn so the agent
    // graph can refuse to re-add it.
    noteTaskDeleted(id);
    setDirty(true);
  };

  const addTask = () => {
    let i = tasks.length + 1;
    let newId = `task_${i}`;
    // A deleted id is not free: reusing it would read as the deleted task
    // coming back, and the backend forgives a deletion when the id returns.
    const taken = new Set([...tasks.map(t => t.id), ...(deletedTaskIds ?? [])]);
    while (taken.has(newId)) { i += 1; newId = `task_${i}`; }
    setTasks([...tasks, {
      id: newId,
      name: "New task",
      duration: 1,
      dependencies: [],
    }]);
    setDirty(true);
  };

  return (
    <div>
      {dirty && onRequestReplan && (
        <StaleScheduleBanner
          message="Tasks edited — schedule is stale."
          onReplan={() => { onRequestReplan(); setDirty(false); }}
          className="mb-2"
        />
      )}

      <div className="overflow-x-auto rounded-xl border border-hairline bg-surface-1">
        <table className="w-full border-collapse">
          <thead>
            <tr>
              <th className={`text-left ${TH} px-3 py-2 border-b border-hairline`} style={{ width: 120 }}>id</th>
              <th className={`text-left ${TH} px-3 py-2 border-b border-hairline`}>name</th>
              <th className={`text-center ${TH} px-3 py-2 border-b border-hairline`} style={{ width: 70 }}>days</th>
              <th className={`text-left ${TH} px-3 py-2 border-b border-hairline`}>depends on</th>
              {hasPeople && (
                <th className={`text-left ${TH} px-3 py-2 border-b border-hairline`} style={{ width: 160 }}>assigned</th>
              )}
              <th className="border-b border-hairline" style={{ width: 36 }} aria-hidden />
              {onSend && (
                <th className={`text-left ${TH} px-3 py-2 border-b border-hairline`} style={{ width: 160 }}>what-if</th>
              )}
            </tr>
          </thead>
          <tbody>
            {tasks.map(t => {
              const isCritical = crit(t.id);
              return (
                <tr
                  key={t.id}
                  data-task-id={t.id}
                  className={
                    "task-row border-b border-hairline last:border-b-0 group " +
                    (isCritical ? "bg-danger-tint" : "")
                  }
                >
                  <td className="px-3 py-1.5 font-mono text-[10px] text-ink-3">{t.id}</td>
                  <td className="px-3 py-1.5 text-[13px] text-ink-0">
                    <span className="flex items-center gap-1.5">
                      {isCritical && (
                        <span className="inline-block w-[5px] h-[5px] rounded-full bg-danger shrink-0" />
                      )}
                      <input
                        className="flex-1 bg-transparent outline-none focus:bg-surface-3 rounded px-1 py-0.5"
                        value={t.name}
                        onChange={e => updateTask(t.id, { name: e.target.value })}
                      />
                    </span>
                  </td>
                  <td className="px-2 py-1.5 text-[13px] text-ink-1 text-center tabular-nums">
                    <input
                      type="number"
                      min={1}
                      className="w-14 bg-transparent outline-none focus:bg-surface-3 rounded text-center"
                      value={t.duration}
                      onChange={e => updateTask(t.id, {
                        duration: Math.max(1, parseInt(e.target.value || "1", 10)),
                      })}
                    />
                  </td>
                  <td className="px-3 py-1.5 text-[11px] text-ink-3 font-mono">
                    <EditableListCell
                      className="w-full bg-transparent outline-none focus:bg-surface-3 rounded px-1 py-0.5"
                      value={t.dependencies.join(", ")}
                      placeholder="—"
                      onCommit={raw => updateTask(t.id, {
                        dependencies: raw
                          .split(",")
                          .map(s => s.trim())
                          .filter(Boolean),
                      })}
                    />
                  </td>
                  {hasPeople && (
                    <td className="px-3 py-1.5 text-[11px]">
                      <EditableListCell
                        className="w-full bg-transparent outline-none focus:bg-surface-3 rounded px-1 py-0.5 text-ink-1 placeholder-ink-3"
                        value={formatAssigneesDisplay(getAssigneeIds(t))}
                        placeholder="—"
                        onCommit={raw => updateTask(t.id, {
                          assigned_to: parseAssignees(raw),
                        })}
                      />
                    </td>
                  )}
                  <td className="px-2 py-1.5 text-right">
                    <button
                      type="button"
                      onClick={() => deleteTask(t.id)}
                      className="opacity-0 group-hover:opacity-100 text-[14px] leading-none text-ink-3 hover:text-danger transition-all"
                      aria-label="Delete task"
                    >
                      ×
                    </button>
                  </td>
                  {onSend && (
                    <td className="px-3 py-1.5">
                      <WhatIfInput taskId={t.id} onSend={onSend} />
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <button
        type="button"
        onClick={addTask}
        className="mt-2 text-[11px] text-ink-3 hover:text-ink-1 transition-colors border border-dashed border-hairline hover:border-ring rounded-lg px-3 py-1.5 w-full text-left"
      >
        + Add task
      </button>
    </div>
  );
}

/**
 * Comma-separated list cell. Keeps the raw string while focused so partial
 * input like "task_1, " isn't normalized away mid-typing; parses and commits
 * on blur (Enter blurs). Unfocused, it always shows the canonical value.
 */
function EditableListCell({
  value,
  onCommit,
  className,
  placeholder,
}: {
  value: string;
  onCommit: (raw: string) => void;
  className: string;
  placeholder?: string;
}) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);

  return (
    <input
      className={className}
      value={focused ? draft : value}
      placeholder={placeholder}
      onFocus={() => { setDraft(value); setFocused(true); }}
      onChange={e => setDraft(e.target.value)}
      onBlur={() => { setFocused(false); onCommit(draft); }}
      onKeyDown={e => { if (e.key === "Enter") e.currentTarget.blur(); }}
    />
  );
}
