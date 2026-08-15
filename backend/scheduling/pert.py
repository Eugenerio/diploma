"""Classical 3-point PERT + optional Monte Carlo.

Formulas:
    tE   = (a + 4m + b) / 6
    var  = ((b - a) / 6) ** 2

Project duration ~ Normal(μ=Σ tE over CP, σ²=Σ var over CP).
Monte Carlo: sample each task's duration from a Beta(α,β) matched to (a,m,b),
recompute forward pass per sample, return empirical CDF.
"""

from __future__ import annotations

import bisect
import math
import random
from typing import Optional

from core.models import PertEstimate, StochasticResult, Task
from scheduling.graph import validate_and_topo_sort


def _estimate_of(t: Task) -> PertEstimate:
    if t.duration_estimate is not None:
        return t.duration_estimate
    return PertEstimate(optimistic=t.duration, most_likely=t.duration, pessimistic=t.duration)


def _expected(e: PertEstimate) -> float:
    return (e.optimistic + 4 * e.most_likely + e.pessimistic) / 6.0


def expected_duration(t: Task) -> float:
    """Expected duration tE = (a + 4m + b) / 6, falling back to t.duration."""
    return _expected(_estimate_of(t))


def _variance(e: PertEstimate) -> float:
    return ((e.pessimistic - e.optimistic) / 6.0) ** 2


def _forward_pass_on_expected(tasks: list[Task], topo_order: list[str]) -> tuple[dict[str, float], list[str]]:
    by_id = {t.id: t for t in tasks}
    tE: dict[str, float] = {t.id: _expected(_estimate_of(t)) for t in tasks}
    ef: dict[str, float] = {}
    for tid in topo_order:
        deps = by_id[tid].dependencies
        es = max((ef[d] for d in deps if d in ef), default=0.0)
        ef[tid] = es + tE[tid]

    project_end = max(ef.values(), default=0.0)
    cp: list[str] = []
    end_candidates = [tid for tid, e in ef.items() if math.isclose(e, project_end, rel_tol=1e-9, abs_tol=1e-9)]
    if end_candidates:
        cur = end_candidates[0]
        while cur:
            cp.append(cur)
            deps = by_id[cur].dependencies
            if not deps:
                break
            cur = max(deps, key=lambda d: ef.get(d, -1.0))
        cp.reverse()
    return ef, cp


def _normal_cdf(x: float, mu: float, sigma: float) -> float:
    if sigma <= 0:
        return 1.0 if x >= mu else 0.0
    return 0.5 * (1.0 + math.erf((x - mu) / (sigma * math.sqrt(2.0))))


def _beta_sample(a: float, m: float, b: float) -> float:
    if b <= a:
        return float(m)
    mean = (a + 4 * m + b) / 6.0
    var = ((b - a) / 6.0) ** 2
    mu = (mean - a) / (b - a)
    var_01 = var / ((b - a) ** 2)
    try:
        common = mu * (1 - mu) / var_01 - 1
        alpha = mu * common
        beta = (1 - mu) * common
        if alpha <= 0 or beta <= 0:
            return mean
        return a + (b - a) * random.betavariate(alpha, beta)
    except (ValueError, ZeroDivisionError):
        return mean


def compute_pert(tasks: list[Task], simulation: Optional[dict] = None) -> StochasticResult:
    if not tasks:
        return StochasticResult(
            expected_project_duration=0.0, variance=0.0, std_dev=0.0,
            p_by_day={}, critical_path_expected=[], distribution_samples=None,
        )

    _, _, topo_order = validate_and_topo_sort(tasks)
    ef, cp = _forward_pass_on_expected(tasks, topo_order)
    project_expected = max(ef.values())
    cp_set = set(cp)
    proj_var = sum(_variance(_estimate_of(t)) for t in tasks if t.id in cp_set)
    std_dev = math.sqrt(proj_var)

    low = math.floor(project_expected - 3 * std_dev) if std_dev > 0 else math.floor(project_expected)
    high = math.ceil(project_expected + 3 * std_dev) if std_dev > 0 else math.ceil(project_expected)
    low = max(0, low)
    p_by_day: dict[int, float] = {}
    for d in range(low, max(high + 1, low + 1)):
        p_by_day[d] = _normal_cdf(float(d), project_expected, std_dev)

    samples: Optional[list[float]] = None
    if simulation and simulation.get("n"):
        n = int(simulation["n"])
        by_id = {t.id: t for t in tasks}
        samples = []
        for _ in range(n):
            d_sample: dict[str, float] = {}
            for t in tasks:
                e = _estimate_of(t)
                d_sample[t.id] = _beta_sample(e.optimistic, e.most_likely, e.pessimistic)
            ef_s: dict[str, float] = {}
            for tid in topo_order:
                deps = by_id[tid].dependencies
                es = max((ef_s[d] for d in deps if d in ef_s), default=0.0)
                ef_s[tid] = es + d_sample[tid]
            samples.append(max(ef_s.values(), default=0.0))

        samples_sorted = sorted(samples)
        empirical: dict[int, float] = {}
        for d in range(low, high + 1):
            empirical[d] = bisect.bisect_right(samples_sorted, d) / n
        p_by_day = empirical

    return StochasticResult(
        expected_project_duration=project_expected,
        variance=proj_var,
        std_dev=std_dev,
        p_by_day=p_by_day,
        critical_path_expected=cp,
        distribution_samples=samples,
    )
