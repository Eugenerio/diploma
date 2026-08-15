"""Gemini LLM wrapper with tool-call scaffolding + a FakeLLM for tests.

`call_agent` drives a tool-call loop and POSTS typed artifacts to a
Blackboard passed in by the caller. The blackboard IS the step stream.

Provider failures are classified into the `LLMError` hierarchy below, retried
when — and only when — a retry can succeed, and reported as a typed
`LLMErrorEvent`. Nothing the provider says reaches the user verbatim.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, List, Literal, Optional, Protocol

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from config import GEMINI_MODEL
from core.blackboard import Blackboard
from core.models import LLMErrorEvent

log = logging.getLogger(__name__)


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)
    # only set when name == "_final"
    text: Optional[str] = None


class LLMProtocol(Protocol):
    """Minimal protocol the agents need. Implemented by both Gemini + FakeLLM."""

    def bind_tools(self, tool_specs: List[dict]) -> None: ...
    def invoke(self, messages: List[BaseMessage]) -> AIMessage: ...


# ---------------------------------------------------------------------------
# Typed provider failures
# ---------------------------------------------------------------------------

class LLMError(Exception):
    """Base class for every model-provider failure we can name.

    `node` is filled in by the caller that knows it (the graph node wrapper),
    because the LLM layer only knows which *agent* it was serving.
    `attempts` records how many times the call was tried before giving up.
    """

    #: whether trying the same call again could plausibly succeed
    is_transient: bool = False

    def __init__(self, message: str = "", *, node: Optional[str] = None):
        super().__init__(message)
        self.node = node
        self.attempts = 1


class LLMRateLimitError(LLMError):
    """HTTP 429 / RESOURCE_EXHAUSTED — the key's request quota is used up."""

    def __init__(
        self,
        message: str = "",
        *,
        retry_after_seconds: Optional[int] = None,
        limit_kind: Literal["per_minute", "per_day", "unknown"] = "unknown",
        quota_value: Optional[int] = None,
        node: Optional[str] = None,
    ):
        super().__init__(message, node=node)
        self.retry_after_seconds = retry_after_seconds
        self.limit_kind = limit_kind
        self.quota_value = quota_value

    @property
    def is_transient(self) -> bool:  # type: ignore[override]
        # A per-minute window clears on its own; a daily one does not, within
        # any timescale the user is willing to wait on this screen.
        return self.limit_kind == "per_minute"


class LLMAuthError(LLMError):
    """Missing or rejected GEMINI_API_KEY. Never clears on retry."""

    is_transient = False


class LLMUnavailableError(LLMError):
    """5xx, timeout or network failure — worth retrying."""

    is_transient = True


# ---------------------------------------------------------------------------
# Exception classification
# ---------------------------------------------------------------------------

_AUTH_MARKERS = (
    "api key", "api_key", "apikey", "google_api_key", "gemini_api_key",
    "unauthenticated", "permission denied", "permission_denied",
    "invalid authentication", "credential",
)
_RATE_MARKERS = (
    "resource_exhausted", "resourceexhausted", "resource has been exhausted",
    "quota", "rate limit", "rate_limit", "ratelimit", "too many requests",
)
_UNAVAILABLE_MARKERS = (
    "internal error", "internal server error", "unavailable", "bad gateway",
    "deadline exceeded", "deadline_exceeded", "timeout", "timed out",
    "connection", "network", "service_unavailable", "overloaded",
)
_PER_MINUTE_MARKERS = (
    "per_minute", "perminute", "per minute", "requests_per_minute",
    "requestsperminute", "/min",
)
_PER_DAY_MARKERS = (
    "per_day", "perday", "per day", "requests_per_day", "requestsperday",
    "daily", "/day",
)

