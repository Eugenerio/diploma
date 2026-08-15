"""Scheduler node — computes CPM/RCPSP and optionally crash optimization."""

import logging
import re
from typing import Any, Optional

from agents.llm import GeminiLLM, LLMProtocol, call_agent
from agents.prompts import SCHEDULER
from agents.state import AgentState, format_budget, latest_budget
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core import toon
from core.models import CrashResult, PertEstimate, ScheduleResult, Task
from scheduling.assign import assign_people_to_tasks
from scheduling.cpm import compute_cpm
from scheduling.resources import infer_task_resources, normalize_resource_capacities

log = logging.getLogger(__name__)

_SCHEDULER_TOOL_NAMES = {"compute_cpm", "solve_rcpsp", "optimize_crash", "compute_sprints", "compute_pert"}

# Map ModelSelection.kind → the canonical solver tool the Scheduler MUST
# call. Restricting the tool surface deterministically prevents the LLM
# from drifting (e.g. picking compute_cpm after the Modeler chose rcpsp).
_KIND_TO_SOLVER: dict[str, str] = {
    "cpm":   "compute_cpm",
    "rcpsp": "solve_rcpsp",
    "crash": "optimize_crash",
    "pert":  "compute_pert",
}


def _extract_pct(label: str, message: str) -> Optional[float]:
    patterns = [
        rf"(\d+(?:\.\d+)?)\s*%\s*{label}",
        rf"{label}\w*\s*(?:by|of|at)?\s*(\d+(?:\.\d+)?)\s*%",
    ]
    for pattern in patterns:
        m = re.search(pattern, message, re.I)
        if m:
            return float(m.group(1))
    return None


def _engineering_task_ids(tasks: list[Task], people: list | None) -> set[str]:
    people_by_id = {getattr(p, "id", ""): p for p in people or []}
    keywords = (
        "engineer", "engineering", "engine", "mechanical", "cad", "design",
        "simulation", "prototype", "assembly", "testing", "tuning",
        "calibration", "durability", "qa",
    )
    out: set[str] = set()
    for task in tasks:
        bits: list[str] = [task.id, task.name]
        bits.extend(task.required_skills or [])
        if task.resources:
            bits.extend(task.resources.keys())
        for pid in task.assigned_to or []:
            person = people_by_id.get(pid)
            if person:
                bits.extend(getattr(person, "skills", []) or [])
                bits.append(getattr(person, "name", ""))
        haystack = " ".join(bits).lower()
        if any(k in haystack for k in keywords):
            out.add(task.id)
    return out


def _tasks_with_pert_estimates(
    tasks: list[Task],
    *,
    user_message: str,
    people: list | None = None,
) -> tuple[list[Task], bool]:
    """Apply a user-level PERT assumption when the Planner did not stamp
    duration_estimate on the tasks. Example: "20% optimism and 50% pessimism
    on engineering tasks" becomes a/m/b = 0.8d / d / 1.5d."""
    if not tasks:
        return tasks, False
    msg = user_message or ""
    optimistic_pct = _extract_pct("optimis", msg)
    pessimistic_pct = _extract_pct("pessimis", msg)
    if optimistic_pct is None or pessimistic_pct is None:
        return tasks, False

    scoped_to_engineering = bool(re.search(r"\bengine(?:ers?|ering|ered)?\b", msg, re.I))
    engineering_ids = _engineering_task_ids(tasks, people) if scoped_to_engineering else set()
    if scoped_to_engineering and not engineering_ids:
        engineering_ids = {t.id for t in tasks}

    changed = False
    updated: list[Task] = []
    for task in tasks:
        if task.duration_estimate is not None:
            updated.append(task)
            continue
        if scoped_to_engineering and task.id not in engineering_ids:
            updated.append(task)
            continue

        most_likely = max(1, int(task.duration))
        optimistic = max(1, int(round(most_likely * (1 - optimistic_pct / 100.0))))
        pessimistic = max(most_likely, int(round(most_likely * (1 + pessimistic_pct / 100.0))))
        optimistic = min(optimistic, most_likely)
        updated.append(task.model_copy(update={
            "duration_estimate": PertEstimate(
                optimistic=optimistic,
                most_likely=most_likely,
                pessimistic=pessimistic,
            ),
        }))
        changed = True
    return updated, changed


