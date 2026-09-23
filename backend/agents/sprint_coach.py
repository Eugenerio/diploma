"""Sprint Coach node — proposes schedule edits when user asked for optimization."""

import logging
import uuid
from typing import Any, Optional

from agents.llm import GeminiLLM, LLMProtocol, call_agent
from agents.prompts import SPRINT_COACH
from agents.state import AgentState, latest_budget_amount
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core.models import Concern, Proposal, Rebuttal

log = logging.getLogger(__name__)


def _bound_tools(tasks, schedule, risks, memory):
    """Bind propose_edits with auto-injected budget when the LLM forgets it.

    The LLM-supplied `budget` always wins when non-zero; otherwise we fall
    back to the most recent budget constraint in WorkingMemory so the user
    doesn't have to restate '50k PLN' on every follow-up turn.
    """
    mem_budget = latest_budget_amount(memory)

    def _propose(strategies, budget=0.0, **_):
        effective_budget = float(budget) if budget else mem_budget
        return TOOL_REGISTRY["propose_edits"](
            tasks=tasks, schedule=schedule, risks=risks,
            strategies=strategies, budget=effective_budget,
        )

    specs = [s for s in TOOL_SPECS if s["name"] == "propose_edits"]
    return {"propose_edits": _propose}, specs, mem_budget


def _memory_context(memory) -> str:
    if memory is None or not (memory.constraints or memory.preferences):
        return ""
    lines = ["\nACTIVE WORKING MEMORY:"]
    if memory.constraints:
        lines.append("Constraints:")
        for c in memory.constraints:
            lines.append(f"- {c.kind}: {c.value}")
    if memory.preferences:
        lines.append("Preferences:")
        for p in memory.preferences:
            lines.append(f"- {p.statement} (weight {p.weight:.1f})")
    return "\n".join(lines)


def _prefers_parallel_over_crash(state: AgentState) -> bool:
    msg = (state.get("input") or "").lower()
    if "parallel" in msg and "crash" in msg and ("prefer" in msg or "over" in msg):
        return True
    mem = state.get("memory")
    for pref in getattr(mem, "preferences", []) or []:
        statement = pref.statement.lower()
        if pref.weight >= 0.6 and "parallel" in statement and "crash" in statement:
            return True
    return False


def _strategy_order(state: AgentState) -> list[str]:
    risks = state.get("risks") or []
    has_resource_pressure = any(
        getattr(r, "kind", None) in {"overloaded", "resource_peak"} for r in risks
    )
    if _prefers_parallel_over_crash(state):
        strategies = ["parallelize", "split"]
        if has_resource_pressure:
            strategies.append("rebalance")
        return strategies

    strategies = ["split", "parallelize"]
    if has_resource_pressure:
        strategies.append("rebalance")
    strategies.append("crash")
    return strategies


def _call_propose_with_trace(
    bb, propose_tool, strategies: list[str], effective_budget: float = 0.0
) -> list[Proposal]:
    # Record the budget the bound tool actually resolves to (the memory
    # budget when the call passes 0), so the timeline doesn't show 0 PLN
    # for a run that used the user's committed budget.
    tc_id = bb.post(
        "sprint_coach",
        "ToolCall",
        {"tool": "propose_edits",
         "args": {"strategies": strategies, "budget": effective_budget,
                  **({"budget_source": "memory"} if effective_budget else {})}},
    )
    proposals = propose_tool(strategies=strategies, budget=0.0)
    bb.post(
        "sprint_coach",
        "ToolResult",
        {
            "tool": "propose_edits",
            "result": {
                "list_count": len(proposals),
                "sample": [p.model_dump() for p in proposals[:3]],
                "deterministic_fallback": True,
            },
        },
        triggered_by=tc_id,
    )
    return proposals


def _honor_preferences(
    state: AgentState,
    proposals: list[Proposal],
    bb,
    propose_tool,
    mem_budget: float = 0.0,
) -> list[Proposal]:
    if not _prefers_parallel_over_crash(state):
        return proposals

    non_crash = [p for p in proposals if p.kind != "crash"]
    if non_crash:
        return non_crash

    return _call_propose_with_trace(
        bb,
        propose_tool,
        [s for s in _strategy_order(state) if s != "crash"],
        mem_budget,
    )


def sprint_coach_node(
    state: AgentState,
    *,
    llm: Optional[LLMProtocol] = None,
    mode: str = "propose",
) -> dict[str, Any]:
    if mode == "propose":
        return _coach_propose(state, llm=llm)
    if mode == "revise":
        return _coach_revise(state)
    raise ValueError(f"Unknown sprint_coach mode: {mode}")


