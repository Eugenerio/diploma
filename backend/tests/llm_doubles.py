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


def usage_metadata(
    *,
    input_tokens: int,
    output_tokens: int,
    reasoning: Optional[int] = None,
    cache_read: Optional[int] = None,
) -> dict:
    """A langchain `UsageMetadata` dict shaped exactly as the installed SDK
    produces it (langchain-core 1.2 / langchain-google-genai 4.2).

    Mirrors the real mapping: the wrapper folds Gemini's `thoughts_token_count`
    INTO `output_tokens` and also reports it under
    `output_token_details["reasoning"]`, so a caller asking for 100 output and
    30 reasoning gets output_tokens=100 of which 30 are reasoning — not 130.
    """
    out: dict = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }
    if reasoning is not None:
        out["output_token_details"] = {"reasoning": reasoning}
    if cache_read is not None:
        out["input_token_details"] = {"cache_read": cache_read}
    return out


class UsageFakeLLM(FakeLLM):
    """FakeLLM that attaches usage metadata to each scripted response.

    `usages` is consumed in step with the script; `None` in that list means the
    provider returned no usage metadata for that call, which must stay
    distinguishable from a measured zero.
    """

    def __init__(self, script, usages, *, model: Optional[str] = "gemini-test-1.0"):
        super().__init__(script)
        self._usages = list(usages)
        self._model = model
        self.calls = 0

    def invoke(self, messages):
        message = super().invoke(messages)
        index = self.calls
        self.calls += 1
        if index < len(self._usages) and self._usages[index] is not None:
            message.usage_metadata = self._usages[index]
        if self._model:
            message.response_metadata = {
                **(getattr(message, "response_metadata", None) or {}),
                "model_name": self._model,
            }
        return message


class FlakyUsageLLM(UsageFakeLLM):
    """Raises on the first `fail_times` calls, then answers with usage.

    Used to check that a retried call is recorded ONCE, with the usage of the
    attempts that actually reached the provider.
    """

    def __init__(self, script, usages, *, exc: Exception, fail_times: int = 1, **kw):
        super().__init__(script, usages, **kw)
        self._exc = exc
        self._fail_times = fail_times
        self.attempts = 0

    def invoke(self, messages):
        self.attempts += 1
        if self.attempts <= self._fail_times:
            raise self._exc
        return super().invoke(messages)
