"""Cross-session integration — two threads, same user_key.

Asserts that strong preferences from turn 1 are persisted and inherited as
`source="prior_sessions"` at the start of a new thread.
"""
import pytest

from agents.state import new_initial_state
from agents.persistor import persist_memory_node
from agents.graph import build_graph
from agents.llm import FakeLLM
from core import persistence
from core.memory import Preference, WorkingMemory


@pytest.fixture
def tmp_db(tmp_path, monkeypatch):
    path = str(tmp_path / "cross.sqlite3")
    monkeypatch.setenv("PERSISTENCE_DB_PATH", path)
    persistence.init_db(path)
    yield path
    persistence.close_db()


def test_second_thread_inherits_promoted_preference(tmp_db):
    # Turn 1: thread t1, user u1, strong preference → persisted via persistor
    state1 = new_initial_state(message="plan a house", user_key="u1")
    state1["thread_id"] = "t1"
    state1["memory"] = WorkingMemory(preferences=[
        Preference(id="p1", statement="user prefers parallelizing over crashing",
                   weight=0.85, evidence_step_ids=["s1"],
                   source="derived_this_thread"),
    ])
    persist_memory_node(state1)

    stored = persistence.load_preferences("u1")
    assert any(p.statement == "user prefers parallelizing over crashing" for p in stored)

    # Turn 2: fresh thread t2, same user_key → preferences inherited
    state2 = new_initial_state(message="plan another house", user_key="u1")
    prefs = state2["memory"].preferences
    assert any(p.statement == "user prefers parallelizing over crashing"
               and p.source == "prior_sessions" for p in prefs)


def test_weak_preference_not_inherited(tmp_db):
    state1 = new_initial_state(message="plan", user_key="u1")
    state1["thread_id"] = "t1"
    state1["memory"] = WorkingMemory(preferences=[
        Preference(id="p1", statement="weak leaning", weight=0.4,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])
    persist_memory_node(state1)

    state2 = new_initial_state(message="plan again", user_key="u1")
    statements = {p.statement for p in state2["memory"].preferences}
    assert "weak leaning" not in statements


def test_no_user_key_no_inheritance(tmp_db):
    state1 = new_initial_state(message="plan", user_key="u1")
    state1["thread_id"] = "t1"
    state1["memory"] = WorkingMemory(preferences=[
        Preference(id="p1", statement="strong leaning", weight=0.9,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])
    persist_memory_node(state1)

    # A different user sees nothing
    state2 = new_initial_state(message="plan", user_key="u2")
    assert state2["memory"].preferences == []

    # No user_key at all — no inheritance
    state3 = new_initial_state(message="plan")
    assert state3["memory"].preferences == []


def test_memory_recall_uses_inherited_preferences_without_planning(tmp_db):
    persistence.upsert_preferences("u1", [
        Preference(id="p1", statement="user prefers parallelizing over crashing",
                   weight=0.85, evidence_step_ids=["s1"],
                   source="derived_this_thread"),
    ])

    state = new_initial_state(
        message="What did we decide last time about the engine?",
        user_key="u1",
    )
    graph = build_graph(llm_factory=lambda: FakeLLM(script=[]))

    final = graph.invoke(state)

    assert "parallelizing over crashing" in final["reply"]
    assert "specific stored engine decision" in final["reply"]
    assert final.get("schedule") is None
