"""persist_memory_node — end-of-graph utility that writes a thread snapshot,
promotes strong thread-local preferences to cross-session storage, and decays
stale preferences that weren't reinforced this turn.

No LLM. Skips gracefully when `user_key` is absent from state.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from langchain_core.runnables import RunnableConfig

from agents.state import AgentState
from core import persistence
from core.memory import WorkingMemory

log = logging.getLogger(__name__)


def persist_memory_node(state: AgentState, config: Optional[RunnableConfig] = None) -> dict[str, Any]:
    user_key = state.get("user_key")
    if not user_key:
        return {}

    memory: WorkingMemory = state.get("memory") or WorkingMemory()
    # The real thread_id lives in the LangGraph run config; LangGraph injects
    # it by parameter name. The state fallback keeps direct calls working.
    thread_id = (
        ((config or {}).get("configurable") or {}).get("thread_id")
        or state.get("thread_id")
        or "default"
    )

    try:
        # Snapshot the thread
        persistence.save_thread_snapshot(
            thread_id=thread_id,
            user_key=user_key,
            memory=memory,
            schedule=state.get("schedule"),
        )

        # Promote strong prefs (threshold handled inside promote_preferences)
        n_promoted = persistence.promote_preferences(user_key, list(memory.preferences))

        # Decay prefs not reinforced this turn
        active = {p.statement for p in memory.preferences}
        n_decayed = persistence.decay_stale_preferences(user_key, active_statements=active)

        log.info("[persist_memory] thread=%s user=%s promoted=%d decayed=%d",
                 thread_id, user_key, n_promoted, n_decayed)
    except Exception:
        log.exception("[persist_memory] persistence failed — continuing")

    return {}
