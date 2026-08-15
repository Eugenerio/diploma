"""Crash-cost optimization using OR-Tools linear programming.

Given a CPM schedule, a budget, and per-task crash costs, finds the optimal
set of task duration reductions that minimizes project duration within budget.

The crash cost for reducing task i by d days is:
  cost_i(d) = d × workers_i × cost_per_day

Constraints:
  - Each task can be reduced by at most max_reduction_pct of its nominal duration
  - Total cost ≤ budget
  - Excludes specified non-crashable tasks (e.g. foundations, final acceptance)
"""

import math
from typing import Dict, List, Optional, Tuple

from ortools.linear_solver import pywraplp

from core.models import Task, ScheduleResult
from scheduling.graph import validate_and_topo_sort

MAX_REDUCTION_PCT = 0.20


def compute_crash_optimization(
    tasks: List[Task],
    budget: float,
    cost_per_day_per_worker: float = 1000.0,
    max_reduction_pct: float = MAX_REDUCTION_PCT,
    non_crashable_ids: Optional[List[str]] = None,
) -> Tuple[ScheduleResult, Dict[str, int], float]:
    """Optimize project duration by crashing tasks within budget.

    Args:
        tasks: Project tasks with resources (workers).
        budget: Total budget available for crashing.
        cost_per_day_per_worker: Cost to reduce 1 day per worker (default 1000).
        max_reduction_pct: Max fraction of duration that can be reduced (default 0.20).
        non_crashable_ids: Task IDs that cannot be crashed.

    Returns:
        (schedule_result, crash_dict, total_cost)
        - schedule_result: ScheduleResult with optimized durations
        - crash_dict: {task_id: days_reduced} for crashed tasks
        - total_cost: total crash cost spent
    """
    non_crashable = set(non_crashable_ids or [])
    validate_and_topo_sort(tasks)  # raises ValueError on missing deps or cycles

    solver = pywraplp.Solver.CreateSolver("GLOP")
    if not solver:
        raise RuntimeError("Could not create LP solver")

    # Decision variables
    # s_i = start time of task i
    # d_i = actual duration of task i (between crashed and nominal)
    # T = project makespan

    starts: Dict[str, pywraplp.Variable] = {}
    durations: Dict[str, pywraplp.Variable] = {}
    crash_amounts: Dict[str, pywraplp.Variable] = {}

    for t in tasks:
        s = solver.NumVar(0, solver.infinity(), f"s_{t.id}")
        starts[t.id] = s

        max_crash = int(t.duration * max_reduction_pct) if t.id not in non_crashable else 0
        min_dur = t.duration - max_crash

        d = solver.NumVar(min_dur, t.duration, f"d_{t.id}")
        durations[t.id] = d

        c = solver.NumVar(0, max_crash, f"crash_{t.id}")
        crash_amounts[t.id] = c

        # d_i = nominal - crash_i
        solver.Add(d == t.duration - c)

    # Makespan variable
    T = solver.NumVar(0, solver.infinity(), "makespan")

    # Precedence constraints: s_j >= s_i + d_i for all (i -> j)
    for t in tasks:
        for dep_id in t.dependencies:
            solver.Add(starts[t.id] >= starts[dep_id] + durations[dep_id])

    # Makespan constraints: T >= s_i + d_i for all i
    for t in tasks:
        solver.Add(T >= starts[t.id] + durations[t.id])

    # Budget constraint: sum(crash_i * workers_i * cost_per_day) <= budget
    cost_terms = []
    for t in tasks:
        workers = (t.resources or {}).get("workers", 1)
        cost_terms.append(crash_amounts[t.id] * workers * cost_per_day_per_worker)
    solver.Add(sum(cost_terms) <= budget)

    # Objective: minimize makespan
    solver.Minimize(T)

    status = solver.Solve()

    if status not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        raise ValueError("Crash optimization: no feasible solution found")

    # Extract results
    crash_dict: Dict[str, int] = {}
    total_cost = 0.0
    optimized_tasks: List[Task] = []

    for t in tasks:
        # Floor (not round) the continuous LP value so the integerized plan
        # can never cost more than the budget the LP respected.
        crash_days = math.floor(crash_amounts[t.id].solution_value() + 1e-9)
        new_duration = t.duration - crash_days
        workers = (t.resources or {}).get("workers", 1)

        if crash_days > 0:
            crash_dict[t.id] = crash_days
            total_cost += crash_days * workers * cost_per_day_per_worker

        optimized_tasks.append(Task(
            id=t.id,
            name=t.name,
            duration=new_duration,
            dependencies=t.dependencies,
            resources=t.resources,
            required_skills=t.required_skills,
            assigned_to=t.assigned_to,
        ))

    # Recompute CPM with optimized durations for full timing data
    from scheduling.cpm import compute_cpm
    scheduled, duration, critical = compute_cpm(optimized_tasks)

    result = ScheduleResult(
        tasks=scheduled,
        project_duration=duration,
        critical_path=critical,
        solver="cpm",
    )

    return result, crash_dict, total_cost
