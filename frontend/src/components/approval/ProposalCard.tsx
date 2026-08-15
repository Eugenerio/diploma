"use client";

import { useApp } from "@/context/AppContext";
import { TONE_DANGER, TONE_OK } from "@/lib/ui";
import type { Proposal } from "@/lib/types";
import { impactLine } from "./impact";

export function ProposalCard({ proposal }: { proposal: Proposal }) {
  const {
    decisions, toggleDecision, previewProposalId, setPreviewProposalId,
    appliedProposalIds, rejectedProposalIds,
  } = useApp();

  const decision = decisions[proposal.id];
  const isApplied = appliedProposalIds.includes(proposal.id);
  const isRejected = rejectedProposalIds.includes(proposal.id);
  const isPreview = previewProposalId === proposal.id;
  const finalized = isApplied || isRejected;

  const impact = proposal.impact;
  const badge = impact.duration_delta < 0
    ? `${impact.duration_delta}d`
    : `+${impact.duration_delta}d`;

  return (
    <div
      data-testid="proposal-card"
      className={
        "border border-hairline rounded p-3 mb-2 text-[12px] " +
        (isApplied ? "border-[#3a5a3a]" : isRejected ? "border-[#5a3a3a]" : "bg-surface-0")
      }
    >
      <div className="flex justify-between items-start gap-2">
        <div>
          <div className="text-ink-0 font-medium">
            {proposal.id} · {proposal.summary}
          </div>
          {/* The one line that answers "what does accepting this cost me?" */}
          <div
            data-testid="proposal-effect"
            className="mt-1 font-mono text-[11px] text-ink-1"
          >
            If accepted: {impactLine(impact)}
          </div>
          <div className="text-ink-2 mt-1">{proposal.rationale}</div>
        </div>
        <span className={
          "px-2 py-0.5 rounded text-[11px] font-mono whitespace-nowrap " +
          (impact.duration_delta < 0 ? "bg-[#1a3320] text-ok-soft" : "bg-hairline-2 text-ink-1")
        }>
          {badge}
        </span>
      </div>

      {isApplied && <div className="mt-2 text-[11px] text-ok-soft">✓ APPLIED</div>}
      {isRejected && <div className="mt-2 text-[11px] text-danger-soft">✗ REJECTED</div>}

      {!finalized && (
        <div className="mt-3 flex gap-2">
          <button
            type="button"
            aria-pressed={decision === true}
            className={
              "rounded px-2 py-1 text-[11px] border " +
              (decision === true
                ? TONE_OK
                : "border-ring text-ink-2 hover:text-ink-0")
            }
            onClick={() => toggleDecision(proposal.id, true)}
          >
            ✓ Accept
          </button>
          <button
            type="button"
            aria-pressed={decision === false}
            className={
              "rounded px-2 py-1 text-[11px] border " +
              (decision === false
                ? TONE_DANGER
                : "border-ring text-ink-2 hover:text-ink-0")
            }
            onClick={() => toggleDecision(proposal.id, false)}
          >
            ✗ Reject
          </button>
          <button
            type="button"
            className={
              "ml-auto rounded px-2 py-1 text-[11px] border " +
              (isPreview
                ? "bg-surface-3 border-ink-3 text-ink-0"
                : "border-hairline text-ink-3 hover:text-ink-1")
            }
            onClick={() => setPreviewProposalId(isPreview ? null : proposal.id)}
          >
            {isPreview ? "Stop preview" : "Preview on Gantt"}
          </button>
        </div>
      )}
    </div>
  );
}
