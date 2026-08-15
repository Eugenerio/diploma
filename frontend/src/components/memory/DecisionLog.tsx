"use client";

import { useState } from "react";
import { useApp } from "@/context/AppContext";
import { EYEBROW_MONO } from "@/lib/ui";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function DecisionLog({ open, onClose }: Props) {
  const { memory, clearAllMemory } = useApp();
  const [hiddenIds, setHiddenIds] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  if (!open) return null;

  const mem = memory ?? {
    constraints: [], preferences: [], decisions: [], open_questions: [],
    summary: "", last_summary_at_turn: 0,
  };

  const inherited = mem.preferences.filter((p) => p.source === "prior_sessions");
  const visibleInherited = inherited.filter((p) => !hiddenIds.has(p.id));
  const visiblePrefs = mem.preferences.filter((p) => !hiddenIds.has(p.id));

  return (
    <aside className="fixed right-0 top-0 bottom-0 w-[360px] bg-surface-1 border-l border-hairline-2 z-40 p-6 overflow-y-auto">
      <header className="flex items-center justify-between mb-6">
        <h2 className={EYEBROW_MONO}>
          § DECISION LOG
        </h2>
        <button
          onClick={onClose}
          className="font-mono text-[11px] text-ink-3 hover:text-ink-0"
        >
          close
        </button>
      </header>

      {mem.summary && (
        <section className="mb-6 text-[13px] text-ink-0 font-serif leading-relaxed">
          {mem.summary}
        </section>
      )}

      <Section title="Constraints" count={mem.constraints.length}>
        {mem.constraints.map((c) => (
          <li key={c.id} className="py-1.5 font-mono text-[11px]">
            <span className="text-ink-2">{c.kind}</span>{" · "}
            <span className="text-ink-0">{JSON.stringify(c.value)}</span>
          </li>
        ))}
      </Section>

      {visibleInherited.length > 0 && (
        <div className="mb-4 border border-hairline-2 bg-surface-1 px-3 py-2 font-mono text-[10px] text-ink-0">
          <span className="uppercase tracking-[0.14em] text-ink-2">§ inherited —</span>{" "}
          {visibleInherited.length} item{visibleInherited.length === 1 ? "" : "s"} from prior sessions.{" "}
          <button
            type="button"
            onClick={() => {
              const nextHidden = new Set(hiddenIds);
              for (const p of visibleInherited) nextHidden.add(p.id);
              setHiddenIds(nextHidden);
            }}
            className="ml-2 text-ink-2 hover:text-ink-0 underline decoration-dotted"
          >
            hide for this session
          </button>
        </div>
      )}

      <Section title="Preferences" count={visiblePrefs.length}>
        {visiblePrefs.map((p) => (
          <li key={p.id} className="py-1.5 font-serif text-[13px] text-ink-0">
            {p.statement}
            <span className="ml-2 font-mono text-[10px] text-ink-3">
              w={p.weight.toFixed(1)}
            </span>
            {p.source === "prior_sessions" && (
              <span className="ml-2 font-mono text-[10px] text-ink-2">· prior</span>
            )}
          </li>
        ))}
      </Section>

      <Section title="Decisions" count={mem.decisions.length}>
        {mem.decisions.map((d) => (
          <li key={d.proposal_id} className="py-1.5 font-mono text-[11px]">
            <span className={d.accepted ? "text-ok-soft" : "text-danger-soft"}>
              {d.accepted ? "✓" : "✗"}
            </span>{" "}
            {d.proposal_id}{" · "}
            <span className="text-ink-2">
              Δd {d.impact_recorded["duration_delta"] ?? 0}
            </span>
          </li>
        ))}
      </Section>

      <Section title="Open questions" count={mem.open_questions.filter(q => !q.resolved).length}>
        {mem.open_questions.filter(q => !q.resolved).map((q) => (
          <li key={q.id} className="py-1.5 font-serif text-[13px] text-ink-0">
            {q.text}
          </li>
        ))}
      </Section>

      <div className="mt-8 pt-4 border-t border-hairline-2">
        <button
          type="button"
          onClick={() => setConfirmOpen(true)}
          className="font-mono text-[10px] text-danger hover:text-danger-soft underline decoration-dotted"
        >
          [ clear all memory ]
        </button>
      </div>

      {confirmOpen && (
        <div
          className="fixed inset-0 bg-black/70 z-[60] flex items-center justify-center"
          onClick={() => setConfirmOpen(false)}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="bg-surface-1 border border-hairline-2 p-6 max-w-sm"
          >
            <h3 className={`${EYEBROW_MONO} mb-3`}>
              § confirm
            </h3>
            <p className="font-serif text-[13px] text-ink-0 mb-5">
              This will delete all cross-session preferences for this device. Continue?
            </p>
            <div className="flex justify-end gap-3 font-mono text-[11px]">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="text-ink-2 hover:text-ink-0"
              >
                cancel
              </button>
              <button
                type="button"
                onClick={async () => {
                  await clearAllMemory();
                  setConfirmOpen(false);
                  onClose();
                }}
                className="text-danger hover:text-danger-soft"
              >
                delete all
              </button>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  return (
    <section className="mb-5">
      <h3 className={`${EYEBROW_MONO} mb-2`}>
        {title} <span className="ml-1 text-ink-3">({count})</span>
      </h3>
      <ul className="border-t border-dotted border-hairline-2">{children}</ul>
    </section>
  );
}
