"""Task A3 — the zero-quota demo replay.

The acceptance criterion is strict: with no API key configured, the replay must
load a full session *including the approval gate* and make no outbound network
call. So these tests do not merely check that nothing crashed — they install a
spy in place of the real Gemini client and assert it is never constructed, and
they break `socket.connect` for the duration of the request.

`tests/conftest.py` already removes GEMINI_API_KEY / GOOGLE_API_KEY for the
session, so "with no API key" is the default condition here.
"""

import json
import os
import socket

import pytest
from fastapi.testclient import TestClient

from agents import llm as llm_module
from core.models import DemoReplayResponse, PhaseEvent
from main import app
from routes import chat as chat_route
from routes import demo as demo_route
from routes import suggestions as suggestions_route


class SpyLLM:
    """Stands in for GeminiLLM. Constructing one is already a failure for A3."""

    instantiations = 0

    def __init__(self, *args, **kwargs):
        type(self).instantiations += 1

    def bind_tools(self, tool_specs):
        raise AssertionError("the demo replay must not bind tools on a live client")

    def invoke(self, messages):
        raise AssertionError("the demo replay must not call the model")


@pytest.fixture
def spy_llm(monkeypatch):
    SpyLLM.instantiations = 0
    monkeypatch.setattr(llm_module, "GeminiLLM", SpyLLM)
    monkeypatch.setattr(chat_route, "GeminiLLM", SpyLLM)
    monkeypatch.setattr(chat_route, "LLM_FACTORY", lambda: SpyLLM())
    return SpyLLM


@pytest.fixture
def no_network(monkeypatch):
    """Any real outbound connection attempt becomes a test failure.

    `TestClient` speaks to the app in-process through httpx's ASGI transport, so
    nothing legitimate here opens a socket.
    """
    def forbidden(*args, **kwargs):
        raise AssertionError("the demo replay made an outbound network call")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)


@pytest.fixture(autouse=True)
def _clean_demo_threads():
    demo_route._reset_demo_threads()
    yield
    demo_route._reset_demo_threads()


def _replay(client, fixture=None):
    url = "/api/demo/replay" + (f"?fixture={fixture}" if fixture else "")
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# The acceptance criterion
# ---------------------------------------------------------------------------

def test_replay_loads_a_full_session_with_no_api_key(spy_llm, no_network):
    assert "GEMINI_API_KEY" not in os.environ
    assert "GOOGLE_API_KEY" not in os.environ

    data = _replay(TestClient(app))
    session = DemoReplayResponse(**data)      # the payload is fully typed

    assert session.used_live_model is False
    assert session.tasks, "a session without tasks is not a session"
    assert session.schedule is not None
    assert session.schedule.project_duration > 0
    assert session.risks, "the Quality agent's output must be part of the replay"
    assert session.proposals, "the gate needs something to decide on"
    assert session.artifacts, "the trace column must have something to show"
    assert session.model_selection is not None
    assert session.reply

    assert spy_llm.instantiations == 0


def test_replay_makes_zero_live_model_calls(spy_llm):
    _replay(TestClient(app))
    assert spy_llm.instantiations == 0, (
        "the real client was constructed — the replay is not offline"
    )


def test_replay_pauses_at_the_approval_gate(spy_llm):
    """"The replay must exercise the approval gate" — the whole point, since the
    gate is what the reviewer could not find."""
    session = DemoReplayResponse(**_replay(TestClient(app)))

    assert session.awaiting_approval is True
    assert [p.phase for p in session.phases] == [
        "planning", "modelling", "scheduling", "auditing",
        "proposing", "proposing", "awaiting_approval",
    ]
    assert session.phases[-1].label == "Awaiting your approval"
    assert session.phases[-1].is_terminal is False


def test_replay_trace_contains_real_tool_calls(spy_llm):
    """The trace has to be worth inspecting: real tool calls, real artifacts."""
    session = DemoReplayResponse(**_replay(TestClient(app)))

    kinds = {a.kind for a in session.artifacts}
    assert {"ToolCall", "ToolResult", "Schedule", "Risk", "Proposal"} <= kinds

    tools = [a.payload.get("tool") for a in session.artifacts if a.kind == "ToolCall"]
    assert "solve_rcpsp" in tools
    assert "analyze_risks" in tools
    assert "propose_edits" in tools

    agents = {a.agent for a in session.artifacts}
    assert {"planner", "modeler", "scheduler", "quality", "sprint_coach"} <= agents


