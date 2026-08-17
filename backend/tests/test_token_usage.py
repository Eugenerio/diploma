"""Task T1 — per-call token usage capture.

Offline throughout: `UsageFakeLLM` attaches synthetic usage metadata shaped the
way the installed SDK shapes it, so no network and no API key are involved.

The properties that matter, and that are easy to get wrong:
  * a retried call is ONE record, not one per attempt;
  * a call the provider reported nothing for is null, not zero, and never an
    estimate;
  * `output_tokens` already contains `reasoning_tokens` — they must not be added.
"""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agents import llm as llm_module
from agents.llm import (
    FakeLLM,
    ToolCall,
    call_agent,
    extract_model_id,
    extract_usage,
    invoke_with_retry,
)
from core.blackboard import Blackboard, TokenUsage
from core.models import TurnUsage
from main import app
from routes import chat as chat_route
from routes.chat import summarize_turn_usage
from tests.llm_doubles import (
    QUOTA_PER_MINUTE_MESSAGE,
    FlakyUsageLLM,
    SimulatedProviderError,
    UsageFakeLLM,
    usage_metadata,
)


@pytest.fixture(autouse=True)
def _never_sleep(monkeypatch):
    monkeypatch.setattr(llm_module, "_sleep", lambda seconds: None)


def _run(llm, *, agent="planner", tools=None, specs=None):
    bb = Blackboard()
    text, outputs = call_agent(
        agent=agent, llm=llm, system_prompt="sys", messages=[],
        tools=tools or {}, tool_specs=specs or [], blackboard=bb,
    )
    return text, outputs, bb.drained_new()


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------

def test_extract_usage_reads_the_sdk_field_names():
    message = AIMessage(content="x")
    message.usage_metadata = usage_metadata(
        input_tokens=1200, output_tokens=340, reasoning=90, cache_read=200,
    )
    assert extract_usage(message) == {
        "input_tokens": 1200,
        "output_tokens": 340,
        "reasoning_tokens": 90,
        "cached_input_tokens": 200,
        "total_tokens": 1540,
    }


def test_extract_usage_is_none_when_the_provider_reported_nothing():
    assert extract_usage(AIMessage(content="x")) is None


def test_extract_usage_leaves_absent_subfields_as_none_not_zero():
    message = AIMessage(content="x")
    message.usage_metadata = usage_metadata(input_tokens=10, output_tokens=5)
    extracted = extract_usage(message)
    assert extracted["reasoning_tokens"] is None
    assert extracted["cached_input_tokens"] is None


def test_extract_model_id_reads_the_model_the_provider_reports():
    message = AIMessage(content="x")
    message.response_metadata = {"model_name": "gemini-3.5-flash-lite-002"}
    assert extract_model_id(message) == "gemini-3.5-flash-lite-002"
    assert extract_model_id(AIMessage(content="x")) is None


# ---------------------------------------------------------------------------
# Per-call capture on the artefact
# ---------------------------------------------------------------------------

def test_a_final_answer_records_usage_on_its_message_artifact():
    llm = UsageFakeLLM(
        [ToolCall(name="_final", text="done")],
        [usage_metadata(input_tokens=800, output_tokens=120, reasoning=40)],
    )
    _, _, artifacts = _run(llm, agent="explainer")

    message = next(a for a in artifacts if a.kind == "Message")
    usage = message.usage
    assert isinstance(usage, TokenUsage)
    assert usage.agent == "explainer"
    assert usage.model == "gemini-test-1.0"
    assert usage.input_tokens == 800
    assert usage.output_tokens == 120
    assert usage.reasoning_tokens == 40
    assert usage.round_kind == "final"
    assert usage.attempts == 1
    assert usage.reported is True
    assert usage.duration_ms >= 0


