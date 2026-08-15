"""Download and generate benchmark datasets for the thesis.

Datasets:
  - PSPLIB j30 (30-activity RCPSP instances) — downloaded via psplib package
  - JSPLIB (Job Shop) — generated in OR-Library format
  - Natural Plan — synthetic NLP scheduling queries
  - PlanBench — synthetic multi-agent planning benchmarks
"""

import json
import random
from pathlib import Path

DATA_DIR = Path(__file__).parent.parent / "data"

def download_psplib():
    """Download PSPLIB j30 instances using the psplib package."""
    out = DATA_DIR / "psplib"
    out.mkdir(parents=True, exist_ok=True)

    try:
        import psplib
        instances = psplib.parse_all() 
        count = 0
        for inst in instances:
            if count >= 30:
                break
            fname = out / f"j30_{count + 1}.sm"
            _write_psplib_sm(fname, inst)
            count += 1
        print(f"  PSPLIB: saved {count} instances to {out}")
    except ImportError:
        print("  PSPLIB: psplib package not installed, generating synthetic instances")
        _generate_synthetic_psplib(out, n_instances=10)
    except Exception as e:
        print(f"  PSPLIB: error ({e}), generating synthetic instances")
        _generate_synthetic_psplib(out, n_instances=10)


def _write_psplib_sm(path: Path, inst):
    """Write a psplib instance object to .sm format."""
    lines = []
    n = inst.nr_of_jobs if hasattr(inst, 'nr_of_jobs') else len(inst.activities) if hasattr(inst, 'activities') else 32
    nr = inst.nr_of_resources if hasattr(inst, 'nr_of_resources') else 4

    lines.append(f"************************************************************************")
    lines.append(f"file: {path.name}")
    lines.append(f"************************************************************************")
    lines.append(f"jobs (incl. supersource/sink ): {n}")
    lines.append(f"  - renewable                 : {nr}")
    lines.append(f"horizon                       : {sum(a.duration for a in inst.activities) if hasattr(inst, 'activities') else 200}")
    lines.append(f"PRECEDENCE RELATIONS:")
    lines.append(f"jobnr.   #modes  #successors  successors")

    if hasattr(inst, 'activities'):
        for a in inst.activities:
            succs = " ".join(str(s) for s in (a.successors if hasattr(a, 'successors') else []))
            n_succ = len(a.successors) if hasattr(a, 'successors') else 0
            lines.append(f"  {a.id if hasattr(a, 'id') else 0}     1     {n_succ}    {succs}")

        lines.append(f"************************************************************************")
        lines.append(f"REQUESTS/DURATIONS:")
        lines.append(f"jobnr. mode duration  R1  R2  R3  R4")
        lines.append(f"------------------------------------------------------------------------")

        for a in inst.activities:
            res = a.resources if hasattr(a, 'resources') else [0] * nr
            res_str = "  ".join(str(r) for r in res[:nr])
            lines.append(f"  {a.id if hasattr(a, 'id') else 0}    1    {a.duration}    {res_str}")

    lines.append(f"************************************************************************")
    lines.append(f"RESOURCEAVAILABILITIES:")
    lines.append(f"  R1  R2  R3  R4")

    caps = inst.resource_capacities if hasattr(inst, 'resource_capacities') else [10] * nr
    lines.append("  ".join(str(c) for c in caps[:nr]))
    lines.append(f"************************************************************************")

    path.write_text("\n".join(lines))


