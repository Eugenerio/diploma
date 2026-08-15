"use client";

import { useApp } from "@/context/AppContext";
import { GanttArtifact } from "@/components/gantt/GanttArtifact";
import { ResourceHistogram } from "@/components/charts/resources/ResourceHistogram";
import { CostTimeCurve } from "@/components/charts/crash/CostTimeCurve";
import { PertProbabilityCurve } from "@/components/charts/pert/PertProbabilityCurve";
import { ChartTabs, type ChartTab } from "./ChartTabs";
import { WhatIfResult } from "./WhatIfResult";
import { EmptyState } from "@/components/shared/EmptyState";
import { EYEBROW } from "@/lib/ui";
import { payloadAs, type CrashResultPayload, type WhatIfPayload } from "@/lib/blackboard";
import type { Proposal } from "@/lib/types";

export function ArtifactColumn() {
  const {
    schedule, resourceCapacities, crashResult, stochasticResult, artifacts,
    proposals, appliedProposalIds,
  } = useApp();

  if (!schedule) {
    return <EmptyState title="No schedule yet." />;
  }

  const effectiveCapacities = resourceCapacities ?? schedule.resource_capacities ?? null;
  const hasResources = !!(effectiveCapacities && Object.keys(effectiveCapacities).length > 0);
  const latestWhatIf = artifacts.findLast((a) => a.kind === "WhatIf");
  const proposalCrashResult = crashResultFromProposals(proposals, appliedProposalIds);
  const effectiveCrashResult = crashResult ?? proposalCrashResult;

  const tabs: ChartTab[] = [
    {
      id: "gantt",
      label: "gantt",
      available: true,
      render: () => <GanttArtifact />,
    },
    {
      id: "resources",
      label: "resources",
      available: hasResources,
      render: () =>
        hasResources ? (
          <ResourceHistogram schedule={schedule} capacities={effectiveCapacities!} />
        ) : null,
    },
    {
      id: "cost-time",
      label: "cost–time",
      available: true,
      render: () =>
        effectiveCrashResult ? (
          <CostTimeCurve crashResult={effectiveCrashResult} />
        ) : (
          <EmptyState variant="framed" title="No cost-time data" detail="Ask to shorten within a crash budget; generated crash proposals will populate this curve." />
        ),
    },
    {
      id: "pert",
      label: "pert",
      available: true,
      render: () =>
        stochasticResult ? (
          <PertProbabilityCurve
            key={stochasticResult.expected_project_duration}
            result={stochasticResult}
          />
        ) : (
          <EmptyState variant="framed" title="No PERT distribution" detail="Re-plan with three-point estimates to populate this view." />
        ),
    },
  ];
  const defaultTabId = stochasticResult ? "pert" : "gantt";

  return (
    <div className="flex flex-col gap-3">
      {/* Summary header — formerly the Schedule tab in SidePanel */}
      <div className="flex items-baseline justify-between px-1">
        <div className="text-[12px] text-ink-1">
          <span className="font-medium text-ink-0">
            {schedule.project_duration} days
          </span>
          <span className="text-ink-3 ml-3">
            critical path · {schedule.critical_path.length} tasks
          </span>
        </div>
        <div className={EYEBROW}>
          {schedule.solver}
        </div>
      </div>
      {latestWhatIf && (
        <WhatIfResult result={payloadAs<WhatIfPayload>(latestWhatIf)} />
      )}
      <ChartTabs tabs={tabs} defaultTabId={defaultTabId} />
    </div>
  );
}

function crashResultFromProposals(
  proposals: Proposal[],
  appliedProposalIds: string[],
): CrashResultPayload | null {
  const crashProposals = proposals.filter(
    (p) => p.kind === "crash" && p.diff.before && p.diff.after && p.impact.cost_delta > 0,
  );
  if (crashProposals.length === 0) return null;

  const applied = crashProposals.filter((p) => appliedProposalIds.includes(p.id));
  const source = (applied.length > 0 ? applied : crashProposals)
    .slice()
    .sort((a, b) => {
      const aAfter = a.diff.after?.project_duration ?? Number.POSITIVE_INFINITY;
      const bAfter = b.diff.after?.project_duration ?? Number.POSITIVE_INFINITY;
      return aAfter - bAfter;
    })[0];

  const before = source.diff.before;
  const after = source.diff.after;
  if (!before || !after) return null;

  const beforeById = new Map(before.tasks.map((task) => [task.id, task.duration]));
  const crashed: Record<string, number> = {};
  for (const mutation of source.mutations) {
    if (mutation.op !== "update_duration") continue;
    const nextDuration = Number(mutation.payload?.duration);
    const priorDuration = beforeById.get(mutation.task_id);
    if (!Number.isFinite(nextDuration) || priorDuration === undefined) continue;
    const saved = priorDuration - nextDuration;
    if (saved > 0) crashed[mutation.task_id] = saved;
  }

  return {
    original: before.project_duration,
    optimized: after.project_duration,
    crashed,
    cost: source.impact.cost_delta,
  };
}
