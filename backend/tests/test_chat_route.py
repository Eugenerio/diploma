"""Tests for /api/chat/stream + /api/chat/resume via FastAPI TestClient.

Uses a LLM factory override so these tests don't call Gemini."""

import json
from contextlib import contextmanager

from fastapi.testclient import TestClient

from agents.llm import FakeLLM, ToolCall
from main import app
from routes import chat as chat_route


def _fake_factory(script):
    llm = FakeLLM(script=script)
    return lambda: llm


def _read_sse(response):
    """Yield (event, data_dict) tuples from an SSE response body."""
    buf = ""
    for chunk in response.iter_bytes():
        buf += chunk.decode()
        while "\n\n" in buf:
            frame, buf = buf.split("\n\n", 1)
            event = None
            data = None
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    event = line[len("event: "):]
                elif line.startswith("data: "):
                    data = line[len("data: "):]
            if event and data is not None:
                yield event, json.loads(data)


@contextmanager
def _override_llm_factory(script):
    original = chat_route.LLM_FACTORY
    chat_route.LLM_FACTORY = _fake_factory(script)
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def test_sse_emits_artifact_events():
    # No-optimize-intent pipeline: sprint_coach skips LLM entirely; quality_b is
    # deterministic (no LLM call). LLM script is:
    # Planner → Modeler → Scheduler → quality_a → Explainer.
    script = (
        [ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 3, "dependencies": []}]}),
         ToolCall(name="_final", text="drafted")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="done")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Plan: 3 days")]
    )
    client = TestClient(app)
    with _override_llm_factory(script):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project",
            "history": [],
            "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    kinds = [e for e, _ in events]
    assert "artifact" in kinds        # new blackboard event name
    assert "step" not in kinds        # old event name must no longer appear
    assert "complete" in kinds
    final = next(d for e, d in events if e == "complete")
    assert final["thread_id"].startswith("t-")
    assert "Plan: 3 days" in final["reply"]
    assert final["schedule"]["project_duration"] == 3

    # memory must be present and have the correct shape
    assert "memory" in final
    mem = final["memory"]
    assert "constraints" in mem
    assert "decisions" in mem
    assert isinstance(mem["constraints"], list)
    assert isinstance(mem["decisions"], list)

    # model_selection and stochastic_result keys must always be present
    # (may be None for non-PERT paths)
    assert "model_selection" in final
    assert "stochastic_result" in final

    # crash_result key must always be present (None for non-crash paths)
    assert "crash_result" in final


def test_awaiting_approval_includes_memory_preferences():
    script = (
        [ToolCall(name="_final", text="planner pass-through")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduler done")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="risks")]
        + [ToolCall(name="_final", text="coach skipped tool")]
    )
    client = TestClient(app)
    with _override_llm_factory(script):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "I prefer parallelizing over crashing — propose alternatives.",
            "history": [],
            "current_tasks": [
                {"id": "a", "name": "A", "duration": 10, "dependencies": []},
                {"id": "b", "name": "B", "duration": 5, "dependencies": ["a"]},
            ],
        }) as response:
            events = list(_read_sse(response))

    awaiting = next(d for e, d in events if e == "awaiting_approval")
    statements = [p["statement"] for p in awaiting["memory"]["preferences"]]
    assert "user prefers parallelizing over crashing" in statements
    assert awaiting["proposals"]


def test_graph_runs_summarize_at_terminus():
    from agents.graph import build_graph
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state
    from core.memory import WorkingMemory
    from core.models import Task

    # Seed tasks so the scheduler has something to solve; all agents return
    # immediately via scripted _final.
    script = [
        ToolCall(name="_final", text="planner done"),
        ToolCall(name="_final", text="modeler done"),
        ToolCall(name="_final", text="scheduler done"),
        ToolCall(name="_final", text="risk done"),
        ToolCall(name="_final", text="coach skip"),
        ToolCall(name="_final", text="Final reply."),
    ]
    g = build_graph(llm_factory=lambda: FakeLLM(script=list(script)))
    result = g.invoke(new_initial_state(
        message="short",
        current_tasks=[Task(id="a", name="A", duration=1, dependencies=[])],
    ))
    # memory must be a WorkingMemory instance at graph terminus — confirms
    # summarize_memory_node ran (even if it was a no-op below threshold).
    assert isinstance(result["memory"], WorkingMemory)
