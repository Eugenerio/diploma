"""Shared graph utilities for dependency validation and topological sort."""

from collections import deque
from typing import Dict, List, Tuple

from core.models import Task, ScheduledTask


def validate_and_topo_sort(tasks: List[Task]) -> Tuple[Dict[str, Task], Dict[str, List[str]], List[str]]:
    """Validate dependencies and compute topological order.

    Returns (task_map, successors, topo_order).
    Raises ValueError on missing deps or cycles.
    """
    task_map = {t.id: t for t in tasks}

    for t in tasks:
        for dep in t.dependencies:
            if dep not in task_map:
                raise ValueError(f"Task '{t.id}' depends on unknown task '{dep}'")

    successors: Dict[str, List[str]] = {t.id: [] for t in tasks}
    in_degree: Dict[str, int] = {t.id: 0 for t in tasks}

    for t in tasks:
        for dep in t.dependencies:
            successors[dep].append(t.id)
            in_degree[t.id] += 1

    queue = deque([tid for tid, deg in in_degree.items() if deg == 0])
    topo_order: List[str] = []

    while queue:
        tid = queue.popleft()
        topo_order.append(tid)
        for succ in successors[tid]:
            in_degree[succ] -= 1
            if in_degree[succ] == 0:
                queue.append(succ)

    if len(topo_order) != len(tasks):
        raise ValueError("Cycle detected in task dependencies")

    return task_map, successors, topo_order


def build_scheduled_tasks(
    topo_order: List[str],
    task_map: Dict[str, Task],
    early_start: Dict[str, int],
    early_finish: Dict[str, int],
    late_start: Dict[str, int],
    late_finish: Dict[str, int],
) -> Tuple[List[ScheduledTask], List[str]]:
    """Assemble ScheduledTask list and critical path from timing data."""
    scheduled: List[ScheduledTask] = []
    critical_path: List[str] = []

    for tid in topo_order:
        t = task_map[tid]
        slack = late_start[tid] - early_start[tid]
        is_critical = slack == 0
        if is_critical:
            critical_path.append(tid)
        scheduled.append(ScheduledTask(
            id=t.id,
            name=t.name,
            duration=t.duration,
            dependencies=t.dependencies,
            resources=t.resources,
            early_start=early_start[tid],
            early_finish=early_finish[tid],
            late_start=late_start[tid],
            late_finish=late_finish[tid],
            slack=slack,
            is_critical=is_critical,
        ))

    return scheduled, critical_path
