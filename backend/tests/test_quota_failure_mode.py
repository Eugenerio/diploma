"""Task A0 — the mid-turn LLM quota failure mode, and what A1 changed about it.

A0 established that `call_agent` swallowed every provider exception, so the
graph always advanced and the failure never reached the SSE protocol. These
tests keep the two invariants A0 found to be *good* (the turn is not aborted,
the checkpoint stays resumable) and pin the three things A1 fixed (a typed
`error` frame is emitted, the reply is plain English, and the auth case is
typed too).

Findings: docs/findings/quota-failure-mode.md. Everything here runs with
FakeLLM: no network, no API key.
"""

import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from agents import llm as llm_module
from agents.llm import FakeLLM, ToolCall
from core.models import LLMErrorEvent
from main import app
from routes import chat as chat_route
from tests.llm_doubles import (
    QUOTA_PER_DAY_MESSAGE,
    FailingFakeLLM,
    SimulatedProviderError,
)

# Call ordering for the optimize-intent script below, one FakeLLM shared by all
# nodes:  1 planner · 2 modeler · 3-4 scheduler · 5-6 quality_a · 7 sprint_coach
SPRINT_COACH_CALL = 7

_OPTIMIZE_SCRIPT = (
    [ToolCall(name="_final", text="planner pass-through")]
    + [ToolCall(name="_final", text="modeler done")]
    + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduler done")]
    + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="risks")]
    + [ToolCall(name="_final", text="coach skipped tool")]
    + [ToolCall(name="_final", text="explainer reply")]
)

_OPTIMIZE_BODY = {
    "message": "I prefer parallelizing over crashing — propose alternatives.",
    "history": [],
    "current_tasks": [
        {"id": "a", "name": "A", "duration": 10, "dependencies": []},
        {"id": "b", "name": "B", "duration": 5, "dependencies": ["a"]},
    ],
}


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
def _override_llm_factory(factory):
    original = chat_route.LLM_FACTORY
    chat_route.LLM_FACTORY = factory
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def _stream(body, factory):
    client = TestClient(app)
    with _override_llm_factory(factory):
        with client.stream("POST", "/api/chat/stream", json=body) as response:
            return list(_read_sse(response))


def _error_artifacts(events):
    return [
        d["artifact"] for e, d in events
        if e == "artifact" and d["artifact"]["kind"] == "Error"
    ]


def _quota_llm(*, fail_from_call, fail_through_call=None):
    return FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=fail_from_call,
        fail_through_call=fail_through_call,
        exc=SimulatedProviderError(QUOTA_PER_DAY_MESSAGE),
    )


@pytest.fixture(autouse=True)
def _never_sleep(monkeypatch):
    monkeypatch.setattr(llm_module, "_sleep", lambda seconds: None)


# ---------------------------------------------------------------------------
# Invariant A0 found and A1 preserved: the turn is not aborted.
# ---------------------------------------------------------------------------

def test_quota_error_at_sprint_coach_still_reaches_approval_gate():
    """The A0 hypothesis was that the turn dies before `await_approval`.

    It does not, and A1 kept it that way: `call_agent` reports the failure but
    lets the node return, Sprint Coach falls back to its deterministic
    `propose_edits` path, and the graph pauses at `await_approval` as usual. A
    rate-limited user still gets the approval gate *and* an explanation.
    """
    llm = _quota_llm(fail_from_call=SPRINT_COACH_CALL,
                     fail_through_call=SPRINT_COACH_CALL)
    events = _stream(_OPTIMIZE_BODY, lambda: llm)

    kinds = [e for e, _ in events]
    assert "awaiting_approval" in kinds
    awaiting = next(d for e, d in events if e == "awaiting_approval")
    assert awaiting["proposals"], "proposals must still be produced"

    errors = _error_artifacts(events)
    assert [a["agent"] for a in errors] == ["sprint_coach"]


