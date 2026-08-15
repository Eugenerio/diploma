"""CLI — python scripts/ampl_compare.py

Runs our OR-Tools RCPSP on the construction fixture and prints a small table
diffing against the AMPL baseline.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # backend/
sys.path.insert(0, str(ROOT))

from evaluation.ampl_compare import AMPL_BASELINE, diff_against_ampl, run_construction_rcpsp


def main() -> None:
    fix_path = ROOT / "evaluation" / "fixtures" / "construction.json"
    ortools_result = run_construction_rcpsp(fix_path)
    diff = diff_against_ampl(ortools_result)

    print("=" * 60)
    print("AMPL baseline vs OR-Tools RCPSP — 24-task construction")
    print("=" * 60)
    print(f"{'Solver':<20}{'Duration':<15}{'CP length':<15}")
    print("-" * 60)
    print(f"{AMPL_BASELINE['solver']:<20}{AMPL_BASELINE['project_duration']:<15}{'(notebook)':<15}")
    print(f"{'ortools-cp-sat':<20}{ortools_result['project_duration']:<15}"
          f"{len(ortools_result['critical_path']):<15}")
    print("-" * 60)
    print(f"delta: {diff['duration_delta']:+d} days   * match: {diff['match']}")
    print()
    print(json.dumps(diff, indent=2, default=str))


if __name__ == "__main__":
    main()
