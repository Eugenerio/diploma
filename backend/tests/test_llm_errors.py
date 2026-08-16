"""Task A1 — typed provider errors, bounded backoff, human-readable messages.

Everything here runs offline with FakeLLM doubles, and nothing sleeps: the
backoff tests inject a recording sleeper, the route tests patch the module's
sleep indirection.
"""

import json
import re
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from agents import llm as llm_module
from agents.llm import (
    MAX_ATTEMPTS,
    MAX_TOTAL_DELAY_SECONDS,
    FakeLLM,
    LLMAuthError,
    LLMError,
    LLMRateLimitError,
    LLMUnavailableError,
    ToolCall,
    classify_llm_exception,
    infer_limit_kind,
    invoke_with_retry,
    llm_error_event,
    parse_retry_after,
)
from core.models import LLMErrorEvent
from main import app
from routes import chat as chat_route
from tests.llm_doubles import (
    QUOTA_PER_DAY_MESSAGE,
    QUOTA_PER_MINUTE_MESSAGE,
    AlwaysFailingLLM,
    FailingFakeLLM,
    RecordingSleeper,
    SimulatedProviderError,
)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def test_per_minute_quota_error_classifies_as_rate_limit_per_minute():
    err = classify_llm_exception(SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE))
    assert isinstance(err, LLMRateLimitError)
    assert err.limit_kind == "per_minute"
    assert err.retry_after_seconds == 27
    assert err.quota_value == 15
    assert err.is_transient is True


def test_per_day_quota_error_classifies_as_rate_limit_per_day():
    err = classify_llm_exception(SimulatedProviderError(QUOTA_PER_DAY_MESSAGE))
    assert isinstance(err, LLMRateLimitError)
    assert err.limit_kind == "per_day"
    assert err.is_transient is False, "a daily limit does not clear on retry"


def test_status_code_429_without_quota_prose_is_still_a_rate_limit():
    err = classify_llm_exception(
        SimulatedProviderError("Too Many Requests", status_code=429)
    )
    assert isinstance(err, LLMRateLimitError)
    assert err.limit_kind == "unknown"


def test_missing_api_key_classifies_as_auth():
    err = classify_llm_exception(RuntimeError(
        "Did not find google_api_key, please add an environment variable "
        "`GOOGLE_API_KEY` which contains it"
    ))
    assert isinstance(err, LLMAuthError)
    assert err.is_transient is False


def test_403_classifies_as_auth():
    err = classify_llm_exception(
        SimulatedProviderError("PERMISSION_DENIED", status_code=403)
    )
    assert isinstance(err, LLMAuthError)


def test_5xx_and_timeouts_classify_as_unavailable():
    for exc in (
        SimulatedProviderError("503 Service Unavailable"),
        SimulatedProviderError("The read operation timed out"),
        SimulatedProviderError("boom", status_code=500),
    ):
        err = classify_llm_exception(exc)
        assert isinstance(err, LLMUnavailableError), exc
        assert err.is_transient is True


def test_unrecognised_failure_stays_a_plain_llm_error():
    err = classify_llm_exception(ValueError("something odd"))
    assert type(err) is LLMError
    assert err.is_transient is False


def test_classification_is_idempotent():
    original = LLMRateLimitError("x", limit_kind="per_day")
    assert classify_llm_exception(original) is original


@pytest.mark.parametrize("text,expected", [
    ("quota_id: GenerateRequestsPerMinutePerProjectPerModel", "per_minute"),
    ("quota_id: GenerateRequestsPerDayPerProjectPerModel", "per_day"),
    ("resource exhausted", "unknown"),
])
def test_infer_limit_kind(text, expected):
    assert infer_limit_kind(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("retry_delay { seconds: 27 }", 27),
    ('"retryDelay": "41s"', 41),
    ("Retry-After: 9", 9),
    ("please retry in 5 seconds", 5),
    ("no hint at all", None),
])
def test_parse_retry_after(text, expected):
    assert parse_retry_after(text) == expected


def test_retry_after_read_from_response_headers():
    class WithHeaders(Exception):
        class response:  # noqa: N801 — mimics the client's attribute shape
            headers = {"retry-after": "12"}

    assert parse_retry_after("", WithHeaders()) == 12


# ---------------------------------------------------------------------------
# Bounded backoff
# ---------------------------------------------------------------------------

