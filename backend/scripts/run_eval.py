"""CLI — python scripts/run_eval.py --out results/eval.json"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # backend/
sys.path.insert(0, str(ROOT))

from evaluation.harness import run_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="results/eval.json",
                    help="Output JSON path relative to backend/")
    args = ap.parse_args()

    fix_dir = ROOT / "evaluation" / "fixtures"
    results = run_all(fix_dir)
    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w") as f:
        json.dump({"results": results}, f, indent=2, default=str)
    print(f"Wrote {len(results)} results to {out_path}")


if __name__ == "__main__":
    main()
