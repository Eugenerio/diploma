"""Strategy dispatcher for Sprint Coach: generates concrete schedule proposals.

Each strategy is a pure function that reads (tasks, schedule, risks) and
returns a list of Proposal objects. Proposals carry their mutation list
plus a diff (before/after schedules) computed via scheduling.dispatch.
"""

import hashlib
import json
import logging
from typing import List, Optional

from core.models import (
    ImpactStats, Proposal, Risk, ScheduleDiff, ScheduleResult, Task, TaskMutation,
)
from scheduling.dispatch import compute_schedule_safe

log = logging.getLogger(__name__)

DEFAULT_BUDGETS = [5_000, 15_000, 40_000]
CRASH_COST_PER_DAY = 1000.0
LONG_TASK_THRESHOLD_DAYS = 5


def _schedule_for(tasks: List[Task], schedule: ScheduleResult) -> Optional[ScheduleResult]:
    return compute_schedule_safe(tasks, schedule.resource_capacities, schedule.people)


def _apply_preview(tasks: List[Task], mutations: List[TaskMutation]) -> List[Task]:
    """Apply mutations via the real apply_mutations; return resulting tasks."""
    from scheduling.edits import apply_mutations
    return apply_mutations(tasks, mutations).tasks


def _proposal_id(kind: str, summary: str, mutations: List[TaskMutation]) -> str:
    """A short id derived from what the proposal *is*, not from a random uuid.

    Proposals used to be identified by `uuid4`, which meant the same input
    produced different ids on every run. That made them impossible to cite: the
    thesis could not name a proposal, two screenshots of the same session
    disagreed, and the trace exporter had to alias them to `p1..p4` to stay
    reproducible. Hashing the content instead gives an id that is stable across
    runs and still distinguishes proposals from one another.

    `summary` is included because two strategies can legitimately arrive at the
    same mutation for the same task and should still be distinguishable; exact
    duplicates are resolved by `_disambiguate`.
    """
    payload = json.dumps(
        {
            "kind": kind,
            "summary": summary,
            "mutations": [
                {"op": m.op, "task_id": m.task_id, "payload": m.payload}
                for m in mutations
            ],
        },
        sort_keys=True,
        default=str,
    )
    return "P-" + hashlib.sha1(payload.encode()).hexdigest()[:6]


def _disambiguate(proposals: List[Proposal]) -> List[Proposal]:
    """Guarantee unique ids within one batch.

    Content-derived ids collide only when two proposals are genuinely identical,
    which should not happen — but an id collision would silently tie two
    approval decisions together, so it is worth making impossible rather than
    unlikely.
    """
    seen: dict[str, int] = {}
    out: List[Proposal] = []
    for proposal in proposals:
        count = seen.get(proposal.id, 0) + 1
        seen[proposal.id] = count
        if count > 1:
            log.warning("duplicate proposal id %s; suffixing", proposal.id)
            proposal = proposal.model_copy(update={"id": f"{proposal.id}-{count}"})
        out.append(proposal)
    return out


def _mk_proposal(
    kind: str, summary: str, rationale: str,
    mutations: List[TaskMutation], before: ScheduleResult, after: ScheduleResult,
    cost: float = 0.0, provenance: dict | None = None,
) -> Proposal:
    changed = sorted({m.task_id for m in mutations})
    return Proposal(
        id=_proposal_id(kind, summary, mutations),
        kind=kind,
        summary=summary,
        rationale=rationale,
        mutations=mutations,
        diff=ScheduleDiff(before=before, after=after, tasks_changed=changed),
        impact=ImpactStats(
            duration_delta=after.project_duration - before.project_duration,
            cost_delta=cost,
            critical_path_changed=tuple(after.critical_path) != tuple(before.critical_path),
        ),
        provenance=provenance or {},
    )


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

def _crash_strategy(tasks: List[Task], schedule: ScheduleResult,
                    budget: float, risks: List[Risk]) -> List[Proposal]:
    """Run crash optimization at 3 budget tiers; return Pareto-efficient options."""
    from scheduling.crash import compute_crash_optimization

    budgets = [budget * 0.25, budget * 0.5, budget] if budget else DEFAULT_BUDGETS
    non_crashable = [t.id for t in tasks if t.duration <= 1]
    task_by_id = {t.id: t for t in tasks}

    out: List[Proposal] = []
    seen_durations = set()
    for b in sorted(set(int(x) for x in budgets if x > 0)):
        try:
            result, crash_dict, cost = compute_crash_optimization(
                tasks, budget=float(b), cost_per_day_per_worker=CRASH_COST_PER_DAY,
                non_crashable_ids=non_crashable,
            )
        except Exception as e:
            log.info("[propose:crash] budget %s failed: %s", b, e)
            continue
        if not crash_dict or result.project_duration in seen_durations:
            continue
        # Only surface crash options that actually beat the current
        # schedule. When the input tasks are already heavily-crashed (e.g.
        # post-edit re-runs), the LP can return identical or worse
        # durations — those are decision-fatigue noise, not options.
        if result.project_duration >= schedule.project_duration:
            log.info("[propose:crash] budget %s did not beat baseline (%dd vs %dd) — skipping",
                     b, result.project_duration, schedule.project_duration)
            continue
        seen_durations.add(result.project_duration)

        mutations = [
            TaskMutation(
                op="update_duration", task_id=tid,
                payload={"duration": task_by_id[tid].duration - days},
            )
            for tid, days in crash_dict.items()
        ]
        names = ", ".join(task_by_id[tid].name for tid in crash_dict)
        prov = {"used_tool": "optimize_crash", "budget": b}
        for r in risks:
            if r.kind in ("zero_slack", "long_crit_task") and any(tid in r.task_ids for tid in crash_dict):
                prov["triggered_by"] = f"risk:{r.kind}:{r.task_ids[0]}"
                break

        out.append(_mk_proposal(
            kind="crash",
            summary=f"Crash {names} → saves {schedule.project_duration - result.project_duration}d for {int(cost):,} PLN",
            rationale=f"Crash optimization at {b:,} PLN budget reduces project duration by reducing durations of critical-path tasks.",
            mutations=mutations, before=schedule, after=result, cost=cost, provenance=prov,
        ))
    return out