def test_per_minute_limit_is_retried_exactly_three_times_without_sleeping():
    llm = AlwaysFailingLLM(SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE))
    sleeper = RecordingSleeper()

    with pytest.raises(LLMRateLimitError) as caught:
        invoke_with_retry(llm, [], agent="sprint_coach", sleep_fn=sleeper)

    assert llm.calls == MAX_ATTEMPTS == 3
    assert caught.value.attempts == 3
    # Two waits for three attempts, and the real clock was never touched.
    assert len(sleeper.delays) == 2
    assert sleeper.total <= MAX_TOTAL_DELAY_SECONDS


def test_a_long_provider_retry_hint_does_not_consume_the_retry_budget():
    """The 429 asks for 27 s. Waiting that long would spend the whole 30 s cap
    on one wait and cost the user an attempt, so the hint is reported to the
    user rather than slept on."""
    llm = AlwaysFailingLLM(SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE))
    sleeper = RecordingSleeper()
    with pytest.raises(LLMRateLimitError) as caught:
        invoke_with_retry(llm, [], agent="planner", sleep_fn=sleeper)

    assert llm.calls == MAX_ATTEMPTS
    assert sleeper.total < MAX_TOTAL_DELAY_SECONDS
    # …but the hint still reaches the user.
    assert caught.value.retry_after_seconds == 27
    assert "27s" in llm_error_event(caught.value, node="planner").message


def test_backoff_is_exponential_from_the_two_second_base():
    llm = AlwaysFailingLLM(SimulatedProviderError("503 Service Unavailable"))
    sleeper = RecordingSleeper()
    with pytest.raises(LLMUnavailableError):
        invoke_with_retry(llm, [], agent="modeler", sleep_fn=sleeper)

    first, second = sleeper.delays
    assert 2.0 <= first < 2.5      # 2 s + jitter
    assert 4.0 <= second < 5.0     # 4 s + jitter
    assert second > first


def test_per_day_limit_is_not_retried():
    llm = AlwaysFailingLLM(SimulatedProviderError(QUOTA_PER_DAY_MESSAGE))
    sleeper = RecordingSleeper()

    with pytest.raises(LLMRateLimitError) as caught:
        invoke_with_retry(llm, [], agent="planner", sleep_fn=sleeper)

    assert llm.calls == 1, "a daily limit cannot clear, so retrying wastes quota"
    assert caught.value.attempts == 1
    assert sleeper.delays == []


def test_auth_failure_is_not_retried():
    llm = AlwaysFailingLLM(RuntimeError("Did not find google_api_key"))
    sleeper = RecordingSleeper()

    with pytest.raises(LLMAuthError):
        invoke_with_retry(llm, [], agent="planner", sleep_fn=sleeper)

    assert llm.calls == 1
    assert sleeper.delays == []


def test_unrecognised_failure_is_not_retried():
    llm = AlwaysFailingLLM(ValueError("odd"))
    sleeper = RecordingSleeper()
    with pytest.raises(LLMError):
        invoke_with_retry(llm, [], agent="planner", sleep_fn=sleeper)
    assert llm.calls == 1


def test_a_transient_failure_that_clears_is_not_reported():
    class FlakyLLM(AlwaysFailingLLM):
        def invoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                raise self._exc
            from langchain_core.messages import AIMessage
            return AIMessage(content="recovered")

    llm = FlakyLLM(SimulatedProviderError("503 Service Unavailable"))
    sleeper = RecordingSleeper()
    result = invoke_with_retry(llm, [], agent="planner", sleep_fn=sleeper)
    assert result.content == "recovered"
    assert llm.calls == 2
    assert len(sleeper.delays) == 1


# ---------------------------------------------------------------------------
# User-facing messages
# ---------------------------------------------------------------------------

_FORBIDDEN_IN_UI = (
    "Traceback", "SimulatedProviderError", "RuntimeError", "ValueError",
    "LLMRateLimitError", "LLMAuthError", "LLMUnavailableError", "Exception",
    "quota_metric", "quota_id", "retry_delay", "google_api_key",
    "GOOGLE_API_KEY", "generativelanguage.googleapis.com", "  File \"",
)

# The status code is matched on a word boundary rather than as a substring.
# Artefacts carry a float `ts` and integer token counts, and roughly one run in
# thirty produced a timestamp like 1786…4293 — a false positive that made this
# sweep flaky long before it was noticed.
_FORBIDDEN_STATUS_RE = re.compile(r"(?<![\d.])429(?![\d.])")


