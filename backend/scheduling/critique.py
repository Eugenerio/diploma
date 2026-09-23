"""Deterministic critique of Sprint Coach proposals.

Rule set (returns Concerns with severity + rule tag + round):
- cost_exceeds_budget     — HIGH
- duplicate_of_rejected   — MED (same kind + mutation shape as a rejected proposal)
- violates_preference     — MED (preference weight >= 0.6)
- dependency_break        — MED (remove_dependency without offsetting add)
"""

from __future__ import annotations

import json
import uuid
from typing import Optional

from core.memory import WorkingMemory
from core.models import Concern, Proposal


def _mutation_signature(p: Proposal) -> tuple:
    # Payloads are JSON-encoded rather than tupled: an add_task payload holds a
    # dependency list, and a tuple containing a list cannot go into a set.
    return (p.kind, tuple(sorted(
        (m.op, m.task_id,
         json.dumps(m.payload, sort_keys=True, default=str)
         if isinstance(m.payload, dict) else "")
        for m in p.mutations
    )))


def _cid() -> str:
    return f"k-{uuid.uuid4().hex[:6]}"


def critique_proposals(
    proposals: list[Proposal],
    *,
    memory: Optional[WorkingMemory] = None,
    prior_proposals_by_id: Optional[dict[str, Proposal]] = None,
    round_num: int = 0,
) -> list[Concern]:
    concerns: list[Concern] = []
    mem = memory or WorkingMemory()
    budget_constraints = [c for c in mem.constraints if c.kind == "budget"]
    strong_prefs = [p for p in mem.preferences if p.weight >= 0.6]
    prior_by_id = prior_proposals_by_id or {}
    rejected_sigs: set[tuple] = set()
    for d in mem.decisions:
        if not d.accepted and d.proposal_id in prior_by_id:
            rejected_sigs.add(_mutation_signature(prior_by_id[d.proposal_id]))

    for p in proposals:
        # cost_exceeds_budget
        for bc in budget_constraints:
            limit = bc.value.get("amount")
            if isinstance(limit, (int, float)) and p.impact.cost_delta > limit:
                concerns.append(Concern(
                    id=_cid(), proposal_id=p.id, severity="high",
                    rule="cost_exceeds_budget",
                    message=f"{p.kind} cost {p.impact.cost_delta:g} exceeds budget {limit:g} {bc.value.get('currency','')}",
                    round=round_num,
                ))
                break

        # duplicate_of_rejected
        sig = _mutation_signature(p)
        if sig in rejected_sigs:
            concerns.append(Concern(
                id=_cid(), proposal_id=p.id, severity="medium",
                rule="duplicate_of_rejected",
                message=f"proposal matches a previously-rejected one ({p.kind})",
                round=round_num,
            ))

        # violates_preference
        if p.kind == "crash":
            for pref in strong_prefs:
                lower = pref.statement.lower()
                if "parallel" in lower and "crash" in lower:
                    concerns.append(Concern(
                        id=_cid(), proposal_id=p.id, severity="medium",
                        rule="violates_preference",
                        message=f"user preference (w={pref.weight:.1f}): {pref.statement}",
                        round=round_num,
                    ))
                    break

        # dependency_break
        ops = {m.op for m in p.mutations}
        if "remove_dependency" in ops and "add_dependency" not in ops:
            concerns.append(Concern(
                id=_cid(), proposal_id=p.id, severity="medium",
                rule="dependency_break",
                message="proposal removes a dependency without replacement",
                round=round_num,
            ))

    return concerns
