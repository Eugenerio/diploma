"""simulate_change — pure counterfactual for Explainer qa-mode.

Runs a hypothetical mutation through the currently-selected solver without
mutating input tasks or the stored schedule.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from core.models import ModelSelection, Risk, ScheduleResult, Task, TaskMutation
from scheduling.edits import apply_mutations
from scheduling.cpm import compute_cpm
from scheduling.pert import expected_duration
from scheduling.rcpsp import compute_rcpsp
from scheduling.risks import analyze_risks


ALLOWED_OPS = {"update_duration", "add_dependency", "remove_dependency", "split", "reassign"}


def _coerce_payload(payload: Any) -> dict[str, Any] | str:
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, str):
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return "payload must be a JSON object"
        if isinstance(parsed, dict):
            return parsed
    return "payload must be an object"


def _norm_id(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (value or "").lower()).strip("_")


def _resolve_task_id(task_id: str, tasks: list[Task]) -> str | dict[str, Any]:
    if any(t.id == task_id for t in tasks):
        return task_id

    wanted = _norm_id(task_id)
    matches = [
        t.id for t in tasks
        if wanted
        and (
            wanted == _norm_id(t.id)
            or wanted in _norm_id(t.id)
            or wanted in _norm_id(t.name)
        )
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        return {"error": f"ambiguous task_id: {task_id}", "matches": matches[:6]}
    return {
        "error": f"unknown task_id: {task_id}",
        "available_task_ids": [t.id for t in tasks[:20]],
    }


def _normalize_update_duration_payload(
    payload: dict[str, Any],
    task: Task,
) -> dict[str, Any]:
    if "duration" in payload:
        return payload

    for key in ("percent", "pct", "percent_increase", "increase_percent", "longer_percent"):
        value = payload.get(key)
        if isinstance(value, (int, float)):
            return {**payload, "duration": max(1, int(round(task.duration * (1 + value / 100))))}

    for key in ("factor", "multiplier"):
        value = payload.get(key)
        if isinstance(value, (int, float)):
            return {**payload, "duration": max(1, int(round(task.duration * value)))}

    return payload


def _risk_counts(risks: list[Risk]) -> dict[str, int]:
    counts = {"high": 0, "medium": 0, "low": 0}
    for risk in risks:
        counts[risk.severity] = counts.get(risk.severity, 0) + 1
    return counts


def _risk_delta(
    *,
    before_schedule: ScheduleResult,
    after_schedule: ScheduleResult,
    before_tasks: list[Task],
    after_tasks: list[Task],
) -> dict[str, Any]:
    before = analyze_risks(before_schedule, before_tasks)
    after = analyze_risks(after_schedule, after_tasks)
    before_counts = _risk_counts(before)
    after_counts = _risk_counts(after)
    return {
        "before_total": len(before),
        "after_total": len(after),
        "total_delta": len(after) - len(before),
        "before_by_severity": before_counts,
        "after_by_severity": after_counts,
        "delta_by_severity": {
            sev: after_counts.get(sev, 0) - before_counts.get(sev, 0)
            for sev in ("high", "medium", "low")
        },
    }


def _solve(
    tasks: list[Task], kind: str, resource_capacities: Optional[dict] = None,
) -> tuple[ScheduleResult, Optional[str]]:
    """Solve with the selected model. Returns (schedule, fallback_reason);
    fallback_reason is non-None when RCPSP was infeasible and CPM was used."""
    if kind == "rcpsp" and resource_capacities:
        try:
            scheduled, duration, critical = compute_rcpsp(tasks, resource_capacities)
            return ScheduleResult(tasks=scheduled, project_duration=duration,
                                  critical_path=critical, solver="rcpsp",
                                  resource_capacities=resource_capacities), None
        except ValueError as e:
            scheduled, duration, critical = compute_cpm(tasks)
            return ScheduleResult(tasks=scheduled, project_duration=duration,
                                  critical_path=critical, solver="cpm_fallback"), str(e)
    if kind == "pert":
        tasks_exp = [t.model_copy(update={
            "duration": int(round(expected_duration(t))),
        }) for t in tasks]
        scheduled, duration, critical = compute_cpm(tasks_exp)
        return ScheduleResult(tasks=scheduled, project_duration=duration,
                              critical_path=critical, solver="pert"), None
    scheduled, duration, critical = compute_cpm(tasks)
    return ScheduleResult(tasks=scheduled, project_duration=duration,
                          critical_path=critical, solver="cpm"), None


def simulate_change(
    *,
    task_id: str,
    op: str,
    payload: dict[str, Any] | str,
    tasks: list[Task],
    current_schedule: ScheduleResult,
    model_selection: ModelSelection,
    resource_capacities: Optional[dict] = None,
) -> dict[str, Any]:
    if op not in ALLOWED_OPS:
        return {"error": f"unknown op: {op}"}
    resolved = _resolve_task_id(task_id, tasks)
    if isinstance(resolved, dict):
        return resolved
    task_id = resolved
    payload_obj = _coerce_payload(payload)
    if isinstance(payload_obj, str):
        return {"error": payload_obj}
    target = next(t for t in tasks if t.id == task_id)
    if op == "update_duration":
        payload_obj = _normalize_update_duration_payload(payload_obj, target)

    mutation = TaskMutation(op=op, task_id=task_id, payload=payload_obj)
    try:
        result = apply_mutations(tasks, [mutation])
    except Exception as e:
        return {"error": f"mutation failed: {e}"}
    if result.skipped:
        op_s, tid_s, reason = result.skipped[0]
        return {"error": f"mutation rejected: {op_s} on {tid_s}: {reason}"}

    after, fallback_reason = _solve(result.tasks, model_selection.kind, resource_capacities)

    before_by_id = {t.id: t for t in current_schedule.tasks}
    after_by_id = {t.id: t for t in after.tasks}
    tasks_changed: list[str] = []
    for tid, t_after in after_by_id.items():
        t_before = before_by_id.get(tid)
        if t_before is None or t_after.early_start != t_before.early_start or t_after.duration != t_before.duration:
            tasks_changed.append(tid)

    out = {
        "op": op,
        "payload": payload_obj,
        "before": current_schedule.model_dump(),
        "after": after.model_dump(),
        "duration_delta": after.project_duration - current_schedule.project_duration,
        "critical_changed": after.critical_path != current_schedule.critical_path,
        "tasks_changed": sorted(tasks_changed),
        "resolved_task_id": task_id,
        "risk_delta": _risk_delta(
            before_schedule=current_schedule,
            after_schedule=after,
            before_tasks=tasks,
            after_tasks=result.tasks,
        ),
    }
    if fallback_reason:
        out["solver_fallback"] = True
        out["fallback_reason"] = f"RCPSP infeasible after change; fell back to CPM: {fallback_reason}"
    return out
