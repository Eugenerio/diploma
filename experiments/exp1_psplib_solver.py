"""Experiment 1: PSPLIB Solver Accuracy

Evaluates the CPM/RCPSP solver against PSPLIB benchmark instances.
Measures: makespan, computation time, feasibility.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from src.scheduler.loaders import load_psplib, list_instances
from experiments.config import DATA, RESULTS, SAMPLE_SIZES


def psplib_to_tasks(instance: dict) -> tuple:
    """Convert a PSPLIB instance to the backend Task format."""
    from models import Task

    activities = instance["activities"]
    caps = instance.get("resource_capacities", [])

    # Build predecessor map (PSPLIB gives successors, we need predecessors)
    preds = {a["id"]: [] for a in activities}
    for a in activities:
        for s in a["successors"]:
            if s in preds:
                preds[s].append(a["id"])

    tasks = []
    for a in activities:
        # Skip supersource/sink (duration=0)
        if a["duration"] == 0:
            continue
        resources = {}
        for ri, demand in enumerate(a.get("resources", [])):
            if demand > 0:
                resources[f"R{ri+1}"] = demand

        tasks.append(Task(
            id=str(a["id"]),
            name=f"Activity_{a['id']}",
            duration=a["duration"],
            dependencies=[str(p) for p in preds[a["id"]] if any(act["duration"] > 0 for act in activities if act["id"] == p)],
            resources=resources if resources else None,
        ))

    # Resource capacities
    resource_caps = {f"R{i+1}": c for i, c in enumerate(caps)} if caps else None

    return tasks, resource_caps


def run_experiment(subset: str, n_samples: int):
    """Run solver on n_samples from a PSPLIB subset."""
    from scheduling.dispatch import compute_schedule

    instances_dir = DATA / "psplib" / subset
    files = list_instances(instances_dir, ".sm")[:n_samples]

    results = []
    for f in files:
        inst = load_psplib(f)
        tasks, caps = psplib_to_tasks(inst)

        if not tasks:
            continue

        start = time.time()
        try:
            schedule = compute_schedule(tasks, caps)
            elapsed = time.time() - start
            results.append({
                "file": f.name,
                "n_activities": len(tasks),
                "n_resources": inst.get("n_resources", 0),
                "makespan": schedule.project_duration,
                "critical_path_len": len(schedule.critical_path),
                "solver": schedule.solver,
                "time_s": round(elapsed, 3),
                "feasible": True,
            })
        except Exception as e:
            elapsed = time.time() - start
            results.append({
                "file": f.name,
                "n_activities": len(tasks),
                "n_resources": inst.get("n_resources", 0),
                "makespan": None,
                "critical_path_len": None,
                "solver": None,
                "time_s": round(elapsed, 3),
                "feasible": False,
                "error": str(e),
            })

    return results


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)

    all_results = {}
    for subset in ["j30", "j60", "j120"]:
        key = f"psplib_{subset}"
        n = SAMPLE_SIZES.get(key, 10)
        print(f"Running {subset} ({n} samples)...", flush=True)
        results = run_experiment(subset, n)
        all_results[subset] = results

        feasible = [r for r in results if r["feasible"]]
        if feasible:
            avg_ms = sum(r["makespan"] for r in feasible) / len(feasible)
            avg_time = sum(r["time_s"] for r in feasible) / len(feasible)
            print(f"  {len(feasible)}/{len(results)} feasible | avg makespan: {avg_ms:.0f} | avg time: {avg_time:.3f}s")
        else:
            print(f"  0/{len(results)} feasible")

    out = RESULTS / "exp1_psplib_solver.json"
    out.write_text(json.dumps(all_results, indent=2))
    print(f"\nResults saved to {out}")


if __name__ == "__main__":
    main()
