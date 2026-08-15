"""Thread-scoped typed working memory for agents.

Unlike the per-turn blackboard (`core.blackboard`), WorkingMemory accumulates
across turns within the same LangGraph thread. Every LLM agent reads this
before acting; `apply_edits` writes `DecisionRecord` entries when the user
approves or rejects proposals.

Cross-session persistence (SQLite) is P5 — memory lives in-process per thread
this phase.
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


ConstraintKind = Literal[
    "budget", "deadline", "resource_cap",
    "no_overtime_weekends", "custom",
]

PreferenceSource = Literal[
    "derived_this_thread", "prior_sessions", "user_pinned",
]


class Constraint(BaseModel):
    id: str
    kind: ConstraintKind
    value: dict                        # e.g. {"amount": 50000, "currency": "PLN"}
    source_step_id: str                # blackboard step_id where this was extracted
    confidence: float = Field(ge=0.0, le=1.0)


class Preference(BaseModel):
    id: str
    statement: str                     # "user prefers parallelizing over crashing"
    evidence_step_ids: list[str] = []
    weight: float = Field(default=0.5, ge=0.0, le=1.0)
    source: PreferenceSource = "derived_this_thread"


class DecisionRecord(BaseModel):
    proposal_id: str
    accepted: bool
    reason: Optional[str] = None       # user-supplied OR inferred
    applied_at_turn: int
    impact_recorded: dict = Field(default_factory=dict)  # {"duration_delta": ..., "cost_delta": ...}


class OpenQuestion(BaseModel):
    id: str
    text: str                          # "do you have a hard deadline?"
    raised_by_agent: str
    turn_raised: int
    resolved: bool = False


class WorkingMemory(BaseModel):
    constraints: list[Constraint] = Field(default_factory=list)
    preferences: list[Preference] = Field(default_factory=list)
    decisions: list[DecisionRecord] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)
    summary: str = ""
    last_summary_at_turn: int = 0
