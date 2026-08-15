"""Integration: load the 24-task construction demo, run it through the graph,
assert we get a sensible schedule. Uses FakeLLM — no Gemini calls."""

from agents.graph import build_graph
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from data import DEMO_TASKS, DEMO_RESOURCE_CAPACITIES


def test_demo_pipeline_produces_schedule():
    planner_script = [
        ToolCall(name="_final", text="Tasks already loaded — passing through."),
    ]
    modeler_script = [
        ToolCall(name="_final", text="modeler done"),
    ]
    scheduler_script = [
        ToolCall(name="solve_rcpsp", args={}),
        ToolCall(name="_final", text="RCPSP done."),
    ]
    # quality_a (risk rules) — deterministic, LLM slot for the call_agent wrapper
    quality_a_script = [
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="Risks listed."),
    ]
    # sprint_coach skips (no optimize_intent); quality_b is deterministic (no LLM)
    explainer_script = [
        ToolCall(name="_final", text="Plan looks good."),
    ]

    script = (
        planner_script + modeler_script + scheduler_script + quality_a_script +
        explainer_script
    )
    llm = FakeLLM(script=script)
    graph = build_graph(llm_factory=lambda: llm)

    state = new_initial_state(
        message="schedule this",
        current_tasks=DEMO_TASKS,
        resource_capacities=DEMO_RESOURCE_CAPACITIES,
    )

    final = graph.invoke(state, config={"configurable": {"thread_id": "demo"}})
    assert final["schedule"] is not None
    assert final["schedule"].project_duration > 0
    assert final["schedule"].solver in ("rcpsp", "cpm_fallback")
    assert len(final["schedule"].critical_path) > 0
    assert "Plan looks good" in final["reply"]
