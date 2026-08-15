"""Explainer node — terminal: synthesises full state into user-facing reply.

Two modes:
  synthesis (default) — no tools, writes the final user-facing answer.
  qa                  — uses explain_critical_path / explain_slack /
                        simulate_change to answer a follow-up question, then
                        writes the reply with a provenance chain.
"""

import logging
from typing import Any, Optional

from agents.llm import GeminiLLM, LLMProtocol, call_agent
from agents.prompts import EXPLAINER, EXPLAINER_QA
from agents.state import AgentState
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core import toon

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# QA-mode tool names
# ---------------------------------------------------------------------------

_QA_TOOL_NAMES = {"simulate_change", "explain_critical_path", "explain_slack"}
_QA_SPECS = [s for s in TOOL_SPECS if s["name"] in _QA_TOOL_NAMES]


def _resource_utilization(schedule, capacities) -> str:
    """Per-resource bottleneck summary the Explainer can quote verbatim.
    Without this the LLM invents numbers like '100% workers around day 600'
    because it has no day-by-day data. Same calc as ResourceHistogram on
    the frontend so the prose and chart agree."""
    if not schedule or not capacities:
        return ""
    total_days = max(1, schedule.project_duration or 1)
    demand: dict[str, list[int]] = {r: [0] * total_days for r in capacities}
    for t in schedule.tasks:
        if not t.resources:
            continue
        for rk, rv in t.resources.items():
            if rk not in demand:
                continue
            for d in range(t.early_start, min(t.early_finish, total_days)):
                demand[rk][d] += int(rv)

    rows: list[str] = []
    for r, cap in capacities.items():
        series = demand[r]
        peak = max(series) if series else 0
        over_days = sum(1 for x in series if x > cap)
        at_cap_days = sum(1 for x in series if x == cap)
        pct_at = (at_cap_days / total_days) * 100 if total_days else 0
        if over_days > 0:
            note = f"BOTTLENECK — over capacity for {over_days} day(s)"
        elif pct_at >= 50:
            note = f"saturated — at capacity {pct_at:.0f}% of project ({at_cap_days}d)"
        elif pct_at >= 20:
            note = f"tight — at capacity {pct_at:.0f}% of project ({at_cap_days}d)"
        elif peak < cap:
            note = f"healthy — peak {peak}/{cap}, never saturates"
        else:
            note = f"peak {peak}/{cap}"
        rows.append(f"  {r} (cap {cap}): {note}")
    return "\nResource utilization (computed; quote verbatim, do NOT invent numbers):\n" + "\n".join(rows)


def _agent_activity(state: AgentState) -> str:
    """One-line per agent: what each one actually contributed this turn.
    The Explainer uses this to write the 'what we did' section so it doesn't
    invent steps that didn't happen (or skip ones that did)."""
    rows: list[str] = []

    tasks = state.get("current_tasks") or []
    draft = state.get("draft_tasks")
    brief = state.get("brief_id")
    if draft:
        rows.append(f"  Planner: produced WBS of {len(draft)} task(s)"
                    + (f" from brief PDF" if brief else ""))
    elif tasks:
        rows.append(f"  Planner: pass-through ({len(tasks)} task(s) carried "
                    "from prior turn)")

    mem = state.get("memory")
    if mem and mem.constraints:
        rows.append(
            f"  Planner/extract_constraints: memory has "
            f"{len(mem.constraints)} constraint(s), "
            f"{len(mem.preferences)} preference(s)"
        )

    ms = state.get("model_selection")
    if ms:
        why_short = ms.why[0] if ms.why else "no reason given"
        rows.append(f"  Modeler: chose **{ms.kind.upper()}** — {why_short}")

    sched = state.get("schedule")
    if sched:
        rows.append(
            f"  Scheduler: solver={sched.solver}, duration={sched.project_duration}d, "
            f"critical_path={len(sched.critical_path)} task(s)"
        )

    cr = state.get("crash_result")
    if cr:
        rows.append(
            f"  Scheduler/crash: {cr.original_duration}d → {cr.optimized_duration}d "
            f"(saves {cr.reduction}d, cost {cr.total_cost:.0f})"
        )

    stoch = state.get("stochastic_result")
    if stoch:
        rows.append(
            f"  Scheduler/PERT: expected {stoch.expected_project_duration:.1f}d, "
            f"σ={stoch.std_dev:.1f}d"
        )

    sprints = state.get("sprint_breakdown") or []
    if sprints:
        rows.append(f"  Scheduler/sprints: {len(sprints)} sprint(s)")

    risks = state.get("risks") or []
    if risks:
        sev = {"high": 0, "medium": 0, "low": 0}
        for r in risks:
            sev[r.severity] = sev.get(r.severity, 0) + 1
        rows.append(
            f"  Quality: {len(risks)} risk(s) "
            f"(H={sev['high']}, M={sev['medium']}, L={sev['low']})"
        )

    proposals = state.get("proposals") or []
    applied = state.get("applied_proposals") or []
    rejected = state.get("rejected_proposals") or []
    if proposals:
        rows.append(f"  Sprint Coach: emitted {len(proposals)} proposal(s)")
    if applied or rejected:
        rows.append(
            f"  apply_edits: applied={len(applied)}, rejected={len(rejected)}"
        )

    concerns = state.get("concerns") or []
    rebuttals = state.get("rebuttals") or []
    if concerns or rebuttals:
        rows.append(
            f"  Quality (debate): {len(concerns)} concern(s), "
            f"{len(rebuttals)} rebuttal(s)"
        )

    if not rows:
        return ""
    return "\nAgent activity this turn:\n" + "\n".join(rows)


