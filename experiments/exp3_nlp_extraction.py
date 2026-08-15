"""Experiment 3: Natural Language Task Extraction

Evaluates the Planner agent's ability to extract structured scheduling data
from natural language project descriptions.

Metrics:
  - Task count accuracy (extracted vs ground truth)
  - Dependency accuracy (correct precedence relations)
  - Duration accuracy (within tolerance)
  - Constraint satisfaction (deadlines, resources)
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from experiments.config import DATA, RESULTS, SAMPLE_SIZES


def extract_tasks_from_query(query: str, model: str = "gemini-2.5-flash") -> dict:
    """Send a natural language query to the planner and extract structured tasks."""
    from agents.nodes import _call_llm, _parse_tasks
    from agents.prompts import PLANNER

    prompt = PLANNER.format(current_tasks="(none yet)", people="(none)")
    raw = _call_llm(model, prompt, [{"role": "user", "content": query}])
    reply, tasks = _parse_tasks(raw)

    return {
        "reply": reply[:200],
        "tasks": [t.model_dump() for t in tasks] if tasks else [],
        "n_extracted": len(tasks) if tasks else 0,
    }


def evaluate_project_planning(n_samples: int) -> list:
    """Evaluate on project_planning.json — structured project descriptions."""
    data = json.loads((DATA / "natural-plan" / "project_planning.json").read_text())
    results = []

    for item in data[:n_samples]:
        query = item["query"]
        gt_activities = item.get("activities", [])
        gt_n = len(gt_activities)
        gt_names = {a["name"].lower() for a in gt_activities}
        gt_deps = {}
        for a in gt_activities:
            gt_deps[a["name"].lower()] = {p.lower() for p in a.get("predecessors", [])}

        start = time.time()
        try:
            extraction = extract_tasks_from_query(query)
            elapsed = time.time() - start

            extracted = extraction["tasks"]
            ext_names = {t["name"].lower() for t in extracted}

            # Metrics
            name_overlap = len(gt_names & ext_names) / max(len(gt_names), 1)
            count_ratio = len(extracted) / max(gt_n, 1)

            # Dependency accuracy: for matched tasks, check if deps are similar
            dep_correct = 0
            dep_total = 0
            for t in extracted:
                tname = t["name"].lower()
                if tname in gt_deps:
                    gt_d = gt_deps[tname]
                    ext_d = {d.lower() for d in t.get("dependencies", [])}
                    # Check by name similarity (fuzzy)
                    dep_total += max(len(gt_d), 1)
                    dep_correct += len(gt_d & ext_d)

            results.append({
                "id": item.get("id", ""),
                "type": item.get("type", ""),
                "gt_tasks": gt_n,
                "extracted_tasks": len(extracted),
                "count_ratio": round(count_ratio, 2),
                "name_overlap": round(name_overlap, 2),
                "dep_accuracy": round(dep_correct / max(dep_total, 1), 2),
                "time_s": round(elapsed, 2),
                "success": len(extracted) > 0,
            })
        except Exception as e:
            results.append({
                "id": item.get("id", ""),
                "error": str(e),
                "success": False,
                "time_s": round(time.time() - start, 2),
            })

        print(f"  [{len(results)}/{n_samples}] {results[-1].get('extracted_tasks', 0)} tasks extracted", flush=True)

    return results


def evaluate_nl_queries(n_samples: int) -> list:
    """Evaluate on nl_scheduling_queries.json — can the agent understand query types?"""
    data = json.loads((DATA / "natural-plan" / "nl_scheduling_queries.json").read_text())
    results = []

    for item in data[:n_samples]:
        query = item["query"]
        query_type = item.get("type", "unknown")

        start = time.time()
        try:
            extraction = extract_tasks_from_query(query)
            elapsed = time.time() - start

            # For analysis queries, we don't expect tasks — we expect a meaningful reply
            has_reply = len(extraction["reply"]) > 20

            results.append({
                "id": item.get("id", ""),
                "type": query_type,
                "complexity": item.get("complexity", ""),
                "has_reply": has_reply,
                "reply_len": len(extraction["reply"]),
                "extracted_tasks": extraction["n_extracted"],
                "time_s": round(elapsed, 2),
                "success": has_reply,
            })
        except Exception as e:
            results.append({
                "id": item.get("id", ""),
                "type": query_type,
                "error": str(e),
                "success": False,
            })

        if len(results) % 10 == 0:
            print(f"  [{len(results)}/{n_samples}]", flush=True)

    return results


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)

    all_results = {}

    n = SAMPLE_SIZES.get("natural_plan_projects", 10)
    print(f"Project planning ({n} samples)...", flush=True)
    all_results["project_planning"] = evaluate_project_planning(n)

    successes = [r for r in all_results["project_planning"] if r.get("success")]
    if successes:
        avg_overlap = sum(r.get("name_overlap", 0) for r in successes) / len(successes)
        avg_ratio = sum(r.get("count_ratio", 0) for r in successes) / len(successes)
        print(f"  {len(successes)}/{n} successful | avg name overlap: {avg_overlap:.0%} | avg count ratio: {avg_ratio:.2f}")

    n = SAMPLE_SIZES.get("natural_plan_queries", 20)
    print(f"\nNL queries ({n} samples)...", flush=True)
    all_results["nl_queries"] = evaluate_nl_queries(n)

    successes = [r for r in all_results["nl_queries"] if r.get("success")]
    print(f"  {len(successes)}/{n} successful responses")

    out = RESULTS / "exp3_nlp_extraction.json"
    out.write_text(json.dumps(all_results, indent=2))
    print(f"\nResults saved to {out}")


if __name__ == "__main__":
    main()
