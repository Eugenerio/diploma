"""Modeler node — classifies the scheduling problem and commits a
ModelSelection record. Sits between Planner and Scheduler in the graph.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from agents.llm import GeminiLLM, LLMProtocol, call_agent
from agents.prompts import MODELER
from agents.state import AgentState, format_budget, latest_budget
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core.blackboard import Blackboard
from core.models import ModelSelection
from scheduling.resources import normalize_resource_capacities

log = logging.getLogger(__name__)

_MODELER_TOOL_NAMES = {"classify_problem", "pick_solver"}
_MODELER_SPECS = [s for s in TOOL_SPECS if s["name"] in _MODELER_TOOL_NAMES]
_MODELER_TOOLS = {k: v for k, v in TOOL_REGISTRY.items() if k in _MODELER_TOOL_NAMES}


_CRASH_KEYWORDS = ("shorten", "crash", "compress", "speed up", "faster", "earlier deadline")


def _fallback_selection(tasks: list, capacities: dict | None, user_message: str) -> ModelSelection:
    """Deterministic ModelSelection used when the LLM forgets to call
    pick_solver. The graph downstream (Scheduler, Sprint Coach) hard-depends
    on a committed kind, so a turn must never proceed without one.

    Priority mirrors the MODELER prompt's decision table: rcpsp > pert >
    crash > cpm. Data shape wins over user intent — when resources exist,
    the baseline must stay resource-constrained so simulate_change remains
    consistent with the committed schedule; "shorten it" is then handled
    downstream by Sprint Coach proposals, not by switching solvers.
    """
    has_resource_caps = bool(normalize_resource_capacities(capacities or {}))
    if has_resource_caps:
        return ModelSelection(
            kind="rcpsp",
            why=["fallback: resource capacities are set"],
            alternatives_considered=[],
        )
    has_uncertainty = any(getattr(t, "duration_estimate", None) for t in tasks)
    if has_uncertainty:
        return ModelSelection(
            kind="pert",
            why=["fallback: tasks carry 3-point duration estimates"],
            alternatives_considered=[],
        )
    msg = (user_message or "").lower()
    if any(kw in msg for kw in _CRASH_KEYWORDS):
        return ModelSelection(
            kind="crash",
            why=["fallback: user message asks to shorten/compress the schedule"],
            alternatives_considered=[],
        )
    return ModelSelection(
        kind="cpm",
        why=["fallback: no resource constraints or uncertainty detected"],
        alternatives_considered=[],
    )


def _summarize_tasks_for_prompt(tasks: list) -> str:
    lines = []
    for t in tasks or []:
        bits = [f"{t.id}({t.duration}d)"]
        if t.resources:
            bits.append(f"res={list(t.resources.keys())}")
        if getattr(t, "duration_estimate", None):
            e = t.duration_estimate
            bits.append(f"pert({e.optimistic}/{e.most_likely}/{e.pessimistic})")
        lines.append(" ".join(bits))
    return "\n".join(lines) if lines else "(no tasks)"


def modeler_node(state: AgentState, *, llm: Optional[LLMProtocol] = None) -> dict[str, Any]:
    tasks = state.get("current_tasks") or []
    if not tasks:
        return {}

    llm = llm or GeminiLLM()
    bb = Blackboard(existing=state.get("blackboard", []))

    mem = state.get("memory")
    mem_constraints = [c.model_dump() for c in mem.constraints] if mem else []

    # Budget surfaced directly in the prompt so the LLM stops asking
    # "how much budget?" — same shared lookup Sprint Coach + Scheduler use.
    amount, currency = latest_budget(mem)

    prompt = MODELER.format(
        tasks=_summarize_tasks_for_prompt(tasks),
        resource_capacities=state.get("resource_capacities") or {},
        memory_constraints=mem_constraints,
        crash_budget=format_budget(amount, currency, "0 (none)"),
    )

    text, tool_outputs = call_agent(
        agent="modeler",
        llm=llm,
        system_prompt=prompt,
        messages=state["messages"],
        tools=_MODELER_TOOLS,
        tool_specs=_MODELER_SPECS,
        blackboard=bb,
        max_rounds=3,
    )

    picked = tool_outputs.get("pick_solver")
    updates: dict[str, Any] = {}
    if picked and picked.get("_selection"):
        selection: ModelSelection = picked["_selection"]
    else:
        # The LLM skipped pick_solver. Synthesize a deterministic selection so
        # the Scheduler doesn't run with a None model_selection (which would
        # unlock the full tool surface and re-introduce the rcpsp→cpm drift
        # this whole pipeline is meant to prevent).
        selection = _fallback_selection(
            tasks, state.get("resource_capacities"), state.get("input") or ""
        )
        log.info("[modeler] LLM skipped pick_solver — fallback kind=%s", selection.kind)

    updates["model_selection"] = selection
    # Chain ModelSelection → Draft so provenance walks Reply ← Risk ←
    # Schedule ← ModelSelection ← Draft instead of stopping at ModelSelection.
    draft_ref = bb.latest("Draft")
    bb.post(
        "modeler", "ModelSelection", selection.model_dump(),
        triggered_by=draft_ref.step_id if draft_ref else None,
    )

    updates["blackboard"] = bb.drained_new()
    return updates
