"""Unit tests for summarize_memory — runs every N turns, rolls up chat + decisions."""
from agents.state import new_initial_state
from agents.summarizer import summarize_memory_node
from core.memory import DecisionRecord, WorkingMemory
from langchain_core.messages import HumanMessage, AIMessage


def test_summarize_noop_before_threshold():
    state = new_initial_state(message="hi")
    state["messages"] = [HumanMessage(content="hi"), AIMessage(content="ok")]
    updates = summarize_memory_node(state)
    assert "memory" not in updates


def test_summarize_at_threshold():
    state = new_initial_state(message="after many turns")
    state["messages"] = [
        HumanMessage(content="plan a house"),
        AIMessage(content="Drafted 12 tasks."),
        HumanMessage(content="add plumbing"),
        AIMessage(content="Added plumbing."),
        HumanMessage(content="schedule it"),
        AIMessage(content="Plan: 87 days, critical path X → Y."),
        HumanMessage(content="shorten with 50k"),
        AIMessage(content="Proposed 3 crashes; user approved 2."),
    ]
    prior_mem = WorkingMemory()
    prior_mem.decisions = [
        DecisionRecord(proposal_id="P1", accepted=True, applied_at_turn=4, impact_recorded={"duration_delta": -3}),
    ]
    state["memory"] = prior_mem

    updates = summarize_memory_node(state)
    assert "memory" in updates
    new_mem = updates["memory"]
    assert new_mem.summary != ""
    assert new_mem.last_summary_at_turn >= 4
