"""Unit tests for simulate_change (pure counterfactual)."""
import pytest
from core.models import (
    ImpactStats, ModelSelection, PertEstimate, ScheduleDiff, ScheduleResult,
    ScheduledTask, Task, TaskMutation,
)
from scheduling.simulate import simulate_change


def _cpm_schedule(tasks):
    from scheduling.cpm import compute_cpm
    scheduled, duration, critical = compute_cpm(tasks)
    return ScheduleResult(tasks=scheduled, project_duration=duration,
                          critical_path=critical, solver="cpm")


def test_simulate_shortens_duration_without_mutating_original():
    tasks = [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="a", op="update_duration", payload={"duration": 3},
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert result["before"]["project_duration"] == 8
    assert result["after"]["project_duration"] == 6
    assert result["duration_delta"] == -2
    assert result["critical_changed"] is False
    assert tasks[0].duration == 5


def test_simulate_accepts_json_string_payload():
    tasks = [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="a", op="update_duration", payload='{"duration": 3}',
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert result["after"]["project_duration"] == 6
    assert result["duration_delta"] == -2


def test_simulate_resolves_partial_task_id_and_percent_payload():
    tasks = [
        Task(id="api_design", name="API Design", duration=4, dependencies=[]),
        Task(
            id="core_engine_dev",
            name="Core Engine Development",
            duration=12,
            dependencies=["api_design"],
        ),
        Task(id="official_launch", name="Official Launch", duration=1,
             dependencies=["core_engine_dev"]),
    ]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="core_engine",
        op="update_duration",
        payload={"percent": 50},
        tasks=tasks,
        current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert result["resolved_task_id"] == "core_engine_dev"
    assert result["after"]["project_duration"] == 23
    assert result["duration_delta"] == 6
    assert result["risk_delta"]["after_total"] >= result["risk_delta"]["before_total"]
    assert tasks[1].duration == 12


def test_simulate_invalid_string_payload_returns_error():
    tasks = [Task(id="a", name="A", duration=5, dependencies=[])]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="a", op="update_duration", payload="duration: 3",
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert result == {"error": "payload must be a JSON object"}


def test_simulate_detects_critical_change():
    tasks = [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=5, dependencies=[]),
        Task(id="c", name="C", duration=1, dependencies=["a", "b"]),
    ]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="a", op="update_duration", payload={"duration": 1},
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert result["critical_changed"] is True


def test_simulate_unknown_op_returns_error():
    tasks = [Task(id="a", name="A", duration=5, dependencies=[])]
    before = _cpm_schedule(tasks)
    result = simulate_change(
        task_id="a", op="warp_spacetime", payload={},
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="cpm", why=[], alternatives_considered=[]),
    )
    assert "error" in result


def test_simulate_with_rcpsp():
    tasks = [
        Task(id="a", name="A", duration=2, dependencies=[], resources={"crane": 1}),
        Task(id="b", name="B", duration=3, dependencies=[], resources={"crane": 1}),
    ]
    from scheduling.rcpsp import compute_rcpsp
    scheduled, duration, critical = compute_rcpsp(tasks, {"crane": 1})
    before = ScheduleResult(tasks=scheduled, project_duration=duration,
                            critical_path=critical, solver="rcpsp",
                            resource_capacities={"crane": 1})
    result = simulate_change(
        task_id="a", op="update_duration", payload={"duration": 1},
        tasks=tasks, current_schedule=before,
        model_selection=ModelSelection(kind="rcpsp", why=[], alternatives_considered=[]),
        resource_capacities={"crane": 1},
    )
    assert result["after"]["solver"] in ("rcpsp", "cpm_fallback")
    assert result["duration_delta"] <= 0
