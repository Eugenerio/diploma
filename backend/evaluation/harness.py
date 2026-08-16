"""Run the LangGraph on a JSON fixture with a FakeLLM; return metrics."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from agents.graph import build_graph
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.blackboard import Blackboard
from core.models import Task


def load_fixture(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def run_plain_turn(fixture: dict, *, llm_factory=None) -> tuple[dict, float]:
    """Run the fixture's own single turn and return (final_state, elapsed_s).

    The turn the fixture describes: no optimisation intent, so it runs straight
    through to the Explainer without reaching the approval gate. Split out of
    `run_eval` so the cost report can read the resulting artefacts — including
    their token usage — instead of only the aggregate metrics.

    `llm_factory` defaults to the scripted substitute, which is what keeps this
    offline; the cost report passes a live factory when asked to.
    """
    tasks = [Task(**t) for t in fixture["tasks"]]
    script = [ToolCall(**c) for c in fixture["script"]]

    # A single FakeLLM instance is shared across all node invocations so the
    # script entries are consumed sequentially (one per agent turn), matching
    # how test_integration_demo.py and test_graph_wiring.py drive the graph.
    if llm_factory is None:
        shared_llm = FakeLLM(script=list(script))
        llm_factory = lambda: shared_llm
    g = build_graph(llm_factory=llm_factory)

    state = new_initial_state(
        message=fixture["message"],
        current_tasks=tasks,
        resource_capacities=fixture.get("resource_capacities"),
        people=fixture.get("people") or [],
    )

    t0 = time.perf_counter()
    result = g.invoke(state)
    return result, time.perf_counter() - t0


def run_eval(fixture: dict) -> dict:
    """Run the graph on one fixture; return a metrics dict."""
    tasks = [Task(**t) for t in fixture["tasks"]]
    result, elapsed_s = run_plain_turn(fixture)

    bb = Blackboard(existing=result.get("blackboard") or [])
    metrics = bb.metrics()

    schedule = result.get("schedule")
    final_duration = schedule.project_duration if schedule else None
    final_critical = schedule.critical_path if schedule else []
    final_solver = schedule.solver if schedule else None

    return {
        "fixture": fixture["name"],
        "description": fixture.get("description", ""),
        "elapsed_s": round(elapsed_s, 3),
        "artifact_count": metrics["artifact_count"],
        "counts_by_kind": metrics["counts_by_kind"],
        "agents_visited": metrics["agents_visited"],
        "total_artifact_elapsed_ms": metrics["total_elapsed_ms"],
        "final_project_duration": final_duration,
        "final_critical_path": final_critical,
        "final_solver": final_solver,
        "task_count": len(tasks),
    }


def run_all(fixtures_dir: Path) -> list[dict]:
    results = []
    for p in sorted(fixtures_dir.glob("*.json")):
        fixture = load_fixture(p)
        results.append(run_eval(fixture))
    return results
