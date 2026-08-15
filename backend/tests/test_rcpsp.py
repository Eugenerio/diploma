"""Unit tests for compute_rcpsp (CP-SAT resource-constrained scheduling).

Two kinds of assertion appear here. Small instances are pinned to a
hand-computed optimum. Larger ones are checked against the two invariants that
must hold for any correct RCPSP solution regardless of which optimum CP-SAT
returns: precedence is respected, and no resource is oversubscribed at any
instant. The second kind matters because CP-SAT may legitimately return
different equally-optimal packings between versions.
"""

import pytest

from core.models import Task
from scheduling.cpm import compute_cpm
from scheduling.rcpsp import compute_rcpsp


def _assert_precedence_holds(scheduled):
    finish = {t.id: t.early_finish for t in scheduled}
    for t in scheduled:
        for dep in t.dependencies:
            assert t.early_start >= finish[dep], (
                f"{t.id} starts at {t.early_start} before {dep} finishes at {finish[dep]}"
            )


def _assert_capacity_never_exceeded(scheduled, capacities):
    """Sweep every time unit and check the cumulative demand per resource."""
    horizon = max((t.early_finish for t in scheduled), default=0)
    for res_name, cap in capacities.items():
        for instant in range(horizon):
            demand = sum(
                (t.resources or {}).get(res_name, 0)
                for t in scheduled
                if t.early_start <= instant < t.early_finish
            )
            assert demand <= cap, (
                f"{res_name} demand {demand} exceeds capacity {cap} at t={instant}"
            )


def test_rcpsp_matches_cpm_when_capacity_is_ample():
    # Both tasks fit side by side under a capacity of 2, so the resource
    # constraint is not binding and the optimum is the CPM makespan.
    tasks = [
        Task(id="a", name="A", duration=3, resources={"workers": 1}),
        Task(id="b", name="B", duration=4, resources={"workers": 1}),
    ]
    _, cpm_duration, _ = compute_cpm(tasks)
    scheduled, duration, _ = compute_rcpsp(tasks, {"workers": 2})

    assert cpm_duration == 4
    assert duration == 4
    _assert_capacity_never_exceeded(scheduled, {"workers": 2})


def test_rcpsp_serialises_tasks_that_cannot_share_the_resource():
    # Each task needs the whole capacity, so they cannot overlap even though
    # there is no precedence between them: 3 + 4 = 7.
    tasks = [
        Task(id="a", name="A", duration=3, resources={"workers": 2}),
        Task(id="b", name="B", duration=4, resources={"workers": 2}),
    ]
    _, cpm_duration, _ = compute_cpm(tasks)
    scheduled, duration, _ = compute_rcpsp(tasks, {"workers": 2})

    assert cpm_duration == 4      # unconstrained they run in parallel
    assert duration == 7          # constrained they cannot
    _assert_precedence_holds(scheduled)
    _assert_capacity_never_exceeded(scheduled, {"workers": 2})


def test_rcpsp_never_shorter_than_the_cpm_relaxation():
    # CPM is the relaxation of RCPSP obtained by dropping resource limits, so
    # the resource-constrained optimum can never come in below it. This is the
    # invariant the AMPL comparison in the evaluation chapter relies on.
    tasks = [
        Task(id="setup", name="Setup", duration=2, resources={"crew": 1}),
        Task(id="x", name="X", duration=5, dependencies=["setup"], resources={"crew": 2}),
        Task(id="y", name="Y", duration=4, dependencies=["setup"], resources={"crew": 2}),
        Task(id="z", name="Z", duration=3, dependencies=["x", "y"], resources={"crew": 1}),
    ]
    caps = {"crew": 2}

    _, cpm_duration, _ = compute_cpm(tasks)
    scheduled, rcpsp_duration, _ = compute_rcpsp(tasks, caps)

    assert rcpsp_duration >= cpm_duration
    _assert_precedence_holds(scheduled)
    _assert_capacity_never_exceeded(scheduled, caps)


def test_rcpsp_respects_multiple_independent_resources():
    tasks = [
        Task(id="a", name="A", duration=3, resources={"devs": 2, "qa": 1}),
        Task(id="b", name="B", duration=3, resources={"devs": 2, "qa": 1}),
        Task(id="c", name="C", duration=2, resources={"qa": 2}),
    ]
    caps = {"devs": 3, "qa": 2}
    scheduled, _, _ = compute_rcpsp(tasks, caps)

    _assert_precedence_holds(scheduled)
    _assert_capacity_never_exceeded(scheduled, caps)


def test_rcpsp_raises_when_a_task_alone_exceeds_capacity():
    # No packing can satisfy a demand larger than the capacity, so the model is
    # infeasible rather than merely tight.
    tasks = [Task(id="a", name="A", duration=3, resources={"workers": 5})]
    with pytest.raises(ValueError):
        compute_rcpsp(tasks, {"workers": 2})


def test_rcpsp_ignores_resources_that_have_no_declared_capacity():
    # A demand for an undeclared resource is unconstrained: only "workers" is
    # capped, so the "crane" demand must not serialise anything.
    tasks = [
        Task(id="a", name="A", duration=3, resources={"workers": 1, "crane": 9}),
        Task(id="b", name="B", duration=3, resources={"workers": 1, "crane": 9}),
    ]
    _, duration, _ = compute_rcpsp(tasks, {"workers": 2})
    assert duration == 3


def test_the_same_instance_always_gives_the_same_schedule():
    """CP-SAT's default parallel portfolio returned whichever optimal schedule a
    race between workers reached first, so identical input produced a critical
    path of 14-16 tasks and 17-20 risks across runs. The evaluation tables and
    the exported session traces both depend on this not happening."""
    import hashlib
    import json
    from pathlib import Path

    fixtures = Path(__file__).resolve().parents[1] / "evaluation" / "fixtures"
    for path in sorted(fixtures.glob("*.json")):
        fixture = json.loads(path.read_text())
        tasks = [Task(**t) for t in fixture["tasks"]]
        capacities = fixture["resource_capacities"]

        signatures = set()
        durations = set()
        for _ in range(5):
            scheduled, duration, critical = compute_rcpsp(tasks, capacities)
            signatures.add(hashlib.md5(
                str([(t.id, t.early_start, t.is_critical) for t in scheduled]).encode()
            ).hexdigest())
            durations.add((duration, len(critical)))

        assert len(signatures) == 1, (
            f"{path.stem}: {len(signatures)} different schedules in 5 solves"
        )
        assert len(durations) == 1, f"{path.stem}: unstable duration/critical path"


def test_solver_is_pinned_to_a_single_seeded_worker():
    """The two settings that actually buy determinism, asserted directly so they
    cannot be removed as apparent dead weight."""
    from ortools.sat.python import cp_model

    from scheduling.rcpsp import _configure_for_reproducibility

    solver = cp_model.CpSolver()
    _configure_for_reproducibility(solver)
    assert solver.parameters.num_workers == 1
    assert solver.parameters.random_seed == 0
    # A limit must exist, so a pathological instance cannot hang a request.
    assert solver.parameters.max_time_in_seconds > 0