def test_approving_a_demo_proposal_also_stays_offline(spy_llm, no_network):
    """Seeing the gate is not enough — the reviewer will press Accept. Finishing
    a demo session must not become a live call either."""
    client = TestClient(app)
    session = DemoReplayResponse(**_replay(client))
    accepted = session.proposals[0].id

    decisions = [
        {"proposal_id": p.id, "accepted": p.id == accepted}
        for p in session.proposals
    ]
    with client.stream("POST", "/api/chat/resume", json={
        "thread_id": session.thread_id, "decisions": decisions,
    }) as response:
        events = list(_read_sse(response))

    kinds = [e for e, _ in events]
    assert "error" not in kinds
    complete = next(d for e, d in events if e == "complete")
    assert complete["applied_proposals"] == [accepted]
    assert complete["schedule"]["project_duration"] > 0
    assert spy_llm.instantiations == 0


def test_all_three_fixtures_replay_offline(spy_llm):
    client = TestClient(app)
    seen = {}
    for name in ("construction", "event_planning", "software"):
        session = DemoReplayResponse(**_replay(client, name))
        seen[name] = len(session.tasks)
        assert session.schedule is not None
        assert session.awaiting_approval is True
    # The three checked-in problems the thesis describes.
    assert seen == {"construction": 24, "event_planning": 12, "software": 16}
    assert spy_llm.instantiations == 0


# ---------------------------------------------------------------------------
# Route surface
# ---------------------------------------------------------------------------

def test_fixtures_endpoint_lists_the_replayable_sessions():
    response = TestClient(app).get("/api/demo/fixtures")
    assert response.status_code == 200
    names = {f["name"]: f["task_count"] for f in response.json()}
    assert names == {"construction": 24, "event_planning": 12, "software": 16}


def test_unknown_fixture_is_a_404_not_a_crash():
    response = TestClient(app).get("/api/demo/replay?fixture=nope")
    assert response.status_code == 404
    assert "nope" in response.json()["detail"]


def test_existing_demo_route_is_unchanged():
    response = TestClient(app).get("/api/demo")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"tasks", "resource_capacities"}
    assert len(body["tasks"]) == 24


def test_the_event_alias_resolves_to_the_event_planning_fixture(spy_llm):
    session = DemoReplayResponse(**_replay(TestClient(app), "event"))
    assert session.fixture == "event_planning"
    assert len(session.tasks) == 12


# ---------------------------------------------------------------------------
# SUGGESTIONS_ENABLED
# ---------------------------------------------------------------------------

_SUGGESTION_BODY = {
    "tasks": [{"id": "a", "name": "A", "duration": 3, "dependencies": []}],
    "schedule": None,
    "count": 4,
}


def test_suggestions_flag_off_skips_the_model_call(monkeypatch):
    monkeypatch.setenv("SUGGESTIONS_ENABLED", "false")

    def forbidden(*args, **kwargs):
        raise AssertionError("SUGGESTIONS_ENABLED=false must skip the model call")

    monkeypatch.setattr(suggestions_route, "_call_gemini_suggestions", forbidden)

    response = TestClient(app).post("/api/suggestions", json=_SUGGESTION_BODY)
    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is True
    assert body["suggestions"], "the grounded local suggestions must still be served"


@pytest.mark.parametrize("value", ["0", "false", "FALSE", "no", "off", ""])
def test_falsey_spellings_all_disable_suggestions(monkeypatch, value):
    monkeypatch.setenv("SUGGESTIONS_ENABLED", value)
    monkeypatch.setattr(
        suggestions_route, "_call_gemini_suggestions",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not be called")),
    )
    response = TestClient(app).post("/api/suggestions", json=_SUGGESTION_BODY)
    assert response.json()["fallback"] is True


def test_suggestions_are_attempted_by_default(monkeypatch):
    monkeypatch.delenv("SUGGESTIONS_ENABLED", raising=False)
    calls = []

    def spy(body, *, fallback, count):
        calls.append(count)
        return ["Where are the biggest risks?"]

    monkeypatch.setattr(suggestions_route, "_call_gemini_suggestions", spy)

    response = TestClient(app).post("/api/suggestions", json=_SUGGESTION_BODY)
    assert calls, "the flag defaults to on, so the model is consulted"
    assert response.json()["fallback"] is False


def test_phase_events_in_the_replay_are_typed():
    session = DemoReplayResponse(**_replay(TestClient(app)))
    for phase in session.phases:
        assert isinstance(phase, PhaseEvent)
        assert phase.label and phase.node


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
