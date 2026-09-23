"""Planner node — drafts/edits WBS and optionally defines team.

When the chat request carries a brief_id, the Planner's last human
message is reassembled as a multimodal content list (text + inline
PDF bytes) so Gemini reads the brief directly. Other nodes don't see
the PDF — they work off the tasks the Planner extracts.
"""

import logging
import re
from typing import Any, Optional

from langchain_core.messages import HumanMessage

from agents.llm import LLMProtocol, GeminiLLM, call_agent
from agents.prompts import PLANNER
from agents.state import AgentState, with_user_values, without_deleted
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core import toon
from core.brief_cache import brief_cache
from core.memory import WorkingMemory
from core.models import TaskMutation
from scheduling.graph import validate_and_topo_sort
from scheduling.resources import (
    normalize_resource_capacities,
    resource_capacities_from_memory,
)

log = logging.getLogger(__name__)

_PLANNER_TOOL_NAMES = {"propose_tasks", "edit_tasks", "assign_people", "extract_constraints"}
_PLANNER_SPECS = [s for s in TOOL_SPECS if s["name"] in _PLANNER_TOOL_NAMES]

_TASK_EDIT_RE = re.compile(
    r"\b(add|remove|delete|rename|change|update|make|set|split)\b.*"
    r"\b(task|tasks|duration|dependency|dependencies|days?|assignee|resource)\b",
    re.I,
)


def _optimization_only_turn(state: AgentState) -> bool:
    if not state.get("optimize_intent") or not (state.get("current_tasks") or []):
        return False
    return not _TASK_EDIT_RE.search(state.get("input") or "")


def _bound_tools(state: AgentState) -> dict[str, Any]:
    """Wrap raw tool callables so cross-agent state is auto-injected.
    The LLM is great at picking *which* tool to call but consistently
    drifts on the args — it summarizes the user's message, forgets the
    prior memory, etc. Auto-injecting these keeps extract_constraints
    deterministic w.r.t. state."""
    user_message = state.get("input") or ""
    mem = state.get("memory")
    existing_constraints = (
        [c.model_dump() for c in mem.constraints] if mem and mem.constraints else []
    )
    existing_preferences = (
        [p.model_dump() for p in mem.preferences] if mem and mem.preferences else []
    )

    def _extract(source_step_id: str = "planner", **kwargs):
        # LLM-supplied user_message is ignored — we always use state["input"]
        # so the extractor sees what the user actually wrote, not a summary.
        return TOOL_REGISTRY["extract_constraints"](
            user_message=user_message,
            source_step_id=source_step_id,
            existing_constraints=existing_constraints,
            existing_preferences=existing_preferences,
        )

    table = state.get("posted_tasks") or state.get("current_tasks") or []

    def _edit(edits=None, **_ignored):
        # Validated against the table as it stands; the LLM cannot supply it.
        return TOOL_REGISTRY["edit_tasks"](edits=edits or [], current_tasks=table)

    tools = {
        "propose_tasks": TOOL_REGISTRY["propose_tasks"],
        "edit_tasks": _edit,
        "assign_people": TOOL_REGISTRY["assign_people"],
        "extract_constraints": _extract,
    }
    if _optimization_only_turn(state):
        return {"extract_constraints": _extract}
    return tools


def _tool_specs_for_state(state: AgentState) -> list[dict]:
    if _optimization_only_turn(state):
        return [s for s in _PLANNER_SPECS if s["name"] == "extract_constraints"]
    return _PLANNER_SPECS


def _messages_with_brief(messages, brief_id: str):
    """Return a copy of `messages` where the last HumanMessage carries
    the cached brief as a multimodal attachment."""
    brief = brief_cache.get(brief_id)
    if brief is None:
        log.warning("[planner] brief_id=%s missing from cache; sending text only", brief_id)
        return list(messages)

    out = list(messages)
    for i in range(len(out) - 1, -1, -1):
        m = out[i]
        if isinstance(m, HumanMessage):
            text = m.content if isinstance(m.content, str) else str(m.content)
            out[i] = HumanMessage(content=[
                {"type": "text", "text": text},
                {"type": "media", "mime_type": brief.mime_type, "data": brief.data},
            ])
            break
    return out


def _as_additions(new_rows: list) -> list[TaskMutation]:
    """add_task ops for rows the model wants that the table lacks, ordered so
    each row's dependencies are added before it."""
    by_id = {t.id: t for t in new_rows}
    ordered: list = []
    placed: set[str] = set()

    def place(t, seen=()):
        if t.id in placed or t.id in seen:
            return
        for d in t.dependencies:
            if d in by_id:
                place(by_id[d], seen + (t.id,))
        placed.add(t.id)
        ordered.append(t)

    for t in new_rows:
        place(t)
    return [
        TaskMutation(op="add_task", task_id=t.id, payload={
            "name": t.name,
            "duration": t.duration,
            "dependencies": list(t.dependencies),
            "resources": t.resources,
            "required_skills": list(t.required_skills),
            "assigned_to": t.assigned_to,
        })
        for t in ordered
    ]