# `retry_delay { seconds: 27 }` (proto text), `"retryDelay": "27s"` (JSON),
# `Retry-After: 27`, `retry after 27 seconds`.
_RETRY_AFTER_PATTERNS = (
    re.compile(r"retry[_\- ]?delay\s*\{?\s*seconds:\s*(\d+)", re.I),
    re.compile(r"retry[_\-]?delay\"?\s*[:=]\s*\"?(\d+)s?", re.I),
    re.compile(r"retry[_\- ]?after\"?\s*[:=]\s*\"?(\d+)", re.I),
    re.compile(r"retry\s+(?:again\s+)?(?:in|after)\s+(\d+)\s*(?:s|sec|seconds)", re.I),
)
_QUOTA_VALUE_RE = re.compile(r"quota[_\- ]?value\"?\s*[:=]\s*\"?(\d+)", re.I)


# Providers prefix the message with the status: "429 You exceeded your quota".
_LEADING_STATUS_RE = re.compile(r"^\s*(\d{3})\b")


def _status_code(exc: BaseException) -> Optional[int]:
    """Best-effort HTTP status extraction across provider client shapes."""
    for attr in ("status_code", "http_status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
        inner = getattr(value, "value", None)
        if isinstance(inner, int):
            return inner
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    match = _LEADING_STATUS_RE.match(str(exc))
    if match:
        code = int(match.group(1))
        if 400 <= code <= 599:
            return code
    return None


def _header_retry_after(exc: BaseException) -> Optional[int]:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is None:
        return None
    try:
        raw = headers.get("retry-after") or headers.get("Retry-After")
    except AttributeError:
        return None
    try:
        return int(float(raw)) if raw is not None else None
    except (TypeError, ValueError):
        return None


def parse_retry_after(text: str, exc: Optional[BaseException] = None) -> Optional[int]:
    """Seconds the provider asked us to wait, or None if it did not say."""
    if exc is not None:
        from_header = _header_retry_after(exc)
        if from_header is not None:
            return max(0, from_header)
        direct = getattr(exc, "retry_after", None)
        if isinstance(direct, (int, float)):
            return max(0, int(direct))
    for pattern in _RETRY_AFTER_PATTERNS:
        match = pattern.search(text)
        if match:
            return max(0, int(match.group(1)))
    return None


def infer_limit_kind(text: str) -> Literal["per_minute", "per_day", "unknown"]:
    lowered = text.lower()
    # Check per-day first: a message naming both windows is reporting the
    # daily one as the blocker (the per-minute name appears in the metric id).
    if any(m in lowered for m in _PER_DAY_MARKERS):
        return "per_day"
    if any(m in lowered for m in _PER_MINUTE_MARKERS):
        return "per_minute"
    return "unknown"


def classify_llm_exception(exc: BaseException) -> LLMError:
    """Map anything the provider client raises onto the typed hierarchy.

    Already-typed errors pass through unchanged so classification is
    idempotent and safe to apply at more than one layer.
    """
    if isinstance(exc, LLMError):
        return exc

    text = f"{type(exc).__name__}: {exc}"
    lowered = text.lower()
    status = _status_code(exc)

    def _rate_limit() -> LLMRateLimitError:
        quota_match = _QUOTA_VALUE_RE.search(text)
        return LLMRateLimitError(
            text,
            retry_after_seconds=parse_retry_after(text, exc),
            limit_kind=infer_limit_kind(text),
            quota_value=int(quota_match.group(1)) if quota_match else None,
        )

    # An explicit status is unambiguous; prefer it over prose matching.
    if status == 429:
        return _rate_limit()
    if status in (401, 403):
        return LLMAuthError(text)
    if status is not None and status >= 500:
        return LLMUnavailableError(text)

    # Fall back to phrase matching, most specific family first.
    if any(m in lowered for m in _RATE_MARKERS):
        return _rate_limit()
    if any(m in lowered for m in _AUTH_MARKERS):
        return LLMAuthError(text)
    if any(m in lowered for m in _UNAVAILABLE_MARKERS):
        return LLMUnavailableError(text)

    return LLMError(text)


# ---------------------------------------------------------------------------
# User-facing messages
# ---------------------------------------------------------------------------

def _plural_attempts(n: int) -> str:
    return "once" if n <= 1 else f"{n} times"


def _reset_phrase(seconds: Optional[int]) -> str:
    if seconds is None:
        return "at the start of the provider's next daily quota window"
    hours, remainder = divmod(max(0, seconds), 3600)
    minutes = remainder // 60
    if hours and minutes:
        return f"in about {hours}h {minutes}m"
    if hours:
        return f"in about {hours}h"
    if minutes:
        return f"in about {minutes} minutes"
    return "in under a minute"


def user_message_for(err: LLMError) -> str:
    """Plain-English explanation. Never contains provider text or class names."""
    if isinstance(err, LLMAuthError):
        return "No valid Gemini API key is configured. See the README for setup."

    if isinstance(err, LLMRateLimitError):
        if err.limit_kind == "per_day":
            return (
                "The daily request limit for this API key has been reached. "
                f"It resets {_reset_phrase(err.retry_after_seconds)}. "
                "You can supply your own key in `.env` — see the README."
            )
        if err.limit_kind == "per_minute":
            quota = (
                f"{err.quota_value} requests per minute"
                if err.quota_value is not None
                else "the per-minute request quota"
            )
            wait = (
                f"about {err.retry_after_seconds}s"
                if err.retry_after_seconds is not None
                else "about a minute"
            )
            return (
                f"The request limit for this API key has been reached ({quota}). "
                f"The system retried automatically {_plural_attempts(err.attempts)} "
                f"and the limit is still in force — please try again in {wait}."
            )
        return (
            "The request limit for this API key has been reached. "
            "Please try again shortly, or supply your own key in `.env` — "
            "see the README."
        )

    if isinstance(err, LLMUnavailableError):
        return (
            "The model service is temporarily unavailable. The system retried "
            f"automatically {_plural_attempts(err.attempts)} without success — "
            "please try again in a moment."
        )

    return "The language model could not be reached. Please try again."


def llm_error_event(err: LLMError, *, node: str) -> LLMErrorEvent:
    """Build the typed event the SSE layer sends and the blackboard stores."""
    if isinstance(err, LLMRateLimitError):
        kind: str = "rate_limit"
        limit_kind: Optional[str] = err.limit_kind
        retry_after = err.retry_after_seconds
    elif isinstance(err, LLMAuthError):
        kind, limit_kind, retry_after = "auth", None, None
    elif isinstance(err, LLMUnavailableError):
        kind, limit_kind, retry_after = "unavailable", None, None
    else:
        kind, limit_kind, retry_after = "unknown", None, None

    return LLMErrorEvent(
        kind=kind,                  # type: ignore[arg-type]
        message=user_message_for(err),
        is_transient=bool(err.is_transient),
        failed_at_node=err.node or node,
        retry_after_seconds=retry_after,
        limit_kind=limit_kind,      # type: ignore[arg-type]
        attempts=err.attempts,
    )


def is_llm_error_payload(payload: Any) -> bool:
    """True for an `Error` artifact payload produced by `llm_error_event`."""
    return (
        isinstance(payload, dict)
        and payload.get("kind") in ("rate_limit", "auth", "unavailable", "unknown")
        and "failed_at_node" in payload
    )


# ---------------------------------------------------------------------------
# Bounded retry with exponential backoff + jitter
# ---------------------------------------------------------------------------

MAX_ATTEMPTS = 3
BASE_DELAY_SECONDS = 2.0
MAX_TOTAL_DELAY_SECONDS = 30.0


def _sleep(seconds: float) -> None:
    """Indirection so tests can suppress real sleeping."""
    time.sleep(seconds)


def _jitter() -> float:
    """Multiplicative jitter in [0, 0.25); patched out in tests."""
    return random.uniform(0.0, 0.25)


def _next_delay(attempt: int, slept: float) -> Optional[float]:
    """Delay before `attempt + 1`, or None when the 30 s budget is spent.

    Purely exponential from `BASE_DELAY_SECONDS`, with jitter so concurrent
    turns do not resynchronise on the same retry instant. The provider's own
    `retry_after` deliberately does *not* drive this: a Gemini per-minute 429
    asks for ~27 s, and honouring that would spend the whole 30 s budget on one
    wait and cost the user an attempt. It is parsed and reported instead, which
    is where a 27-second hint is actually useful to a human.
    """
    remaining = MAX_TOTAL_DELAY_SECONDS - slept
    if remaining <= 0:
        return None
    delay = BASE_DELAY_SECONDS * (2 ** (attempt - 1)) * (1.0 + _jitter())
    return min(delay, remaining)


def invoke_with_retry(
    llm: LLMProtocol,
    conversation: List[BaseMessage],
    *,
    agent: str,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> AIMessage:
    """Call the model, retrying only failures a retry can fix.

    At most `MAX_ATTEMPTS` attempts, exponential backoff from
    `BASE_DELAY_SECONDS` with jitter, and at most `MAX_TOTAL_DELAY_SECONDS` of
    total sleeping. Per-day limits and auth failures are raised on the first
    attempt: neither clears, so retrying only wastes the user's time and the
    remaining quota.

    Always raises `LLMError` (never the provider's own exception type).
    """
    sleep = sleep_fn or _sleep
    slept = 0.0
    attempt = 0

    while True:
        attempt += 1
        try:
            return llm.invoke(conversation)
        except Exception as raw:
            err = classify_llm_exception(raw)
            err.attempts = attempt

            if not err.is_transient or attempt >= MAX_ATTEMPTS:
                raise err from raw

            delay = _next_delay(attempt, slept)
            if delay is None:
                raise err from raw

            log.warning(
                "[%s] model call failed (attempt %d/%d, %s) — retrying in %.1fs",
                agent, attempt, MAX_ATTEMPTS, type(err).__name__, delay,
            )
            sleep(delay)
            slept += delay


# ---------------------------------------------------------------------------
# Real Gemini implementation
# ---------------------------------------------------------------------------

class GeminiLLM:
    def __init__(self, model: str = GEMINI_MODEL, temperature: float = 0.7):
        # Checked before construction so a first run without a key gets the
        # README pointer instead of the client library's env-var advice.
        if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
            raise LLMAuthError("GEMINI_API_KEY / GOOGLE_API_KEY is not set")
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            self._llm = ChatGoogleGenerativeAI(model=model, temperature=temperature)
        except Exception as e:
            raise classify_llm_exception(e) from e

    def bind_tools(self, tool_specs: List[dict]) -> None:
        self._llm = self._llm.bind_tools(tool_specs)

    def invoke(self, messages: List[BaseMessage]) -> AIMessage:
        return self._llm.invoke(messages)


# ---------------------------------------------------------------------------
# FakeLLM for tests
# ---------------------------------------------------------------------------

class FakeLLM:
    def __init__(self, script: List[ToolCall]):
        self._script = list(script)
        self._i = 0

    def bind_tools(self, tool_specs: List[dict]) -> None:
        pass  # ignored

    def invoke(self, messages: List[BaseMessage]) -> AIMessage:
        call = self.next_call()
        if call.name == "_final":
            return AIMessage(content=call.text or "")
        return AIMessage(
            content="",
            tool_calls=[{"id": f"tc-{self._i}", "name": call.name, "args": call.args}],
        )

    def next_call(self) -> ToolCall:
        if self._i >= len(self._script):
            return ToolCall(name="_final", text="(FakeLLM script exhausted)")
        c = self._script[self._i]
        self._i += 1
        return c


# ---------------------------------------------------------------------------
# Agent tool-call loop
# ---------------------------------------------------------------------------

def call_agent(
    *,
    agent: str,
    llm: LLMProtocol,
    system_prompt: str,
    messages: List[BaseMessage],
    tools: dict[str, Callable[..., Any]],
    tool_specs: List[dict],
    blackboard: Blackboard,
    max_rounds: int = 6,
    sleep_fn: Optional[Callable[[float], None]] = None,
) -> tuple[str, dict[str, Any]]:
    """Drive an agent turn: LLM ↔ tools loop until LLM emits a final text.

    Posts to `blackboard`:
      - ToolCall / ToolResult per tool invocation
      - Message on the final text
      - Error on LLM failure, payload = a typed `LLMErrorEvent`

    On a model failure the agent turn ends but the *graph* continues, so
    whatever the deterministic fallbacks can still compute is preserved. The
    typed Error artifact is what `routes/chat.py` turns into an SSE `error`
    frame, and the returned text is the same plain-English message — never the
    provider's own wording.

    Returns (final_text, tool_outputs).
    """
    llm.bind_tools(tool_specs)

    conversation: List[BaseMessage] = [SystemMessage(content=system_prompt)] + list(messages)
    # Gemini rejects requests with no user-visible contents. If the caller
    # only passed us a system prompt (e.g. after an approval resume where the
    # checkpointer lost the user turn), synthesise a nudge so the API call
    # succeeds. The agent prompt already knows what to do.
    if not any(isinstance(m, (HumanMessage, AIMessage)) for m in conversation):
        conversation.append(HumanMessage(content="(continue)"))

    tool_outputs: dict[str, Any] = {}

    for _ in range(max_rounds):
        t0 = time.perf_counter()
        try:
            ai: AIMessage = invoke_with_retry(
                llm, conversation, agent=agent, sleep_fn=sleep_fn,
            )
        except LLMError as err:
            # The provider's own wording is logged, never returned: the user is
            # a project manager, not a Python developer.
            log.error("[%s] model call failed after %d attempt(s): %s",
                      agent, err.attempts, err)
            event = llm_error_event(err, node=agent)
            blackboard.post(agent, "Error", event.model_dump())
            return event.message, tool_outputs

        tool_calls = getattr(ai, "tool_calls", None) or []
        if not tool_calls:
            elapsed = int((time.perf_counter() - t0) * 1000)
            text = _extract_text(ai.content)
            blackboard.post(agent, "Message", {"text": text}, elapsed_ms=elapsed)
            return text, tool_outputs

        conversation.append(ai)
        for tc in tool_calls:
            name = tc["name"]
            args = tc.get("args", {})
            tool_fn = tools.get(name)

            tc_id = blackboard.post(
                agent, "ToolCall", {"tool": name, "args": args},
            )

            if not tool_fn:
                err = (f"unknown tool: {name}. "
                       f"Available tools this turn: {', '.join(sorted(tools))}.")
                blackboard.post(agent, "ToolResult",
                                {"tool": name, "error": err},
                                triggered_by=tc_id)
                conversation.append(ToolMessage(content=err, tool_call_id=tc.get("id", "x")))
                continue

            t1 = time.perf_counter()
            try:
                result = tool_fn(**args)
            except Exception as e:
                log.exception("[%s] tool %s raised", agent, name)
                result = {"error": str(e)}

            tool_outputs[name] = result
            summary = _summarize(result)
            elapsed = int((time.perf_counter() - t1) * 1000)
            blackboard.post(
                agent, "ToolResult",
                {"tool": name, "result": summary},
                triggered_by=tc_id, elapsed_ms=elapsed,
            )

            conversation.append(ToolMessage(
                content=json.dumps(summary, default=str),
                tool_call_id=tc.get("id", "x"),
            ))

    blackboard.post(agent, "Message", {"text": "(max rounds reached)"})
    return "(max rounds reached)", tool_outputs


def _extract_text(content: Any) -> str:
    """Gemini sometimes returns a list of content parts (text + signature /
    reasoning blocks). Flatten to just the user-visible text; never leak the
    raw dict repr into the UI."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for p in content:
            if isinstance(p, dict):
                if p.get("type") == "text":
                    parts.append(str(p.get("text", "")))
            elif isinstance(p, str):
                parts.append(p)
        return " ".join(x for x in parts if x).strip()
    return str(content).strip()


def _summarize(obj: Any) -> dict[str, Any]:
    """Shrink tool result to something LLM + UI can consume cheaply.

    Pydantic models → model_dump(); dicts pass through; anything else gets str()'d.
    Keys prefixed with '_' are stripped (internal-only full objects); noisy
    Gemini signature/reasoning blobs are dropped too.
    """
    if hasattr(obj, "model_dump"):
        d = obj.model_dump()
    elif isinstance(obj, dict):
        d = obj
    elif isinstance(obj, list):
        return {"list_count": len(obj), "sample": [_summarize(x) for x in obj[:3]]}
    else:
        return {"value": str(obj)}
    noisy = {"signature", "thought_signature", "extras", "reasoning_content"}
    return {k: v for k, v in d.items()
            if not str(k).startswith("_") and k not in noisy}
