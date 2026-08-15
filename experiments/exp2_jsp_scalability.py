"""Experiment 2: JSP Scalability

Tests the OR-Tools CP-SAT solver on Job Shop instances of increasing size.
Measures: makespan, computation time, optimality gap.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from src.scheduler.loaders import load_jsp, list_instances
from experiments.config import DATA, RESULTS, SAMPLE_SIZES, SOLVER_TIMEOUT_SECONDS


def solve_jsp_with_ortools(instance: dict, timeout: float = 30.0) -> dict:
    """Solve a JSP instance using OR-Tools CP-SAT."""
    from ortools.sat.python import cp_model

    n_jobs = instance["n_jobs"]
    n_machines = instance["n_machines"]
    jobs = instance["jobs"]

    model = cp_model.CpModel()
    horizon = sum(dur for job in jobs for _, dur in job)

    # Variables
    starts = {}
    ends = {}
    intervals = {}

    for j, job in enumerate(jobs):
        for o, (machine, duration) in enumerate(job):
            s = model.new_int_var(0, horizon, f"s_{j}_{o}")
            e = model.new_int_var(0, horizon, f"e_{j}_{o}")
            iv = model.new_interval_var(s, duration, e, f"iv_{j}_{o}")
            starts[(j, o)] = s
            ends[(j, o)] = e
            intervals[(j, o)] = iv

    # Precedence within each job
    for j, job in enumerate(jobs):
        for o in range(1, len(job)):
            model.add(starts[(j, o)] >= ends[(j, o - 1)])

    # No overlap on each machine
    for m in range(n_machines):
        machine_intervals = []
        for j, job in enumerate(jobs):
            for o, (machine, _) in enumerate(job):
                if machine == m:
                    machine_intervals.append(intervals[(j, o)])
        if machine_intervals:
            model.add_no_overlap(machine_intervals)

    # Minimize makespan
    makespan = model.new_int_var(0, horizon, "makespan")
    for j, job in enumerate(jobs):
        last_op = len(job) - 1
        model.add(makespan >= ends[(j, last_op)])
    model.minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = timeout
    status = solver.solve(model)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {
            "makespan": solver.value(makespan),
            "optimal": status == cp_model.OPTIMAL,
            "feasible": True,
        }
    return {"makespan": None, "optimal": False, "feasible": False}


def run_experiment(subset: str, n_samples: int):
    """Run solver on n_samples from a JSP subset."""
    instances_dir = DATA / "jsplib" / subset
    files = list_instances(instances_dir, ".txt")[:n_samples]

    results = []
    for f in files:
        inst = load_jsp(f)
        start = time.time()
        sol = solve_jsp_with_ortools(inst, timeout=SOLVER_TIMEOUT_SECONDS)
        elapsed = time.time() - start

        results.append({
            "file": f.name,
            "n_jobs": inst["n_jobs"],
            "n_machines": inst["n_machines"],
            "n_operations": sum(len(j) for j in inst["jobs"]),
            **sol,
            "time_s": round(elapsed, 3),
        })

    return results


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)

    all_results = {}
    for subset in ["small", "medium", "large"]:
        key = f"jsp_{subset}"
        n = SAMPLE_SIZES.get(key, 5)
        print(f"Running {subset} ({n} samples)...", flush=True)
        results = run_experiment(subset, n)
        all_results[subset] = results

        feasible = [r for r in results if r["feasible"]]
        optimal = [r for r in results if r.get("optimal")]
        if feasible:
            avg_ms = sum(r["makespan"] for r in feasible) / len(feasible)
            avg_time = sum(r["time_s"] for r in feasible) / len(feasible)
            print(f"  {len(feasible)}/{len(results)} feasible, {len(optimal)} optimal | avg makespan: {avg_ms:.0f} | avg time: {avg_time:.3f}s")
        else:
            print(f"  0/{len(results)} feasible")

    out = RESULTS / "exp2_jsp_scalability.json"
    out.write_text(json.dumps(all_results, indent=2))
    print(f"\nResults saved to {out}")


if __name__ == "__main__":
    main()
