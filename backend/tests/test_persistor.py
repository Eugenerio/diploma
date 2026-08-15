"""Unit tests for persist_memory_node."""
import pytest

from agents.persistor import persist_memory_node
from agents.state import new_initial_state
from core.memory import Preference, WorkingMemory
from core import persistence


@pytest.fixture
def tmp_db(tmp_path):
    persistence.init_db(str(tmp_path / "p5.sqlite3"))
    yield
    persistence.close_db()


def test_skip_when_no_user_key(tmp_db):
    state = new_initial_state(message="hi")
    assert persist_memory_node(state) == {}


def test_snapshot_and_promote(tmp_db):
    state = new_initial_state(message="plan")
    state["user_key"] = "u1"
    state["thread_id"] = "t1"
    state["memory"] = WorkingMemory(preferences=[
        Preference(id="p1", statement="user prefers parallel", weight=0.8,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
        Preference(id="p2", statement="weak", weight=0.4,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])

    result = persist_memory_node(state)
    assert result == {}  # node does not mutate state

    # Promoted prefs: weight >= 0.7
    loaded = persistence.load_preferences("u1")
    statements = {p.statement for p in loaded}
    assert "user prefers parallel" in statements
    assert "weak" not in statements


def test_decay_stale_on_subsequent_turn(tmp_db):
    # Seed an existing preference
    persistence.upsert_preferences("u1", [
        Preference(id="p-old", statement="avoid overtime", weight=0.8,
                   evidence_step_ids=[], source="prior_sessions"),
    ])

    # New state does NOT reinforce the old one
    state = new_initial_state(message="plan")
    state["user_key"] = "u1"
    state["thread_id"] = "t2"
    state["memory"] = WorkingMemory(preferences=[
        Preference(id="p-new", statement="parallel over crash", weight=0.85,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])

    persist_memory_node(state)

    loaded_map = {p.statement: p.weight for p in persistence.load_preferences("u1")}
    # New one was promoted
    assert loaded_map["parallel over crash"] == pytest.approx(0.85)
    # Old one was decayed (0.8 * default 0.9 = 0.72)
    assert loaded_map["avoid overtime"] == pytest.approx(0.72, abs=0.01)
