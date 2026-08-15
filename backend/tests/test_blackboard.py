"""Unit tests for the Blackboard append-only typed artifact store."""
import re

from core.blackboard import Artifact, Blackboard


def test_post_assigns_unique_step_ids():
    bb = Blackboard()
    s1 = bb.post("planner", "Draft", {"tasks": []})
    s2 = bb.post("scheduler", "Schedule", {"duration": 10}, triggered_by=s1)
    assert s1 != s2
    assert re.fullmatch(r"s[0-9a-f]{8}", s1)
    assert re.fullmatch(r"s[0-9a-f]{8}", s2)
    # Newly-posted artifacts live in the scratch list
    new = bb.drained_new()
    assert [a.step_id for a in new] == [s1, s2]
    assert new[0].agent == "planner"
    assert new[1].triggered_by == s1


def test_latest_returns_most_recent_matching_kind():
    bb = Blackboard()
    bb.post("scheduler", "Schedule", {"duration": 10})
    bb.post("quality", "Risk", {"severity": "high"})
    bb.post("scheduler", "Schedule", {"duration": 12})
    latest = bb.latest("Schedule")
    assert latest is not None
    assert latest.payload["duration"] == 12


def test_latest_searches_existing_and_new():
    existing = [Artifact(step_id="sA", agent="planner", kind="Draft", payload={})]
    bb = Blackboard(existing=existing)
    bb.post("scheduler", "Schedule", {"duration": 7})
    assert bb.latest("Draft").step_id == "sA"
    assert bb.latest("Schedule").payload["duration"] == 7


def test_all_filters_by_kind_and_since():
    bb = Blackboard()
    s1 = bb.post("quality", "Risk", {"severity": "high"})
    bb.post("coach", "Proposal", {"id": "p1"})
    s3 = bb.post("quality", "Risk", {"severity": "medium"})
    all_risks = bb.all("Risk")
    assert [a.step_id for a in all_risks] == [s1, s3]
    since = bb.all("Risk", since=s1)
    assert [a.step_id for a in since] == [s3]


def test_chain_walks_triggered_by_to_root():
    bb = Blackboard()
    s1 = bb.post("planner", "Draft", {})
    s2 = bb.post("modeler", "ModelSelection", {}, triggered_by=s1)
    s3 = bb.post("scheduler", "Schedule", {}, triggered_by=s2)
    chain = bb.chain(s3)
    assert [a.step_id for a in chain] == [s3, s2, s1]


def test_chain_stops_on_missing_ancestor():
    bb = Blackboard()
    s1 = bb.post("scheduler", "Schedule", {}, triggered_by="does-not-exist")
    chain = bb.chain(s1)
    assert [a.step_id for a in chain] == [s1]


def test_format_chain_renders_human_readable_trace():
    bb = Blackboard()
    s1 = bb.post("planner", "Draft", {})
    s2 = bb.post("scheduler", "Schedule", {}, triggered_by=s1)
    text = bb.format_chain(s2)
    assert "Schedule (scheduler)" in text
    assert "Draft (planner)" in text
    assert " ← " in text


def test_drained_new_empties_scratch():
    bb = Blackboard()
    bb.post("planner", "Draft", {})
    bb.post("scheduler", "Schedule", {})
    first = bb.drained_new()
    second = bb.drained_new()
    assert len(first) == 2
    assert second == []


def test_existing_artifacts_are_not_drained():
    a = Artifact(step_id="sX", agent="planner", kind="Draft", payload={})
    bb = Blackboard(existing=[a])
    assert bb.drained_new() == []
    # latest still finds the existing one
    assert bb.latest("Draft").step_id == "sX"


def test_call_agent_posts_artifacts_to_blackboard():
    from agents.llm import FakeLLM, ToolCall, call_agent
    from core.blackboard import Blackboard
    from langchain_core.messages import HumanMessage

    bb = Blackboard()
    fake = FakeLLM(script=[
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 1, "dependencies": []},
        ]}),
        ToolCall(name="_final", text="done"),
    ])

    # Minimal stub tool so call_agent can execute it.
    def fake_tool(tasks):
        return {"task_count": len(tasks)}

    text, tool_outputs = call_agent(
        agent="planner",
        llm=fake,
        system_prompt="you are the planner",
        messages=[HumanMessage(content="plan a house")],
        tools={"propose_tasks": fake_tool},
        tool_specs=[{"name": "propose_tasks", "parameters": {}}],
        blackboard=bb,
    )

    assert text == "done"
    assert tool_outputs == {"propose_tasks": {"task_count": 1}}

    new = bb.drained_new()
    kinds = [a.kind for a in new]
    # tool_call for propose_tasks, tool_result for propose_tasks, final Message
    assert kinds == ["ToolCall", "ToolResult", "Message"]
    assert all(a.agent == "planner" for a in new)
    assert new[0].payload["tool"] == "propose_tasks"
    assert new[1].payload["tool"] == "propose_tasks"
    assert new[2].payload["text"] == "done"


def test_metrics_aggregates_counts_and_agents():
    bb = Blackboard()
    bb.post("planner", "Draft", {}, elapsed_ms=10)
    bb.post("scheduler", "Schedule", {}, elapsed_ms=20)
    bb.post("scheduler", "Schedule", {}, elapsed_ms=15)
    m = bb.metrics()
    assert m["counts_by_kind"] == {"Draft": 1, "Schedule": 2}
    assert m["agents_visited"] == ["planner", "scheduler"]
    assert m["total_elapsed_ms"] == 45
    assert m["artifact_count"] == 3
