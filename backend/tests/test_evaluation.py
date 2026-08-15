"""Smoke tests for the eval harness over each fixture."""
from pathlib import Path

import pytest

from evaluation.harness import run_eval, load_fixture


FIX_DIR = Path(__file__).resolve().parent.parent / "evaluation" / "fixtures"


@pytest.mark.parametrize("name", ["construction", "software", "event_planning"])
def test_fixture_runs_end_to_end(name):
    fixture = load_fixture(FIX_DIR / f"{name}.json")
    result = run_eval(fixture)
    assert result["fixture"] == name
    assert result["artifact_count"] > 0
    assert result["task_count"] > 0
    # A schedule must be produced for all three fixtures (they all have resources)
    assert result["final_project_duration"] is not None
    assert result["final_project_duration"] > 0
    assert len(result["agents_visited"]) >= 2
