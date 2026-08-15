"""Quality specialist — Phase A (risk rules) and Phase B (critique).

Phase A: runs the deterministic risk rule engine on the current schedule
(identical behavior to the pre-P3 risk_node).

Phase B (filled in P3 Task 5): critiques Sprint Coach proposals via
critique_proposals and files typed Concern artifacts.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from agents.llm import GeminiLLM, LLMProtocol, call_agent
from agents.prompts import QUALITY_A
from agents.state import AgentState
from agents.tools import TOOL_REGISTRY, TOOL_SPECS
from core.blackboard import Blackboard

log = logging.getLogger(__name__)


def _bound_tools(schedule, tasks):
    def _analyze(**kwargs):
        return TOOL_REGISTRY["analyze_risks"](schedule=schedule, tasks=tasks)

    return {"analyze_risks": _analyze}, [s for s in TOOL_SPECS if s["name"] == "analyze_risks"]


def quality_node(
    state: AgentState,
    *,
    llm: Optional[LLMProtocol] = None,
    mode: str = "risk",
) -> dict[str, Any]:
    if mode == "risk":
        return _quality_phase_a(state, llm=llm)
    if mode == "critique":
        return _quality_phase_b(state)
    raise ValueError(f"Unknown quality mode: {mode}")


def _quality_phase_a(state: AgentState, *, llm: Optional[LLMProtocol]) -> dict[str, Any]:
    llm = llm or GeminiLLM()
    schedule = state.get("schedule")
    if not schedule:
        return {"blackboard": []}

    tasks = state.get("current_tasks") or []
    log.info("[quality] invoked  tasks=%d", len(tasks))
    tools, specs = _bound_tools(schedule, tasks)

    bb = Blackboard(existing=state.get("blackboard", []))

    text, tool_outputs = call_agent(
        agent="quality",
        llm=llm,
        system_prompt=QUALITY_A,
        messages=state["messages"],
        tools=tools,
        tool_specs=specs,
        blackboard=bb,
    )

    updates: dict[str, Any] = {}
    raw = tool_outputs.get("analyze_risks") or []
    risks = raw if isinstance(raw, list) else []
    if risks:
        updates["risks"] = risks
        schedule_ref = bb.latest("Schedule")
        trigger = schedule_ref.step_id if schedule_ref else None
        for r in risks:
            bb.post("quality", "Risk", r.model_dump(), triggered_by=trigger)

    # Persist Quality's prose summary so the Explainer can re-use it instead
    # of re-deriving (and potentially distorting) the risk story. We store it
    # on state under `quality_summary` and post a RiskSummary artifact for
    # provenance.
    if text and text.strip():
        summary = text.strip()
        updates["quality_summary"] = summary
        schedule_ref = bb.latest("Schedule")
        bb.post(
            "quality", "RiskSummary", {"text": summary},
            triggered_by=schedule_ref.step_id if schedule_ref else None,
        )

    updates["blackboard"] = bb.drained_new()
    return updates


def _quality_phase_b(state: AgentState) -> dict[str, Any]:
    from core.models import Proposal
    from scheduling.critique import critique_proposals

    proposals = state.get("proposals") or []
    if not proposals:
        return {"blackboard": []}

    bb = Blackboard(existing=state.get("blackboard", []))

    # Round number — all proposals in a given invocation share a round
    round_num = proposals[0].round if proposals else 0

    # Build prior_proposals_by_id from historical Proposal artifacts on the blackboard.
    prior_proposals_by_id: dict[str, Proposal] = {}
    for a in bb.artifacts:
        if a.kind == "Proposal":
            pid = a.payload.get("id")
            if pid and pid not in {p.id for p in proposals}:
                try:
                    prior_proposals_by_id[pid] = Proposal(**a.payload)
                except Exception:
                    # Skip proposal dicts that can't be re-hydrated cleanly.
                    continue

    concerns = critique_proposals(
        proposals,
        memory=state.get("memory"),
        prior_proposals_by_id=prior_proposals_by_id,
        round_num=round_num,
    )

    # Post each Concern with triggered_by pointing at the Proposal artifact.
    for c in concerns:
        prop_art = next(
            (a for a in bb.artifacts if a.kind == "Proposal" and a.payload.get("id") == c.proposal_id),
            None,
        )
        bb.post("quality", "Concern", c.model_dump(),
                triggered_by=prop_art.step_id if prop_art else None)

    return {"concerns": concerns, "blackboard": bb.drained_new()}
