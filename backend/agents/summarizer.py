"""summarize_memory utility node — compacts chat history + resolved decisions
into a rolling WorkingMemory.summary every N turns. No LLM.

Runs at graph terminus (before END, after Explainer). The resulting
`summary` is visible to Planner + Explainer on subsequent turns.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage

from agents.state import AgentState
from core.memory import WorkingMemory


SUMMARIZE_EVERY_N_TURNS = 4


def _turn_count(messages: list) -> int:
    return sum(1 for m in messages if isinstance(m, AIMessage))


def _format_summary(prior: WorkingMemory, messages: list) -> str:
    turns = _turn_count(messages)
    decisions_total = len(prior.decisions)
    accepted = sum(1 for d in prior.decisions if d.accepted)
    budget = next((c for c in prior.constraints if c.kind == "budget"), None)
    deadline = next((c for c in prior.constraints if c.kind == "deadline"), None)

    parts = [f"Turn {turns} summary."]
    if budget:
        parts.append(f"Budget: {budget.value.get('amount')} {budget.value.get('currency')}.")
    if deadline:
        parts.append(f"Deadline: day {deadline.value.get('day')}.")
    if decisions_total:
        parts.append(f"Decisions so far: {decisions_total} ({accepted} accepted).")
    if prior.preferences:
        parts.append(f"Preferences: {len(prior.preferences)} recorded.")
    return " ".join(parts)


def summarize_memory_node(state: AgentState) -> dict[str, Any]:
    messages = state.get("messages") or []
    turns = _turn_count(messages)
    prior_mem = state.get("memory") or WorkingMemory()

    if turns < SUMMARIZE_EVERY_N_TURNS:
        return {}
    if turns == prior_mem.last_summary_at_turn:
        return {}

    updated = prior_mem.model_copy(deep=True)
    updated.summary = _format_summary(prior_mem, messages)
    updated.last_summary_at_turn = turns
    return {"memory": updated}
