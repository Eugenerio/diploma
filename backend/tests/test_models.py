"""Sanity tests for the new typed surface."""

from core.models import (
    Task, ScheduledTask, ScheduleResult, ChatMessage,
    Proposal, TaskMutation, Risk, Decision,
    ChatRequest, ChatResumeRequest,
    ImpactStats, ScheduleDiff,
)


def test_task_mutation_roundtrip():
    m = TaskMutation(op="update_duration", task_id="a", payload={"duration": 3})
    assert m.op == "update_duration"


def test_proposal_shape():
    p = Proposal(
        id="P1", kind="crash", summary="crash a by 2 days",
        rationale="zero slack", mutations=[],
        diff=ScheduleDiff(tasks_changed=["a"]),
        impact=ImpactStats(duration_delta=-2, cost_delta=4000, critical_path_changed=False),
        provenance={"triggered_by": "risk:zero_slack:a"},
    )
    assert p.id == "P1"
    assert p.impact.duration_delta == -2


def test_decision_shape():
    d = Decision(proposal_id="P1", accepted=True)
    assert d.accepted


def test_risk_shape():
    r = Risk(severity="high", kind="zero_slack", task_ids=["a"],
             message="a has 0d slack", mitigation="add buffer")
    assert r.severity == "high"


def test_chat_request_minimal():
    req = ChatRequest(message="hello", thread_id=None)
    assert req.thread_id is None
    assert req.current_tasks == []


def test_chat_resume_request():
    req = ChatResumeRequest(
        thread_id="t1",
        decisions=[Decision(proposal_id="P1", accepted=True)],
    )
    assert len(req.decisions) == 1


def test_pert_estimate_bounds():
    from core.models import PertEstimate
    e = PertEstimate(optimistic=3, most_likely=5, pessimistic=8)
    assert e.optimistic <= e.most_likely <= e.pessimistic


def test_task_carries_optional_pert_estimate():
    from core.models import Task, PertEstimate
    t = Task(id="a", name="A", duration=5, dependencies=[],
             duration_estimate=PertEstimate(optimistic=3, most_likely=5, pessimistic=8))
    assert t.duration_estimate.most_likely == 5


def test_model_selection_records_alternatives():
    from core.models import ModelSelection
    sel = ModelSelection(
        kind="pert",
        why=["task a has duration_estimate set", "weather uncertainty mentioned"],
        alternatives_considered=[{"kind": "rcpsp", "why_rejected": "no resource conflicts"}],
    )
    assert sel.kind == "pert"
    assert len(sel.alternatives_considered) == 1


def test_stochastic_result_carries_cdf():
    from core.models import StochasticResult
    r = StochasticResult(
        expected_project_duration=42.0,
        variance=9.0, std_dev=3.0,
        p_by_day={40: 0.25, 42: 0.5, 45: 0.84, 50: 0.99},
        critical_path_expected=["a", "b"],
    )
    assert r.p_by_day[42] == 0.5
    assert r.critical_path_expected == ["a", "b"]


def test_concern_shape():
    from core.models import Concern
    c = Concern(
        id="k1", proposal_id="P1", severity="high",
        rule="new_zero_slack_created",
        message="crashing a_walls creates a new zero-slack chain on day 12",
        round=1,
    )
    assert c.severity == "high"
    assert c.round == 1


def test_rebuttal_shape():
    from core.models import Rebuttal
    r = Rebuttal(id="r1", concern_id="k1", proposal_id="P1",
                 argument="the new zero-slack is on a non-critical branch",
                 round=1)
    assert r.concern_id == "k1"


def test_proposal_revision_fields_default():
    from core.models import Proposal, ImpactStats, ScheduleDiff
    p = Proposal(id="P1", kind="crash", summary="x", rationale="y",
                 mutations=[], diff=ScheduleDiff(), impact=ImpactStats(duration_delta=0),
                 provenance={})
    assert p.revision_of is None
    assert p.round == 0