def _assert_ui_safe(text: str):
    for banned in _FORBIDDEN_IN_UI:
        assert banned not in text, f"{banned!r} must never reach the UI: {text!r}"
    assert not _FORBIDDEN_STATUS_RE.search(text), (
        f"a bare 429 status must never reach the UI: {text!r}"
    )


def test_per_minute_message_is_plain_english_and_names_the_quota():
    event = llm_error_event(
        classify_llm_exception(SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE)),
        node="sprint_coach",
    )
    assert event.kind == "rate_limit"
    assert event.limit_kind == "per_minute"
    assert event.is_transient is True
    assert event.retry_after_seconds == 27
    assert "15 requests per minute" in event.message
    assert "27s" in event.message
    _assert_ui_safe(event.message)


def test_per_day_message_points_at_the_readme_and_is_not_transient():
    event = llm_error_event(
        classify_llm_exception(SimulatedProviderError(QUOTA_PER_DAY_MESSAGE)),
        node="planner",
    )
    assert event.kind == "rate_limit"
    assert event.limit_kind == "per_day"
    assert event.is_transient is False
    assert "daily request limit" in event.message
    assert "README" in event.message
    _assert_ui_safe(event.message)


def test_auth_message_is_the_readme_pointer():
    event = llm_error_event(LLMAuthError("Did not find google_api_key"), node="planner")
    assert event.kind == "auth"
    assert event.is_transient is False
    assert event.message == (
        "No valid Gemini API key is configured. See the README for setup."
    )
    _assert_ui_safe(event.message)


def test_unavailable_and_unknown_messages_are_ui_safe():
    for err in (LLMUnavailableError("503 Service Unavailable"), LLMError("odd")):
        event = llm_error_event(err, node="modeler")
        _assert_ui_safe(event.message)
        assert event.message


def test_event_carries_the_node_the_exception_was_stamped_with():
    err = LLMAuthError("x", node="quality_a")
    assert llm_error_event(err, node="fallback").failed_at_node == "quality_a"


# ---------------------------------------------------------------------------
# Route level
# ---------------------------------------------------------------------------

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

# 1 planner · 2 modeler · 3-4 scheduler · 5-6 quality_a · 7 sprint_coach
SPRINT_COACH_CALL = 7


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


@pytest.fixture(autouse=True)
def _never_sleep(monkeypatch):
    """No route-level test may spend real time in backoff."""
    monkeypatch.setattr(llm_module, "_sleep", lambda seconds: None)


def test_sse_error_event_is_typed_and_names_the_failing_node():
    """One 429 at Sprint Coach → exactly one typed `error` frame naming it."""
    llm = FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=SPRINT_COACH_CALL,
        fail_through_call=SPRINT_COACH_CALL,
        exc=SimulatedProviderError(QUOTA_PER_DAY_MESSAGE),
    )
    events = _stream(_OPTIMIZE_BODY, lambda: llm)

    errors = [d for e, d in events if e == "error"]
    assert len(errors) == 1
    payload = errors[0]
    # A well-formed LLMErrorEvent, not an ad-hoc dict.
    event = LLMErrorEvent(**payload)
    assert event.kind == "rate_limit"
    assert event.limit_kind == "per_day"
    assert event.failed_at_node == "sprint_coach"
    assert event.is_transient is False
    assert event.attempts == 1
    _assert_ui_safe(event.message)


@pytest.mark.parametrize("fail_at_call,expected_node", [
    (1, "planner"),
    (2, "modeler"),
    (3, "scheduler"),
    (5, "quality_a"),
    (7, "sprint_coach"),
])
def test_a_429_at_any_llm_node_names_that_node(fail_at_call, expected_node):
    """`failed_at_node` must be the graph node, not the agent label — which is
    what lets `quality_a` be told apart from `quality_b`."""
    llm = FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=fail_at_call,
        fail_through_call=fail_at_call,
        exc=SimulatedProviderError(QUOTA_PER_DAY_MESSAGE),
    )
    events = _stream(_OPTIMIZE_BODY, lambda: llm)
    errors = [LLMErrorEvent(**d) for e, d in events if e == "error"]
    assert [e.failed_at_node for e in errors] == [expected_node]
    assert errors[0].kind == "rate_limit"


