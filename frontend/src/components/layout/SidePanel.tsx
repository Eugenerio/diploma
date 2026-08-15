"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "@/context/AppContext";
import { useDragResize } from "@/hooks/useDragResize";
import { AgentStepCard } from "@/components/timeline/AgentStepCard";
import { InlineTaskTable } from "@/components/gantt/InlineTaskTable";
import { ProposalCard } from "@/components/approval/ProposalCard";
import { ReportView } from "@/components/report/ReportView";
import { ResourcesView } from "@/components/resources/ResourcesView";
import { EmptyState } from "@/components/shared/EmptyState";
import { BTN_GHOST, EYEBROW_DANGER, EYEBROW_OK } from "@/lib/ui";
import type { Artifact } from "@/lib/types";

type Tab = "tasks" | "resources" | "proposals" | "trace";

export function SidePanel({ onSend }: { onSend?: (text: string) => void }) {
  const {
    artifacts, tasks, schedule, proposals, awaitingApproval,
    appliedProposalIds, rejectedProposalIds,
    resourceCapacities,
    hoodOpen, setHoodOpen,
  } = useApp();

  const effectiveCapacities = resourceCapacities ?? schedule?.resource_capacities ?? null;
  const hasResources = Boolean(
    (effectiveCapacities && Object.keys(effectiveCapacities).length > 0) ||
    schedule?.tasks.some(t => t.resources && Object.keys(t.resources).length > 0) ||
    tasks.some(t => t.resources && Object.keys(t.resources).length > 0),
  );
  const bottomRef = useRef<HTMLDivElement>(null);

  const hasSchedule = schedule != null;
  const hasTasks = tasks.length > 0;
  const hasProposals = proposals.length > 0 || appliedProposalIds.length > 0 || rejectedProposalIds.length > 0;
  const hasSteps = artifacts.length > 0;

  const [tab, setTab] = useState<Tab>("tasks");
  const [reportOpen, setReportOpen] = useState(false);
  const activeTab = useMemo<Tab>(() => {
    if (awaitingApproval && hasProposals) return "proposals";
    if (tab === "tasks" && hasTasks) return "tasks";
    if (tab === "resources" && hasResources) return "resources";
    if (tab === "proposals" && hasProposals) return "proposals";
    if (tab === "trace" && hasSteps) return "trace";
    if (hasTasks) return "tasks";
    if (hasResources) return "resources";
    if (hasProposals) return "proposals";
    return "trace";
  }, [awaitingApproval, hasProposals, tab, hasTasks, hasResources, hasSteps]);

  // Resizable width. Persists in localStorage; clamped on drag and on
  // window resize.
  const { width, onDragStart } = useDragResize({
    storageKey: "sidepanel.width",
    min: 420,
    defaultWidth: () => Math.round(window.innerWidth * 0.7),
    computeMax: () => window.innerWidth - 340,
    // Side panel lives on the right — its width = viewport - mouseX.
    computeWidth: (e) => window.innerWidth - e.clientX,
    clampOnWindowResize: true,
  });

  useEffect(() => {
    if (activeTab === "trace") {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [activeTab, artifacts.length]);

  const grouped = useMemo(() => groupConsecutive(artifacts), [artifacts]);

  const anyContent = hasSchedule || hasTasks || hasResources || hasProposals || hasSteps;
  if (!anyContent) return null;

  if (!hoodOpen) {
    const label = awaitingApproval ? "proposals" : hasTasks ? "tasks" : "trace";
    return (
      <aside className="border-l border-hairline w-[44px] flex flex-col items-center pt-4 bg-surface-0">
        <button
          type="button"
          className="text-[11px] text-ink-3 hover:text-ink-1 [writing-mode:vertical-rl] rotate-180 transition-colors"
          onClick={() => setHoodOpen(true)}
        >
          open {label}
        </button>
      </aside>
    );
  }

  return (
    <>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize side panel"
        onMouseDown={onDragStart}
        className="w-[4px] shrink-0 cursor-col-resize hover:bg-[#2a2a2a] active:bg-[#3a3a3a] transition-colors"
        title="Drag to resize"
      />
      <aside
        className="border-l border-hairline flex flex-col bg-surface-0 shrink-0"
        style={{ width }}
      >
        <div className="flex items-center justify-between px-3 h-[48px] border-b border-hairline">
          <div className="flex items-center gap-1">
            {hasTasks && (
              <TabButton active={activeTab === "tasks"} onClick={() => setTab("tasks")}>
                Tasks
                <span className="ml-1.5 text-[10px] text-ink-3 tabular-nums">{tasks.length}</span>
              </TabButton>
            )}
            {hasResources && (
              <TabButton active={activeTab === "resources"} onClick={() => setTab("resources")}>
                Resources
              </TabButton>
            )}
            {hasProposals && (
              <TabButton
                active={activeTab === "proposals"}
                onClick={() => setTab("proposals")}
                pulse={awaitingApproval}
              >
                Proposals
                {awaitingApproval && (
                  <span className="ml-1.5 text-[10px] text-ok tabular-nums">
                    {proposals.length}
                  </span>
                )}
              </TabButton>
            )}
            {hasSteps && (
              <TabButton active={activeTab === "trace"} onClick={() => setTab("trace")}>
                Trace
                <span className="ml-1.5 text-[10px] text-ink-3 tabular-nums">{artifacts.length}</span>
              </TabButton>
            )}
          </div>
          <div className="flex items-center gap-3">
            {hasSchedule && (
              <button
                type="button"
                onClick={() => setReportOpen(true)}
                className={BTN_GHOST}
              >
                Report
              </button>
            )}
            <button
              type="button"
              className="text-[11px] text-ink-4 hover:text-ink-2 transition-colors tracking-wide"
              onClick={() => setHoodOpen(false)}
            >
              hide
            </button>
          </div>
        </div>

        {activeTab === "tasks" && (
          <div key="tasks" className="flex-1 overflow-y-auto timeline-scroll p-4 animate-fade-in">
            {hasTasks ? (
              <InlineTaskTable
                onRequestReplan={onSend ? () => onSend("I edited the tasks. Re-plan and re-schedule.") : undefined}
              />
            ) : (
              <EmptyState title="No tasks yet." />
            )}
          </div>
        )}

        {activeTab === "resources" && (
          <div key="resources" className="flex-1 overflow-y-auto timeline-scroll p-4 animate-fade-in">
            <ResourcesView
              onRequestReplan={onSend ? () => onSend("I updated the resource capacities. Re-plan and re-schedule.") : undefined}
            />
          </div>
        )}

        {activeTab === "proposals" && (
          <div key="proposals" className="flex-1 overflow-y-auto timeline-scroll p-4 animate-fade-in">
            <ProposalsPane />
          </div>
        )}

        {activeTab === "trace" && (
          <div key="trace" className="flex-1 overflow-y-auto timeline-scroll p-4 animate-fade-in">
            {grouped.length === 0 ? (
              <EmptyState
                variant="framed"
                title="Agent trace"
                detail={
                  "A step-by-step record of the current turn: which agent ran, "
                  + "which tool it called, what came back, and how long it took. "
                  + "It fills in from the top as the agents work, and is where "
                  + "any model error is reported. Nothing here yet — send a "
                  + "message to start a turn."
                }
              />
            ) : (
              grouped.map((g, i) => (
                <AgentStepCard key={i} agent={g.agent} steps={g.steps} />
              ))
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </aside>

      {reportOpen && <ReportView onClose={() => setReportOpen(false)} />}
    </>
  );
}

function TabButton({
  active, onClick, pulse, children,
}: {
  active: boolean;
  onClick: () => void;
  pulse?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`relative px-2.5 py-1 rounded-md text-[12px] transition-colors ${
        active ? "bg-surface-2 text-ink-0" : "text-ink-3 hover:text-ink-1"
      }`}
    >
      {children}
      {pulse && !active && (
        <span className="absolute -top-0.5 -right-0.5 inline-block w-[6px] h-[6px] rounded-full bg-ok animate-pulse" />
      )}
    </button>
  );
}

function ProposalsPane() {
  const {
    proposals, appliedProposalIds, rejectedProposalIds, awaitingApproval,
  } = useApp();

  if (proposals.length === 0 && appliedProposalIds.length === 0 && rejectedProposalIds.length === 0) {
    return <EmptyState title="No proposals yet." />;
  }

  const active = proposals.filter(p => !appliedProposalIds.includes(p.id) && !rejectedProposalIds.includes(p.id));
  const applied = proposals.filter(p => appliedProposalIds.includes(p.id));
  const rejected = proposals.filter(p => rejectedProposalIds.includes(p.id));

  return (
    <div>
      {awaitingApproval && active.length > 0 && (
        <div className="mb-4">
          <div className={`${EYEBROW_OK} mb-2`}>
            Awaiting approval · {active.length}
          </div>
          {active.map(p => <ProposalCard key={p.id} proposal={p} />)}
          <p className="text-[11px] text-ink-3 mt-2">
            Decide on each one in the chat message above — this panel only
            reflects what&apos;s pending.
          </p>
        </div>
      )}

      {applied.length > 0 && (
        <div className="mb-4">
          <div className={`${EYEBROW_OK} mb-2`}>
            Applied · {applied.length}
          </div>
          {applied.map(p => <ProposalCard key={p.id} proposal={p} />)}
        </div>
      )}

      {rejected.length > 0 && (
        <div>
          <div className={`${EYEBROW_DANGER} mb-2`}>
            Rejected · {rejected.length}
          </div>
          {rejected.map(p => <ProposalCard key={p.id} proposal={p} />)}
        </div>
      )}

      {applied.length === 0 && rejected.length === 0 && !awaitingApproval && active.length === 0 && (
        <EmptyState title="Sprint Coach will suggest optimizations when you ask for shorter schedules or budget-driven crashes." />
      )}
    </div>
  );
}

function groupConsecutive(artifacts: Artifact[]): { agent: string; steps: Artifact[] }[] {
  const out: { agent: string; steps: Artifact[] }[] = [];
  for (const s of artifacts) {
    const last = out[out.length - 1];
    if (last && last.agent === s.agent) last.steps.push(s);
    else out.push({ agent: s.agent, steps: [s] });
  }
  return out;
}
