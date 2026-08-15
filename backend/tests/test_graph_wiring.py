"""Integration tests for the LangGraph state machine using FakeLLM throughout."""

import pytest

from agents.graph import build_graph
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.models import Decision, Task


def _fake_for(scripts: dict[str, list[ToolCall]], *, visit_order=None):
    """Given a map agent_name → ToolCall list, build a single round-robin queue
    in the order agents actually invoke the LLM during the graph run.

    Graph topology (P3-T7):
      planner → modeler → scheduler → quality_a → sprint_coach → quality_b → explainer
    Note: sprint_coach skips LLM when optimize_intent=False; apply_edits is pure
    Python; quality_b (critique) is deterministic and never calls the LLM.
    The caller supplies the exact visit_order; otherwise we default to the
    straight-line "no-optimize" order.
    """
    if visit_order is None:
        # quality_b never calls LLM; sprint_coach skips on no-optimize
        visit_order = ("planner", "modeler", "scheduler", "quality_a", "explainer")
    queue = []
    for agent in visit_order:
        queue.extend(scripts.get(agent, [ToolCall(name="_final", text="(skip)")]))
    return FakeLLM(script=queue)


def test_simple_pipeline_no_optimize():
    """Planner → Scheduler → quality_a → Explainer. sprint_coach/quality_b skip LLM. No approval."""
    scripts = {
        "planner": [
            ToolCall(name="propose_tasks", args={"tasks": [
                {"id": "a", "name": "A", "duration": 3, "dependencies": []},
                {"id": "b", "name": "B", "duration": 2, "dependencies": ["a"]},
            ]}),
            ToolCall(name="_final", text="Drafted 2 tasks."),
        ],
        "modeler": [ToolCall(name="_final", text="modeler done")],
        "scheduler": [
            ToolCall(name="compute_cpm", args={}),
            ToolCall(name="_final", text="CPM: 5 days."),
        ],
        "quality_a": [
            ToolCall(name="analyze_risks", args={}),
            ToolCall(name="_final", text="HIGH: a has 0d slack."),
        ],
        # sprint_coach skips LLM (no optimize_intent); quality_b is deterministic
        "explainer": [ToolCall(name="_final", text="Your 2-task plan runs 5 days.")],
    }
    llm = _fake_for(scripts)
    graph = build_graph(llm_factory=lambda: llm)

    state = new_initial_state(message="plan me a simple 2-task project")
    final = graph.invoke(state)
    assert final["schedule"].project_duration == 5
    assert "5 days" in final["reply"]
    assert final["proposals"] == []


def test_pause_on_proposals_and_resume():
    """Planner → Scheduler → quality_a → sprint_coach → quality_b → await_approval (pause).
    Resume with decisions → apply_edits → Scheduler → quality_a → sprint_coach [skip]
    → quality_b → Explainer."""
    scripts_turn1 = {
        "planner": [
            ToolCall(name="propose_tasks", args={"tasks": [
                {"id": "a", "name": "A", "duration": 10, "dependencies": []},
                {"id": "b", "name": "B", "duration": 5, "dependencies": ["a"]},
            ]}),
            ToolCall(name="_final", text="Drafted 2 tasks."),
        ],
        "modeler": [ToolCall(name="_final", text="modeler done")],
        "scheduler": [
            ToolCall(name="compute_cpm", args={}),
            ToolCall(name="_final", text="CPM: 15 days."),
        ],
        "quality_a": [
            ToolCall(name="analyze_risks", args={}),
            ToolCall(name="_final", text="2 risks."),
        ],
        "sprint_coach": [
            ToolCall(name="propose_edits", args={"strategies": ["split"], "budget": 0}),
            ToolCall(name="_final", text="1 proposal."),
        ],
        # quality_b is deterministic, no LLM slot needed
    }
    llm1 = _fake_for(
        scripts_turn1,
        visit_order=("planner", "modeler", "scheduler", "quality_a", "sprint_coach"),
    )

    graph = build_graph(llm_factory=lambda: llm1,
                        checkpointer_cls=lambda: _memory_saver())
    thread = {"configurable": {"thread_id": "test-thread"}}

    state = new_initial_state(message="shorten this please")
    state["optimize_intent"] = True

    # First leg: should pause at await_approval
    result = graph.invoke(state, config=thread)
    # LangGraph returns the state at the interrupt; we check proposals materialised
    assert len(result["proposals"]) > 0
    pid = result["proposals"][0].id

    # Resume with an approval decision.
    # Post-approval path: scheduler [deterministic — re-runs the same solver
    # as schedule_pre_edit, NO LLM] → quality_a → sprint_coach [skips,
    # applied_proposals set] → quality_b [no HIGH concerns] → explainer.
    scripts_turn2 = {
        "quality_a": [
            ToolCall(name="analyze_risks", args={}),
            ToolCall(name="_final", text="no high risks."),
        ],
        "explainer": [ToolCall(name="_final", text="Saved 5 days by splitting.")],
    }
    llm2 = _fake_for(
        scripts_turn2,
        visit_order=("quality_a", "explainer"),
    )
    # inject new llm via the same factory
    graph2 = build_graph(llm_factory=lambda: llm2, existing_checkpointer=graph.checkpointer)

    from langgraph.types import Command
    resumed = graph2.invoke(
        Command(resume={"approvals": [Decision(proposal_id=pid, accepted=True)]}),
        config=thread,
    )
    assert resumed["applied_proposals"] == [pid]
    assert "5 days" in resumed["reply"]


def _memory_saver():
    from langgraph.checkpoint.memory import MemorySaver
    return MemorySaver()
