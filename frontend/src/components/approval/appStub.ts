import { vi } from "vitest";
import type { ImpactStats, Proposal } from "@/lib/types";

/**
 * A minimal stand-in for the AppContext value, so approval components can be
 * rendered with a chosen gate state. Only the fields these components read are
 * present; anything else would be untested scaffolding.
 */
export function appStub(overrides: Record<string, unknown> = {}) {
  return {
    awaitingApproval: true,
    proposals: [] as Proposal[],
    decisions: {} as Record<string, boolean>,
    toggleDecision: vi.fn(),
    previewProposalId: null as string | null,
    setPreviewProposalId: vi.fn(),
    appliedProposalIds: [] as string[],
    rejectedProposalIds: [] as string[],
    phase: null,
    isStreaming: false,
    ...overrides,
  };
}

export function makeProposal(
  id: string,
  impact: Partial<ImpactStats> = {},
): Proposal {
  return {
    id,
    kind: "crash",
    summary: `shorten ${id}`,
    rationale: `${id} is on the critical path`,
    mutations: [],
    diff: { before: null, after: null, tasks_changed: [] },
    impact: {
      duration_delta: -4,
      cost_delta: 120000,
      critical_path_changed: false,
      ...impact,
    },
    provenance: {},
  };
}