def _describe(m: TaskMutation, names: dict[str, str]) -> str:
    label = names.get(m.task_id, m.task_id)
    p = m.payload or {}
    if m.op == "add_task":
        after = f", after {', '.join(p.get('dependencies') or [])}" if p.get("dependencies") else ""
        return f"add {p.get('name', m.task_id)} ({p.get('duration', 1)}d{after})"
    if m.op == "rename":
        return f"rename {label} to {p.get('name')}"
    if m.op == "update_duration":
        return f"set {label} to {p.get('duration')}d"
    if m.op == "add_dependency":
        return f"make {label} wait for {names.get(p.get('dep'), p.get('dep'))}"
    if m.op == "remove_dependency":
        return f"let {label} stop waiting for {names.get(p.get('dep'), p.get('dep'))}"
    if m.op == "reassign":
        return f"assign {label} to {', '.join(p.get('assigned_to') or []) or 'nobody'}"
    if m.op == "delete_task":
        return f"remove {label}"
    return f"{m.op} {label}"


def _edit_proposal(base: list, wanted: list[TaskMutation], message: str):
    """Package table edits the model asked for as one proposal for the gate.

    Edits are applied in order to a copy, only the ones that actually apply
    are kept, and the impact is measured with CPM before and after — the same
    yardstick the user sees on the Gantt. Returns None when nothing applies.
    """
    from core.models import ImpactStats, Proposal, ScheduleDiff, ScheduleResult
    from scheduling.cpm import compute_cpm
    from scheduling.edits import apply_mutations
    from scheduling.proposals import _proposal_id

    running = list(base)
    kept: list[TaskMutation] = []
    for m in wanted:
        r = apply_mutations(running, [m])
        if r.applied:
            kept.append(m)
            running = r.tasks
        else:
            log.info("planner: dropped edit %s %s (%s)", m.op, m.task_id,
                     r.skipped[0][2] if r.skipped else "no effect")
    if not kept:
        return None

    def solve(tasks):
        scheduled, duration, critical = compute_cpm(tasks)
        return ScheduleResult(tasks=scheduled, project_duration=duration,
                              critical_path=critical, solver="cpm")

    try:
        before, after = solve(base), solve(running)
    except ValueError as e:
        log.warning("planner: edits leave an unsolvable table (%s); not proposing", e)
        return None

    names = {t.id: t.name for t in base}
    parts = [_describe(m, names) for m in kept]
    summary = parts[0][0].upper() + parts[0][1:] if len(parts) == 1 else \
        f"{len(parts)} table edits: " + "; ".join(parts)
    rationale = (f"Asked for in chat: \u201c{message.strip()}\u201d. "
                 "Nothing in the table changes until you accept.") if message.strip() else \
        "Nothing in the table changes until you accept."
    return Proposal(
        id=_proposal_id("edit", summary, kept),
        kind="edit",
        summary=summary,
        rationale=rationale,
        mutations=kept,
        diff=ScheduleDiff(before=before, after=after,
                          tasks_changed=sorted({m.task_id for m in kept})),
        impact=ImpactStats(
            duration_delta=after.project_duration - before.project_duration,
            cost_delta=0.0,
            critical_path_changed=before.critical_path != after.critical_path,
        ),
        provenance={"agent": "planner"},
    )


