"""Unit tests for compute_crash_optimization (LP crash within budget)."""

from core.models import Task
from scheduling.crash import compute_crash_optimization


def _chain_tasks():
    return [
        Task(id="a", name="A", duration=10, dependencies=[], resources={"workers": 1}),
        Task(id="b", name="B", duration=10, dependencies=["a"], resources={"workers": 1}),
    ]


def test_crash_cost_never_exceeds_budget():
    # Budget 1500 affords 1.5 crash-days at 1000/day. The fractional LP
    # optimum must be floored, not rounded up to 2 days (cost 2000).
    budget = 1500.0
    result, crash_dict, total_cost = compute_crash_optimization(
        _chain_tasks(), budget=budget,
    )
    assert total_cost <= budget
    assert sum(crash_dict.values()) <= 1
    assert result.project_duration >= 19  # 20d nominal minus at most 1 crashed day


def test_crash_integer_budget_fully_used():
    budget = 2000.0
    result, crash_dict, total_cost = compute_crash_optimization(
        _chain_tasks(), budget=budget,
    )
    assert total_cost <= budget
    assert sum(crash_dict.values()) == 2
    assert result.project_duration == 18


def test_crash_respects_non_crashable_ids():
    result, crash_dict, total_cost = compute_crash_optimization(
        _chain_tasks(), budget=10_000.0, non_crashable_ids=["a", "b"],
    )
    assert crash_dict == {}
    assert total_cost == 0.0
    assert result.project_duration == 20
