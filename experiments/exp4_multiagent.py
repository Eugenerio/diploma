"""Experiment 4: Multi-Agent Collaboration (PlanBench)

Evaluates the multi-agent system on:
  - Task ordering accuracy (planner respects dependencies)
  - Resource allocation quality (skill matching)
  - Logistics scheduling feasibility
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from experiments.config import DATA, RESULTS, SAMPLE_SIZES


def evaluate_task_ordering(n_samples: int) -> list:
    """Can the planner produce a valid task ordering given dependencies?"""
    data = json.loads((DATA / "planbench" / "task_ordering.json").read_text())
    results = []

    for item in data[:n_samples]:
        query = item["query"]
        goal_order = item.get("goal_order", [])
        optimal_steps = item.get("optimal_steps", None)

        start = time.time()
        try:
            from agents.nodes import _call_llm, _parse_tasks
            from agents.prompts import PLANNER

            prompt = PLANNER.format(current_tasks="(none yet)", people="(none)")
            raw = _call_llm("gemini-2.5-flash", prompt, [
                {"role": "user", "content": f"Given these tasks: {item['initial_order']}, reorder them to: {goal_order}. Create a task list with the correct dependency order."}
            ])
            _, tasks = _parse_tasks(raw)
            elapsed = time.time() - start

            extracted_order = [t.id for t in tasks] if tasks else []

            # Measure: does the extracted order match the goal?
            correct_positions = 0
            for i, tid in enumerate(extracted_order):
                if i < len(goal_order) and tid == goal_order[i]:
                    correct_positions += 1

            order_accuracy = correct_positions / max(len(goal_order), 1)

            results.append({
                "initial": item["initial_order"],
                "goal": goal_order,
                "extracted": extracted_order,
                "order_accuracy": round(order_accuracy, 2),
                "n_tasks_extracted": len(extracted_order),
                "optimal_steps": optimal_steps,
                "time_s": round(elapsed, 2),
                "success": len(extracted_order) > 0,
            })
        except Exception as e:
            results.append({"error": str(e), "success": False, "time_s": round(time.time() - start, 2)})

        print(f"  [{len(results)}/{n_samples}] accuracy: {results[-1].get('order_accuracy', 0):.0%}", flush=True)

    return results


def evaluate_allocation(n_samples: int) -> list:
    """Can the system assign tasks to agents based on skills?"""
    data = json.loads((DATA / "planbench" / "multi_agent_allocation.json").read_text())
    results = []

    for item in data[:n_samples]:
        agents = item.get("agents", [])
        tasks = item.get("tasks", [])

        start = time.time()
        try:
            from models import Person, Task
            from scheduling.assign import assign_people_to_tasks

            # Convert to our models
            people = [
                Person(id=a["id"], name=a["id"], skills=a.get("skills", []))
                for a in agents
            ]
            task_objs = [
                Task(
                    id=t.get("task_id", t.get("id", f"t{i}")),
                    name=t.get("task_id", t.get("id", f"task_{i}")),
                    duration=t.get("duration", 1),
                    dependencies=[],
                    required_skills=t.get("required_skills", []),
                )
                for i, t in enumerate(tasks)
            ]

            assigned = assign_people_to_tasks(task_objs, people)
            elapsed = time.time() - start

            # Measure: how many assignments match required skills?
            skill_matches = 0
            total_assigned = 0
            for t_orig, t_assigned in zip(tasks, assigned):
                if t_assigned.assigned_to:
                    total_assigned += 1
                    person = next((p for p in people if p.id == t_assigned.assigned_to), None)
                    if person:
                        req = set(t_orig.get("required_skills", []))
                        has = set(person.skills)
                        if not req or req & has:
                            skill_matches += 1

            results.append({
                "n_agents": len(agents),
                "n_tasks": len(tasks),
                "n_assigned": total_assigned,
                "skill_match_rate": round(skill_matches / max(total_assigned, 1), 2),
                "time_s": round(elapsed, 3),
                "success": total_assigned > 0,
            })
        except Exception as e:
            results.append({"error": str(e), "success": False, "time_s": round(time.time() - start, 2)})

        if len(results) % 10 == 0:
            print(f"  [{len(results)}/{n_samples}]", flush=True)

    return results


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)

    all_results = {}

    n = SAMPLE_SIZES.get("planbench_ordering", 10)
    print(f"Task ordering ({n} samples)...", flush=True)
    all_results["task_ordering"] = evaluate_task_ordering(n)
    successes = [r for r in all_results["task_ordering"] if r.get("success")]
    if successes:
        avg_acc = sum(r.get("order_accuracy", 0) for r in successes) / len(successes)
        print(f"  {len(successes)}/{n} successful | avg accuracy: {avg_acc:.0%}")

    n = SAMPLE_SIZES.get("planbench_allocation", 10)
    print(f"\nResource allocation ({n} samples)...", flush=True)
    all_results["allocation"] = evaluate_allocation(n)
    successes = [r for r in all_results["allocation"] if r.get("success")]
    if successes:
        avg_match = sum(r.get("skill_match_rate", 0) for r in successes) / len(successes)
        print(f"  {len(successes)}/{n} successful | avg skill match: {avg_match:.0%}")

    out = RESULTS / "exp4_multiagent.json"
    out.write_text(json.dumps(all_results, indent=2))
    print(f"\nResults saved to {out}")


if __name__ == "__main__":
    main()