def planner_node(state: AgentState, *, llm: Optional[LLMProtocol] = None) -> dict[str, Any]:
    from core.blackboard import Blackboard

    llm = llm or GeminiLLM()
    log.info("[planner] invoked  current_tasks=%d brief=%s",
             len(state.get("current_tasks") or []),
             state.get("brief_id") or "-")

    mem = state.get("memory")
    mem_block = ""
    if mem and (mem.constraints or mem.preferences):
        lines = []
        if mem.constraints:
            lines.append("Existing constraints:")
            for c in mem.constraints:
                lines.append(f"  - {c.kind}: {c.value}")
        if mem.preferences:
            lines.append("Existing preferences:")
            for p in mem.preferences:
                lines.append(f"  - {p.statement} (weight {p.weight:.1f})")
        mem_block = "\n".join(lines)

    prompt = PLANNER.format(
        current_tasks=toon.encode_tasks(state.get("current_tasks") or []),
        people=toon.encode_people(state.get("people") or []),
        memory=mem_block,
    )

    messages = state["messages"]
    brief_id = state.get("brief_id")
    if brief_id:
        messages = _messages_with_brief(messages, brief_id)

    bb = Blackboard(existing=state.get("blackboard", []))

    text, tool_outputs = call_agent(
        agent="planner",
        llm=llm,
        system_prompt=prompt,
        messages=messages,
        tools=_bound_tools(state),
        tool_specs=_tool_specs_for_state(state),
        blackboard=bb,
    )

    updates: dict[str, Any] = {}

    # Always run extract_constraints, regardless of whether the LLM called
    # the tool. The Planner prompt asks the LLM to invoke it whenever the
    # user states a new constraint, but the LLM frequently skips it on
    # pass-through turns ("change budget to 5kk" — task list unchanged, so
    # the LLM thinks there's nothing to do). Running deterministically here
    # guarantees the message is parsed. The LLM's tool call (if any) runs
    # through the same bound extractor with identical injected inputs, so its
    # output duplicates this direct call and is used only for the blackboard
    # trace.
    from scheduling.constraints import extract_constraints as _extract_constraints
    _mem = state.get("memory") or WorkingMemory()
    _direct = _extract_constraints(
        user_message=state.get("input") or "",
        source_step_id="planner",
        existing_constraints=_mem.constraints,
        existing_preferences=_mem.preferences,
    )

    _combined_c = list(_direct["constraints"])
    _combined_p = list(_direct["preferences"])

    new_memory: Optional[WorkingMemory] = None
    if _combined_c or _combined_p:
        prior = state.get("memory") or WorkingMemory()
        new_memory = prior.model_copy(deep=True)
        new_memory.constraints.extend(_combined_c)
        new_memory.preferences.extend(_combined_p)
        bb.post("planner", "ConstraintExtraction", {
            "constraints": [c.model_dump() for c in _combined_c],
            "preferences": [p.model_dump() for p in _combined_p],
        })

    tool_result_ref = bb.latest("ToolResult")
    trigger = tool_result_ref.step_id if tool_result_ref else None

    # The table the user already has, if any. A first draft (no table) is the
    # model's to write; an existing table only ever gets a proposal.
    table = state.get("posted_tasks") or state.get("current_tasks") or []
    deleted = set(state.get("deleted_task_ids") or [])
    optimising_only = _optimization_only_turn(state)
    task_out = None if optimising_only else tool_outputs.get("propose_tasks")
    edit_out = None if optimising_only else tool_outputs.get("edit_tasks")
    wanted: list[TaskMutation] = []

    tasks: list = []
    if task_out and task_out.get("_tasks"):
        # The model re-authors the list from a conversation that still names
        # every task the last reply mentioned — including ones the user has
        # since deleted, and old values the user has since changed.
        dropped = [t.id for t in task_out["_tasks"] if t.id in deleted]
        if dropped:
            log.info("planner: refused to re-add deleted tasks %s", dropped)
        model_tasks = without_deleted(task_out["_tasks"], deleted)
        if table:
            # The user's rows stand as they are (with any column the table
            # never shows filled in); rows the table lacks are new work, and
            # new work is asked for, not applied.
            merged = with_user_values(model_tasks, table)
            table_ids = {t.id for t in table}
            tasks = [t for t in merged if t.id in table_ids]
            wanted.extend(_as_additions([t for t in merged if t.id not in table_ids]))
        else:
            tasks = model_tasks
        try:
            validate_and_topo_sort(tasks)
        except ValueError as e:
            # A list that will not solve is not worth writing over a table
            # that did; pass through and keep what the user has.
            log.warning("planner: task list is invalid (%s); keeping the table", e)
            tasks = []

    if edit_out and edit_out.get("_mutations"):
        wanted.extend(edit_out["_mutations"])

    if wanted and table:
        proposal = _edit_proposal(tasks or table, wanted, state.get("input") or "")
        if proposal is not None:
            updates["proposals"] = [proposal]
            bb.post("planner", "Proposal", proposal.model_dump(), triggered_by=trigger)

    # An empty list is never written. The model proposing nothing but deleted
    # work is a no-op turn, not an instruction to clear the plan — writing []
    # here would wipe the table and the schedule at once.
    if tasks:
        updates["draft_tasks"] = tasks
        updates["current_tasks"] = tasks
        bb.post("planner", "Draft", {"tasks": tasks}, triggered_by=trigger)

    people_out = tool_outputs.get("assign_people")
    if people_out and people_out.get("_people"):
        updates["people"] = people_out["_people"]
        bb.post("planner", "Draft", {"people": people_out["_people"]}, triggered_by=trigger)

    # Pass-through turn (no propose_tasks / assign_people called) — emit a
    # stub Draft so downstream artifacts have a chain root. Without this,
    # ModelSelection chains to nothing on no-op planner turns.
    if (
        not tasks
        and not (people_out and people_out.get("_people"))
        and (state.get("current_tasks") or [])
    ):
        bb.post(
            "planner", "Draft",
            {"tasks": [t.model_dump() for t in state.get("current_tasks") or []],
             "passthrough": True},
            triggered_by=trigger,
        )

    if new_memory is not None:
        updates["memory"] = new_memory

    memory_caps = resource_capacities_from_memory(new_memory or _mem)
    if memory_caps:
        updates["resource_capacities"] = {
            **normalize_resource_capacities(state.get("resource_capacities") or {}),
            **memory_caps,
        }

    updates["blackboard"] = bb.drained_new()
    return updates