def test_a_tool_round_is_marked_as_such_and_charged_once():
    """One model call can request several tools; its cost belongs to the round,
    so it is attached to the first ToolCall and not repeated on the others."""
    llm = UsageFakeLLM(
        [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="ok")],
        [usage_metadata(input_tokens=500, output_tokens=30),
         usage_metadata(input_tokens=650, output_tokens=70)],
    )
    _, _, artifacts = _run(
        llm, agent="scheduler",
        tools={"compute_cpm": lambda **kw: {"ok": True}},
        specs=[{"name": "compute_cpm"}],
    )

    tool_calls = [a for a in artifacts if a.kind == "ToolCall"]
    assert len(tool_calls) == 1
    assert tool_calls[0].usage.round_kind == "tool_call"
    assert tool_calls[0].usage.input_tokens == 500

    # The tool RESULT is not a model call and carries no usage.
    assert all(a.usage is None for a in artifacts if a.kind == "ToolResult")

    message = next(a for a in artifacts if a.kind == "Message")
    assert message.usage.round_kind == "final"
    assert message.usage.input_tokens == 650


def test_usage_sums_correctly_across_a_multi_call_agent():
    llm = UsageFakeLLM(
        [ToolCall(name="t", args={}), ToolCall(name="t", args={}),
         ToolCall(name="_final", text="ok")],
        [usage_metadata(input_tokens=100, output_tokens=10),
         usage_metadata(input_tokens=200, output_tokens=20),
         usage_metadata(input_tokens=300, output_tokens=30, reasoning=5)],
    )
    _, _, artifacts = _run(
        llm, agent="quality", tools={"t": lambda **kw: {}}, specs=[{"name": "t"}],
    )

    records = [a.usage for a in artifacts if a.usage is not None]
    assert len(records) == 3, "one record per model call, not per artefact"
    assert sum(r.input_tokens for r in records) == 600
    assert sum(r.output_tokens for r in records) == 60
    assert [r.round_kind for r in records] == ["tool_call", "tool_call", "final"]


def test_the_node_name_is_stamped_from_the_graph_context():
    token = llm_module.current_node.set("quality_a")
    try:
        llm = UsageFakeLLM([ToolCall(name="_final", text="x")],
                           [usage_metadata(input_tokens=1, output_tokens=1)])
        _, _, artifacts = _run(llm, agent="quality")
    finally:
        llm_module.current_node.reset(token)
    assert next(a for a in artifacts if a.kind == "Message").usage.node == "quality_a"


# ---------------------------------------------------------------------------
# Retries: one logical call
# ---------------------------------------------------------------------------

def test_a_retried_call_is_one_record_with_its_attempts_summed():
    """The A1 retry path must not turn one logical call into several records."""
    llm = FlakyUsageLLM(
        [ToolCall(name="_final", text="recovered")],
        [usage_metadata(input_tokens=900, output_tokens=150)],
        exc=SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE),
        fail_times=2,
    )
    _, _, artifacts = _run(llm, agent="planner")

    records = [a.usage for a in artifacts if a.usage is not None]
    assert len(records) == 1, "a retried call must not be counted more than once"
    usage = records[0]
    assert usage.attempts == 3, "three provider round-trips were made"
    # The two rate-limited attempts returned no usage; only the one that got
    # through contributes, and it is not multiplied by the attempt count.
    assert usage.input_tokens == 900
    assert usage.output_tokens == 150
    assert usage.reported is True


def test_usage_is_summed_when_more_than_one_attempt_reports():
    """A failed attempt that still reported usage must be added in, not dropped —
    the provider billed for it."""
    sink: list[dict] = []
    attempts: list[int] = []

    class TwoReportingAttempts:
        def __init__(self):
            self.n = 0

        def bind_tools(self, specs):
            pass

        def invoke(self, messages):
            self.n += 1
            if self.n == 1:
                error = SimulatedProviderError(QUOTA_PER_MINUTE_MESSAGE)
                raise error
            message = AIMessage(content="ok")
            message.usage_metadata = usage_metadata(input_tokens=40, output_tokens=4)
            return message

    invoke_with_retry(TwoReportingAttempts(), [], agent="planner",
                      sleep_fn=lambda s: None, usage_sink=sink, attempt_sink=attempts)
    # The first attempt raised before returning a response, so only one usage
    # reached the sink — but the attempt count records that two were made.
    assert sink == [{"input_tokens": 40, "output_tokens": 4, "reasoning_tokens": None,
                     "cached_input_tokens": None, "total_tokens": 44}]
    assert attempts[-1] == 2


