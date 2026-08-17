"""Append-only typed artifact store — the shared conversational environment.

Every LLM and utility node writes typed Artifact records here. The list is
reduced across parallel LangGraph nodes with `operator.add`, so each node
must return ONLY its newly-posted artifacts (via `drained_new()`). Reads
are cheap: agents grab the latest record of a kind or walk a triggered_by
chain for provenance.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError

log = logging.getLogger(__name__)


class TokenUsage(BaseModel):
    """What one logical model call cost, in tokens.

    "Logical call" matters: a call retried after a rate limit is ONE record
    whose counts are the sum of the attempts that actually reached the
    provider, with `attempts` saying how many that was. Counting the retries
    separately would inflate the totals.

    Field names are taken from the installed SDK, not assumed. langchain-google-
    genai maps Gemini's `usage_metadata` onto langchain's `UsageMetadata`:

        prompt_token_count          -> input_tokens
        candidates_token_count      -> output_tokens  (see below)
        thoughts_token_count        -> output_token_details["reasoning"]
        cached_content_token_count  -> input_token_details["cache_read"]

    **`output_tokens` already includes the reasoning tokens** — the wrapper adds
    `thoughts_token_count` into it. So `reasoning_tokens` is a *subset* of
    `output_tokens`, not an extra amount to add on. Billing follows the same
    convention, which is why it is stored this way rather than "corrected".

    Every count is Optional and stays `None` when the provider reported nothing.
    A missing measurement is never replaced by an estimate or by zero.
    """

    agent: str
    node: Optional[str] = None
    #: The model id the provider says it used, which need not be the one asked
    #: for (an alias can resolve to a dated build).
    model: Optional[str] = None

    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    cached_input_tokens: Optional[int] = None
    total_tokens: Optional[int] = None

    #: "tool_call" when the model asked for tools this round, "final" when it
    #: produced the answer. One agent turn is usually several tool_call rounds
    #: followed by one final.
    round_kind: str = "final"
    duration_ms: int = 0

    #: Characters actually sent and received. These are EXACT measurements of
    #: what crossed the wire, and they are NOT tokens and must never be
    #: converted into tokens — the ratio varies by language, by whitespace and
    #: by tokenizer version. They are here because they are the only size signal
    #: obtainable offline, which is what makes it possible to compare the
    #: *shape* of agents' calls (who ships a large state snapshot) without an
    #: API key. Cost must still come from `input_tokens` / `output_tokens`.
    prompt_chars: Optional[int] = None
    completion_chars: Optional[int] = None

    #: Money for this call, from backend/pricing.json. None — never 0.0 — when
    #: the model has no configured price or the provider reported no tokens:
    #: "unknown" and "free" are different claims.
    cost: Optional[float] = None
    currency: Optional[str] = None
    #: Provider round-trips folded into this record (>1 only after a retry).
    attempts: int = 1
    #: False when the provider returned no usage metadata at all.
    reported: bool = True


class Artifact(BaseModel):
    """One typed record on the blackboard.

    `triggered_by` is the previous step_id that causally produced this one;
    used by `Blackboard.chain` for provenance display and by the Explainer's
    provenance chain rendering.
    """

    step_id: str
    agent: str
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    triggered_by: Optional[str] = None
    ts: float = Field(default_factory=time.time)
    elapsed_ms: int = 0
    #: Token usage of the model call that produced this artefact, when it was
    #: produced by one. Typed rather than stuffed into `payload` so it crosses
    #: the HTTP boundary with a schema.
    usage: Optional[TokenUsage] = None


def _new_step_id() -> str:
    # 8 hex chars is enough to avoid collisions across parallel nodes,
    # short enough to render in the UI.
    return "s" + uuid.uuid4().hex[:8]


class Blackboard:
    """Wrapper over an existing (reduced) artifact list + a scratch list for new writes.

    Usage inside a node:
        bb = Blackboard(existing=state.get("blackboard", []))
        sid = bb.post("planner", "Draft", {"tasks": ...})
        ...
        return {"blackboard": bb.drained_new(), ...}
    """

    def __init__(self, existing: Optional[list[Any]] = None):
        # LangGraph's checkpointer round-trips Pydantic models as plain dicts;
        # by the time another node reads `state["blackboard"]`, prior-turn
        # items are dict-shaped. Re-hydrate so `.kind`, `.step_id`,
        # `.triggered_by`, and `.payload` lookups in latest/chain/format_chain
        # don't silently fail with AttributeError.
        items: list[Artifact] = []
        for a in existing or []:
            if isinstance(a, Artifact):
                items.append(a)
            elif isinstance(a, dict):
                try:
                    items.append(Artifact(**a))
                except (TypeError, ValidationError):
                    # Skip malformed records rather than crashing a node.
                    log.warning("dropping malformed blackboard artifact: %r", a)
                    continue
        self._existing: list[Artifact] = items
        self._new: list[Artifact] = []

    # -- writes --------------------------------------------------------

    def post(
        self,
        agent: str,
        kind: str,
        payload: dict[str, Any],
        *,
        triggered_by: Optional[str] = None,
        elapsed_ms: int = 0,
        usage: Optional[TokenUsage] = None,
    ) -> str:
        step_id = _new_step_id()
        self._new.append(Artifact(
            step_id=step_id,
            agent=agent,
            kind=kind,
            payload=payload,
            triggered_by=triggered_by,
            elapsed_ms=elapsed_ms,
            usage=usage,
        ))
        return step_id

    def drained_new(self) -> list[Artifact]:
        out = self._new
        self._new = []
        return out

    # -- reads ---------------------------------------------------------

    @property
    def artifacts(self) -> list[Artifact]:
        return self._existing + self._new

    def latest(self, kind: str) -> Optional[Artifact]:
        for a in reversed(self.artifacts):
            if a.kind == kind:
                return a
        return None

    def all(self, kind: str, *, since: Optional[str] = None) -> list[Artifact]:
        """All artifacts of `kind`. With `since=step_id`, returns only those
        posted AFTER that step. If `since` is not found on the blackboard,
        returns `[]` (silent miss — callers pairing `since` with an id from a
        different thread will get nothing rather than everything)."""
        out: list[Artifact] = []
        cursor_passed = since is None
        for a in self.artifacts:
            if not cursor_passed:
                if a.step_id == since:
                    cursor_passed = True
                continue
            if a.kind == kind:
                out.append(a)
        return out

    def chain(self, step_id: str) -> list[Artifact]:
        by_id = {a.step_id: a for a in self.artifacts}
        chain: list[Artifact] = []
        cur: Optional[str] = step_id
        while cur is not None:
            a = by_id.get(cur)
            if a is None:
                break
            chain.append(a)
            cur = a.triggered_by
        return chain

    def format_chain(self, step_id: str) -> str:
        parts: list[str] = []
        for a in self.chain(step_id):
            label = a.kind
            pid = a.payload.get("id") if isinstance(a.payload, dict) else None
            if isinstance(pid, str):
                label = f"{a.kind}:{pid}"
            parts.append(f"{label} ({a.agent})")
        return " ← ".join(parts)

    def metrics(self) -> dict:
        """Aggregate counts + agent set + total elapsed_ms across all artifacts."""
        counts: dict[str, int] = {}
        agents: set[str] = set()
        total_ms = 0
        for a in self.artifacts:
            counts[a.kind] = counts.get(a.kind, 0) + 1
            agents.add(a.agent)
            total_ms += a.elapsed_ms or 0
        return {
            "counts_by_kind": counts,
            "agents_visited": sorted(agents),
            "total_elapsed_ms": total_ms,
            "artifact_count": len(self.artifacts),
        }