def _attach_people(schedule: ScheduleResult, tasks, people) -> ScheduleResult:
    """Run the skill-based assignment + stamp each ScheduledTask with its
    people. Keeps the schedule immutable by copying into a new model."""
    assigned = assign_people_to_tasks(list(tasks), list(people), schedule.tasks)
    assign_map = {t.id: (t.assigned_to or None) for t in assigned}
    new_tasks = [
        st.model_copy(update={"assigned_to": assign_map.get(st.id)})
        for st in schedule.tasks
    ]
    return schedule.model_copy(update={"tasks": new_tasks, "people": list(people)})


def _pert_expected_schedule(tasks: list[Task]) -> ScheduleResult:
    """Deterministic CPM on PERT expected durations ((o + 4m + p) / 6) so the
    Gantt has a concrete schedule to render alongside the PERT curve."""
    tasks_expected = [t.model_copy(update={
        "duration": int(round(
            (t.duration_estimate.optimistic
             + 4 * t.duration_estimate.most_likely
             + t.duration_estimate.pessimistic) / 6
        )) if t.duration_estimate else t.duration,
    }) for t in tasks]
    scheduled, duration, critical = compute_cpm(tasks_expected)
    return ScheduleResult(
        tasks=scheduled, project_duration=duration,
        critical_path=critical, solver="pert",
    )


def _bound_tools(
    tasks,
    capacities,
    existing_schedule,
    allowed: set[str],
    people=None,
    mem_budget: float = 0.0,
):
    """Inject `tasks` + `resource_capacities` + `mem_budget` into each tool
    without leaving them in the public tool signature. `compute_sprints` also
    reads the most recent schedule — from a live cell that's updated as
    CPM/RCPSP/crash run within the same agent turn. Returns (callable_map, specs).

    `allowed` constrains the surface to the solver tools the Modeler picked,
    so the LLM can't accidentally pick a different solver than was selected.
    `mem_budget` is the budget the user committed via the UI / memory —
    auto-injected into optimize_crash when the LLM passes 0.
    """
    latest_schedule: list = [existing_schedule]

    def _keep_allowed(kwargs: dict[str, Any], *keys: str) -> dict[str, Any]:
        """The LLM may still send args despite the trimmed tool schema.
        Forward only what the underlying deterministic tool accepts."""
        return {key: kwargs[key] for key in keys if key in kwargs}

    def _cpm(**kwargs):
        out = TOOL_REGISTRY["compute_cpm"](tasks=tasks)
        if out.get("_schedule"):
            latest_schedule[0] = out["_schedule"]
        return out

    def _rcpsp(**kwargs):
        caps = normalize_resource_capacities(
            kwargs.pop("resource_capacities", None) or capacities or {}
        )
        effective_tasks = infer_task_resources(tasks, caps, people)
        out = TOOL_REGISTRY["solve_rcpsp"](
            tasks=effective_tasks, resource_capacities=caps
        )
        if out.get("_schedule"):
            latest_schedule[0] = out["_schedule"]
        return out

    def _crash(**kwargs):
        # LLM-supplied budget always wins when non-zero; otherwise fall back
        # to the user's committed memory budget so we don't downgrade to
        # propose_edits' DEFAULT_BUDGETS for every post-edit re-run.
        budget = kwargs.pop("budget", 0)
        if not budget and mem_budget > 0:
            budget = mem_budget
        kwargs = _keep_allowed(kwargs, "cost_per_day")
        out = TOOL_REGISTRY["optimize_crash"](tasks=tasks, budget=float(budget or 0.0), **kwargs)
        if out.get("_schedule"):
            latest_schedule[0] = out["_schedule"]
        return out

    def _sprints(**kwargs):
        kwargs = _keep_allowed(kwargs, "sprint_days")
        sched = latest_schedule[0]
        if sched is None:
            return {"error": "No schedule has been computed yet this turn — "
                             "call compute_cpm or solve_rcpsp first.",
                    "_sprints": []}
        return TOOL_REGISTRY["compute_sprints"](schedule=sched, **kwargs)

    def _pert(**kwargs):
        kwargs = _keep_allowed(kwargs, "simulation")
        return TOOL_REGISTRY["compute_pert"](tasks=tasks, **kwargs)

    candidates: dict[str, Any] = {
        "compute_cpm":     _cpm,
        "solve_rcpsp":     _rcpsp,
        "optimize_crash":  _crash,
        "compute_sprints": _sprints,
        "compute_pert":    _pert,
    }
    reg = {k: v for k, v in candidates.items() if k in allowed}
    specs = [s for s in TOOL_SPECS if s["name"] in allowed]
    return reg, specs


