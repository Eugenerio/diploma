"""Unit tests for compute_pert (classical 3-point + Monte Carlo)."""
import pytest
from core.models import PertEstimate, Task
from scheduling.pert import compute_pert


def _t(id, m, dep=None, a=None, b=None):
    return Task(
        id=id, name=id.upper(),
        duration=m,
        dependencies=dep or [],
        duration_estimate=PertEstimate(
            optimistic=a if a is not None else max(1, m - 2),
            most_likely=m,
            pessimistic=b if b is not None else m + 3,
        ),
    )


def test_classical_three_point_matches_hand_computation():
    tasks = [
        _t("a", 4, a=2, b=9),
        _t("b", 3, dep=["a"], a=1, b=7),
    ]
    r = compute_pert(tasks)
    # tE(a) = (2 + 16 + 9)/6 = 4.5 ; tE(b) = (1 + 12 + 7)/6 = 3.333
    assert r.expected_project_duration == pytest.approx(7.833, abs=0.01)
    assert r.variance == pytest.approx(2.361, abs=0.01)
    assert r.std_dev == pytest.approx(1.536, abs=0.01)
    assert r.critical_path_expected == ["a", "b"]


def test_p_by_day_is_monotonic():
    tasks = [_t("a", 5), _t("b", 5, dep=["a"])]
    r = compute_pert(tasks)
    days = sorted(r.p_by_day.keys())
    probs = [r.p_by_day[d] for d in days]
    for p1, p2 in zip(probs, probs[1:]):
        assert p2 >= p1 - 1e-9


def test_monte_carlo_converges():
    tasks = [_t("a", 5, a=3, b=10), _t("b", 5, dep=["a"], a=3, b=10)]
    r = compute_pert(tasks, simulation={"n": 2000})
    assert r.distribution_samples is not None
    assert len(r.distribution_samples) == 2000
    empirical_mean = sum(r.distribution_samples) / len(r.distribution_samples)
    assert abs(empirical_mean - r.expected_project_duration) < 1.5


def test_no_estimates_falls_back_to_duration():
    tasks = [
        Task(id="a", name="A", duration=4, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    r = compute_pert(tasks)
    assert r.expected_project_duration == pytest.approx(7.0)
    assert r.variance == 0.0
    assert r.std_dev == 0.0
