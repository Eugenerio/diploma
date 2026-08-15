"use client";

import { useState, type ReactNode } from "react";
import { EmptyState } from "@/components/shared/EmptyState";

export interface ChartTab {
  id: string;
  label: string;
  available: boolean;
  render: () => ReactNode;
}

interface Props {
  tabs: ChartTab[];
  defaultTabId?: string;
}

export function ChartTabs({ tabs, defaultTabId }: Props) {
  const availableTabs = tabs.filter((t) => t.available);
  const initial = defaultTabId && tabs.find((t) => t.id === defaultTabId)?.available
    ? defaultTabId
    : availableTabs[0]?.id ?? tabs[0]?.id ?? "";
  const [activeId, setActiveId] = useState<string>(initial);
  const [prevDefault, setPrevDefault] = useState(defaultTabId);

  const defaultAvailable = !!defaultTabId && !!tabs.find((t) => t.id === defaultTabId)?.available;
  if (defaultTabId !== prevDefault) {
    setPrevDefault(defaultTabId);
    if (defaultTabId && defaultAvailable) setActiveId(defaultTabId);
  }
  const activeAvailable = !!tabs.find((t) => t.id === activeId)?.available;
  const effectiveId = activeAvailable
    ? activeId
    : (defaultAvailable ? defaultTabId : availableTabs[0]?.id) ?? "";
  const active = tabs.find((t) => t.id === effectiveId) ?? availableTabs[0];

  if (tabs.length === 0) return null;

  return (
    <div>
      <div className="flex items-center gap-1 border-b border-hairline-2 mb-3 pb-1">
        {tabs.map((t) => {
          const selected = t.id === effectiveId;
          const cls = t.available
            ? selected
              ? "text-ink-0"
              : "text-ink-2 hover:text-ink-0 cursor-pointer"
            : "text-ink-3 cursor-not-allowed";
          return (
            <button
              key={t.id}
              type="button"
              disabled={!t.available}
              onClick={() => t.available && setActiveId(t.id)}
              className={`font-mono text-[10px] px-2 py-1 ${cls}`}
            >
              [ {t.label} ]
            </button>
          );
        })}
      </div>
      <div>
        {active?.available ? active.render() : (
          <EmptyState title="No data for this view." className="p-4" />
        )}
      </div>
    </div>
  );
}