_SOLVER_TO_TOOL = {
    "cpm":           "compute_cpm",
    "rcpsp":         "solve_rcpsp",
    # Post-edit re-runs use the BASELINE solver. Crash mutations are now
    # baked into the tasks (apply_edits already updated their durations),
    # so re-running the baseline on the mutated tasks gives the right
    # post-edit schedule without needing the LP again.
    "rcpsp_crash":   "solve_rcpsp",
    "cpm_fallback":  "compute_cpm",
    "pert":          "compute_pert",
    "crash":         "compute_cpm",
}


def _deterministic_post_edit(state: AgentState, bb, log_) -> Optional[dict[str, Any]]:
    """Post-edit re-entry: bypass the LLM and re-run the SAME solver as the
    pre-edit schedule on the mutated tasks. Without this the Scheduler's LLM
    is free to pick a totally different solver (e.g. drop from RCPSP 655d to
    CPM 445d because no budget is set), making post-edit results meaningless
    relative to pre-edit. Returns the updates dict, or None if the bypass
    isn't applicable (no pre-edit schedule, or unknown solver name)."""
    pre = state.get("schedule_pre_edit")
    if pre is None:
        return None
    solver_name = getattr(pre, "solver", None)
    tool_name = _SOLVER_TO_TOOL.get(solver_name or "")
    if tool_name is None:
        return None

    tasks = state.get("current_tasks") or []
    caps = normalize_resource_capacities(
        state.get("resource_capacities") or pre.resource_capacities or {}
    )
    people = state.get("people") or []
    log_.info("[scheduler] post-edit deterministic run · solver=%s tool=%s",
              solver_name, tool_name)

    out = None
    try:
        if tool_name == "compute_cpm":
            out = TOOL_REGISTRY["compute_cpm"](tasks=tasks)
        elif tool_name == "solve_rcpsp":
            out = TOOL_REGISTRY["solve_rcpsp"](
                tasks=infer_task_resources(tasks, caps, people),
                resource_capacities=caps,
            )
        elif tool_name == "compute_pert":
            out = TOOL_REGISTRY["compute_pert"](tasks=tasks)
    except Exception as e:
        log_.warning("[scheduler] deterministic post-edit run failed: %s", e)
        return None

    schedule = None
    stochastic = None
    if tool_name == "compute_pert":
        # compute_pert returns a distribution, not a schedule — synthesize the
        # expected-duration CPM schedule the same way scheduler_node does.
        if out and out.get("_stochastic"):
            stochastic = out["_stochastic"]
            schedule = _pert_expected_schedule(tasks)
    elif out and out.get("_schedule"):
        schedule = out["_schedule"]
    if schedule is None:
        return None

    if people:
        schedule = _attach_people(schedule, tasks, people)

    ms_ref = bb.latest("ModelSelection") or bb.latest("Draft")
    bb.post(
        "scheduler", "Schedule", schedule.model_dump(),
        triggered_by=ms_ref.step_id if ms_ref else None,
    )
    updates: dict[str, Any] = {"schedule": schedule}
    if stochastic is not None:
        updates["stochastic_result"] = stochastic
        bb.post("scheduler", "StochasticResult", stochastic.model_dump())
    updates["blackboard"] = bb.drained_new()
    if schedule.resource_capacities:
        updates["resource_capacities"] = schedule.resource_capacities
    return updates


