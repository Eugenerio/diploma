"""Slice a computed schedule into fixed-length sprints (agile windows).

Pure function over a ScheduleResult. No solving — just a projection of the
CPM/RCPSP output onto contiguous time-boxes. Used when the user asks
sprint-style questions ("how many sprints?", "what's in sprint 3?") so the
agents can answer concretely instead of refusing.
"""

from __future__ import annotations

import math
from typing import Any, List

from core.models import ScheduleResult


def compute_sprints(
    schedule: ScheduleResult,
    *,
    sprint_days: int = 10,
) -> list[dict[str, Any]]:
    """Group scheduled tasks into sprints of `sprint_days` length (default 10
    working days ≈ 2 weeks).

    A task is attributed to every sprint whose window it overlaps, with an
    overlap-day count. Tasks that start before a sprint and end inside it
    therefore appear in multiple sprints.
    """
    if sprint_days <= 0:
        raise ValueError("sprint_days must be > 0")
    if not schedule.tasks:
        return []

    total = schedule.project_duration
    n_sprints = max(1, math.ceil(total / sprint_days))

    sprints: list[dict[str, Any]] = []
    for i in range(n_sprints):
        start = i * sprint_days
        end = min(start + sprint_days, total)
        entries: list[dict[str, Any]] = []
        for t in schedule.tasks:
            if t.early_finish <= start or t.early_start >= end:
                continue
            overlap = min(t.early_finish, end) - max(t.early_start, start)
            entries.append({
                "id": t.id,
                "name": t.name,
                "duration": t.duration,
                "early_start": t.early_start,
                "early_finish": t.early_finish,
                "is_critical": t.is_critical,
                "overlap_days": overlap,
                "assigned_to": list(t.assigned_to) if t.assigned_to else None,
            })
        entries.sort(key=lambda e: (-e["overlap_days"], e["early_start"]))
        sprints.append({
            "sprint": i + 1,
            "start_day": start,
            "end_day": end,
            "length_days": end - start,
            "task_count": len(entries),
            "tasks": entries,
        })
    return sprints