def _coach_propose(state: AgentState, *, llm: Optional[LLMProtocol] = None) -> dict[str, Any]:
    from core.blackboard import Blackboard

    # Post-approval re-entry: when apply_edits has populated `applied_proposals`
    # or `rejected_proposals`, the user has already decided — do not re-propose.
    # Only non-empty after the interrupt resume, so initial runs pass through.
    # Checked first: it must clear every proposal, the Planner's table edits
    # included, or the graph would route back to the gate forever.
    if state.get("applied_proposals") or state.get("rejected_proposals"):
        log.info("[sprint_coach] post-approval re-entry, skipping")
        return {"proposals": [], "blackboard": []}

    # Table edits the Planner proposed this turn travel to the gate with
    # whatever Sprint Coach adds; they are never Sprint Coach's to discard.
    table_edits = [p for p in (state.get("proposals") or []) if p.kind == "edit"]

    if not state.get("optimize_intent"):
        log.info("[sprint_coach] no optimize_intent, skipping")
        return {"proposals": table_edits, "blackboard": []}

    schedule = state.get("schedule")
    if not schedule:
        return {"proposals": table_edits, "blackboard": []}

    llm = llm or GeminiLLM()
    bb = Blackboard(existing=state.get("blackboard", []))

    tools, specs, mem_budget = _bound_tools(
        state.get("current_tasks") or [],
        schedule,
        state.get("risks") or [],
        state.get("memory"),
    )

    text, tool_outputs = call_agent(
        agent="sprint_coach",
        llm=llm,
        system_prompt=SPRINT_COACH + _memory_context(state.get("memory")),
        messages=state["messages"],
        tools=tools,
        tool_specs=specs,
        blackboard=bb,
    )

    updates: dict[str, Any] = {}
    proposals = tool_outputs.get("propose_edits") or []
    proposals = _honor_preferences(state, proposals, bb, tools["propose_edits"], mem_budget)
    if not proposals:
        proposals = _call_propose_with_trace(
            bb, tools["propose_edits"], _strategy_order(state), mem_budget
        )
    if proposals or table_edits:
        updates["proposals"] = table_edits + list(proposals)
        # bb.latest("Schedule") is safe because the graph runs Scheduler before
        # Sprint Coach serially; by the time we run, the Schedule artifact is
        # already in the reduced blackboard. If the topology ever changes to
        # parallelize this, this lookup needs revisiting.
        schedule_ref = bb.latest("Schedule")
        trigger = schedule_ref.step_id if schedule_ref else None
        for p in proposals:
            bb.post("sprint_coach", "Proposal", p.model_dump(), triggered_by=trigger)
    else:
        updates["proposals"] = []

    updates["blackboard"] = bb.drained_new()
    return updates


def _coach_revise(state: AgentState) -> dict[str, Any]:
    from core.blackboard import Blackboard

    bb = Blackboard(existing=state.get("blackboard", []))
    concerns: list[Concern] = state.get("concerns") or []
    proposals: list[Proposal] = state.get("proposals") or []
    proposals_by_id = {p.id: p for p in proposals}

    revised_proposals: list[Proposal] = []
    rebuttals: list[Rebuttal] = []

    # Find the Proposal step_ids so revised posts can chain triggered_by
    proposal_step_by_id: dict[str, str] = {}
    concern_step_by_id: dict[str, str] = {}
    for a in bb.artifacts:
        if a.kind == "Proposal":
            pid = a.payload.get("id")
            if pid:
                proposal_step_by_id[pid] = a.step_id
        elif a.kind == "Concern":
            kid = a.payload.get("id")
            if kid:
                concern_step_by_id[kid] = a.step_id

    for c in concerns:
        p = proposals_by_id.get(c.proposal_id)
        if p is None:
            continue

        if c.rule == "violates_preference":
            revised = _revise_via_split(p, state)
            if revised is not None:
                revised.revision_of = p.id
                revised.round = 1
                revised_proposals.append(revised)
                bb.post("sprint_coach", "Proposal", revised.model_dump(),
                        triggered_by=proposal_step_by_id.get(p.id))
                continue
            # fall through to defend

        elif c.rule == "cost_exceeds_budget":
            # Halve cost_delta; preserve mutations + duration_delta
            new_id = f"{p.id}-r1"
            halved = p.impact.cost_delta / 2.0
            revised = p.model_copy(update={
                "id": new_id,
                "impact": p.impact.model_copy(update={"cost_delta": halved}),
                "revision_of": p.id,
                "round": 1,
                "summary": f"{p.summary} (revised: cost halved)",
            })
            revised_proposals.append(revised)
            bb.post("sprint_coach", "Proposal", revised.model_dump(),
                    triggered_by=proposal_step_by_id.get(p.id))
            continue

        # Defend (unknown rule, or violates_preference that couldn't be revised)
        r = Rebuttal(
            id=f"r-{uuid.uuid4().hex[:6]}",
            concern_id=c.id,
            proposal_id=p.id,
            argument=f"keeping original: rule={c.rule} is acceptable for this turn",
            round=1,
        )
        rebuttals.append(r)
        bb.post("sprint_coach", "Rebuttal", r.model_dump(),
                triggered_by=concern_step_by_id.get(c.id))

    return {
        "proposals": proposals + revised_proposals,
        "rebuttals": (state.get("rebuttals") or []) + rebuttals,
        "blackboard": bb.drained_new(),
    }


def _revise_via_split(p: Proposal, state: AgentState) -> Optional[Proposal]:
    """Try to regenerate this proposal using `split` strategy instead of crash.

    Returns the first emitted proposal, or None if propose_edits produces
    nothing usable. Falls back to returning None so the caller can defend.
    """
    from scheduling.proposals import propose_edits
    schedule = state.get("schedule")
    tasks = state.get("current_tasks") or []
    if schedule is None or not tasks:
        return None
    try:
        alternatives = propose_edits(tasks, schedule, state.get("risks") or [],
                                      strategies=["split"], budget=0.0)
    except Exception:
        return None
    if not alternatives:
        return None
    # Pick first alt as the substitute
    alt = alternatives[0]
    alt_copy = alt.model_copy(update={
        "id": f"{p.id}-r1",
        "summary": f"{alt.summary} (revised from {p.id}: prefers split over crash)",
    })
    return alt_copy
