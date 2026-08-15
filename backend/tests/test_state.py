"""Tests for AgentState shape."""

from agents.state import AgentState, new_initial_state


def test_initial_state_defaults():
    s = new_initial_state(message="plan my project")
    assert s["input"] == "plan my project"
    assert s["current_tasks"] == []
    assert s["optimize_intent"] is False
    assert s["proposals"] == []
    assert s["applied_proposals"] == []
    assert s["rejected_proposals"] == []


def test_optimize_intent_detected():
    s = new_initial_state(message="please shorten this within 50k PLN")
    assert s["optimize_intent"] is True


def test_optimize_intent_detected_for_propose_alternatives():
    s = new_initial_state(message="I prefer parallelizing over crashing — propose alternatives.")
    assert s["optimize_intent"] is True


def test_optimize_intent_not_detected():
    s = new_initial_state(message="what is the critical path?")
    assert s["optimize_intent"] is False


def test_initial_state_threads_brief_id():
    s = new_initial_state(message="read this brief", brief_id="abc-123")
    assert s["brief_id"] == "abc-123"


def test_initial_state_brief_id_defaults_to_none():
    s = new_initial_state(message="hi")
    assert s.get("brief_id") is None


def test_new_initial_state_seeds_empty_blackboard():
    from agents.state import new_initial_state
    from core.blackboard import Artifact

    state = new_initial_state(message="plan a house")
    assert "blackboard" in state
    assert state["blackboard"] == []
    # Document the type constraint even though the list is empty — future-proofs
    # this test when agents start posting real Artifact records.
    assert all(isinstance(a, Artifact) for a in state["blackboard"])


def test_new_initial_state_seeds_empty_working_memory():
    from agents.state import new_initial_state
    from core.memory import WorkingMemory

    state = new_initial_state(message="plan")
    assert "memory" in state
    assert isinstance(state["memory"], WorkingMemory)
    assert state["memory"].constraints == []
    assert state["memory"].decisions == []


def test_qa_intent_set_when_user_asks_why():
    from agents.state import new_initial_state
    from core.models import Task
    s = new_initial_state(
        message="why is a on the critical path?",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    assert s["qa_intent"] is True


def test_new_initial_state_keeps_client_schedule_for_qa():
    from agents.state import new_initial_state
    from core.models import ScheduleResult, ScheduledTask, Task

    task = Task(id="a", name="A", duration=3, dependencies=[])
    schedule = ScheduleResult(
        tasks=[ScheduledTask(
            id="a", name="A", duration=3, dependencies=[],
            early_start=0, early_finish=3, late_start=0, late_finish=3,
            slack=0, is_critical=True,
        )],
        project_duration=3,
        critical_path=["a"],
        solver="cpm",
    )

    state = new_initial_state(
        message="why is a critical?",
        current_tasks=[task],
        schedule=schedule,
    )

    assert state["qa_intent"] is True
    assert state["schedule"] is schedule


def test_qa_intent_false_without_existing_tasks():
    from agents.state import new_initial_state
    s = new_initial_state(message="why would this take forever?")
    assert s["qa_intent"] is False


def test_memory_recall_intent_detected_without_tasks():
    from agents.state import new_initial_state
    s = new_initial_state(message="What did we decide last time about the engine?")
    assert s["memory_recall_intent"] is True
    assert s["qa_intent"] is False


def test_qa_intent_false_for_optimize_request():
    from agents.state import new_initial_state
    from core.models import Task
    s = new_initial_state(
        message="shorten this with 50k budget",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    assert s["qa_intent"] is False


def test_new_initial_state_inherits_preferences_when_user_key_given(tmp_path, monkeypatch):
    from core import persistence
    from core.memory import Preference
    from agents.state import new_initial_state

    monkeypatch.setenv("PERSISTENCE_DB_PATH", str(tmp_path / "test.sqlite3"))
    persistence.init_db(str(tmp_path / "test.sqlite3"))
    persistence.upsert_preferences("u1", [
        Preference(id="p1", statement="user prefers parallel", weight=0.85,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])

    state = new_initial_state(message="plan", user_key="u1")
    assert state["user_key"] == "u1"
    prefs = state["memory"].preferences
    assert any(p.statement == "user prefers parallel" for p in prefs)
    assert all(p.source == "prior_sessions" for p in prefs)

    persistence.close_db()


def test_new_initial_state_no_user_key_no_inheritance():
    from agents.state import new_initial_state
    state = new_initial_state(message="plan")
    assert state["memory"].preferences == []
    assert state.get("user_key") is None
