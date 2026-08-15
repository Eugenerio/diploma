"""Unit tests for critique_proposals rule set."""
from core.memory import WorkingMemory, Constraint, Preference, DecisionRecord
from core.models import ImpactStats, Proposal, ScheduleDiff, TaskMutation
from scheduling.critique import critique_proposals


def _prop(pid, kind="crash", cost=1000, mutations=None):
    return Proposal(
        id=pid, kind=kind, summary=f"{pid} summary", rationale="…",
        mutations=mutations or [TaskMutation(op="update_duration", task_id="a", payload={"duration": 3})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=-1, cost_delta=cost),
        provenance={},
    )


def test_cost_exceeds_budget_flags_high():
    mem = WorkingMemory(constraints=[
        Constraint(id="c1", kind="budget", value={"amount": 500, "currency": "PLN"},
                   source_step_id="s1", confidence=0.9)
    ])
    concerns = critique_proposals([_prop("P1", cost=1000)], memory=mem)
    assert any(c.rule == "cost_exceeds_budget" and c.severity == "high" for c in concerns)


def test_duplicate_of_rejected_flags_medium():
    prior = _prop("P_prev", cost=2000)
    mem = WorkingMemory(decisions=[
        DecisionRecord(proposal_id="P_prev", accepted=False, applied_at_turn=1,
                       impact_recorded={"duration_delta": -1, "cost_delta": 2000}),
    ])
    p = _prop("P1", cost=2000)
    concerns = critique_proposals([p], memory=mem,
                                   prior_proposals_by_id={"P_prev": prior})
    assert any(c.rule == "duplicate_of_rejected" and c.severity == "medium" for c in concerns)


def test_violates_strong_preference_flags_medium():
    mem = WorkingMemory(preferences=[
        Preference(id="p1", statement="user prefers parallelizing over crashing",
                   evidence_step_ids=["s1"], weight=0.8, source="derived_this_thread")
    ])
    p = _prop("P1", kind="crash", cost=100)
    concerns = critique_proposals([p], memory=mem)
    assert any(c.rule == "violates_preference" and c.severity == "medium" for c in concerns)


def test_no_concerns_when_proposal_is_fine():
    concerns = critique_proposals([_prop("P1", cost=100)], memory=None)
    assert concerns == []


def test_round_field_defaults_to_zero():
    concerns = critique_proposals([_prop("P1", cost=10_000_000)],
                                   memory=WorkingMemory(constraints=[
                                       Constraint(id="c1", kind="budget",
                                                  value={"amount": 1, "currency": "PLN"},
                                                  source_step_id="s1", confidence=1.0)
                                   ]))
    assert all(c.round == 0 for c in concerns)


def test_dependency_break_flags_medium():
    from core.models import TaskMutation
    p = _prop("P1", cost=100, mutations=[TaskMutation(op="remove_dependency", task_id="a", payload={"from": "root"})])
    concerns = critique_proposals([p], memory=None)
    assert any(c.rule == "dependency_break" and c.severity == "medium" for c in concerns)
