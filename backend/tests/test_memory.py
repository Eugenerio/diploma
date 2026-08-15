"""Unit tests for WorkingMemory types + basic mutations."""
from core.memory import (
    Constraint, DecisionRecord, OpenQuestion, Preference, WorkingMemory,
)


def test_working_memory_empty_defaults():
    wm = WorkingMemory()
    assert wm.constraints == []
    assert wm.preferences == []
    assert wm.decisions == []
    assert wm.open_questions == []
    assert wm.summary == ""
    assert wm.last_summary_at_turn == 0


def test_constraint_round_trip():
    c = Constraint(
        id="c1", kind="budget",
        value={"amount": 50000, "currency": "PLN"},
        source_step_id="s3", confidence=0.9,
    )
    dumped = c.model_dump()
    assert dumped["kind"] == "budget"
    assert dumped["value"]["amount"] == 50000
    restored = Constraint(**dumped)
    assert restored == c


def test_preference_weights_are_bounded():
    p = Preference(
        id="p1", statement="user prefers parallel over crash",
        evidence_step_ids=["s5"], weight=0.6, source="derived_this_thread",
    )
    assert 0.0 <= p.weight <= 1.0


def test_decision_record_with_impact():
    d = DecisionRecord(
        proposal_id="P1", accepted=True, reason="within budget",
        applied_at_turn=3, impact_recorded={"duration_delta": -5, "cost_delta": 18000},
    )
    assert d.impact_recorded["duration_delta"] == -5


def test_open_question_lifecycle():
    q = OpenQuestion(
        id="q1", text="do you have a deadline?", raised_by_agent="planner",
        turn_raised=1, resolved=False,
    )
    q.resolved = True
    assert q.resolved
