"""apply_edits node — mutates tasks per user approval, preserves pre-edit schedule."""

import logging
from typing import Any

from langchain_core.messages import AIMessage

from agents.state import AgentState
from core.blackboard import Blackboard
from core.memory import Constraint, DecisionRecord, WorkingMemory
from scheduling.edits import apply_mutations

log = logging.getLogger(__name__)


def _apply_budget_spend(memory: WorkingMemory, accepted: list) -> tuple[WorkingMemory, float, float | None]:
    spent = sum(float(getattr(p.impact, "cost_delta", 0.0) or 0.0) for p in accepted)
    if spent <= 0:
        return memory, 0.0, None

    latest_budget = next((c for c in reversed(memory.constraints) if c.kind == "budget"), None)
    if latest_budget is None:
        return memory, spent, None

    amount = latest_budget.value.get("amount")
    if not isinstance(amount, (int, float)):
        return memory, spent, None

    remaining = max(0.0, float(amount) - spent)
    updated = memory.model_copy(deep=True)
    updated.constraints.append(Constraint(
        id=f"budget-after-{len(updated.constraints) + 1}",
        kind="budget",
        value={
            **latest_budget.value,
            "amount": remaining,
            "spent": spent,
            "previous_amount": float(amount),
        },
        source_step_id="apply_edits",
        confidence=1.0,
    ))
    return updated, spent, remaining


def apply_edits_node(state: AgentState) -> dict[str, Any]:
    bb = Blackboard(existing=state.get("blackboard", []))

    approvals = state.get("approvals") or []
    proposals = state.get("proposals") or []
    approval_map = {d.proposal_id: d.accepted for d in approvals}

    accepted = [p for p in proposals if approval_map.get(p.id, False)]
    rejected_ids = sorted([p.id for p in proposals if approval_map.get(p.id) is False])

    log.info("[apply_edits]  accepted=%d  rejected=%d", len(accepted), len(rejected_ids))

    applied_ids: list[str] = []
    warnings: list[str] = []
    new_tasks = state.get("current_tasks") or []
    schedule_invalidate = False

    if accepted:
        all_mutations = []
        for p in accepted:
            all_mutations.extend(p.mutations)
        result = apply_mutations(new_tasks, all_mutations)
        new_tasks = result.tasks
        applied_ids = [p.id for p in accepted]
        schedule_invalidate = True
        for op, tid, reason in getattr(result, "skipped", []) or []:
            msg = f"skipped {op} on {tid}: {reason}"
            warnings.append(msg)
            log.warning("[apply_edits] %s", msg)  # ops-log visibility; artifact also posted below
            bb.post("apply_edits", "Warning", {"message": msg})

    # Write decisions into WorkingMemory so future turns can cite them.
    prior_mem = state.get("memory") or WorkingMemory()
    new_memory = prior_mem.model_copy(deep=True)
    proposal_by_id = {p.id: p for p in proposals}
    # AIMessage count = completed prior turns (same convention as
    # agents.summarizer); +1 = the in-progress turn.
    current_turn = sum(
        1 for m in state.get("messages") or [] if isinstance(m, AIMessage)
    ) + 1
    for d in approvals:
        p = proposal_by_id.get(d.proposal_id)
        if p is None:
            continue
        new_memory.decisions.append(DecisionRecord(
            proposal_id=d.proposal_id,
            accepted=d.accepted,
            reason=None,
            applied_at_turn=current_turn,
            impact_recorded={
                "duration_delta": p.impact.duration_delta,
                "cost_delta": p.impact.cost_delta,
            },
        ))

    new_memory, budget_spent, budget_remaining = _apply_budget_spend(new_memory, accepted)

    # ApplyResult: batched summary for the frontend chip.
    # The per-skip Warning artifacts (above) feed the timeline's one-row-per-op view.
    bb.post("apply_edits", "ApplyResult", {
        "applied": applied_ids,
        "rejected": rejected_ids,
        "warnings": warnings,
        "budget_spent": budget_spent,
        "budget_remaining": budget_remaining,
    })

    updates: dict[str, Any] = {
        "current_tasks": new_tasks,
        # An approved deletion becomes a tombstone like one made in the table,
        # so the Planner cannot quietly re-add it on a later turn.
        "deleted_task_ids": sorted(
            set(state.get("deleted_task_ids") or [])
            | {m.task_id for p in accepted for m in p.mutations if m.op == "delete_task"}
        ),
        "applied_proposals": applied_ids,
        "rejected_proposals": rejected_ids,
        "schedule_pre_edit": state.get("schedule"),
        "blackboard": bb.drained_new(),
        "memory": new_memory,
    }
    if schedule_invalidate:
        updates["schedule"] = None  # invalidate so Scheduler recomputes
        # Also clear stale Risks + Quality summary so the Explainer doesn't
        # quote pre-edit numbers if Quality short-circuits for any reason.
        updates["risks"] = []
        updates["quality_summary"] = None

    return updates