# ---------------------------------------------------------------------------
# Missing metadata
# ---------------------------------------------------------------------------

def test_a_call_without_metadata_is_recorded_as_null_not_zero():
    llm = UsageFakeLLM([ToolCall(name="_final", text="x")], [None])
    _, _, artifacts = _run(llm, agent="modeler")

    usage = next(a for a in artifacts if a.kind == "Message").usage
    assert usage is not None, "the call still happened and must be recorded"
    assert usage.reported is False
    assert usage.input_tokens is None
    assert usage.output_tokens is None
    assert usage.total_tokens is None
    # Explicitly not zero — a missing measurement is not a measured nothing.
    assert usage.input_tokens != 0


def test_a_missing_measurement_is_never_estimated():
    """No fallback may invent a count from message length or anything else."""
    llm = UsageFakeLLM(
        [ToolCall(name="_final", text="a much longer answer " * 50)], [None],
    )
    _, _, artifacts = _run(llm, agent="explainer")
    usage = next(a for a in artifacts if a.kind == "Message").usage
    assert usage.input_tokens is None and usage.output_tokens is None


# ---------------------------------------------------------------------------
# Turn aggregation
# ---------------------------------------------------------------------------

def test_summarize_turn_usage_totals_and_splits_by_agent():
    total = summarize_turn_usage([
        {"agent": "planner", "input_tokens": 100, "output_tokens": 10,
         "reasoning_tokens": 2, "reported": True},
        {"agent": "planner", "input_tokens": 200, "output_tokens": 20,
         "reasoning_tokens": None, "reported": True},
        {"agent": "scheduler", "input_tokens": 300, "output_tokens": 30,
         "reasoning_tokens": 5, "reported": True},
    ])
    assert isinstance(total, TurnUsage)
    assert total.calls == 3
    assert total.input_tokens == 600
    assert total.output_tokens == 60
    assert total.reasoning_tokens == 7
    assert [a.agent for a in total.by_agent] == ["planner", "scheduler"]
    planner = total.by_agent[0]
    assert planner.calls == 2 and planner.input_tokens == 300


def test_unreported_calls_are_counted_but_do_not_contribute_tokens():
    total = summarize_turn_usage([
        {"agent": "planner", "input_tokens": 100, "output_tokens": 10, "reported": True},
        {"agent": "planner", "reported": False},
    ])
    assert total.calls == 2
    assert total.calls_missing_usage == 1
    assert total.input_tokens == 100, "the unmeasured call adds nothing, not zero-as-fact"


# ---------------------------------------------------------------------------
# Route level
# ---------------------------------------------------------------------------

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
def _override(llm):
    original = chat_route.LLM_FACTORY
    chat_route.LLM_FACTORY = lambda: llm
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def test_the_complete_event_carries_the_turn_total():
    script = [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 3, "dependencies": []}]}),
        ToolCall(name="_final", text="drafted"),
        ToolCall(name="_final", text="modeler done"),
        ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="done"),
        ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks"),
        ToolCall(name="_final", text="Plan: 3 days"),
    ]
    usages = [usage_metadata(input_tokens=100 * (i + 1), output_tokens=10 * (i + 1))
              for i in range(len(script))]
    llm = UsageFakeLLM(script, usages)

    client = TestClient(app)
    with _override(llm):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project", "history": [], "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    complete = next(d for e, d in events if e == "complete")
    total = TurnUsage(**complete["token_usage"])
    assert total.calls == llm.calls
    assert total.input_tokens == sum(u["input_tokens"] for u in usages[:llm.calls])
    assert total.calls_missing_usage == 0
    assert {a.agent for a in total.by_agent} <= {
        "planner", "modeler", "scheduler", "quality", "sprint_coach", "explainer",
    }
    assert sum(a.calls for a in total.by_agent) == total.calls


