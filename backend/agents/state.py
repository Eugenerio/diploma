"""LangGraph AgentState definition + initial-state builder.

AgentState is the single mutable context passed between graph nodes. Fields
are grouped by agent role: inputs, timeline, Planner output, Scheduler output,
Risk output, Sprint Coach output, final reply.
"""

import logging
import operator
from typing import Annotated, Optional
from typing_extensions import TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph.message import add_messages

from core.blackboard import Artifact
from core.memory import WorkingMemory
from core.models import (
    ChatMessage, Concern, CrashResult, Decision, ModelSelection, Person, Proposal,
    Rebuttal, Risk, ScheduleResult, StochasticResult, Task,
)

log = logging.getLogger(__name__)


def latest_budget(memory: Optional[WorkingMemory]) -> tuple[float, str]:
    """Most recent budget constraint as (amount, currency); (0.0, "") if none.

    Shared by Scheduler, Sprint Coach and Modeler so the "what budget did
    the user commit?" lookup can't drift between agents. Currency is whatever
    the user stated ("PLN", "EUR", …) — prompt fill sites must not assume one.
    """
    if memory is None:
        return 0.0, ""
    for c in reversed(memory.constraints):
        if c.kind == "budget":
            amt = c.value.get("amount") if isinstance(c.value, dict) else None
            if isinstance(amt, (int, float)):
                return float(amt), str(c.value.get("currency") or "")
    return 0.0, ""


def latest_budget_amount(memory: Optional[WorkingMemory]) -> float:
    """Most recent budget constraint amount, or 0.0 if none."""
    return latest_budget(memory)[0]


def format_budget(amount: float, currency: str, zero_text: str) -> str:
    """Render a budget for prompt interpolation without inventing a currency."""
    if amount <= 0:
        return zero_text
    return f"{int(amount):,} {currency}".rstrip()


# Action-verbs / explicit phrasing that imply "do this NOW". Generic nouns
# like 'budget' or 'crash' alone trigger false positives ("our budget is X"
# or "we prefer parallelizing over crashing" are constraint statements,
# NOT optimization requests). Each entry is a substring that must appear
# as written; phrases beat single nouns for precision.
OPTIMIZE_PHRASES = (
    "shorten", "speed up", "make it faster", "make this faster",
    "crash a", "crash the", "crash it", "crash some",
    "optimize", "optimise", "compress", "tighten", "fast-track",
    "propose edits", "propose changes", "suggest edits", "suggest changes",
    "propose alternatives", "suggest alternatives", "show alternatives",
    "give alternatives",
    "reduce the duration", "reduce duration",
    # Polish imperatives
    "skróć", "skroć", "przyspiesz", "zoptymalizuj",
)

QA_INTENT_KEYWORDS = {"why", "what if", "explain", "critical path", "slack"}
MEMORY_RECALL_PHRASES = (
    "what did we decide",
    "what did i decide",
    "what did you remember",
    "what do you remember",
    "last time",
    "previously",
    "from before",
    "did we decide",
    "did i decide",
    "remember about",
)


def _detect_optimize_intent(message: str) -> bool:
    low = (message or "").lower()
    return any(p in low for p in OPTIMIZE_PHRASES)


def _detect_qa_intent(message: str, current_tasks: list) -> bool:
    if not current_tasks:
        return False
    low = (message or "").lower()
    return any(kw in low for kw in QA_INTENT_KEYWORDS)


def _detect_memory_recall_intent(message: str) -> bool:
    low = (message or "").lower()
    return any(phrase in low for phrase in MEMORY_RECALL_PHRASES)


class AgentState(TypedDict, total=False):
    # Inputs
    messages: Annotated[list[BaseMessage], add_messages]
    input: str
    current_tasks: list[Task]
    resource_capacities: Optional[dict[str, int]]
    people: Optional[list[Person]]
    optimize_intent: bool
    qa_intent: bool
    memory_recall_intent: bool
    brief_id: Optional[str]
    user_key: Optional[str]

    # Blackboard — append-only typed record stream; reducer = list concat.
    # Nodes return ONLY newly-posted artifacts via bb.drained_new().
    blackboard: Annotated[list[Artifact], operator.add]

    # Working memory — thread-scoped typed store; last-writer-wins reducer
    # (replace, not concat — updates are whole-object).
    memory: WorkingMemory

    # Planner output
    draft_tasks: Optional[list[Task]]

    # Modeler output
    model_selection: Optional[ModelSelection]

    # Scheduler output
    schedule_pre_edit: Optional[ScheduleResult]
    schedule: Optional[ScheduleResult]
    crash_result: Optional[CrashResult]
    sprint_breakdown: Optional[list[dict]]
    stochastic_result: Optional[StochasticResult]

    # Risk output
    risks: list[Risk]
    # Quality's own prose summary of the risks — the Explainer quotes this
    # verbatim instead of re-deriving its own version.
    quality_summary: Optional[str]

    # Sprint Coach + approval lifecycle
    proposals: list[Proposal]
    concerns: list[Concern]
    rebuttals: list[Rebuttal]
    debate_rounds: int
    approvals: Optional[list[Decision]]
    applied_proposals: list[str]
    rejected_proposals: list[str]

    # Final
    reply: str


def new_initial_state(
    *,
    message: str,
    history: Optional[list[ChatMessage]] = None,
    current_tasks: Optional[list[Task]] = None,
    schedule: Optional[ScheduleResult] = None,
    resource_capacities: Optional[dict[str, int]] = None,
    people: Optional[list[Person]] = None,
    brief_id: Optional[str] = None,
    user_key: Optional[str] = None,
    memory: Optional[WorkingMemory] = None,
) -> AgentState:
    from core import persistence as _persistence

    lc_messages: list[BaseMessage] = []
    for m in history or []:
        if m.role == "user":
            lc_messages.append(HumanMessage(content=m.content))
        else:
            lc_messages.append(AIMessage(content=m.content))
    lc_messages.append(HumanMessage(content=message))

    if memory is None and user_key:
        try:
            inherited = _persistence.load_preferences(user_key)
        except Exception:
            log.warning("failed to load preferences for %s", user_key, exc_info=True)
            inherited = []
        memory = WorkingMemory(preferences=inherited)

    state = AgentState(
        messages=lc_messages,
        input=message,
        current_tasks=current_tasks or [],
        resource_capacities=resource_capacities,
        people=people,
        optimize_intent=_detect_optimize_intent(message),
        qa_intent=_detect_qa_intent(message, current_tasks or []),
        memory_recall_intent=_detect_memory_recall_intent(message),
        brief_id=brief_id,
        blackboard=[],
        memory=memory if memory is not None else WorkingMemory(),
        draft_tasks=None,
        schedule_pre_edit=None,
        schedule=schedule,
        crash_result=None,
        risks=[],
        proposals=[],
        concerns=[],
        rebuttals=[],
        debate_rounds=0,
        approvals=None,
        applied_proposals=[],
        rejected_proposals=[],
        reply="",
    )
    if user_key is not None:
        state["user_key"] = user_key
    return state
