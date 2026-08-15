"""Skill-based task assignment algorithm.

Assigns people to tasks based on skill matching and workload balancing.
Supports multi-person assignment when a task requires multiple skills
that no single person can cover.
"""

import logging
from typing import Dict, List, Optional, Set

from core.models import Person, Task, ScheduledTask

log = logging.getLogger(__name__)


def _is_busy(person_id: str, task_st: Optional[ScheduledTask],
             busy_slots: Dict[str, List[tuple[int, int]]]) -> bool:
    """Check if a person has a time conflict with the given scheduled task."""
    if not task_st:
        return False
    return any(
        not (task_st.early_finish <= start or task_st.early_start >= end)
        for start, end in busy_slots[person_id]
    )


def assign_people_to_tasks(
    tasks: List[Task],
    people: List[Person],
    scheduled: Optional[List[ScheduledTask]] = None,
) -> List[Task]:
    """Assign people to tasks based on skill matching and availability.

    Strategy:
    1. If one person can cover all required skills → assign that person.
    2. If no single person covers all skills → assign multiple people whose
       combined skills cover the requirements, preferring fewer people.
    3. Among candidates with equal coverage, pick those with least workload.
    4. Tasks already fully assigned are left unchanged.

    Returns a new task list with assigned_to populated (list of person IDs).
    """
    if not people:
        return tasks

    person_map = {p.id: p for p in people}
    workload: Dict[str, int] = {p.id: 0 for p in people}
    busy_slots: Dict[str, List[tuple[int, int]]] = {p.id: [] for p in people}

    sched_map: Dict[str, ScheduledTask] = {}
    if scheduled:
        for st in scheduled:
            sched_map[st.id] = st

    # Order tasks by schedule (early_start) if available
    task_order = list(tasks)
    if sched_map:
        task_order.sort(
            key=lambda t: sched_map[t.id].early_start if t.id in sched_map else float("inf"),
        )

    updated = {t.id: t.model_copy() for t in tasks}

    for task in task_order:
        t = updated[task.id]
        st = sched_map.get(t.id)

        # Skip if already assigned and all assignees still exist
        if t.assigned_to and all(pid in person_map for pid in t.assigned_to):
            for pid in t.assigned_to:
                workload[pid] += t.duration
                if st:
                    busy_slots[pid].append((st.early_start, st.early_finish))
            continue

        required: Set[str] = set(t.required_skills) if t.required_skills else set()

        # Get available candidates (not busy during this task)
        available = [
            p for p in people
            if not _is_busy(p.id, st, busy_slots)
        ]
        if not available:
            available = list(people)  # fallback: ignore conflicts

        if not required:
            # No skill requirements — assign the person with least workload
            available.sort(key=lambda p: workload[p.id])
            best = available[0]
            t.assigned_to = [best.id]
            workload[best.id] += t.duration
            if st:
                busy_slots[best.id].append((st.early_start, st.early_finish))
            continue

        # Try single-person assignment first
        solo_candidates = []
        for p in available:
            covered = required & set(p.skills)
            if len(covered) == len(required):
                solo_candidates.append((p, workload[p.id]))

        if solo_candidates:
            solo_candidates.sort(key=lambda x: x[1])
            best = solo_candidates[0][0]
            t.assigned_to = [best.id]
            workload[best.id] += t.duration
            if st:
                busy_slots[best.id].append((st.early_start, st.early_finish))
            continue

        # Multi-person: greedily pick people who cover the most uncovered skills
        uncovered = set(required)
        assigned_ids: List[str] = []

        # Sort by: most matching skills first, then least workload
        pool = sorted(
            available,
            key=lambda p: (-len(set(p.skills) & uncovered), workload[p.id]),
        )

        for p in pool:
            if not uncovered:
                break
            match = set(p.skills) & uncovered
            if match:
                assigned_ids.append(p.id)
                uncovered -= match

        # No available person has any required skill — fall back to the
        # least-loaded person so the task is not left unassigned.
        if not assigned_ids:
            best = min(available, key=lambda p: workload[p.id])
            assigned_ids = [best.id]

        if uncovered:
            log.warning("Task %s assigned with uncovered skills: %s", t.id, sorted(uncovered))

        t.assigned_to = assigned_ids
        for pid in assigned_ids:
            workload[pid] += t.duration
            if st:
                busy_slots[pid].append((st.early_start, st.early_finish))

    return [updated[t.id] for t in tasks]