def _deterministic_solver_fallback(
    *,
    state: AgentState,
    allowed: set[str],
    tasks_override: Optional[list[Task]] = None,
    people_override: Optional[list] = None,
) -> dict[str, Any]:
    """Compute the committed baseline solver when the LLM skipped tool use.

    The graph must never continue with tasks but no schedule: downstream
    Quality and Explainer QA tools require a ScheduleResult. This fallback is
    intentionally conservative and mirrors the allowed tool surface already
    chosen from ModelSelection.
    """
    tasks = tasks_override or state.get("current_tasks") or []
    prior_schedule = state.get("schedule")
    caps = normalize_resource_capacities(
        state.get("resource_capacities")
        or (prior_schedule.resource_capacities if prior_schedule else None)
        or {}
    )
    people = people_override if people_override is not None else state.get("people") or []

    if "solve_rcpsp" in allowed:
        log.warning("[scheduler] LLM skipped solver tool — fallback solve_rcpsp")
        return TOOL_REGISTRY["solve_rcpsp"](
            tasks=infer_task_resources(tasks, caps, people),
            resource_capacities=caps,
        )
    if "compute_cpm" in allowed:
        log.warning("[scheduler] LLM skipped solver tool — fallback compute_cpm")
        return TOOL_REGISTRY["compute_cpm"](tasks=tasks)
    if "compute_pert" in allowed:
        log.warning("[scheduler] LLM skipped solver tool — fallback compute_pert")
        return TOOL_REGISTRY["compute_pert"](tasks=tasks)

    log.warning("[scheduler] LLM skipped solver tool and no baseline fallback is allowed")
    return {}


