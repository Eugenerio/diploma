"""CLI — python scripts/export_figures.py --out ../figures/"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from evaluation.figures import (
    export_gantt_svg, export_resource_histogram_svg, export_pert_curve_svg,
)
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.models import ScheduleResult, Task
from scheduling.pert import compute_pert

# ---------------------------------------------------------------------------
# Harness helpers — use evaluation.harness when available; fall back to inline
# implementations so the script works before P7-T3 lands.
# ---------------------------------------------------------------------------

try:
    from evaluation.harness import load_fixture, run_eval  # noqa: F401
except ImportError:  # pragma: no cover
    def load_fixture(path: Path) -> dict:  # type: ignore[misc]
        return json.loads(path.read_text())

    def run_eval(fixture: dict):  # type: ignore[misc]
        """Minimal inline harness — mirrors evaluation.harness.run_eval."""
        pass  # unused when _run_fixture is called directly


def _run_fixture(fixture: dict):
    """Run the scheduling pipeline directly (bypasses graph/LLM for figure
    export so no GEMINI_API_KEY is required and the smoke run is fast).

    Replicates the scheduler node's tool dispatch: tries RCPSP when capacities
    are present, falls back to CPM.
    """
    from scheduling.cpm import compute_cpm
    from scheduling.rcpsp import compute_rcpsp

    tasks = [Task(**t) for t in fixture["tasks"]]
    caps: dict = fixture.get("resource_capacities") or {}

    if caps:
        sched_tasks, duration, cp = compute_rcpsp(tasks, caps)
        solver = "rcpsp"
    else:
        sched_tasks, duration, cp = compute_cpm(tasks)
        solver = "cpm"

    schedule = ScheduleResult(
        tasks=sched_tasks,
        project_duration=duration,
        critical_path=cp,
        solver=solver,  # type: ignore[arg-type]
        resource_capacities=caps or None,
    )
    return schedule, tasks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../figures")
    args = ap.parse_args()
    out_dir = (ROOT / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    fix_dir = ROOT / "evaluation" / "fixtures"
    construction = load_fixture(fix_dir / "construction.json")
    sched, tasks = _run_fixture(construction)
    export_gantt_svg(sched, out_dir / "construction_gantt.svg")
    export_resource_histogram_svg(sched,
                                   construction["resource_capacities"],
                                   out_dir / "construction_resources.svg")

    # PERT — compute on construction tasks even without duration_estimates
    # (yields a degenerate curve but demonstrates the pipeline)
    stoch = compute_pert(tasks)
    export_pert_curve_svg(stoch, out_dir / "pert_example.svg")

    print(f"Wrote figures to {out_dir}")


if __name__ == "__main__":
    main()
