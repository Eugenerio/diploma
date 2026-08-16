"""LangGraph state machine for the 5-agent project-scheduling pipeline.

Topology (post P3-T7: Quality-B + bounded one-round debate):

    planner → modeler → scheduler → quality_a → sprint_coach → quality_b
                                                                      │
                                              conditional:            │
                                        has HIGH concern AND rounds<1 → coach_revise → quality_b
                                        has proposals (and no HIGH or rounds≥1) → await_approval
                                        else → explainer → summarize_memory → persist_memory → END

    await_approval → apply_edits → scheduler → quality_a → sprint_coach → quality_b
                                               (sprint_coach short-circuits post-approval)
                                               (quality_b → explainer, no HIGH concerns)

Checkpointer: PostgresSaver (Neon) when DATABASE_URL is configured, otherwise
MemorySaver (in-process). A single module-level instance is reused across
/stream and /resume HTTP requests, keyed by thread_id so the HTTP handler can
resume the right paused graph.

The Postgres backing matters in deployment: /stream pauses the graph at
`await_approval` and /resume continues it in a *separate* HTTP request, which
on any multi-instance or restart-prone host may not be the same process.
In-process state cannot survive that; a checkpoint row can.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import StateGraph, END, START
from langgraph.types import interrupt

from agents.apply_edits import apply_edits_node
from agents.explainer import explainer_node
from agents.llm import GeminiLLM, LLMError, LLMProtocol, current_node
from agents.modeler import modeler_node
from agents.planner import planner_node
from agents.quality import quality_node
from agents.scheduler import scheduler_node
from agents.sprint_coach import sprint_coach_node
from agents.state import AgentState
from agents.persistor import persist_memory_node
from agents.summarizer import summarize_memory_node
from core import db
from core.models import Decision, PhaseEvent


# ---------------------------------------------------------------------------
# User-facing phases
# ---------------------------------------------------------------------------
#
# The twelve nodes collapse onto seven phases. The user has no use for
# `quality_a` vs `quality_b`, or for the memory-housekeeping tail, so those are
# folded into the phase whose work they belong to. `apply_edits` is grouped with
# `scheduling` because its only observable effect is that the schedule is
# recomputed from the accepted proposals.

NODE_PHASES: dict[str, str] = {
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

PHASE_LABELS: dict[str, str] = {
    "planning":          "Drafting the work breakdown",
    "modelling":         "Choosing the scheduling model",
    "scheduling":        "Computing the schedule",
    "auditing":          "Checking risks",
    "proposing":         "Preparing improvement proposals",
    "awaiting_approval": "Awaiting your approval",
    "done":              "Writing the answer",
}

# `awaiting_approval` is deliberately NOT terminal: the turn is paused, not
# over, and the UI must keep that state on screen rather than clearing it.
TERMINAL_PHASES: frozenset[str] = frozenset({"done"})


def phase_event_for(node: str) -> Optional[PhaseEvent]:
    """The PhaseEvent for entering `node`, or None for an unmapped node.

    Unmapped nodes return None rather than a guess, so adding a node to the
    graph without deciding what the user should be told is visible in the
    wiring test instead of silently mislabelled.
    """
    phase = NODE_PHASES.get(node)
    if phase is None:
        return None
    return PhaseEvent(
        phase=phase,                     # type: ignore[arg-type]
        node=node,
        label=PHASE_LABELS[phase],
        is_terminal=phase in TERMINAL_PHASES,
    )


# Every pydantic model from core.models that can end up inside checkpointed
# state. Passed to the checkpointer's serializer so langgraph's jsonplus
# deserializer recognizes them instead of emitting "unregistered type"
# warnings (blocked in future langgraph versions).
_ALLOWED_CHECKPOINT_MODELS: tuple[tuple[str, str], ...] = (
    ("core.models", "Person"),
    ("core.models", "Task"),
    ("core.models", "ScheduledTask"),
    ("core.models", "ScheduleResult"),
    ("core.models", "CrashResult"),
    ("core.models", "Risk"),
    ("core.models", "TaskMutation"),
    ("core.models", "ImpactStats"),
    ("core.models", "ScheduleDiff"),
    ("core.models", "Proposal"),
    ("core.models", "PertEstimate"),
    ("core.models", "ModelSelection"),
    ("core.models", "StochasticResult"),
    ("core.models", "Decision"),
    ("core.models", "ChatMessage"),
    ("core.models", "Concern"),
    ("core.models", "Rebuttal"),
    ("core.blackboard", "Artifact"),
    ("core.memory", "WorkingMemory"),
    ("core.memory", "Constraint"),
    ("core.memory", "Preference"),
    ("core.memory", "DecisionRecord"),
    ("core.memory", "OpenQuestion"),
)


def _make_serde() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=list(_ALLOWED_CHECKPOINT_MODELS))


# ---------------------------------------------------------------------------
# Node adapters that inject the LLM
# ---------------------------------------------------------------------------

def _wrap_llm_node(fn, llm_factory, node_name: Optional[str] = None):
    """Adapt a node to the graph, injecting a fresh LLM.

    `llm_factory()` runs here, *outside* `call_agent`'s error handling, so a
    missing API key surfaces as an `LLMAuthError` escaping the node. Stamp the
    node name on it while we still know it — routes/chat.py needs it for the
    typed error event's `failed_at_node`.
    """
    def node(state: AgentState):
        # Publish the node name so the LLM layer can stamp it onto usage
        # records without every agent signature having to carry it.
        token = current_node.set(node_name or fn.__name__)
        try:
            return fn(state, llm=llm_factory())
        except LLMError as err:
            if not err.node:
                err.node = node_name or fn.__name__
            raise
        finally:
            current_node.reset(token)
    node.__name__ = fn.__name__
    return node


def _await_approval_node(state: AgentState) -> dict[str, Any]:
    """Pause the graph until the user posts approval decisions.

    The interrupt payload is intentionally empty: routes/chat.py rebuilds the
    awaiting_approval event from the checkpoint snapshot, and the approvals
    arrive via the resume value."""
    payload = interrupt({})
    approvals_raw = (payload or {}).get("approvals") or []
    approvals = [
        a if isinstance(a, Decision) else Decision(**a) for a in approvals_raw
    ]
    return {"approvals": approvals}


# ---------------------------------------------------------------------------
# Conditional routing
# ---------------------------------------------------------------------------

def _graph_entry(state: AgentState) -> str:
    if state.get("memory_recall_intent"):
        return "explainer"
    if state.get("qa_intent") and state.get("schedule"):
        return "explainer"
    return "planner"


def _after_quality_b(state: AgentState) -> str:
    """After Quality-B: debate round, approval, or terminal Explainer?"""
    concerns = state.get("concerns") or []
    has_high = any(getattr(c, "severity", None) == "high" for c in concerns)
    rounds = state.get("debate_rounds", 0) or 0
    if has_high and rounds < 1:
        return "coach_revise"
    if state.get("proposals"):
        return "await_approval"
    return "explainer"


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

_shared_checkpointer: Optional[BaseCheckpointSaver] = None


def get_shared_checkpointer() -> BaseCheckpointSaver:
    """Single shared store used across /stream and /resume.

    Postgres when core.db holds a pool (production), in-process otherwise
    (tests and local dev without DATABASE_URL).
    """
    global _shared_checkpointer
    if _shared_checkpointer is None:
        if db.has_pool():
            saver = PostgresSaver(db.get_pool(), serde=_make_serde())
            saver.setup()  # idempotent: creates langgraph's checkpoint tables
            _shared_checkpointer = saver
        else:
            _shared_checkpointer = MemorySaver(serde=_make_serde())
    return _shared_checkpointer


def make_memory_checkpointer() -> MemorySaver:
    """A fresh in-process checkpointer using the project's serializer.

    Plain `MemorySaver()` round-trips our Pydantic models as "unregistered
    types" and warns about it on every read, which is noise in a CLI tool.
    """
    return MemorySaver(serde=_make_serde())


def reset_shared_checkpointer() -> None:
    """Drop the cached instance so the next call re-reads the backend choice."""
    global _shared_checkpointer
    _shared_checkpointer = None


def build_graph(
    *,
    llm_factory: Callable[[], LLMProtocol] = lambda: GeminiLLM(),
    existing_checkpointer: Optional[MemorySaver] = None,
    checkpointer_cls: Optional[Callable[[], MemorySaver]] = None,
    use_shared_checkpointer: bool = False,
    node_wrapper: Optional[Callable[[str, Callable], Callable]] = None,
):
    """Build and compile the graph.

    llm_factory: function returning a (possibly fresh) LLM for each node call.
                 For Gemini we make one per node call (cheap); for FakeLLM tests
                 we pass a lambda capturing a shared scripted FakeLLM.

    node_wrapper: optional `(node_name, node_callable) -> node_callable` applied
                 to every node as it is registered. Used by
                 evaluation/trace_export.py to observe which state fields each
                 node reads and writes, so the thesis's session trace is
                 generated from the running graph rather than written by hand.
                 Must return something callable with the same signature.

    Checkpointer resolution order:
      1. existing_checkpointer (explicitly provided)
      2. checkpointer_cls() (factory provided)
      3. get_shared_checkpointer() (if use_shared_checkpointer=True)
      4. None (default — no persistence; used for synchronous test runs)
    """
    graph = StateGraph(AgentState)

    def add_node(name: str, fn: Callable) -> None:
        graph.add_node(name, node_wrapper(name, fn) if node_wrapper else fn)

    # --- Node registrations ---

    add_node("planner", _wrap_llm_node(planner_node, llm_factory, "planner"))
    add_node("modeler", _wrap_llm_node(modeler_node, llm_factory, "modeler"))
    add_node("scheduler", _wrap_llm_node(scheduler_node, llm_factory, "scheduler"))

    # Phase A — risk rules on the schedule (renamed from "risk")
    add_node("quality_a", _wrap_llm_node(
        lambda s, llm=None: quality_node(s, llm=llm, mode="risk"),
        llm_factory,
        "quality_a",
    ))

    # Sprint Coach: propose mode (default)
    add_node("sprint_coach",
             _wrap_llm_node(sprint_coach_node, llm_factory, "sprint_coach"))

    # Phase B — critique proposals (deterministic, no LLM)
    add_node("quality_b", lambda s: quality_node(s, mode="critique"))

    # coach_revise — pure (no LLM), increments debate_rounds to 1
    def _coach_revise_node(state: AgentState) -> dict[str, Any]:
        result = sprint_coach_node(state, mode="revise")
        result["debate_rounds"] = 1
        return result

    add_node("coach_revise", _coach_revise_node)

    add_node("explainer", _wrap_llm_node(explainer_node, llm_factory, "explainer"))
    add_node("apply_edits", apply_edits_node)  # pure, no LLM
    add_node("await_approval", _await_approval_node)
    add_node("summarize_memory", summarize_memory_node)  # pure, no LLM
    add_node("persist_memory", persist_memory_node)  # pure, no LLM

    # --- Entry ---
    graph.add_conditional_edges(START, _graph_entry, {
        "explainer": "explainer",
        "planner": "planner",
    })

    # --- Straight line: planner → modeler → scheduler ---
    graph.add_edge("planner", "modeler")
    graph.add_edge("modeler", "scheduler")

    # --- Main pipeline: scheduler → quality_a → sprint_coach → quality_b ---
    graph.add_edge("scheduler", "quality_a")
    graph.add_edge("quality_a", "sprint_coach")
    graph.add_edge("sprint_coach", "quality_b")

    # --- Conditional after quality_b ---
    graph.add_conditional_edges("quality_b", _after_quality_b, {
        "coach_revise": "coach_revise",
        "await_approval": "await_approval",
        "explainer": "explainer",
    })

    # --- Debate loop: coach_revise → quality_b (second pass; rounds will be 1) ---
    graph.add_edge("coach_revise", "quality_b")

    # --- Approval branch ---
    graph.add_edge("await_approval", "apply_edits")
    graph.add_edge("apply_edits", "scheduler")  # re-run Scheduler on mutated tasks
    # (scheduler → quality_a → sprint_coach [short-circuits] → quality_b → explainer)

    # --- Terminal ---
    graph.add_edge("explainer", "summarize_memory")
    graph.add_edge("summarize_memory", "persist_memory")
    graph.add_edge("persist_memory", END)

    if existing_checkpointer is not None:
        checkpointer = existing_checkpointer
    elif checkpointer_cls is not None:
        checkpointer = checkpointer_cls()
    elif use_shared_checkpointer:
        checkpointer = get_shared_checkpointer()
    else:
        checkpointer = None

    return graph.compile(checkpointer=checkpointer)
