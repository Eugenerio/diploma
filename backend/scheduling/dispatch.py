"""Shared schedule computation — single source of truth for CPM/RCPSP dispatch."""

import logging
from typing import Dict, List, Optional

from core.models import Task, Person, ScheduleResult

log = logging.getLogger(__name__)


def compute_schedule(
    tasks: List[Task],
    resource_capacities: Optional[Dict[str, int]] = None,
    people: Optional[List[Person]] = None,
) -> ScheduleResult:
    """Compute CPM or RCPSP schedule, then assign people if provided.

    Returns a typed ScheduleResult. Raises ValueError on invalid input.
    """
    from scheduling.cpm import compute_cpm
    from scheduling.rcpsp import compute_rcpsp
    from scheduling.assign import assign_people_to_tasks

    has_resources = resource_capacities and any(t.resources for t in tasks)

    if has_resources:
        scheduled, duration, critical = compute_rcpsp(tasks, resource_capacities)
        solver = "rcpsp"
    else:
        scheduled, duration, critical = compute_cpm(tasks)
        solver = "cpm"

    # Assign people based on skills if people are provided
    if people:
        assigned_tasks = assign_people_to_tasks(tasks, people, scheduled)
        assign_map = {t.id: t.assigned_to for t in assigned_tasks}
        for st in scheduled:
            st.assigned_to = assign_map.get(st.id) or None

    return ScheduleResult(
        tasks=scheduled,
        project_duration=duration,
        critical_path=critical,
        solver=solver,
        resource_capacities=resource_capacities,
        people=people,
    )


def compute_schedule_safe(
    tasks: List[Task],
    resource_capacities: Optional[Dict[str, int]] = None,
    people: Optional[List[Person]] = None,
) -> Optional[ScheduleResult]:
    """Like compute_schedule but returns None on failure instead of raising."""
    if not tasks:
        return None
    try:
        return compute_schedule(tasks, resource_capacities, people)
    except Exception as e:
        log.warning("Schedule computation failed: %s", e)
        return None
