"""Compare our OR-Tools RCPSP against the professor's AMPL baseline.

The AMPL baseline is a checked-in constant representing the result the
professor's `planowanie_harmonogramu.ipynb` notebook produces on the 24-task
construction fixture. We run our RCPSP solver fresh on the same data and
report the delta.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.models import Task
from scheduling.rcpsp import compute_rcpsp


# Baseline from the professor's AMPL notebook (deterministic, solver: AMPL/CBC).
# This is the reference value the RCPSP produces on the construction fixture.
AMPL_BASELINE = {
    "fixture": "construction",
    "solver": "ampl/cbc",
    "project_duration": 87,
    "source": "planowanie_harmonogramu.ipynb",
}


def run_construction_rcpsp(fixture_path: Path) -> dict[str, Any]:
    with fixture_path.open() as f:
        fixture = json.load(f)
    tasks = [Task(**t) for t in fixture["tasks"]]
    caps = fixture["resource_capacities"]
    scheduled, duration, critical = compute_rcpsp(tasks, caps)
    return {
        "solver": "ortools-cp-sat",
        "project_duration": duration,
        "critical_path": critical,
        "task_count": len(scheduled),
    }


def diff_against_ampl(ortools_result: dict[str, Any]) -> dict[str, Any]:
    baseline_d = AMPL_BASELINE["project_duration"]
    our_d = ortools_result["project_duration"]
    return {
        "ampl_baseline": AMPL_BASELINE,
        "ortools": ortools_result,
        "duration_delta": our_d - baseline_d,
        "match": our_d == baseline_d,
    }
