from typing import Dict, List, Tuple

from core.models import Task, ScheduledTask
from scheduling.graph import validate_and_topo_sort, build_scheduled_tasks


def compute_cpm(tasks: List[Task]) -> Tuple[List[ScheduledTask], int, List[str]]:
    """Compute CPM schedule using forward and backward pass.

    Returns (scheduled_tasks, project_duration, critical_path_ids).
    Returns ([], 0, []) for an empty task list.
    Raises ValueError on invalid input (cycles, missing deps).
    """
    if not tasks:
        return [], 0, []

    task_map, successors, topo_order = validate_and_topo_sort(tasks)

    # Forward pass
    early_start: Dict[str, int] = {}
    early_finish: Dict[str, int] = {}

    for tid in topo_order:
        t = task_map[tid]
        if not t.dependencies:
            early_start[tid] = 0
        else:
            early_start[tid] = max(early_finish[dep] for dep in t.dependencies)
        early_finish[tid] = early_start[tid] + t.duration

    project_duration = max(early_finish.values())

    # Backward pass
    late_finish: Dict[str, int] = {}
    late_start: Dict[str, int] = {}

    for tid in reversed(topo_order):
        if not successors[tid]:
            late_finish[tid] = project_duration
        else:
            late_finish[tid] = min(late_start[succ] for succ in successors[tid])
        late_start[tid] = late_finish[tid] - task_map[tid].duration

    scheduled, critical_path = build_scheduled_tasks(
        topo_order, task_map, early_start, early_finish, late_start, late_finish,
    )
    return scheduled, project_duration, critical_path