def test_quota_error_now_reaches_the_sse_protocol_as_a_typed_event():
    """Before A1 the failure existed only as a blackboard artifact, so a client
    could not distinguish a rate-limited turn from a clean one. Now the same
    failure also produces a typed `error` frame naming the node."""
    llm = _quota_llm(fail_from_call=SPRINT_COACH_CALL,
                     fail_through_call=SPRINT_COACH_CALL)
    events = _stream(_OPTIMIZE_BODY, lambda: llm)

    errors = [d for e, d in events if e == "error"]
    assert len(errors) == 1
    event = LLMErrorEvent(**errors[0])
    assert event.kind == "rate_limit"
    assert event.limit_kind == "per_day"
    assert event.failed_at_node == "sprint_coach"


def test_quota_error_leaves_the_thread_resumable():
    """The checkpoint is intact after a mid-turn failure: the same thread can
    be resumed with approval decisions and runs to completion."""
    llm = _quota_llm(fail_from_call=SPRINT_COACH_CALL,
                     fail_through_call=SPRINT_COACH_CALL)
    events = _stream(_OPTIMIZE_BODY, lambda: llm)
    awaiting = next(d for e, d in events if e == "awaiting_approval")
    thread_id = awaiting["thread_id"]
    first_proposal = awaiting["proposals"][0]["id"]

    healthy = FakeLLM(script=[
        ToolCall(name="_final", text="scheduler ok"),
        ToolCall(name="_final", text="risks ok"),
        ToolCall(name="_final", text="Applied. Final answer."),
    ] * 4)
    client = TestClient(app)
    with _override_llm_factory(lambda: healthy):
        with client.stream("POST", "/api/chat/resume", json={
            "thread_id": thread_id,
            "decisions": [{"proposal_id": first_proposal, "accepted": True}],
        }) as response:
            resumed = list(_read_sse(response))

    kinds = [e for e, _ in resumed]
    assert "error" not in kinds
    complete = next(d for e, d in resumed if e == "complete")
    assert complete["applied_proposals"] == [first_proposal]


# ---------------------------------------------------------------------------
# What A1 fixed: no provider text in the reply, and a typed auth failure.
# ---------------------------------------------------------------------------

def test_persistent_quota_error_no_longer_leaks_provider_text_into_the_reply():
    """A rate limit that holds for the whole turn used to end in a `complete`
    event whose `reply` was the raw provider string — the supervisor's
    "unexplained error". The reply is now the same plain-English explanation
    that the typed `error` frame carries."""
    llm = _quota_llm(fail_from_call=1)
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        lambda: llm,
    )

    kinds = [e for e, _ in events]
    assert "complete" in kinds
    assert "error" in kinds

    complete = next(d for e, d in events if e == "complete")
    assert "quota_metric" not in complete["reply"]
    assert "429" not in complete["reply"]
    assert "daily request limit" in complete["reply"]

    event = LLMErrorEvent(**next(d for e, d in events if e == "error"))
    assert event.failed_at_node == "planner"
    assert event.message == complete["reply"]


def test_llm_construction_failure_is_reported_as_a_typed_auth_error():
    """`llm_factory()` runs outside `call_agent`, so a missing key propagates
    out of `graph.stream`. It used to surface as `error: {"message": str(e)}`
    — the client library's env-var advice, printed verbatim. It is now the same
    typed event as any other model failure, stamped with the node."""
    from agents.llm import LLMAuthError

    def boom():
        raise LLMAuthError("GEMINI_API_KEY / GOOGLE_API_KEY is not set")

    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        boom,
    )

    # The turn dies at the first node: only the phase it entered, then the error.
    assert [e for e, _ in events] == ["phase", "error"]
    event = LLMErrorEvent(**next(d for e, d in events if e == "error"))
    assert event.kind == "auth"
    assert event.failed_at_node == "planner"
    assert event.is_transient is False
    assert "google_api_key" not in event.message.lower()
    assert event.message == (
        "No valid Gemini API key is configured. See the README for setup."
    )