def _context_block(state: AgentState) -> str:
    lines: list[str] = []
    sched = state.get("schedule")
    pre = state.get("schedule_pre_edit")
    lines.append(toon.encode_schedule(sched))
    if pre and pre != sched:
        lines.append("---")
        lines.append("Pre-edit schedule:")
        lines.append(toon.encode_schedule(pre))

    activity = _agent_activity(state)
    if activity:
        lines.append(activity)

    capacities = state.get("resource_capacities") or (
        sched.resource_capacities if sched else None
    )
    res_block = _resource_utilization(sched, capacities)
    if res_block:
        lines.append(res_block)

    risks = state.get("risks") or []
    if risks:
        lines.append("\nRisks:")
        for r in risks:
            lines.append(f"  {r.severity.upper()} [{r.kind}] {r.message}")

    quality_summary = state.get("quality_summary")
    if quality_summary:
        lines.append(
            "\nQuality agent's risk paragraph (prefer quoting / paraphrasing "
            "this over writing your own — Quality already analysed the risks):\n"
            f"  {quality_summary}"
        )

    applied = state.get("applied_proposals") or []
    rejected = state.get("rejected_proposals") or []
    if applied or rejected:
        lines.append("\nProposal decisions:")
        for pid in applied:
            lines.append(f"  APPLIED {pid}")
        for pid in rejected:
            lines.append(f"  REJECTED {pid}")

    proposals = state.get("proposals") or []
    if proposals and not (applied or rejected):
        lines.append("\nPending proposals (not yet decided):")
        for p in proposals:
            lines.append(f"  {p.id}: {p.summary}")

    sprints = state.get("sprint_breakdown") or []
    if sprints:
        lines.append("\nSprint breakdown:")
        for s in sprints:
            names = ", ".join(t["id"] for t in s["tasks"][:5])
            more = "" if len(s["tasks"]) <= 5 else f" (+{len(s['tasks']) - 5} more)"
            lines.append(
                f"  sprint {s['sprint']} · d{s['start_day']}–{s['end_day']} "
                f"({s['task_count']} tasks): {names}{more}"
            )

    return "\n".join(lines)


def _build_qa_tools(state: AgentState) -> dict[str, Any]:
    """Return closure-bound wrappers for the three QA tools.

    explain_critical_path and explain_slack require a `schedule` argument that
    is injected from state, so the LLM only needs to supply `task_id`.
    simulate_change similarly needs tasks, current_schedule, and model_selection.
    """
    raw_schedule = state.get("schedule")
    schedule_dict = raw_schedule.model_dump() if raw_schedule else None

    raw_tasks = state.get("current_tasks") or []
    tasks_list = [t.model_dump() if hasattr(t, "model_dump") else t for t in raw_tasks]

    raw_ms = state.get("model_selection")
    if raw_ms:
        ms_dict = raw_ms.model_dump()
    elif raw_schedule:
        solver = raw_schedule.solver
        kind = "rcpsp" if solver == "rcpsp" else "pert" if solver == "pert" else "cpm"
        ms_dict = {
            "kind": kind,
            "why": ["derived from current schedule solver"],
            "alternatives_considered": [],
        }
    else:
        ms_dict = {}

    rc = state.get("resource_capacities") or (
        raw_schedule.resource_capacities if raw_schedule else {}
    )

    def _explain_critical_path(task_id: str) -> dict:
        if schedule_dict is None:
            return {"error": "No schedule is available for critical-path explanation."}
        return TOOL_REGISTRY["explain_critical_path"](
            task_id=task_id, schedule=schedule_dict
        )

    def _explain_slack(task_id: str) -> dict:
        if schedule_dict is None:
            return {"error": "No schedule is available for slack explanation."}
        return TOOL_REGISTRY["explain_slack"](
            task_id=task_id, schedule=schedule_dict
        )

    def _simulate_change(task_id: str, op: str, payload: dict | str) -> dict:
        if schedule_dict is None:
            return {"error": "No schedule is available for simulation."}
        return TOOL_REGISTRY["simulate_change"](
            task_id=task_id, op=op, payload=payload,
            tasks=tasks_list, current_schedule=schedule_dict,
            model_selection=ms_dict, resource_capacities=rc,
        )

    return {
        "explain_critical_path": _explain_critical_path,
        "explain_slack": _explain_slack,
        "simulate_change": _simulate_change,
    }


