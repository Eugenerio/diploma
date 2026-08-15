"use client";

import { useMemo } from "react";
import { useApp } from "@/context/AppContext";
import { BTN_QUIET, TONE_OK, TONE_OK_HOVER } from "@/lib/ui";
import { ProposalCard } from "./ProposalCard";

/**
 * The approval gate. Its header is deliberately blunt: the supervisor could not
 * tell that the system had stopped and was waiting for him, because the only
 * signal was that cards had appeared. The heading now says so in words, and
 * says what does *not* happen until he decides.
 */
export function ProposalList({ onSubmit }: { onSubmit: () => void | Promise<void> }) {
  const {
    awaitingApproval, proposals, decisions, toggleDecision,
  } = useApp();

  const decidedCount = useMemo(
    () => proposals.filter(p => decisions[p.id] !== undefined).length,
    [decisions, proposals],
  );
  const acceptedCount = useMemo(
    () => proposals.filter(p => decisions[p.id] === true).length,
    [decisions, proposals],
  );

  if (!awaitingApproval || proposals.length === 0) return null;

  const allDecided = decidedCount === proposals.length;
  const remaining = proposals.length - decidedCount;

  const rejectAll = () => {
    proposals.forEach(p => toggleDecision(p.id, false));
  };

  return (
    <section
      id="approval-gate"
      aria-labelledby="approval-gate-heading"
      data-testid="approval-gate"
      className="mt-4 rounded-lg border border-ok/40 bg-[#0f1c15] p-4"
    >
      <h2
        id="approval-gate-heading"
        data-testid="approval-gate-heading"
        className="text-[13px] font-medium leading-[1.5] text-ok-soft"
      >
        Awaiting your approval — the schedule will not change until you decide.
      </h2>
      <p className="mt-1 text-[11px] leading-[1.6] text-ink-2">
        Sprint Coach suggested {proposals.length} change
        {proposals.length === 1 ? "" : "s"}. Accept or reject each one, then
        submit. Rejecting everything is a valid answer and lets the turn finish.
      </p>

      <div className="mt-3">
        {proposals.map(p => <ProposalCard key={p.id} proposal={p} />)}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          data-testid="approval-submit"
          className={`rounded px-3 py-2 text-[12px] border ${TONE_OK} ${TONE_OK_HOVER} disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer`}
          onClick={() => onSubmit()}
          disabled={!allDecided}
          title={allDecided ? undefined : "Decide on every proposal first"}
        >
          {submitLabel(allDecided, acceptedCount, proposals.length)}
        </button>
        <button type="button" className={`${BTN_QUIET} px-3 py-2`} onClick={rejectAll}>
          Reject all
        </button>
        {!allDecided && (
          <span className="text-[11px] text-ink-3" data-testid="approval-remaining">
            {remaining} of {proposals.length} still undecided.
          </span>
        )}
      </div>
    </section>
  );
}

/** The button says what pressing it will do, not merely "submit". */
function submitLabel(allDecided: boolean, accepted: number, total: number): string {
  if (!allDecided) return "Apply accepted proposals";
  if (accepted === 0) return `Continue — reject all ${total}`;
  return `Apply ${accepted} accepted proposal${accepted === 1 ? "" : "s"}`;
}
