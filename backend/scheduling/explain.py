"""Explanation primitives — why is a task critical, who consumes its slack.

Pure-Python functions on ScheduleResult; zero LLM cost.
"""

from __future__ import annotations

from typing import Any

from core.models import ScheduleResult


def explain_critical_path(schedule: ScheduleResult, task_id: str) -> dict[str, Any]:
    by_id = {t.id: t for t in schedule.tasks}
    t = by_id.get(task_id)
    if t is None:
        return {"error": f"unknown task_id: {task_id}"}
    if not t.is_critical:
        return {
            "task_id": task_id,
            "predecessors_on_cp": [],
            "slack": t.slack,
            "reason": f"{task_id} is not on critical path (slack={t.slack}).",
            "total_duration_contribution": 0,
        }
    cp_set = set(schedule.critical_path)
    predecessors: list[str] = []
    frontier = list(t.dependencies)
    seen: set[str] = set()
    while frontier:
        pid = frontier.pop(0)
        if pid in seen:
            continue
        seen.add(pid)
        if pid in cp_set:
            predecessors.append(pid)
            p = by_id.get(pid)
            if p is not None:
                frontier = list(p.dependencies) + frontier
    predecessors.sort(key=lambda pid: by_id[pid].early_start)
    total = sum(by_id[pid].duration for pid in predecessors) + t.duration
    return {
        "task_id": task_id,
        "predecessors_on_cp": predecessors,
        "slack": t.slack,
        "reason": f"{task_id} has zero slack because its predecessors on the CP "
                  f"({' → '.join(predecessors) or 'none'}) force its earliest start "
                  f"to equal its latest start.",
        "total_duration_contribution": total,
    }


def explain_slack(schedule: ScheduleResult, task_id: str) -> dict[str, Any]:
    by_id = {t.id: t for t in schedule.tasks}
    t = by_id.get(task_id)
    if t is None:
        return {"error": f"unknown task_id: {task_id}"}
    if t.slack == 0:
        return {
            "task_id": task_id,
            "slack_days": 0,
            "consumed_by": [],
            "note": f"{task_id} is on the critical path — no slack to consume.",
        }
    consumers: list[dict[str, Any]] = []
    for succ in schedule.tasks:
        if task_id not in succ.dependencies:
            continue
        pressure = min(t.slack, succ.slack)
        consumers.append({"task": succ.id, "consumption": pressure})
    return {
        "task_id": task_id,
        "slack_days": t.slack,
        "consumed_by": consumers,
        "note": f"If {task_id} slips by more than {t.slack} days, it begins "
                f"delaying downstream work via {', '.join(c['task'] for c in consumers) or '(none)'}.",
    }