def test_a_429_at_the_explainer_names_the_explainer():
    """The Explainer is the one node whose failure used to become the reply."""
    script = (
        [ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 3, "dependencies": []}]}),
         ToolCall(name="_final", text="drafted")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="done")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Plan: 3 days")]
    )
    # 1-2 planner · 3 modeler · 4-5 scheduler · 6-7 quality_a · 8 explainer
    llm = FailingFakeLLM(
        script,
        fail_from_call=8,
        exc=SimulatedProviderError(QUOTA_PER_DAY_MESSAGE),
    )
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        lambda: llm,
    )

    errors = [LLMErrorEvent(**d) for e, d in events if e == "error"]
    assert [e.failed_at_node for e in errors] == ["explainer"]
    complete = next(d for e, d in events if e == "complete")
    # The turn still delivers the schedule it computed before the model died.
    assert complete["schedule"]["project_duration"] == 3
    assert complete["reply"] == errors[0].message
    _assert_ui_safe(complete["reply"])


def test_per_minute_error_surfaces_after_three_attempts_at_the_route():
    llm = FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=SPRINT_COACH_CALL,
        exc=SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE),
    )
    events = _stream(_OPTIMIZE_BODY, lambda: llm)

    errors = [d for e, d in events if e == "error"]
    assert errors, "a per-minute limit must still be reported once retries run out"
    first = LLMErrorEvent(**errors[0])
    assert first.failed_at_node == "sprint_coach"
    assert first.limit_kind == "per_minute"
    assert first.is_transient is True
    assert first.attempts == MAX_ATTEMPTS == 3
    assert first.retry_after_seconds == 27


def test_rate_limited_turn_still_reaches_the_approval_gate():
    """A1 must not trade the approval gate away for an error message: the
    deterministic fallbacks still run, so the user gets both."""
    llm = FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=SPRINT_COACH_CALL,
        fail_through_call=SPRINT_COACH_CALL,
        exc=SimulatedProviderError(QUOTA_PER_DAY_MESSAGE),
    )
    events = _stream(_OPTIMIZE_BODY, lambda: llm)

    kinds = [e for e, _ in events]
    assert "error" in kinds and "awaiting_approval" in kinds
    awaiting = next(d for e, d in events if e == "awaiting_approval")
    assert awaiting["proposals"]


def test_no_provider_text_reaches_any_client_facing_field():
    """Sweep every frame of a fully rate-limited turn for leaked diagnostics."""
    llm = FailingFakeLLM(
        list(_OPTIMIZE_SCRIPT),
        fail_from_call=1,
        exc=SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE),
    )
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        lambda: llm,
    )

    for event, data in events:
        if event == "artifact" and data["artifact"]["kind"] not in ("Error", "Reply", "Message"):
            continue
        _assert_ui_safe(json.dumps(data))


def test_missing_api_key_produces_a_typed_auth_error_event():
    from agents.llm import GeminiLLM

    def factory():
        return GeminiLLM()

    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        factory,
    )

    # The turn dies at the first node: the phase it entered, then the error.
    assert [e for e, _ in events] == ["phase", "error"]
    event = LLMErrorEvent(**next(d for e, d in events if e == "error"))
    assert event.kind == "auth"
    assert event.is_transient is False
    assert event.failed_at_node == "planner"
    _assert_ui_safe(event.message)


def test_non_model_defects_are_reported_without_leaking_the_exception():
    def factory():
        raise ZeroDivisionError("division by zero in some node")

    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        factory,
    )
    event = LLMErrorEvent(**next(d for e, d in events if e == "error"))
    assert event.kind == "unknown"
    assert "division by zero" not in event.message
    _assert_ui_safe(event.message)


def test_healthy_turn_emits_no_error_event():
    """The typed error path must be inert on a normal turn."""
    script = (
        [ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 3, "dependencies": []}]}),
         ToolCall(name="_final", text="drafted")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="done")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Plan: 3 days")]
    )
    llm = FakeLLM(script=script)
    events = _stream(
        {"message": "plan a simple project", "history": [], "current_tasks": []},
        lambda: llm,
    )
    assert "error" not in [e for e, _ in events]
    complete = next(d for e, d in events if e == "complete")
    assert "Plan: 3 days" in complete["reply"]


def test_gemini_llm_refuses_to_construct_without_a_key(monkeypatch):
    from agents.llm import GeminiLLM

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(LLMAuthError):
        GeminiLLM()
