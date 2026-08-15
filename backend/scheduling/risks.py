"""Deterministic rule engine for schedule risk analysis.

Rules are pure functions over ScheduleResult + Task list. No LLM calls.
Each rule returns zero or more Risk entries.
"""

import itertools
from typing import List

from core.models import Risk, ScheduleResult, ScheduledTask, Task

LONG_CRIT_THRESHOLD = 0.10   # task duration / project_duration > 10% → MED
ZERO_SLACK_MIN_DURATION = 2
RESOURCE_PEAK_UTILIZATION = 0.9


def _zero_slack(schedule: ScheduleResult) -> List[Risk]:
    out: List[Risk] = []
    for t in schedule.tasks:
        if t.slack == 0 and t.duration >= ZERO_SLACK_MIN_DURATION:
            out.append(Risk(
                severity="high",
                kind="zero_slack",
                task_ids=[t.id],
                message=f"{t.name} has 0d slack — any delay slips the whole project.",
                mitigation="Add a buffer day or parallelize this task.",
            ))
    return out


def _long_crit_task(schedule: ScheduleResult) -> List[Risk]:
    out: List[Risk] = []
    if schedule.project_duration <= 0:
        return out
    for t in schedule.tasks:
        if t.is_critical and t.duration / schedule.project_duration > LONG_CRIT_THRESHOLD:
            out.append(Risk(
                severity="medium",
                kind="long_crit_task",
                task_ids=[t.id],
                message=f"{t.name} occupies more than {LONG_CRIT_THRESHOLD:.0%} of the critical path.",
                mitigation="Consider splitting or crashing this task.",
            ))
    return out


def _spof(schedule: ScheduleResult, tasks: List[Task]) -> List[Risk]:
    out: List[Risk] = []
    crit = {t.id for t in schedule.tasks if t.is_critical}
    for t in tasks:
        if t.id not in crit:
            continue
        if t.assigned_to and len(t.assigned_to) == 1:
            out.append(Risk(
                severity="high",
                kind="spof",
                task_ids=[t.id],
                message=f"{t.name} on critical path with a single assignee — single point of failure.",
                mitigation="Assign a backup person or cross-train a teammate.",
            ))
    return out


def _first_overlap(assigned: List[ScheduledTask]) -> tuple[ScheduledTask, ScheduledTask] | None:
    for a, b in itertools.combinations(assigned, 2):
        if not (a.early_finish <= b.early_start or b.early_finish <= a.early_start):
            return a, b
    return None


def _overloaded(schedule: ScheduleResult) -> List[Risk]:
    """Detect people assigned to >1 concurrent task (one finding per person)."""
    out: List[Risk] = []
    by_person: dict[str, List[ScheduledTask]] = {}
    for t in schedule.tasks:
        for pid in (t.assigned_to or []):
            by_person.setdefault(pid, []).append(t)

    for pid, assigned in by_person.items():
        pair = _first_overlap(assigned)
        if pair:
            a, b = pair
            out.append(Risk(
                severity="medium",
                kind="overloaded",
                task_ids=sorted([a.id, b.id]),
                message=f"{pid} assigned to overlapping tasks {a.name} and {b.name}.",
                mitigation="Reassign one task or split across team members.",
            ))
    return out


def _resource_peak(schedule: ScheduleResult) -> List[Risk]:
    """Flag days where any resource sits >90% of capacity."""
    out: List[Risk] = []
    caps = schedule.resource_capacities or {}
    if not caps or not schedule.tasks:
        return out

    horizon = schedule.project_duration or 0
    for res, cap in caps.items():
        if cap <= 0:
            continue
        for day in range(horizon):
            load = sum(
                (t.resources or {}).get(res, 0)
                for t in schedule.tasks
                if t.early_start <= day < t.early_finish
            )
            if load / cap >= RESOURCE_PEAK_UTILIZATION:
                out.append(Risk(
                    severity="medium",
                    kind="resource_peak",
                    task_ids=[t.id for t in schedule.tasks
                              if t.early_start <= day < t.early_finish and (t.resources or {}).get(res, 0)],
                    message=f"{res} at {load}/{cap} ({int(load / cap * 100)}%) around day {day}.",
                    mitigation="Smooth the workload by resequencing non-critical tasks.",
                ))
                break  # one finding per resource
    return out


def analyze_risks(schedule: ScheduleResult, tasks: List[Task]) -> List[Risk]:
    """Run all rules and return the combined risk list, high-severity first."""
    risks: List[Risk] = []
    risks += _zero_slack(schedule)
    risks += _long_crit_task(schedule)
    risks += _spof(schedule, tasks)
    risks += _overloaded(schedule)
    risks += _resource_peak(schedule)

    severity_order = {"high": 0, "medium": 1, "low": 2}
    risks.sort(key=lambda r: severity_order[r.severity])
    return risks
