"""Tool registry for agent function-calling.

Each tool is a Python function that:
  - runs deterministic work (CPM, RCPSP, crash LP, risk rules, edit proposals)
  - returns a dict of plain types suitable for LLM consumption

The TOOL_REGISTRY maps tool name → callable. TOOL_SPECS maps tool name → JSON
schema for Gemini function-calling.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional

from core.memory import Constraint, Preference
from core.models import (
    Person, Proposal, Risk, ScheduleResult, Task, TaskMutation,
)
from scheduling.cpm import compute_cpm
from scheduling.crash import compute_crash_optimization
from scheduling.graph import validate_and_topo_sort
from scheduling.rcpsp import compute_rcpsp
from scheduling.risks import analyze_risks
from scheduling.proposals import propose_edits
from scheduling.sprints import compute_sprints


# ---------------------------------------------------------------------------
# Planner tools
# ---------------------------------------------------------------------------

def tool_propose_tasks(
    tasks: List[dict],
) -> dict:
    parsed: List[Task] = []
    rejected = []
    for raw in tasks:
        try:
            parsed.append(Task(**raw))
        except Exception as e:
            rejected.append({"id": raw.get("id", "?"), "reason": str(e)})
    try:
        validate_and_topo_sort(parsed)
    except ValueError as e:
        return {"accepted": 0, "rejected": [{"reason": str(e)}], "_tasks": []}

    result = {
        "accepted": len(parsed),
        "rejected": rejected,
        "_tasks": parsed,                    # internal full objects for node to consume
        "task_count": len(parsed),
    }
    return result


def tool_edit_tasks(edits: List[dict], current_tasks: Optional[List[Task]] = None) -> dict:
    """Validate a list of table edits against the table as it stands.

    Nothing is applied here: the edits become a proposal the user approves
    first. Each edit is tried in order on a running copy, so a later edit can
    build on an earlier one (add a task, then depend on it), and an edit that
    would not apply is reported with its reason and left out of `_mutations`.
    """
    from scheduling.edits import apply_mutations

    running = list(current_tasks or [])
    kept: List[TaskMutation] = []
    skipped: List[dict] = []
    for raw in edits or []:
        try:
            m = TaskMutation(**raw)
        except Exception as e:
            skipped.append({"task_id": (raw or {}).get("task_id", "?"), "reason": str(e)})
            continue
        try:
            r = apply_mutations(running, [m])
        except (TypeError, ValueError) as e:
            skipped.append({"op": m.op, "task_id": m.task_id, "reason": str(e)})
            continue
        if r.applied:
            kept.append(m)
            running = r.tasks
        else:
            skipped.extend({"op": op, "task_id": tid, "reason": why}
                           for op, tid, why in r.skipped)
    return {"accepted": len(kept), "skipped": skipped, "_mutations": kept}


def tool_assign_people(
    people: List[dict],
) -> dict:
    parsed = [Person(**p) for p in people]
    result = {
        "_people": parsed,
        "count": len(parsed),
    }
    return result


def tool_extract_constraints(
    user_message: str,
    source_step_id: str,
    existing_constraints: Optional[List[dict]] = None,
    existing_preferences: Optional[List[dict]] = None,
) -> dict:
    """Wrapper the Planner calls via LLM function-calling. Accepts dict forms
    of existing constraints/preferences (LLM-friendly input) and re-hydrates."""
    from scheduling.constraints import extract_constraints
    ex_cons = [Constraint(**c) for c in (existing_constraints or [])]
    ex_prefs = [Preference(**p) for p in (existing_preferences or [])]
    result = extract_constraints(
        user_message=user_message,
        source_step_id=source_step_id,
        existing_constraints=ex_cons,
        existing_preferences=ex_prefs,
    )
    return {
        "new_constraints": [c.model_dump() for c in result["constraints"]],
        "new_preferences": [p.model_dump() for p in result["preferences"]],
        "_constraints": result["constraints"],    # internal — the Planner node reads this
        "_preferences": result["preferences"],
    }


# ---------------------------------------------------------------------------
# Scheduler tools
# ---------------------------------------------------------------------------

def tool_compute_cpm(
    tasks: List[Task],
) -> dict:
    scheduled, duration, critical = compute_cpm(tasks)
    schedule = ScheduleResult(tasks=scheduled, project_duration=duration,
                              critical_path=critical, solver="cpm")
    out = {
        "duration": duration,
        "critical": critical,
        "_schedule": schedule,
    }
    return out


def tool_solve_rcpsp(
    tasks: List[Task],
    resource_capacities: dict,
) -> dict:
    try:
        scheduled, duration, critical = compute_rcpsp(tasks, resource_capacities)
        schedule = ScheduleResult(tasks=scheduled, project_duration=duration,
                                   critical_path=critical, solver="rcpsp",
                                   resource_capacities=resource_capacities)
        out = {"duration": duration, "critical": critical, "solver": "rcpsp",
               "_schedule": schedule}
    except ValueError as e:
        scheduled, duration, critical = compute_cpm(tasks)
        schedule = ScheduleResult(tasks=scheduled, project_duration=duration,
                                   critical_path=critical, solver="cpm_fallback")
        out = {"duration": duration, "critical": critical, "solver": "cpm_fallback",
               "reason": str(e), "_schedule": schedule}
    return out


def tool_optimize_crash(
    tasks: List[Task],
    budget: float,
    cost_per_day: float = 1000.0,
) -> dict:
    # Baseline: CPM on the unmodified tasks. Using `max(task.duration)` here
    # was wrong — that's the longest single task, not the schedule length, and
    # produced nonsense output like "original 4d · optimized 17d" (17 > 4).
    _, baseline_duration, _ = compute_cpm(tasks)
    result, crash_dict, total_cost = compute_crash_optimization(
        tasks, budget=budget, cost_per_day_per_worker=cost_per_day,
        max_reduction_pct=0.20,
    )
    out = {
        "original_duration": baseline_duration,
        "optimized_duration": result.project_duration,
        "crashed": crash_dict,
        "cost": total_cost,
        "_schedule": result,
    }
    return out


# ---------------------------------------------------------------------------
# Risk tool
# ---------------------------------------------------------------------------

def tool_analyze_risks(
    schedule: ScheduleResult,
    tasks: List[Task],
) -> List[Risk]:
    risks = analyze_risks(schedule, tasks)
    return risks


# ---------------------------------------------------------------------------
# Sprint Coach tool
# ---------------------------------------------------------------------------

def tool_critique_proposals(
    proposals: List[dict],
    memory: Optional[dict] = None,
    prior_proposals_by_id: Optional[dict] = None,
    round_num: int = 0,
) -> dict:
    from scheduling.critique import critique_proposals
    from core.memory import WorkingMemory
    props = [Proposal(**p) for p in proposals]
    mem = WorkingMemory(**memory) if memory else None
    prior = {pid: Proposal(**p) for pid, p in (prior_proposals_by_id or {}).items()}
    concerns = critique_proposals(props, memory=mem,
                                  prior_proposals_by_id=prior, round_num=round_num)
    return {
        "concerns": [c.model_dump() for c in concerns],
        "_concerns": concerns,
        "count": len(concerns),
        "by_severity": {
            "high": sum(1 for c in concerns if c.severity == "high"),
            "medium": sum(1 for c in concerns if c.severity == "medium"),
            "low": sum(1 for c in concerns if c.severity == "low"),
        },
    }


def tool_propose_edits(
    tasks: List[Task],
    schedule: ScheduleResult,
    risks: List[Risk],
    strategies: List[str],
    budget: float = 0.0,
) -> List[Proposal]:
    proposals = propose_edits(tasks, schedule, risks, strategies, budget=budget)
    return proposals


# ---------------------------------------------------------------------------
# Explainer qa-mode tools
# ---------------------------------------------------------------------------

def tool_simulate_change(
    task_id: str,
    op: str,
    payload: dict | str,
    tasks: List[dict],
    current_schedule: dict,
    model_selection: dict,
    resource_capacities: Optional[dict] = None,
) -> dict:
    from scheduling.simulate import simulate_change
    from core.models import ModelSelection
    ts = [Task(**t) if isinstance(t, dict) else t for t in tasks]
    sched = ScheduleResult(**current_schedule) if isinstance(current_schedule, dict) else current_schedule
    if isinstance(model_selection, dict) and model_selection.get("kind"):
        ms = ModelSelection(**model_selection)
    elif isinstance(model_selection, ModelSelection):
        ms = model_selection
    else:
        kind = "rcpsp" if getattr(sched, "solver", None) == "rcpsp" else "cpm"
        if getattr(sched, "solver", None) == "pert":
            kind = "pert"
        ms = ModelSelection(
            kind=kind,
            why=["derived from current schedule solver"],
            alternatives_considered=[],
        )
    return simulate_change(
        task_id=task_id, op=op, payload=payload,
        tasks=ts, current_schedule=sched, model_selection=ms,
        resource_capacities=resource_capacities,
    )


def tool_explain_critical_path(task_id: str, schedule: dict) -> dict:
    from scheduling.explain import explain_critical_path
    sched = ScheduleResult(**schedule) if isinstance(schedule, dict) else schedule
    return explain_critical_path(sched, task_id)


def tool_explain_slack(task_id: str, schedule: dict) -> dict:
    from scheduling.explain import explain_slack
    sched = ScheduleResult(**schedule) if isinstance(schedule, dict) else schedule
    return explain_slack(sched, task_id)


# ---------------------------------------------------------------------------
# Registries
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Modeler tools
# ---------------------------------------------------------------------------

def tool_classify_problem(tasks: List[dict]) -> dict:
    """Compute metadata flags from the provided task summaries."""
    has_resources = any(t.get("resources") for t in tasks)
    has_uncertainty = any(t.get("duration_estimate") for t in tasks)
    return {
        "task_count": len(tasks),
        "has_resources": has_resources,
        "has_uncertainty": has_uncertainty,
    }


def tool_pick_solver(
    kind: str,
    why: List[str],
    alternatives_considered: Optional[List[dict]] = None,
) -> dict:
    from core.models import ModelSelection
    selection = ModelSelection(
        kind=kind,
        why=why,
        alternatives_considered=alternatives_considered or [],
    )
    return {
        "kind": selection.kind,
        "why": selection.why,
        "alternatives_considered": selection.alternatives_considered,
        "_selection": selection,
    }


def tool_compute_pert(
    tasks: List[Task],
    simulation: Optional[dict] = None,
) -> dict:
    from scheduling.pert import compute_pert
    result = compute_pert(tasks, simulation=simulation)
    return {
        "expected_project_duration": result.expected_project_duration,
        "variance": result.variance,
        "std_dev": result.std_dev,
        "p_by_day": result.p_by_day,
        "critical_path_expected": result.critical_path_expected,
        "solver": "pert",
        "_stochastic": result,
    }


def tool_compute_sprints(
    schedule: ScheduleResult,
    sprint_days: int = 10,
) -> dict:
    try:
        sprints = compute_sprints(schedule, sprint_days=sprint_days)
    except ValueError as e:
        return {"error": str(e), "_sprints": []}
    out = {
        "sprint_count": len(sprints),
        "sprint_days": sprint_days,
        "total_duration": schedule.project_duration,
        "summary": [
            {"sprint": s["sprint"], "start": s["start_day"], "end": s["end_day"],
             "task_count": s["task_count"]}
            for s in sprints
        ],
        "_sprints": sprints,
    }
    return out


TOOL_REGISTRY: dict[str, Callable[..., Any]] = {
    "propose_tasks": tool_propose_tasks,
    "edit_tasks": tool_edit_tasks,
    "assign_people": tool_assign_people,
    "extract_constraints": tool_extract_constraints,
    "classify_problem": tool_classify_problem,
    "pick_solver": tool_pick_solver,
    "compute_cpm": tool_compute_cpm,
    "solve_rcpsp": tool_solve_rcpsp,
    "optimize_crash": tool_optimize_crash,
    "compute_pert": tool_compute_pert,
    "compute_sprints": tool_compute_sprints,
    "analyze_risks": tool_analyze_risks,
    "propose_edits": tool_propose_edits,
    "critique_proposals": tool_critique_proposals,
    "simulate_change": tool_simulate_change,
    "explain_critical_path": tool_explain_critical_path,
    "explain_slack": tool_explain_slack,
}


# Gemini function specs (plain JSON schema fragments).
# Kept minimal — Gemini only needs name + description + parameters.
TOOL_SPECS: List[dict] = [
    {
        "name": "propose_tasks",
        "description": "Commit the project WBS. Validates dependencies form a DAG.",
        "parameters": {
            "type": "object",
            "properties": {
                "tasks": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "duration": {"type": "integer"},
                            "dependencies": {"type": "array", "items": {"type": "string"}},
                            "resources": {"type": "object"},
                            "required_skills": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["id", "name", "duration"],
                    },
                },
            },
            "required": ["tasks"],
        },
    },
    {
        "name": "edit_tasks",
        "description": (
            "Propose changes to the user's EXISTING task table. List only the "
            "changes; rows you do not name are kept exactly as they are. The "
            "user approves or rejects them before anything is applied. Payload "
            "per op: add_task {name, duration, dependencies?, assigned_to?}; "
            "rename {name}; update_duration {duration}; add_dependency {dep}; "
            "remove_dependency {dep}; reassign {assigned_to: [person ids]}; "
            "delete_task {}."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "op": {"type": "string", "enum": [
                                "add_task", "rename", "update_duration",
                                "add_dependency", "remove_dependency",
                                "reassign", "delete_task",
                            ]},
                            "task_id": {"type": "string"},
                            "payload": {"type": "object"},
                        },
                        "required": ["op", "task_id"],
                    },
                },
            },
            "required": ["edits"],
        },
    },
    {
        "name": "assign_people",
        "description": "Define the team. Each person has an id, name, and list of skills.",
        "parameters": {
            "type": "object",
            "properties": {
                "people": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "skills": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["id", "name"],
                    },
                },
            },
            "required": ["people"],
        },
    },
    {
        "name": "extract_constraints",
        "description": (
            "Mine a user message for budget / deadline / resource constraints and "
            "soft preferences. Call this when the user states numbers, deadlines, "
            "or phrasings like 'prefer X over Y'. Skip when the message is purely "
            "a question with no new context."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "user_message": {"type": "string"},
                "source_step_id": {
                    "type": "string",
                    "description": "blackboard step_id of the user turn that prompted the extraction",
                },
                "existing_constraints": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Memory's current constraints, for dedup.",
                },
                "existing_preferences": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "Memory's current preferences, for dedup.",
                },
            },
            "required": ["user_message", "source_step_id"],
        },
    },
    {
        "name": "compute_cpm",
        "description": "Run the CPM forward/backward pass. Returns project duration + critical path.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "solve_rcpsp",
        "description": "Solve the resource-constrained scheduling problem via OR-Tools CP-SAT.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "optimize_crash",
        "description": "Run linear-programming crash optimization within the user's stated budget.",
        "parameters": {
            "type": "object",
            "properties": {
                "budget": {"type": "number", "description": "Budget for crashing tasks, in the user's stated currency"},
            },
            "required": ["budget"],
        },
    },
    {
        "name": "compute_sprints",
        "description": (
            "Slice the current schedule into fixed-length sprints (agile "
            "windows). Useful when the user asks sprint-style questions — "
            "'how many sprints?', 'what's in sprint 3?', 'split by 2-week "
            "sprints'. Default sprint length is 10 working days (~2 weeks)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "sprint_days": {
                    "type": "integer",
                    "description": "Sprint length in working days. Default 10 (≈ 2 weeks).",
                },
            },
        },
    },
    {
        "name": "analyze_risks",
        "description": "Run the deterministic risk rule engine on the computed schedule.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "propose_edits",
        "description": "Generate concrete schedule-mutation proposals for user review.",
        "parameters": {
            "type": "object",
            "properties": {
                "strategies": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["crash", "split", "parallelize", "rebalance"]},
                },
                "budget": {"type": "number"},
            },
            "required": ["strategies"],
        },
    },
    {
        "name": "compute_pert",
        "description": "Run 3-point PERT on tasks carrying duration_estimate; optional Monte Carlo via {simulation: {n: N}}.",
        "parameters": {
            "type": "object",
            "properties": {
                "simulation": {
                    "type": "object",
                    "description": "Optional {n: int} to run Monte Carlo with n samples.",
                    "properties": {"n": {"type": "integer"}},
                },
            },
        },
    },
    {
        "name": "classify_problem",
        "description": "Compute metadata flags (resources / uncertainty / task count) from tasks.",
        "parameters": {
            "type": "object",
            "properties": {"tasks": {"type": "array", "items": {"type": "object"}}},
            "required": ["tasks"],
        },
    },
    {
        "name": "pick_solver",
        "description": "Commit a ModelSelection record with rationale.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["cpm", "rcpsp", "crash", "pert"]},
                "why": {"type": "array", "items": {"type": "string"}},
                "alternatives_considered": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "[{kind, why_rejected}, ...]",
                },
            },
            "required": ["kind", "why"],
        },
    },
    {
        "name": "critique_proposals",
        "description": "Critique Sprint Coach proposals against memory + schedule. Returns typed Concern records with severity + rule tag.",
        "parameters": {
            "type": "object",
            "properties": {
                "round_num": {
                    "type": "integer",
                    "description": "0 for first critique, 1 for post-revise",
                },
            },
        },
    },
    {
        "name": "simulate_change",
        "description": "Run a hypothetical mutation on the current schedule without mutating state. Returns before/after, duration_delta, critical_changed, tasks_changed. Ops: update_duration | add_dependency | remove_dependency | split | reassign.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "op": {"type": "string", "enum": ["update_duration", "add_dependency", "remove_dependency", "split", "reassign"]},
                "payload": {"type": "object", "description": "op-specific payload (e.g. {duration: 3})"},
            },
            "required": ["task_id", "op", "payload"],
        },
    },
    {
        "name": "explain_critical_path",
        "description": "Return the ancestor chain on the critical path that forces a task onto it.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "explain_slack",
        "description": "For a non-CP task, list who consumes its slack.",
        "parameters": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
            },
            "required": ["task_id"],
        },
    },
]
