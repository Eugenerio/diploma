"""Shared FakeLLM variants for the error-path tests.

Not a test module (no `test_` prefix, so pytest does not collect it). Every
double here is offline: no network, no API key.
"""

from __future__ import annotations

from typing import Optional

from agents.llm import FakeLLM


class SimulatedProviderError(Exception):
    """Stand-in for whatever the Gemini client raises.

    The real client raises `google.api_core.exceptions.ResourceExhausted` (or a
    `ChatGoogleGenerativeAIError` wrapping it). The agent layer must not depend
    on the concrete type — it classifies on status and message — so an
    arbitrary exception carrying a realistic message is the honest double.
    """

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


# Verbatim shape of a Gemini free-tier per-minute 429, minus the project id.
QUOTA_PER_MINUTE_MESSAGE = (
    "429 You exceeded your current quota, please check your plan and billing "
    "details. violations { quota_metric: "
    '"generativelanguage.googleapis.com/generate_content_free_tier_requests" '
    'quota_id: "GenerateRequestsPerMinutePerProjectPerModel-FreeTier" '
    "quota_value: 15 } retry_delay { seconds: 27 }"
)

QUOTA_PER_DAY_MESSAGE = (
    "429 You exceeded your current quota. violations { quota_metric: "
    '"generativelanguage.googleapis.com/generate_content_free_tier_requests" '
    'quota_id: "GenerateRequestsPerDayPerProjectPerModel-FreeTier" '
    "quota_value: 200 }"
)


class FailingFakeLLM(FakeLLM):
    """FakeLLM that raises on the n-th `invoke` and every one after it.

    `fail_from_call` is 1-based and counts invocations across the whole graph
    run, because one FakeLLM instance is shared by every node.
    `fail_through_call` (inclusive) bounds the failure window; the default None
    means "and every call after it".
    """

    def __init__(
        self,
        script,
        *,
        fail_from_call: int,
        exc: Exception,
        fail_through_call: Optional[int] = None,
    ):
        super().__init__(script)
        self._fail_from_call = fail_from_call
        self._fail_through_call = fail_through_call
        self._exc = exc
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        within = self.calls >= self._fail_from_call and (
            self._fail_through_call is None or self.calls <= self._fail_through_call
        )
        if within:
            raise self._exc
        return super().invoke(messages)


class AlwaysFailingLLM:
    """Raises on every `invoke`, counting attempts. Used to pin retry counts."""

    def __init__(self, exc: Exception):
        self._exc = exc
        self.calls = 0

    def bind_tools(self, tool_specs):
        pass

    def invoke(self, messages):
        self.calls += 1
        raise self._exc


class RecordingSleeper:
    """Captures the backoff schedule instead of sleeping through it."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)

    @property
    def total(self) -> float:
        return sum(self.delays)