def _signed_days(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "unknown"
    sign = "+" if value > 0 else ""
    return f"{sign}{int(value)}d"


def _task_duration(schedule: dict[str, Any], task_id: str | None) -> Any:
    if not task_id:
        return None
    for task in schedule.get("tasks") or []:
        if isinstance(task, dict) and task.get("id") == task_id:
            return task.get("duration")
    return None


def _what_if_payload(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("error"):
        return {
            "error": result.get("error"),
            "matches": result.get("matches") or [],
            "available_task_ids": result.get("available_task_ids") or [],
        }

    before = result.get("before") if isinstance(result.get("before"), dict) else {}
    after = result.get("after") if isinstance(result.get("after"), dict) else {}
    task_id = result.get("resolved_task_id")

    return {
        "task_id": task_id,
        "op": result.get("op"),
        "payload": result.get("payload") if isinstance(result.get("payload"), dict) else {},
        "before_project_duration": before.get("project_duration"),
        "after_project_duration": after.get("project_duration"),
        "duration_delta": result.get("duration_delta"),
        "before_task_duration": _task_duration(before, task_id),
        "after_task_duration": _task_duration(after, task_id),
        "risk_delta": result.get("risk_delta") if isinstance(result.get("risk_delta"), dict) else {},
        "critical_changed": bool(result.get("critical_changed")),
        "before_critical_path": before.get("critical_path") or [],
        "after_critical_path": after.get("critical_path") or [],
        "tasks_changed": result.get("tasks_changed") or [],
        "committed_schedule_mutated": False,
    }


def _qa_simulation_reply(result: dict[str, Any]) -> str:
    if result.get("error"):
        choices = result.get("matches") or result.get("available_task_ids") or []
        suffix = f" Available task IDs: {', '.join(str(x) for x in choices[:8])}." if choices else ""
        return f"I could not run that what-if: {result['error']}.{suffix}"

    before = result.get("before") if isinstance(result.get("before"), dict) else {}
    after = result.get("after") if isinstance(result.get("after"), dict) else {}
    before_d = before.get("project_duration")
    after_d = after.get("project_duration")
    delta = result.get("duration_delta")
    task_id = result.get("resolved_task_id")
    after_task_duration = _task_duration(after, task_id)

    task_phrase = f"`{task_id}`" if task_id else "that task"
    if isinstance(after_task_duration, (int, float)):
        task_phrase += f" takes {int(after_task_duration)} days"
    elif task_id:
        task_phrase += " changes"

    if isinstance(before_d, (int, float)) and isinstance(after_d, (int, float)):
        duration_sentence = (
            f"If {task_phrase}, projected duration is {int(after_d)} days "
            f"({_signed_days(delta)} vs {int(before_d)} days)."
        )
    else:
        duration_sentence = f"If {task_phrase}, projected duration could not be computed."

    risk = result.get("risk_delta") if isinstance(result.get("risk_delta"), dict) else {}
    if isinstance(risk.get("before_total"), int) and isinstance(risk.get("after_total"), int):
        risk_sentence = (
            f"Risk count changes from {risk['before_total']} to {risk['after_total']} "
            f"({_signed_days(risk.get('total_delta')).removesuffix('d')})."
        )
        severity_delta = risk.get("delta_by_severity") or {}
        changed = [
            f"{sev} {_signed_days(value).removesuffix('d')}"
            for sev, value in severity_delta.items()
            if isinstance(value, int) and value != 0
        ]
        if changed:
            risk_sentence += f" Severity delta: {', '.join(changed)}."
    else:
        risk_sentence = "Risk delta could not be computed."

    critical_sentence = (
        "The critical path changes."
        if result.get("critical_changed")
        else "The critical path is unchanged."
    )
    changed_tasks = result.get("tasks_changed") or []
    changed_sentence = ""
    if changed_tasks:
        changed_sentence = f" Changed tasks: {', '.join(str(t) for t in changed_tasks[:8])}."

    return (
        "What-if only: the committed schedule and Gantt remain unchanged. "
        f"{duration_sentence} {risk_sentence} {critical_sentence}{changed_sentence}"
    )


def _memory_recall_reply(state: AgentState) -> str:
    mem = state.get("memory")
    prefs = list(getattr(mem, "preferences", []) or [])
    decisions = list(getattr(mem, "decisions", []) or [])
    constraints = list(getattr(mem, "constraints", []) or [])

    if not prefs and not decisions and not constraints:
        return (
            "I do not have any stored cross-session preferences or decisions for this user yet."
        )

    lines: list[str] = []
    if prefs:
        lines.append("I remember these preference(s) from prior sessions:")
        for p in prefs[:5]:
            source = "prior session" if getattr(p, "source", None) == "prior_sessions" else "this thread"
            lines.append(f"- {p.statement} ({source}, weight {p.weight:.2f})")

    if decisions:
        accepted = [d for d in decisions if d.accepted]
        rejected = [d for d in decisions if not d.accepted]
        lines.append(
            f"Turn-scoped decisions in this thread: {len(accepted)} accepted, "
            f"{len(rejected)} rejected."
        )
    else:
        lines.append(
            "I do not have a specific stored engine decision in this fresh chat; "
            "only cross-session preferences are persisted."
        )

    if constraints:
        recent = constraints[-3:]
        formatted = ", ".join(f"{c.kind}: {c.value}" for c in recent)
        lines.append(f"Recent remembered constraint(s): {formatted}.")

    return "\n".join(lines)


def explainer_node(state: AgentState, *, llm: Optional[LLMProtocol] = None) -> dict[str, Any]:
    from core.blackboard import Blackboard

    llm = llm or GeminiLLM()
    bb = Blackboard(existing=state.get("blackboard", []))

    if state.get("memory_recall_intent"):
        text = _memory_recall_reply(state)
        bb.post("explainer", "Reply", {
            "text": text,
            "provenance": "Reply (explainer) ← WorkingMemory",
        })
        return {"reply": text, "blackboard": bb.drained_new()}

    mode = "qa" if state.get("qa_intent") else "synthesis"

    if mode == "qa":
        prompt = EXPLAINER_QA.format(
            user_question=state.get("input") or "",
            schedule=(state.get("schedule").model_dump() if state.get("schedule") else {}),
            tasks=[t.model_dump() if hasattr(t, "model_dump") else t
                   for t in (state.get("current_tasks") or [])],
            model_selection=(state.get("model_selection").model_dump()
                             if state.get("model_selection") else {}),
        )
        tools = _build_qa_tools(state)
        tool_specs = _QA_SPECS
    else:
        # Synthesis mode — preserve existing formatting exactly.
        prompt = EXPLAINER.format(context_block=_context_block(state))
        tools = {}
        tool_specs = []

    text, tool_outputs = call_agent(
        agent="explainer",
        llm=llm,
        system_prompt=prompt,
        messages=state["messages"],
        tools=tools,
        tool_specs=tool_specs,
        blackboard=bb,
        max_rounds=6,
    )

    if mode == "qa" and isinstance(tool_outputs.get("simulate_change"), dict):
        sim_result = tool_outputs["simulate_change"]
        tool_ref = bb.latest("ToolResult") or bb.latest("ToolCall")
        bb.post(
            "explainer",
            "WhatIf",
            _what_if_payload(sim_result),
            triggered_by=tool_ref.step_id if tool_ref else None,
        )
        text = _qa_simulation_reply(sim_result)

    # Provenance chain: prefer domain artifacts (Risk / Proposal / Schedule /
    # ModelSelection / Draft) over raw ToolResult, because ToolResult only
    # chains one step back to its paired ToolCall — producing the useless
    # 2-node stub ToolResult ← ToolCall. The domain artifacts chain deeper:
    #   Reply ← Risk ← Schedule ← ModelSelection ← Draft
    latest = (
        bb.latest("WhatIf")
        or bb.latest("Risk")
        or bb.latest("Proposal")
        or bb.latest("Schedule")
        or bb.latest("ModelSelection")
        or bb.latest("Draft")
    )
    trigger = latest.step_id if latest else None
    upstream = bb.format_chain(trigger) if trigger else None
    # Prepend Reply node so the chain reads end-to-end:
    #   Reply (explainer) ← Risk (quality) ← Schedule (scheduler) ← …
    prov = f"Reply (explainer) ← {upstream}" if upstream else "Reply (explainer)"

    bb.post("explainer", "Reply", {"text": text, "provenance": prov},
            triggered_by=trigger)
    return {"reply": text, "blackboard": bb.drained_new()}