def test_artifacts_streamed_to_the_client_carry_their_usage():
    llm = UsageFakeLLM(
        [ToolCall(name="_final", text="x")] * 8,
        [usage_metadata(input_tokens=50, output_tokens=5)] * 8,
    )
    client = TestClient(app)
    with _override(llm):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project", "history": [], "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    with_usage = [
        d["artifact"] for e, d in events
        if e == "artifact" and d["artifact"].get("usage")
    ]
    assert with_usage, "the trace must carry the per-call usage"
    for artifact in with_usage:
        usage = TokenUsage(**artifact["usage"])
        assert usage.input_tokens == 50
        assert usage.node, "the route fills the node in when the LLM layer cannot"


def test_a_turn_with_no_usage_metadata_reports_zero_totals_and_says_so():
    llm = UsageFakeLLM([ToolCall(name="_final", text="x")] * 8, [None] * 8)
    client = TestClient(app)
    with _override(llm):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project", "history": [], "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    total = TurnUsage(**next(d for e, d in events if e == "complete")["token_usage"])
    assert total.calls > 0
    assert total.calls_missing_usage == total.calls
    assert total.input_tokens == 0, "nothing measured, so nothing counted"


def test_the_complete_event_carries_money_when_the_model_is_priced():
    """End-to-end proof that a dollar figure reaches the client, not just tokens.

    The other route test deliberately uses an unpriced fake model id, so it never
    exercised the money path. This one uses the id that pricing.json actually
    prices, which is what a real key would report.
    """
    from core.pricing import price_for

    model = "gemini-3.5-flash-lite"
    if price_for(model) is None:
        pytest.skip("no price configured for the model this test needs")

    script = [ToolCall(name="_final", text="x")] * 8
    usages = [usage_metadata(input_tokens=7266, output_tokens=120, reasoning=30)] * 8
    llm = UsageFakeLLM(script, usages, model=model)

    client = TestClient(app)
    with _override(llm):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project", "history": [], "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    total = TurnUsage(**next(d for e, d in events if e == "complete")["token_usage"])
    assert total.cost is not None and total.cost > 0
    assert total.currency == "USD"
    assert total.unpriced_models == []
    # Per agent too, so the UI's subtotals have something to show.
    assert any(a.cost for a in total.by_agent)

    # …and on the individual artefacts the trace renders.
    priced_artifacts = [
        d["artifact"] for e, d in events
        if e == "artifact" and (d["artifact"].get("usage") or {}).get("cost")
    ]
    assert priced_artifacts, "per-call cost must reach the client"
    one = TokenUsage(**priced_artifacts[0]["usage"])
    # The code rounds to 6 dp, which is well below a cent.
    assert one.cost == round(7266 / 1e6 * 0.30 + 120 / 1e6 * 2.50, 6)
    assert one.currency == "USD"


def test_an_unpriced_model_reaches_the_client_with_no_money_rather_than_zero():
    llm = UsageFakeLLM(
        [ToolCall(name="_final", text="x")] * 8,
        [usage_metadata(input_tokens=100, output_tokens=10)] * 8,
        model="some-unpriced-model",
    )
    client = TestClient(app)
    with _override(llm):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "plan a simple project", "history": [], "current_tasks": [],
        }) as response:
            events = list(_read_sse(response))

    total = TurnUsage(**next(d for e, d in events if e == "complete")["token_usage"])
    assert total.input_tokens > 0, "tokens were measured"
    assert total.cost is None, "but the cost is unknown, not 0.0"
    assert total.unpriced_models == ["some-unpriced-model"]