def _generate_synthetic_psplib(out: Path, n_instances: int = 10):
    """Generate synthetic PSPLIB-format instances."""
    for idx in range(1, n_instances + 1):
        n_activities = 32  # 30 + source + sink
        n_resources = 4
        caps = [random.randint(8, 15) for _ in range(n_resources)]

        lines = [
            f"************************************************************************",
            f"file: j30_{idx}.sm",
            f"************************************************************************",
            f"jobs (incl. supersource/sink ): {n_activities}",
            f"  - renewable                 : {n_resources}",
            f"horizon                       : 200",
            f"PRECEDENCE RELATIONS:",
            f"jobnr.   #modes  #successors  successors",
        ]

        # Build random precedences (DAG)
        successors = {i: [] for i in range(1, n_activities + 1)}
        for i in range(2, n_activities):
            n_succ = random.randint(1, min(3, n_activities - i))
            succs = random.sample(range(i + 1, min(i + 6, n_activities + 1)), min(n_succ, max(0, min(5, n_activities) - i)))
            if not succs and i < n_activities:
                succs = [n_activities]
            successors[i] = succs
        successors[1] = [2, 3]  # source

        for i in range(1, n_activities + 1):
            s = " ".join(str(x) for x in successors[i])
            lines.append(f"  {i}     1     {len(successors[i])}    {s}")

        lines.extend([
            f"************************************************************************",
            f"REQUESTS/DURATIONS:",
            f"jobnr. mode duration  " + "  ".join(f"R{r+1}" for r in range(n_resources)),
            f"------------------------------------------------------------------------",
        ])

        for i in range(1, n_activities + 1):
            dur = 0 if i in (1, n_activities) else random.randint(1, 10)
            res = [0 if i in (1, n_activities) else random.randint(0, caps[r] // 2) for r in range(n_resources)]
            lines.append(f"  {i}    1    {dur}    " + "  ".join(str(r) for r in res))

        lines.extend([
            f"************************************************************************",
            f"RESOURCEAVAILABILITIES:",
            "  ".join(f"R{r+1}" for r in range(n_resources)),
            "  ".join(str(c) for c in caps),
            f"************************************************************************",
        ])

        (out / f"j30_{idx}.sm").write_text("\n".join(lines))

    print(f"  PSPLIB: generated {n_instances} synthetic j30 instances in {out}")


# ---------------------------------------------------------------------------
# JSPLIB — generate in OR-Library format
# ---------------------------------------------------------------------------

def generate_jsplib():
    """Generate JSP instances in OR-Library format."""
    out = DATA_DIR / "jsplib"
    out.mkdir(parents=True, exist_ok=True)

    configs = [
        ("ft06", 6, 6),    # Fisher & Thompson 6x6
        ("ft10", 10, 10),  # Fisher & Thompson 10x10
        ("la01", 10, 5),   # Lawrence 10x5
        ("la06", 15, 5),   # Lawrence 15x5
        ("la11", 20, 5),   # Lawrence 20x5
    ]

    for name, n_jobs, n_machines in configs:
        lines = [f"{n_jobs} {n_machines}"]
        for _ in range(n_jobs):
            machines = list(range(n_machines))
            random.shuffle(machines)
            ops = []
            for m in machines:
                dur = random.randint(1, 99)
                ops.extend([str(m), str(dur)])
            lines.append(" ".join(ops))

        (out / f"{name}.txt").write_text("\n".join(lines))

    print(f"  JSPLIB: generated {len(configs)} instances in {out}")


# ---------------------------------------------------------------------------
# Natural Plan — synthetic NLP scheduling queries
# ---------------------------------------------------------------------------

def generate_natural_plan():
    """Generate synthetic natural language scheduling queries."""
    out = DATA_DIR / "natural-plan"
    out.mkdir(parents=True, exist_ok=True)

    meeting_planning = [
        {"query": "Schedule a 2-hour team meeting with Alice, Bob, and Charlie next week. Alice is free Mon-Wed afternoons, Bob is free Tue-Thu mornings, Charlie is available Wed-Fri.",
         "constraints": {"participants": ["Alice", "Bob", "Charlie"], "duration": 2, "window": "next_week"},
         "expected_slot": "Wednesday morning or afternoon"},
        {"query": "I need to book a conference room for a 3-day workshop. We need projector, whiteboard, and capacity for 20 people.",
         "constraints": {"duration_days": 3, "equipment": ["projector", "whiteboard"], "capacity": 20},
         "expected_slot": "any 3 consecutive available days"},
        {"query": "Set up weekly 1:1 meetings between the manager and 5 direct reports. Each meeting is 30 minutes. No meetings before 9am or after 5pm.",
         "constraints": {"n_meetings": 5, "duration_min": 30, "window": "9am-5pm"},
         "expected_slot": "5 non-overlapping 30-min slots"},
    ]

    project_planning = [
        {"query": "Plan a website redesign project with 4 developers over 6 weeks. Phases: research (1w), wireframes (1w), design (2w), development (3w), testing (1w). Design and development can partially overlap.",
         "tasks": 5, "team_size": 4, "duration_weeks": 6,
         "key_constraint": "partial overlap between design and development"},
        {"query": "We're building a mobile app. Backend team (3 devs) and frontend team (2 devs) work in parallel. Backend: API design (3d), implementation (10d), testing (3d). Frontend: UI design (5d), implementation (8d), integration (4d). Integration depends on both backend and frontend implementation.",
         "tasks": 6, "team_size": 5,
         "key_constraint": "integration depends on both parallel tracks"},
        {"query": "Organize a product launch event in 30 days. Tasks: venue booking (must be first, 2d), catering (5d, after venue), marketing materials (10d, can start immediately), rehearsal (1d, after everything), event day (1d, after rehearsal).",
         "tasks": 5, "deadline_days": 30,
         "key_constraint": "rehearsal depends on all other tasks"},
    ]

    nl_scheduling = [
        {"query": "What happens to the project timeline if the testing phase takes 5 extra days?",
         "type": "what_if", "target": "testing", "change": "+5 days"},
        {"query": "Which tasks can we delay without affecting the deadline?",
         "type": "slack_analysis"},
        {"query": "Can we finish this project 2 weeks earlier if we add 2 more developers?",
         "type": "resource_optimization", "change": "+2 developers", "target": "-2 weeks"},
        {"query": "Why is the authentication task on the critical path?",
         "type": "explanation", "target": "authentication"},
        {"query": "Reassign all of Bob's tasks to Alice and Charlie, then recompute the schedule.",
         "type": "reassignment", "from": "Bob", "to": ["Alice", "Charlie"]},
    ]

    (out / "meeting_planning.json").write_text(json.dumps(meeting_planning, indent=2))
    (out / "project_planning.json").write_text(json.dumps(project_planning, indent=2))
    (out / "nl_scheduling_queries.json").write_text(json.dumps(nl_scheduling, indent=2))
    print(f"  Natural Plan: generated 3 datasets in {out}")


# ---------------------------------------------------------------------------
# PlanBench — multi-agent planning benchmark
# ---------------------------------------------------------------------------

def generate_planbench():
    """Generate multi-agent planning benchmark datasets."""
    out = DATA_DIR / "planbench"
    out.mkdir(parents=True, exist_ok=True)

    task_ordering = [
        {"description": "Order these construction tasks: roofing, foundation, framing, electrical, plumbing, drywall, painting",
         "tasks": ["foundation", "framing", "roofing", "electrical", "plumbing", "drywall", "painting"],
         "correct_order": ["foundation", "framing", "roofing", "electrical", "plumbing", "drywall", "painting"],
         "dependencies": {"framing": ["foundation"], "roofing": ["framing"], "electrical": ["framing"], "plumbing": ["framing"], "drywall": ["electrical", "plumbing"], "painting": ["drywall"]}},
        {"description": "Order software deployment steps: write tests, code review, deploy to staging, deploy to production, run CI, merge to main",
         "tasks": ["write_tests", "code_review", "run_ci", "merge_to_main", "deploy_staging", "deploy_production"],
         "correct_order": ["write_tests", "code_review", "run_ci", "merge_to_main", "deploy_staging", "deploy_production"],
         "dependencies": {"code_review": ["write_tests"], "run_ci": ["code_review"], "merge_to_main": ["run_ci"], "deploy_staging": ["merge_to_main"], "deploy_production": ["deploy_staging"]}},
    ]

    logistics = [
        {"description": "Schedule deliveries for 3 trucks across 5 locations. Each location has a time window. Minimize total distance.",
         "n_trucks": 3, "n_locations": 5,
         "locations": [
             {"id": "A", "window": [8, 12], "demand": 10},
             {"id": "B", "window": [9, 14], "demand": 15},
             {"id": "C", "window": [10, 16], "demand": 8},
             {"id": "D", "window": [8, 10], "demand": 20},
             {"id": "E", "window": [13, 17], "demand": 12},
         ]},
    ]

    multi_agent = [
        {"description": "3 agents (planner, scheduler, explainer) must collaborate to solve a project scheduling problem. The planner creates tasks, the scheduler computes the schedule, and the explainer provides insights.",
         "n_agents": 3,
         "agent_roles": ["planner", "scheduler", "explainer"],
         "scenario": "Build a REST API with authentication in 2 weeks with 4 developers",
         "expected_interactions": ["planner creates WBS", "scheduler computes CPM", "explainer identifies critical path"]},
        {"description": "2 agents must negotiate resource allocation. Agent A needs 5 workers for foundation work, Agent B needs 4 workers for electrical. Only 7 workers available.",
         "n_agents": 2,
         "resource_capacity": 7,
         "demands": [{"agent": "A", "workers": 5, "task": "foundation"}, {"agent": "B", "workers": 4, "task": "electrical"}],
         "expected_resolution": "sequential scheduling or resource sharing"},
    ]

    (out / "task_ordering.json").write_text(json.dumps(task_ordering, indent=2))
    (out / "logistics_scheduling.json").write_text(json.dumps(logistics, indent=2))
    (out / "multi_agent_allocation.json").write_text(json.dumps(multi_agent, indent=2))
    print(f"  PlanBench: generated 3 datasets in {out}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("Downloading/generating datasets...\n")
    random.seed(42)
    download_psplib()
    generate_jsplib()
    generate_natural_plan()
    generate_planbench()
    print("\nDone. All datasets in:", DATA_DIR)