def scheduler_node(state: AgentState, *, llm: Optional[LLMProtocol] = None) -> dict[str, Any]:
    from core.blackboard import Blackboard

    llm = llm or GeminiLLM()
    tasks = state.get("current_tasks") or []
    if not tasks:
        log.info("[scheduler] no tasks, skipping")
        return {"blackboard": []}
    people = state.get("people") or []
    ms = state.get("model_selection")
    tasks_modified = False
    if ms is not None and ms.kind == "pert":
        pert_tasks, pert_changed = _tasks_with_pert_estimates(
            list(tasks),
            user_message=state.get("input") or "",
            people=people,
        )
        if pert_changed:
            tasks = pert_tasks
            tasks_modified = True
    prior_schedule = state.get("schedule")
    base_capacities = (
        state.get("resource_capacities")
        or (prior_schedule.resource_capacities if prior_schedule else None)
    )
    log.info("[scheduler] invoked  tasks=%d  caps=%s", len(tasks), base_capacities)

    # Post-edit short-circuit: if we just came out of apply_edits, run the
    # exact solver the user already accepted instead of letting the LLM
    # re-decide. Stops the "RCPSP 655 → CPM 445 looks like −210d" surprise.
    bb_pre = Blackboard(existing=state.get("blackboard", []))
    post_edit_updates = _deterministic_post_edit(state, bb_pre, log)
    if post_edit_updates is not None:
        return post_edit_updates

    crash_budget, budget_currency = latest_budget(state.get("memory"))
    prompt = SCHEDULER.format(
        current_tasks=toon.encode_tasks(tasks),
        user_message=state["input"],
        crash_budget=format_budget(crash_budget, budget_currency,
                                   "0 (none set — use defaults)"),
    )

    # Lock the tool surface to the solver the Modeler committed to. Falls
    # back to the full set if no ModelSelection is on state (e.g. legacy
    # turns that bypassed the Modeler).
    if ms is not None:
        primary = _KIND_TO_SOLVER.get(ms.kind)
        # When the Modeler picked CRASH, the Scheduler computes the
        # BASELINE schedule (RCPSP if resources are configured, CPM
        # otherwise). The crash itself is a Sprint Coach proposal that
        # goes through await_approval — Scheduler never bypasses HITL by
        # calling optimize_crash directly. This fixes the bug where a
        # crash request would return a fait-accompli 1.24M PLN schedule
        # that exceeded the user's stated budget.
        if primary == "optimize_crash":
            has_resources = bool(normalize_resource_capacities(base_capacities or {}))
            baseline = "solve_rcpsp" if has_resources else "compute_cpm"
            allowed = {baseline, "compute_sprints"}
        elif primary in ("compute_cpm", "solve_rcpsp"):
            allowed = {primary, "compute_sprints"}
        elif primary == "compute_pert":
            allowed = {"compute_pert", "compute_cpm"}   # CPM for the deterministic Gantt fallback
        else:
            allowed = set(_SCHEDULER_TOOL_NAMES) - {"optimize_crash"}
    else:
        allowed = set(_SCHEDULER_TOOL_NAMES) - {"optimize_crash"}

    tools, specs = _bound_tools(tasks, base_capacities,
                                 existing_schedule=state.get("schedule"),
                                 allowed=allowed,
                                 people=people,
                                 mem_budget=crash_budget)

    bb = Blackboard(existing=state.get("blackboard", []))

    text, tool_outputs = call_agent(
        agent="scheduler",
        llm=llm,
        system_prompt=prompt,
        messages=state["messages"],
        tools=tools,
        tool_specs=specs,
        blackboard=bb,
    )

    updates: dict[str, Any] = {}
    if tasks_modified:
        updates["current_tasks"] = tasks

    # When optimize_crash ran, its output IS the canonical schedule (the user
    # explicitly requested the shortened plan). Fall through to it first; the
    # separate CrashResult post below keeps the crash-specific summary
    # discoverable as a distinct artifact kind.
    schedule = None
    for key in ("optimize_crash", "solve_rcpsp", "compute_cpm"):
        out = tool_outputs.get(key)
        if out and out.get("_schedule"):
            schedule = out["_schedule"]
            break

    if schedule is None and not tool_outputs.get("compute_pert"):
        fallback = _deterministic_solver_fallback(
            state=state,
            allowed=allowed,
            tasks_override=tasks,
            people_override=people,
        )
        if fallback:
            if fallback.get("_schedule"):
                schedule = fallback["_schedule"]
            elif fallback.get("_stochastic"):
                tool_outputs["compute_pert"] = fallback

    if schedule is not None:
        if people:
            schedule = _attach_people(schedule, tasks, people)
        updates["schedule"] = schedule
        if schedule.resource_capacities:
            updates["resource_capacities"] = schedule.resource_capacities
        ms_ref = bb.latest("ModelSelection") or bb.latest("Draft")
        bb.post(
            "scheduler", "Schedule", schedule.model_dump(),
            triggered_by=ms_ref.step_id if ms_ref else None,
        )

    crash_out = tool_outputs.get("optimize_crash")
    if crash_out and crash_out.get("_schedule"):
        updates["crash_result"] = CrashResult(
            schedule=crash_out["_schedule"],
            crash_dict=crash_out["crashed"],
            total_cost=crash_out["cost"],
            original_duration=crash_out["original_duration"],
            optimized_duration=crash_out["optimized_duration"],
            reduction=crash_out["original_duration"] - crash_out["optimized_duration"],
        )
        bb.post("scheduler", "CrashResult", {
            "original": crash_out.get("original_duration"),
            "optimized": crash_out.get("optimized_duration"),
            "crashed": crash_out.get("crashed"),
            "cost": crash_out.get("cost"),
        })

    pert = tool_outputs.get("compute_pert")
    if pert and pert.get("_stochastic"):
        stoch = pert["_stochastic"]
        updates["stochastic_result"] = stoch
        bb.post("scheduler", "StochasticResult", stoch.model_dump())
        # Synthesize a deterministic Schedule artifact from expected durations
        # so the Gantt has something to render alongside the PERT curve.
        if updates.get("schedule") is None:
            sched = _pert_expected_schedule(tasks)
            updates["schedule"] = sched
            ms_ref = bb.latest("ModelSelection") or bb.latest("Draft")
            bb.post(
                "scheduler", "Schedule", sched.model_dump(),
                triggered_by=ms_ref.step_id if ms_ref else None,
            )

    sprint_out = tool_outputs.get("compute_sprints")
    if sprint_out and sprint_out.get("_sprints"):
        updates["sprint_breakdown"] = sprint_out["_sprints"]

    updates["blackboard"] = bb.drained_new()
    return updates
