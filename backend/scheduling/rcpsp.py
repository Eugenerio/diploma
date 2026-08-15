from typing import Dict, List, Tuple

from ortools.sat.python import cp_model

from core.models import Task, ScheduledTask
from scheduling.graph import validate_and_topo_sort, build_scheduled_tasks


#: Search budget in CP-SAT's *deterministic* time units. Not seconds — see
#: `_configure_for_reproducibility`. Generous: the 24-task fixture needs ~0.01.
MAX_DETERMINISTIC_TIME = 60.0

#: Wall-clock backstop, so a pathological instance cannot hang a request. It
#: should never be what stops the search; if it does, the result is not
#: reproducible and the deterministic budget above is too high for that instance.
MAX_WALL_CLOCK_SECONDS = 120.0


def _configure_for_reproducibility(solver) -> None:
    """Make CP-SAT return the same optimal schedule every time.

    An RCPSP instance usually has many optimal schedules: the makespan is
    unique, the start times achieving it are not. Two settings do the work:

    1. `num_workers = 1` — the default portfolio races several strategies in
       parallel and keeps whichever optimum arrives first. This was the bug:
       the construction fixture's critical path varied between 14 and 16 tasks
       and its risk count between 17 and 20 across runs of identical input.
    2. `random_seed = 0` — fixes the search's own randomisation.

    Those two are sufficient, and verified so: 20 consecutive solves of each
    fixture give byte-identical schedules.

    The time budget is expressed in CP-SAT's *deterministic* time units rather
    than seconds, with the wall clock kept only as a hard backstop. This is
    belt-and-braces rather than a fix for anything observed: the fixtures solve
    in milliseconds and come nowhere near either limit, but if an instance ever
    grew large enough to be stopped by a limit, a wall-clock one would make the
    answer depend on how fast the machine happened to be that day, whereas a
    deterministic one would not.

    The cost is losing multi-core search, which at these instance sizes is
    immaterial: the 24-task fixture solves in a few milliseconds.
    """
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = MAX_DETERMINISTIC_TIME
    solver.parameters.max_time_in_seconds = MAX_WALL_CLOCK_SECONDS


def compute_rcpsp(
    tasks: List[Task],
    resource_capacities: Dict[str, int],
) -> Tuple[List[ScheduledTask], int, List[str]]:
    """Solve RCPSP using OR-Tools CP-SAT solver.

    Returns (scheduled_tasks, project_duration, critical_path_ids).
    Raises ValueError on invalid input or infeasible problem.
    """
    task_map, successors, topo_order = validate_and_topo_sort(tasks)

    # Build CP-SAT model
    model = cp_model.CpModel()
    horizon = sum(t.duration for t in tasks)

    starts: Dict[str, cp_model.IntVar] = {}
    ends: Dict[str, cp_model.IntVar] = {}
    intervals: Dict[str, cp_model.IntervalVar] = {}

    for t in tasks:
        s = model.new_int_var(0, horizon, f"start_{t.id}")
        e = model.new_int_var(0, horizon, f"end_{t.id}")
        iv = model.new_interval_var(s, t.duration, e, f"interval_{t.id}")
        starts[t.id] = s
        ends[t.id] = e
        intervals[t.id] = iv

    for t in tasks:
        for dep in t.dependencies:
            model.add(starts[t.id] >= ends[dep])

    for res_name, capacity in resource_capacities.items():
        res_intervals = []
        res_demands = []
        for t in tasks:
            demand = (t.resources or {}).get(res_name, 0)
            if demand > 0:
                res_intervals.append(intervals[t.id])
                res_demands.append(demand)
        if res_intervals:
            model.add_cumulative(res_intervals, res_demands, capacity)

    makespan = model.new_int_var(0, horizon, "makespan")
    for t in tasks:
        model.add(makespan >= ends[t.id])
    model.minimize(makespan)

    solver = cp_model.CpSolver()
    _configure_for_reproducibility(solver)
    status = solver.solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise ValueError("No feasible schedule found with given resource constraints")

    project_duration = solver.value(makespan)

    early_start: Dict[str, int] = {}
    early_finish: Dict[str, int] = {}
    for t in tasks:
        early_start[t.id] = solver.value(starts[t.id])
        early_finish[t.id] = solver.value(ends[t.id])

    # Backward "pass" relative to the fixed solver solution: late_finish is
    # bounded by the successors' SOLVED early starts, so the slack derived
    # below is FREE FLOAT w.r.t. this one solution, not CPM-style total
    # float. A task flagged is_critical may merely be packed tightly against
    # its successor by CP-SAT's (arbitrary) resource packing.
    late_finish: Dict[str, int] = {}
    late_start: Dict[str, int] = {}
    for tid in reversed(topo_order):
        if not successors[tid]:
            late_finish[tid] = project_duration
        else:
            late_finish[tid] = min(early_start[succ] for succ in successors[tid])
        late_start[tid] = late_finish[tid] - task_map[tid].duration

    scheduled, critical_path = build_scheduled_tasks(
        topo_order, task_map, early_start, early_finish, late_start, late_finish,
    )
    return scheduled, project_duration, critical_path