def _split_strategy(tasks: List[Task], schedule: ScheduleResult,
                    risks: List[Risk]) -> List[Proposal]:
    """For each critical-path task >= LONG_TASK_THRESHOLD_DAYS (5d), propose a 2-way split."""
    out: List[Proposal] = []
    crit = {t.id for t in schedule.tasks if t.is_critical}
    for t in tasks:
        if t.id not in crit or t.duration < LONG_TASK_THRESHOLD_DAYS:
            continue
        mutations = [TaskMutation(op="split", task_id=t.id, payload={"n_crews": 2})]
        preview_tasks = _apply_preview(tasks, mutations)
        after = _schedule_for(preview_tasks, schedule)
        if not after or after.project_duration >= schedule.project_duration:
            continue
        prov = {"used_tool": "split", "triggered_by": f"long_task:{t.id}"}
        for r in risks:
            if t.id in r.task_ids:
                prov["triggered_by"] = f"risk:{r.kind}:{t.id}"
                break
        out.append(_mk_proposal(
            kind="split",
            summary=f"Split {t.name} into 2 parallel crews → saves {schedule.project_duration - after.project_duration}d",
            rationale=f"{t.name} is on the critical path at {t.duration}d. Two crews can run each half in parallel.",
            mutations=mutations, before=schedule, after=after, cost=0.0, provenance=prov,
        ))
    return out


def _parallelize_strategy(tasks: List[Task], schedule: ScheduleResult,
                          risks: List[Risk]) -> List[Proposal]:
    """Find sequential critical tasks that could have one dependency removed."""
    out: List[Proposal] = []
    task_by_id = {t.id: t for t in tasks}
    crit = [t.id for t in schedule.tasks if t.is_critical]

    for i in range(len(crit) - 1):
        a_id, b_id = crit[i], crit[i + 1]
        b = task_by_id.get(b_id)
        if not b or a_id not in b.dependencies:
            continue
        # Only safe to parallelize if removing that dep would not introduce
        # work-order violation — simple heuristic: only propose when b has
        # other dependencies (otherwise it would start at 0 with nothing else).
        if len(b.dependencies) == 1:
            continue
        mutations = [TaskMutation(op="remove_dependency", task_id=b.id, payload={"dep": a_id})]
        preview = _apply_preview(tasks, mutations)
        after = _schedule_for(preview, schedule)
        if not after or after.project_duration >= schedule.project_duration:
            continue
        prov = {"used_tool": "parallelize", "triggered_by": f"sequential:{a_id}→{b_id}"}
        out.append(_mk_proposal(
            kind="parallelize",
            summary=f"Run {b.name} in parallel with {task_by_id[a_id].name} → saves {schedule.project_duration - after.project_duration}d",
            rationale=f"The dependency {a_id} → {b.id} is on the critical path but not structurally required (user should confirm).",
            mutations=mutations, before=schedule, after=after, cost=0.0, provenance=prov,
        ))
    return out


def _rebalance_strategy(tasks: List[Task], schedule: ScheduleResult,
                        risks: List[Risk]) -> List[Proposal]:
    """Propose reassignments for overloaded people flagged in risks."""
    from scheduling.assign import assign_people_to_tasks

    people = schedule.people or []
    if not people:
        return []

    out: List[Proposal] = []
    for r in risks:
        if r.kind != "overloaded":
            continue
        # Reassign with auto-assignment (clear assigned_to for the tasks, then reassign)
        mutations = [
            TaskMutation(op="reassign", task_id=tid, payload={"assigned_to": None})
            for tid in r.task_ids
        ]
        preview = _apply_preview(tasks, mutations)
        preview = assign_people_to_tasks(preview, people)
        after = _schedule_for(preview, schedule)
        if not after:
            continue
        prov = {"used_tool": "rebalance", "triggered_by": f"risk:overloaded:{','.join(r.task_ids)}"}
        out.append(_mk_proposal(
            kind="rebalance",
            summary=f"Rebalance assignments for {', '.join(r.task_ids)}",
            rationale=r.message,
            mutations=mutations, before=schedule, after=after, cost=0.0, provenance=prov,
        ))
    return out


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

STRATEGY_FNS = {
    "crash": _crash_strategy,
    "split": _split_strategy,
    "parallelize": _parallelize_strategy,
    "rebalance": _rebalance_strategy,
}


def propose_edits(
    tasks: List[Task],
    schedule: ScheduleResult,
    risks: List[Risk],
    strategies: List[str],
    budget: float = 0.0,
) -> List[Proposal]:
    out: List[Proposal] = []
    for s in strategies:
        fn = STRATEGY_FNS.get(s)
        if not fn:
            continue
        if s == "crash":
            out.extend(fn(tasks, schedule, budget, risks))
        else:
            out.extend(fn(tasks, schedule, risks))
    return _disambiguate(out[:4])  # cap decision fatigue
