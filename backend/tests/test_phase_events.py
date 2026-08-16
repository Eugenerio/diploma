"""Task A2 — `phase` SSE events make the graph's state visible.

The supervisor asked, verbatim: "How can I know that the system is in the
await_approval state?" These tests pin the answer: every node entry emits
exactly one phase event, and the last one before the graph pauses says
`awaiting_approval`.

Offline: FakeLLM, no network, no API key.
"""

import json
from contextlib import contextmanager

from fastapi.testclient import TestClient

from agents.graph import (
    NODE_PHASES,
    PHASE_LABELS,
    TERMINAL_PHASES,
    build_graph,
    phase_event_for,
)
from agents.llm import FakeLLM, ToolCall
from core.models import PhaseEvent
from main import app
from routes import chat as chat_route


def _read_sse(response):
    buf = ""
    for chunk in response.iter_bytes():
        buf += chunk.decode()
        while "\n\n" in buf:
            frame, buf = buf.split("\n\n", 1)
            event = data = None
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    event = line[len("event: "):]
                elif line.startswith("data: "):
                    data = line[len("data: "):]
            if event and data is not None:
                yield event, json.loads(data)


@contextmanager
def _override_llm_factory(script):
    llm = FakeLLM(script=list(script))
    original = chat_route.LLM_FACTORY
    chat_route.LLM_FACTORY = lambda: llm
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def _stream(body, script):
    client = TestClient(app)
    with _override_llm_factory(script):
        with client.stream("POST", "/api/chat/stream", json=body) as response:
            return list(_read_sse(response))


def _phases(events):
    return [d["phase"] for e, d in events if e == "phase"]


def _nodes(events):
    return [d["node"] for e, d in events if e == "phase"]


_PLAIN_SCRIPT = (
    [ToolCall(name="propose_tasks", args={"tasks": [
        {"id": "a", "name": "A", "duration": 3, "dependencies": []}]}),
     ToolCall(name="_final", text="drafted")]
    + [ToolCall(name="_final", text="modeler done")]
    + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="done")]
    + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
    + [ToolCall(name="_final", text="Plan: 3 days")]
)

_OPTIMIZE_SCRIPT = (
    [ToolCall(name="_final", text="planner pass-through")]
    + [ToolCall(name="_final", text="modeler done")]
    + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduler done")]
    + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="risks")]
    + [ToolCall(name="_final", text="coach skipped tool")]
)

_OPTIMIZE_BODY = {
    "message": "I prefer parallelizing over crashing — propose alternatives.",
    "history": [],
    "current_tasks": [
        {"id": "a", "name": "A", "duration": 10, "dependencies": []},
        {"id": "b", "name": "B", "duration": 5, "dependencies": ["a"]},
    ],
}


# ---------------------------------------------------------------------------
# The mapping itself
# ---------------------------------------------------------------------------

def test_every_graph_node_has_a_phase():
    """Adding a node without deciding what to tell the user must fail here
    rather than silently produce an unlabelled turn."""
    graph = build_graph(llm_factory=lambda: FakeLLM(script=[]))
    nodes = {
        n for n in graph.get_graph().nodes
        if n not in ("__start__", "__end__")
    }
    assert nodes, "the compiled graph must expose its nodes"
    assert nodes <= set(NODE_PHASES), (
        f"nodes with no user-facing phase: {sorted(nodes - set(NODE_PHASES))}"
    )
    assert set(NODE_PHASES) == nodes, (
        f"phase map has entries for nodes that do not exist: "
        f"{sorted(set(NODE_PHASES) - nodes)}"
    )


def test_labels_are_exactly_the_ones_the_spec_prescribes():
    """Quoted from IMPLEMENTATION_SPEC.md A2's phase table, so a reworded label
    cannot drift away from what the thesis says the user is shown."""
    assert PHASE_LABELS == {
        "planning":          "Drafting the work breakdown",
        "modelling":         "Choosing the scheduling model",
        "scheduling":        "Computing the schedule",
        "auditing":          "Checking risks",
        "proposing":         "Preparing improvement proposals",
        "awaiting_approval": "Awaiting your approval",
        "done":              "Writing the answer",
    }
    assert NODE_PHASES == {
        "planner":          "planning",
        "modeler":          "modelling",
        "scheduler":        "scheduling",
        "apply_edits":      "scheduling",
        "quality_a":        "auditing",
        "sprint_coach":     "proposing",
        "quality_b":        "proposing",
        "coach_revise":     "proposing",
        "await_approval":   "awaiting_approval",
        "explainer":        "done",
        "summarize_memory": "done",
        "persist_memory":   "done",
    }


def test_internal_node_names_are_never_the_label():
    """quality_a / quality_b / coach_revise are implementation detail: they must
    share their phase's label, not leak their own name."""
    for node in NODE_PHASES:
        event = phase_event_for(node)
        assert event is not None
        assert event.label == PHASE_LABELS[event.phase]
        assert node not in event.label


def test_quality_and_coach_internals_collapse_onto_one_phase():
    assert phase_event_for("quality_a").phase == "auditing"
    assert phase_event_for("quality_b").phase == "proposing"
    assert phase_event_for("coach_revise").phase == "proposing"
    assert phase_event_for("sprint_coach").phase == "proposing"


