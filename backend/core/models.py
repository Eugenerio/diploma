"""Typed data models for tasks, schedule, agents, and approval flow."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from core.blackboard import Artifact, TokenUsage
from core.memory import WorkingMemory


# ---------------------------------------------------------------------------
# Domain: Tasks & Schedule
# ---------------------------------------------------------------------------

SolverName = Literal["cpm", "rcpsp", "cpm_fallback", "crash", "pert"]


class Person(BaseModel):
    id: str
    name: str
    skills: List[str] = []


class PertEstimate(BaseModel):
    optimistic: int     # "a"
    most_likely: int    # "m"
    pessimistic: int    # "b"


class Task(BaseModel):
    id: str
    name: str
    duration: int
    dependencies: List[str] = []
    resources: Optional[Dict[str, int]] = None
    required_skills: List[str] = []
    assigned_to: Optional[List[str]] = None
    duration_estimate: Optional[PertEstimate] = None


class ScheduledTask(Task):
    early_start: int
    early_finish: int
    late_start: int
    late_finish: int
    slack: int
    is_critical: bool


class ScheduleResult(BaseModel):
    tasks: List[ScheduledTask]
    project_duration: int
    critical_path: List[str]
    solver: SolverName = "cpm"
    resource_capacities: Optional[Dict[str, int]] = None
    people: Optional[List[Person]] = None


class CrashResult(BaseModel):
    schedule: ScheduleResult
    crash_dict: Dict[str, int]
    total_cost: float
    original_duration: int
    optimized_duration: int
    reduction: int


# ---------------------------------------------------------------------------
# Model selection & stochastic (PERT) results
# ---------------------------------------------------------------------------

ModelKind = Literal["cpm", "rcpsp", "crash", "pert"]


class ModelSelection(BaseModel):
    kind: ModelKind
    why: List[str] = []
    alternatives_considered: List[Dict[str, Any]] = []   # [{"kind": "...", "why_rejected": "..."}]


class StochasticResult(BaseModel):
    expected_project_duration: float
    variance: float
    std_dev: float
    p_by_day: Dict[int, float] = {}
    critical_path_expected: List[str] = []
    distribution_samples: Optional[List[float]] = None


# ---------------------------------------------------------------------------
# Risks (deterministic analysis output)
# ---------------------------------------------------------------------------

RiskKind = Literal["zero_slack", "long_crit_task", "spof", "overloaded", "resource_peak"]
Severity = Literal["high", "medium", "low"]


class Risk(BaseModel):
    severity: Severity
    kind: RiskKind
    task_ids: List[str]
    message: str
    mitigation: str


class Concern(BaseModel):
    id: str
    proposal_id: str
    severity: Severity
    rule: str
    message: str
    round: int = 0


class Rebuttal(BaseModel):
    id: str
    concern_id: str
    proposal_id: str
    argument: str
    round: int = 1


# ---------------------------------------------------------------------------
# Sprint Coach proposals
# ---------------------------------------------------------------------------

MutationOp = Literal[
    "update_duration",
    "add_task",
    "remove_dependency",
    "add_dependency",
    "reassign",
    "split",
    # Table edits an agent can ask for. Optimisation never needed them; a user
    # asking in chat to rename or drop a task does.
    "rename",
    "delete_task",
]


class TaskMutation(BaseModel):
    op: MutationOp
    task_id: str
    payload: Dict[str, Any] = {}


class ImpactStats(BaseModel):
    duration_delta: int
    cost_delta: float = 0.0
    critical_path_changed: bool = False


class ScheduleDiff(BaseModel):
    before: Optional[ScheduleResult] = None
    after: Optional[ScheduleResult] = None
    tasks_changed: List[str] = []


# "edit" is a change to the user's table asked for in chat — it goes through the
# same approval gate as Sprint Coach's optimisations.
ProposalKind = Literal["parallelize", "crash", "rebalance", "split", "edit"]


class Proposal(BaseModel):
    id: str
    kind: ProposalKind
    summary: str
    rationale: str
    mutations: List[TaskMutation]
    diff: ScheduleDiff
    impact: ImpactStats
    provenance: Dict[str, Any] = {}
    revision_of: Optional[str] = None
    round: int = 0


class Decision(BaseModel):
    proposal_id: str
    accepted: bool


# ---------------------------------------------------------------------------
# Chat I/O
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str
    history: List[ChatMessage] = []
    current_tasks: List[Task] = []
    schedule: Optional[ScheduleResult] = None
    resource_capacities: Optional[Dict[str, int]] = None
    people: Optional[List[Person]] = None
    thread_id: Optional[str] = None
    brief_id: Optional[str] = None
    user_key: Optional[str] = None
    # Ids the user removed from the task table since the last turn. The client
    # states this outright because the server cannot tell a deletion from a
    # list that is merely out of date — see routes/chat.py::_tombstones.
    deleted_task_ids: List[str] = []
    # User-set crash budget in PLN. Routed straight into WorkingMemory as a
    # `budget` constraint so Sprint Coach picks it up via the existing
    # auto-injection in agents/sprint_coach.py.
    budget_pln: Optional[float] = None


class ChatResumeRequest(BaseModel):
    thread_id: str
    decisions: List[Decision]


# ---------------------------------------------------------------------------
# Graph progress
# ---------------------------------------------------------------------------

GraphPhase = Literal[
    "planning", "modelling", "scheduling", "auditing", "proposing",
    "awaiting_approval", "done",
]


class PhaseEvent(BaseModel):
    """Which stage of a turn the graph has just entered.

    Emitted per node entry so the UI can always say what the system is doing —
    and, crucially, when it has stopped and is waiting for the user. `phase` and
    `label` are user-facing; `node` is the internal LangGraph node name, kept for
    the trace and for tests, and never shown as prose.
    """

    phase: GraphPhase
    node: str
    label: str
    is_terminal: bool


# ---------------------------------------------------------------------------
# Model-provider failures
# ---------------------------------------------------------------------------

LLMErrorKind = Literal["rate_limit", "auth", "unavailable", "unknown"]
LLMLimitKind = Literal["per_minute", "per_day", "unknown"]


class LLMErrorEvent(BaseModel):
    """A model-provider failure, described in terms the user can act on.

    Emitted as the SSE `error` frame and stored as the payload of an `Error`
    blackboard artifact. `message` is the only field rendered as prose and is
    written for a project manager: no provider strings, no exception class
    names, no stack traces — those stay in the server log.
    """

    kind: LLMErrorKind
    message: str
    is_transient: bool
    failed_at_node: str
    retry_after_seconds: Optional[int] = None
    # Only meaningful when kind == "rate_limit".
    limit_kind: Optional[LLMLimitKind] = None
    # How many times the call was attempted before the failure was reported.
    attempts: int = 1


# ---------------------------------------------------------------------------
# Token usage
# ---------------------------------------------------------------------------

class AgentUsage(BaseModel):
    """One agent's share of a turn.

    `calls_missing_usage` is here so a consumer can tell "this agent used no
    tokens" from "nobody measured this agent". Without it the two are both 0 and
    a UI would render the second as the first.
    """

    agent: str
    calls: int = 0
    calls_missing_usage: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    #: None when no call of this agent could be costed.
    cost: Optional[float] = None


class TurnUsage(BaseModel):
    """What one conversational turn cost, in tokens.

    Summed over the model calls made *during this turn only* — the blackboard
    accumulates across the whole thread, so totalling it would count earlier
    turns again.

    `output_tokens` includes `reasoning_tokens`, following the provider's own
    convention (see `core.blackboard.TokenUsage`). `calls_missing_usage` counts
    calls the provider returned no metadata for; those contribute nothing to the
    totals, so a non-zero value means the totals are a lower bound.
    """

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    calls_missing_usage: int = 0
    #: Money for the turn, or None when nothing could be costed. Never 0.0 as a
    #: stand-in for "unknown".
    cost: Optional[float] = None
    currency: Optional[str] = None
    #: Models seen in this turn that have no configured price, so a reader can
    #: tell a partial total from a complete one.
    unpriced_models: List[str] = []
    by_agent: List[AgentUsage] = []


def summarize_usage_records(records: List[Dict[str, Any]]) -> "TurnUsage":
    """Total a turn's model calls, and split them by agent.

    Counts only what the provider reported. A call it returned no metadata for
    contributes nothing and is counted in `calls_missing_usage`, so a non-zero
    value there means the totals are a lower bound rather than an estimate.
    """
    per_agent: Dict[str, AgentUsage] = {}
    total = TurnUsage()

    seen_models: set = set()
    for record in records:
        agent = str(record.get("agent") or "unknown")
        bucket = per_agent.setdefault(agent, AgentUsage(agent=agent))

        total.calls += 1
        bucket.calls += 1
        if record.get("model"):
            seen_models.add(record["model"])
        if not record.get("reported", True):
            total.calls_missing_usage += 1
            bucket.calls_missing_usage += 1
            continue

        for field in ("input_tokens", "output_tokens", "reasoning_tokens"):
            value = record.get(field)
            if value is None:
                continue
            setattr(total, field, getattr(total, field) + int(value))
            setattr(bucket, field, getattr(bucket, field) + int(value))

        cost = record.get("cost")
        if cost is not None:
            total.cost = (total.cost or 0.0) + float(cost)
            bucket.cost = (bucket.cost or 0.0) + float(cost)
            total.currency = total.currency or record.get("currency")

    if total.cost is not None:
        total.cost = round(total.cost, 6)
    for bucket in per_agent.values():
        if bucket.cost is not None:
            bucket.cost = round(bucket.cost, 6)

    from core.pricing import unpriced_models
    total.unpriced_models = unpriced_models(seen_models)
    total.by_agent = [per_agent[name] for name in sorted(per_agent)]
    return total


# ---------------------------------------------------------------------------
# Zero-quota demo replay
# ---------------------------------------------------------------------------

class DemoFixture(BaseModel):
    """One checked-in evaluation fixture, offered as a replayable session."""

    name: str
    description: str
    task_count: int


class DemoReplayResponse(BaseModel):
    """A complete pre-computed session: everything the UI needs to render a
    finished turn that is paused at the approval gate, produced by running the
    real graph against a checked-in fixture with a scripted model substitute.

    `used_live_model` is part of the contract, not decoration: the point of this
    endpoint is that it is false.
    """

    fixture: str
    description: str
    message: str
    reply: str
    thread_id: str
    awaiting_approval: bool
    used_live_model: bool = False

    tasks: List[Task] = []
    people: List[Person] = []
    resource_capacities: Dict[str, int] = {}
    schedule: Optional[ScheduleResult] = None
    schedule_pre_edit: Optional[ScheduleResult] = None
    risks: List[Risk] = []
    proposals: List[Proposal] = []
    concerns: List[Concern] = []
    artifacts: List[Artifact] = []
    phases: List[PhaseEvent] = []
    memory: WorkingMemory = Field(default_factory=WorkingMemory)
    model_selection: Optional[ModelSelection] = None
    stochastic_result: Optional[StochasticResult] = None
    #: What the replayed turn cost. Offline it reports no tokens — the scripted
    #: substitute has none — which is itself worth showing rather than hiding.
    token_usage: TurnUsage = Field(default_factory=TurnUsage)
