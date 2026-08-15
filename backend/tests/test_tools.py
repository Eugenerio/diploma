"""Tests for tool registry + FakeLLM driver."""

from agents.tools import (
    TOOL_REGISTRY, tool_compute_cpm, tool_analyze_risks, tool_solve_rcpsp,
)
from agents.llm import FakeLLM, ToolCall
from core.models import Task, ScheduleResult


def test_registry_contains_expected_tools():
    expected = {
        "propose_tasks", "assign_people",
        "compute_cpm", "solve_rcpsp", "optimize_crash",
        "analyze_risks", "propose_edits",
    }
    assert expected.issubset(set(TOOL_REGISTRY.keys()))


def test_tool_compute_cpm_returns_result():
    tasks = [
        Task(id="a", name="A", duration=3, dependencies=[]),
        Task(id="b", name="B", duration=2, dependencies=["a"]),
    ]
    result = tool_compute_cpm(tasks=tasks)
    # result is a summarized dict, not the full ScheduleResult
    assert result["duration"] == 5
    assert result["critical"] == ["a", "b"]


def test_tool_analyze_risks_works_end_to_end():
    tasks = [Task(id="a", name="A", duration=3, dependencies=[])]
    cpm = tool_compute_cpm(tasks=tasks)
    schedule = cpm["_schedule"]  # internal full ScheduleResult
    risks = tool_analyze_risks(schedule=schedule, tasks=tasks)
    assert isinstance(risks, list)


def test_fake_llm_returns_scripted_tool_calls():
    script = [
        ToolCall(name="compute_cpm", args={}),
        ToolCall(name="_final", args={"text": "Scheduler done."}),
    ]
    llm = FakeLLM(script=script)
    first = llm.next_call()
    assert first.name == "compute_cpm"
    second = llm.next_call()
    assert second.name == "_final"