def test_awaiting_approval_is_not_terminal():
    """The turn is paused, not finished — the UI must keep the state on screen."""
    event = phase_event_for("await_approval")
    assert event.phase == "awaiting_approval"
    assert event.is_terminal is False
    assert event.label == "Awaiting your approval"
    assert "done" in TERMINAL_PHASES


def test_unmapped_node_yields_no_event():
    assert phase_event_for("not_a_node") is None


# ---------------------------------------------------------------------------
# Route level — the ordered sequences
# ---------------------------------------------------------------------------

def test_phase_sequence_for_a_full_planning_turn():
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        _PLAIN_SCRIPT,
    )

    assert _nodes(events) == [
        "planner", "modeler", "scheduler", "quality_a",
        "sprint_coach", "quality_b",
        "explainer", "summarize_memory", "persist_memory",
    ]
    assert _phases(events) == [
        "planning", "modelling", "scheduling", "auditing",
        "proposing", "proposing",
        "done", "done", "done",
    ]


def test_every_node_entry_emits_exactly_one_phase_event():
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        _PLAIN_SCRIPT,
    )
    nodes = _nodes(events)
    # One event per entry — a node that legitimately runs twice in a turn
    # appears twice, but no entry is duplicated or dropped.
    assert len(nodes) == len(_phases(events))
    assert all(PhaseEvent(**d) for e, d in events if e == "phase")


def test_phase_sequence_for_an_approval_interrupted_turn():
    events = _stream(_OPTIMIZE_BODY, _OPTIMIZE_SCRIPT)

    assert _phases(events) == [
        "planning", "modelling", "scheduling", "auditing",
        "proposing", "proposing", "awaiting_approval",
    ]
    assert _nodes(events)[-1] == "await_approval"


def test_last_phase_before_awaiting_approval_is_awaiting_approval():
    """The acceptance criterion, asserted directly on the frame order: the
    client learns the system has paused *before* it is told what to decide."""
    events = _stream(_OPTIMIZE_BODY, _OPTIMIZE_SCRIPT)

    kinds = [e for e, _ in events]
    assert "awaiting_approval" in kinds
    gate_index = kinds.index("awaiting_approval")
    phases_before = [
        d["phase"] for (e, d) in events[:gate_index] if e == "phase"
    ]
    assert phases_before[-1] == "awaiting_approval"

    # …and it is the only phase event carrying that value.
    assert _phases(events).count("awaiting_approval") == 1


def test_phase_sequence_on_resume_after_approval():
    events = _stream(_OPTIMIZE_BODY, _OPTIMIZE_SCRIPT)
    awaiting = next(d for e, d in events if e == "awaiting_approval")
    accepted = awaiting["proposals"][0]["id"]

    resume_script = [
        ToolCall(name="_final", text="scheduler ok"),
        ToolCall(name="_final", text="risks ok"),
        ToolCall(name="_final", text="Applied. Final answer."),
    ] * 4
    client = TestClient(app)
    with _override_llm_factory(resume_script):
        with client.stream("POST", "/api/chat/resume", json={
            "thread_id": awaiting["thread_id"],
            "decisions": [{"proposal_id": accepted, "accepted": True}],
        }) as response:
            resumed = list(_read_sse(response))

    assert _nodes(resumed) == [
        "await_approval", "apply_edits", "scheduler", "quality_a",
        "sprint_coach", "quality_b",
        "explainer", "summarize_memory", "persist_memory",
    ]
    assert _phases(resumed) == [
        "awaiting_approval", "scheduling", "scheduling", "auditing",
        "proposing", "proposing",
        "done", "done", "done",
    ]
    assert _phases(resumed)[-1] == "done"
    assert next(d for e, d in resumed if e == "phase" and d["phase"] == "done")["is_terminal"]


# ---------------------------------------------------------------------------
# The pre-existing contract must be untouched
# ---------------------------------------------------------------------------

def test_phase_events_are_additive_and_change_no_existing_frame():
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        _PLAIN_SCRIPT,
    )
    kinds = [e for e, _ in events]
    assert "artifact" in kinds
    assert "complete" in kinds
    assert "phase" in kinds

    complete = next(d for e, d in events if e == "complete")
    # The pre-A2 contract, plus `token_usage`, which T1 added deliberately so a
    # turn reports what it cost. Kept as an exact set: a key appearing here
    # without a decision to add it is the drift this assertion exists to catch.
    assert set(complete) == {
        "thread_id", "reply", "tasks", "schedule", "schedule_pre_edit", "risks",
        "applied_proposals", "rejected_proposals", "people", "memory",
        "model_selection", "stochastic_result", "crash_result",
        "token_usage",
    }

    awaiting_body = _stream(_OPTIMIZE_BODY, _OPTIMIZE_SCRIPT)
    awaiting = next(d for e, d in awaiting_body if e == "awaiting_approval")
    # `token_usage` likewise: a turn that pauses at the gate has already spent
    # its tokens, so the total is reported here as well as on `complete`.
    assert set(awaiting) == {"thread_id", "proposals", "memory", "token_usage"}
