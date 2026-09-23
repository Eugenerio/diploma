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
    # Ids the user removed from the task table since the last turn. The
    # Planner may not re-introduce them, whatever the model emits.
    deleted_task_ids: list[str]
    # The table exactly as the client posted it this turn. The Planner
    # overwrites current_tasks, so this is what its output is reconciled
    # against (with_user_values). Empty when the client sent no table.
    posted_tasks: list[Task]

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


def without_deleted(tasks: list[Task], deleted_ids: set[str]) -> list[Task]:
    """Drop deleted tasks, and any dependency edge pointing at one.

    A task the user removed must not come back because a model re-listed it.
    Leaving a dangling dependency behind would be worse than the resurrection
    itself: validate_and_topo_sort rejects the whole list, so the Scheduler
    would lose the plan entirely.
    """
    if not deleted_ids:
        return tasks
    kept = [t for t in tasks if t.id not in deleted_ids]
    out: list[Task] = []
    for t in kept:
        if any(d in deleted_ids for d in t.dependencies):
            t = t.model_copy(update={
                "dependencies": [d for d in t.dependencies if d not in deleted_ids],
            })
        out.append(t)
    return out


def with_user_values(model_tasks: list[Task], posted_tasks: list[Task]) -> list[Task]:
    """Merge the model's task list over the table the user posted, user first.

    The Planner re-authors the list from a conversation that still holds the
    old values, so on its own it quietly reverts renames, new durations and
    changed dependencies, and drops rows the user added. The table is the
    record:

    - a row the user posted keeps the user's name, duration, dependencies and
      assignees; the model may only fill columns the table never shows
      (resources, skills, and a PERT estimate — unless the user changed the
      duration it was built around, in which case it is stale and dropped);
    - a row the user posted and the model left out is kept;
    - a row only the model has is new work, appended after the user's rows.

    With nothing posted (a first draft) the model's list stands as it is.
    """
    if not posted_tasks:
        return model_tasks
    model_by_id = {t.id: t for t in model_tasks}
    posted_ids = {t.id for t in posted_tasks}
    out: list[Task] = []
    for mine in posted_tasks:
        theirs = model_by_id.get(mine.id)
        if theirs is None:
            out.append(mine)
            continue
        fill: dict = {}
        if not mine.resources and theirs.resources:
            fill["resources"] = theirs.resources
        if not mine.required_skills and theirs.required_skills:
            fill["required_skills"] = theirs.required_skills
        if (mine.duration_estimate is None and theirs.duration_estimate is not None
                and mine.duration == theirs.duration):
            fill["duration_estimate"] = theirs.duration_estimate
        out.append(mine.model_copy(update=fill) if fill else mine)
    out.extend(t for t in model_tasks if t.id not in posted_ids)
    return out


def _pruned_schedule(
    schedule: Optional[ScheduleResult], tasks: list[Task],
) -> Optional[ScheduleResult]:
    """Reconcile a posted schedule with the task list posted alongside it.

    The UI edits its task list without touching the schedule it is holding, so
    a turn that follows a deletion posts a schedule that still contains the
    deleted task. When the Scheduler writes no new schedule — a Q&A turn, say —
    that stale copy is echoed straight back to the client.

    Dropping the extra rows is not enough: every number in a schedule is
    derived from the whole graph, so a half-pruned result reports a duration no
    surviving row supports, and the Explainer reads it out. The timings are
    recomputed instead, and a list that cannot be solved at all (a dependency
    on something that no longer exists) yields no schedule rather than a wrong
    one. Returns the schedule untouched when it already agrees with the tasks.
    """
    if schedule is None or not tasks:
        return schedule
    live = {t.id for t in tasks}
    if all(st.id in live for st in schedule.tasks):
        return schedule

    from scheduling.cpm import compute_cpm

    try:
        scheduled, duration, critical = compute_cpm(tasks)
    except ValueError:
        log.warning("posted schedule is stale and the task list will not solve; dropping it")
        return None
    return schedule.model_copy(update={
        "tasks": scheduled,
        "project_duration": duration,
        "critical_path": critical,
        "solver": "cpm_fallback",
    })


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
    deleted_task_ids: Optional[list[str]] = None,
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
        deleted_task_ids=list(deleted_task_ids or []),
        posted_tasks=list(current_tasks or []),
        blackboard=[],
        memory=memory if memory is not None else WorkingMemory(),
        draft_tasks=None,
        schedule_pre_edit=None,
        schedule=_pruned_schedule(schedule, current_tasks or []),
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
