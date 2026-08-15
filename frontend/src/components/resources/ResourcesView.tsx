"use client";

import { useMemo, useState } from "react";
import { useApp } from "@/context/AppContext";
import { EYEBROW, TH } from "@/lib/ui";
import { EmptyState } from "@/components/shared/EmptyState";
import { StaleScheduleBanner } from "@/components/shared/StaleScheduleBanner";

/**
 * Resources tab — editable capacities, per-resource utilization, and a
 * per-task resource requirement breakdown. Utilization is computed from the
 * current schedule: for each day d, sum resource usage across tasks active
 * on d; peak is max over all days.
 */
export function ResourcesView({ onRequestReplan }: { onRequestReplan?: () => void }) {
  const { tasks, schedule, resourceCapacities, setResourceCapacities } = useApp();
  const [dirty, setDirty] = useState(false);
  const effectiveCapacities = resourceCapacities ?? schedule?.resource_capacities ?? null;

  // Gather every resource key that appears anywhere (capacities + tasks),
  // so newly-declared per-task resources also get a row.
  const resourceKeys = useMemo(() => {
    const keys = new Set<string>();
    if (effectiveCapacities) for (const k of Object.keys(effectiveCapacities)) keys.add(k);
    for (const t of tasks) {
      if (t.resources) for (const k of Object.keys(t.resources)) keys.add(k);
    }
    for (const t of schedule?.tasks ?? []) {
      if (t.resources) for (const k of Object.keys(t.resources)) keys.add(k);
    }
    return Array.from(keys).sort();
  }, [tasks, schedule, effectiveCapacities]);

  // Utilization per resource: for each day, sum of resource[r] across tasks
  // whose [early_start, early_finish) contains that day. Returns peak + avg.
  const utilization = useMemo(() => {
    const peak = new Map<string, { peak: number; peakDay: number; avg: number }>();
    if (!schedule || schedule.tasks.length === 0) return peak;

    const D = schedule.project_duration;
    const byId = new Map(tasks.map(t => [t.id, t]));
    for (const r of resourceKeys) {
      const reqs = schedule.tasks
        .map(st => ({ st, rr: byId.get(st.id)?.resources?.[r] ?? st.resources?.[r] ?? 0 }))
        .filter(x => x.rr > 0);
      let peakVal = 0;
      let peakDay = 0;
      let sum = 0;
      for (let d = 0; d < D; d++) {
        let used = 0;
        for (const { st, rr } of reqs) {
          if (d >= st.early_start && d < st.early_finish) used += rr;
        }
        if (used > peakVal) { peakVal = used; peakDay = d; }
        sum += used;
      }
      peak.set(r, { peak: peakVal, peakDay, avg: D > 0 ? sum / D : 0 });
    }
    return peak;
  }, [schedule, tasks, resourceKeys]);

  const updateCapacity = (key: string, value: number) => {
    const next = { ...(effectiveCapacities ?? {}), [key]: value };
    setResourceCapacities(next);
    setDirty(true);
  };

  const removeResource = (key: string) => {
    if (!effectiveCapacities) return;
    const next = { ...effectiveCapacities };
    delete next[key];
    setResourceCapacities(next);
    setDirty(true);
  };

  const [newKey, setNewKey] = useState("");
  const [newVal, setNewVal] = useState(1);

  const addResource = () => {
    const k = newKey.trim().toLowerCase().replace(/\s+/g, "_");
    if (!k) return;
    updateCapacity(k, Math.max(1, newVal));
    setNewKey("");
    setNewVal(1);
  };

  // Per-task resource usage rows
  const tasksWithResources = (schedule?.tasks ?? tasks)
    .filter(t => t.resources && Object.keys(t.resources).length > 0);

  return (
    <div className="space-y-6">
      {dirty && onRequestReplan && (
        <StaleScheduleBanner
          message="Capacities edited — schedule is stale."
          onReplan={() => { onRequestReplan(); setDirty(false); }}
        />
      )}

      {/* Capacities */}
      <div>
        <div className={`${EYEBROW} mb-2`}>
          Capacities
        </div>
        {resourceKeys.length === 0 ? (
          <EmptyState title="No resources defined." />
        ) : (
          <div className="rounded-lg border border-hairline bg-surface-1 overflow-hidden">
            <table className="w-full text-[12px]">
              <thead>
                <tr className={TH}>
                  <th className="text-left px-3 py-2 border-b border-hairline font-normal">Resource</th>
                  <th className="text-right px-3 py-2 border-b border-hairline font-normal w-[100px]">Capacity</th>
                  <th className="text-right px-3 py-2 border-b border-hairline font-normal w-[110px]">Peak used</th>
                  <th className="text-right px-3 py-2 border-b border-hairline font-normal w-[110px]">Avg used</th>
                  <th className="border-b border-hairline w-[36px]" aria-hidden />
                </tr>
              </thead>
              <tbody>
                {resourceKeys.map(r => {
                  const cap = effectiveCapacities?.[r] ?? 0;
                  const u = utilization.get(r);
                  const peak = u?.peak ?? 0;
                  const avg = u?.avg ?? 0;
                  const saturated = cap > 0 && peak >= cap;
                  return (
                    <tr
                      key={r}
                      className={"border-b border-hairline last:border-b-0 group " +
                        (saturated ? "bg-danger-tint" : "")}
                    >
                      <td className="px-3 py-1.5 text-ink-0 flex items-center gap-2">
                        {saturated && (
                          <span className="inline-block w-[5px] h-[5px] rounded-full bg-danger shrink-0" />
                        )}
                        <span className="font-mono text-[11px]">{r}</span>
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        <input
                          type="number"
                          min={0}
                          className="w-16 bg-transparent outline-none focus:bg-surface-3 rounded text-right tabular-nums text-ink-0"
                          value={cap}
                          onChange={e => updateCapacity(r, Math.max(0, parseInt(e.target.value || "0", 10)))}
                        />
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums">
                        {u ? (
                          <span className={saturated ? "text-danger-soft" : "text-ink-1"}>
                            {peak}
                          </span>
                        ) : (
                          <span className="text-ink-3">—</span>
                        )}
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-ink-2">
                        {u ? avg.toFixed(1) : "—"}
                      </td>
                      <td className="px-2 py-1.5 text-right">
                        <button
                          type="button"
                          onClick={() => removeResource(r)}
                          className="opacity-0 group-hover:opacity-100 text-[14px] leading-none text-ink-3 hover:text-danger transition-all"
                          aria-label={`Remove ${r}`}
                        >
                          ×
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="mt-2 flex items-center gap-2">
          <input
            type="text"
            placeholder="new resource name"
            value={newKey}
            onChange={e => setNewKey(e.target.value)}
            className="flex-1 bg-transparent border border-dashed border-hairline hover:border-ring focus:border-ring outline-none rounded-lg px-3 py-1.5 text-[11px] text-ink-1 placeholder-ink-3"
          />
          <input
            type="number"
            min={1}
            value={newVal}
            onChange={e => setNewVal(Math.max(1, parseInt(e.target.value || "1", 10)))}
            className="w-20 bg-transparent border border-dashed border-hairline hover:border-ring focus:border-ring outline-none rounded-lg px-3 py-1.5 text-[11px] text-center text-ink-1"
          />
          <button
            type="button"
            onClick={addResource}
            disabled={!newKey.trim()}
            className="text-[11px] text-ink-3 hover:text-ink-1 disabled:opacity-40 transition-colors border border-dashed border-hairline hover:border-ring rounded-lg px-3 py-1.5"
          >
            + Add
          </button>
        </div>

        {schedule && resourceKeys.length > 0 && (
          <div className="mt-3 text-[11px] text-ink-3">
            Peak values computed over {schedule.project_duration} days of the
            current schedule.
          </div>
        )}
      </div>

      {/* Per-task requirements */}
      {tasksWithResources.length > 0 && (
        <div>
          <div className={`${EYEBROW} mb-2`}>
            Per-task requirements
          </div>
          <div className="rounded-lg border border-hairline bg-surface-1 overflow-hidden">
            {tasksWithResources.map((t, i) => (
              <div
                key={t.id}
                className={
                  "flex items-center gap-3 px-3 py-2 text-[12px] " +
                  (i === 0 ? "" : "border-t border-hairline")
                }
              >
                <span className="font-mono text-[10px] text-ink-3 w-[14ch] shrink-0 truncate">
                  {t.id}
                </span>
                <span className="text-ink-1 flex-1 truncate">{t.name}</span>
                <span className="flex flex-wrap gap-1.5">
                  {Object.entries(t.resources ?? {}).map(([k, v]) => {
                    const cap = effectiveCapacities?.[k] ?? Infinity;
                    const over = v > cap;
                    return (
                      <span
                        key={k}
                        className={
                          "font-mono text-[10px] px-1.5 py-0.5 rounded " +
                          (over
                            ? "bg-danger/8 text-danger-soft border border-danger/20"
                            : "bg-surface-3 text-ink-2")
                        }
                      >
                        {k}·{v}
                      </span>
                    );
                  })}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
