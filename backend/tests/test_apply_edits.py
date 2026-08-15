from agents.apply_edits import apply_edits_node
from agents.state import new_initial_state
from core.models import Decision, Proposal, ImpactStats, ScheduleDiff, TaskMutation, Task


def test_apply_edits_posts_apply_result_artifact():
    tasks = [Task(id="a", name="A", duration=5, dependencies=[])]
    state = new_initial_state(message="apply", current_tasks=tasks)

    p1 = Proposal(
        id="P1", kind="crash", summary="crash a by 1",
        rationale="...", mutations=[TaskMutation(op="update_duration", task_id="a", payload={"duration": 4})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=-1),
        provenance={},
    )
    state["proposals"] = [p1]
    state["approvals"] = [Decision(proposal_id="P1", accepted=True)]

    updates = apply_edits_node(state)

    assert updates["applied_proposals"] == ["P1"]
    new_artifacts = updates["blackboard"]
    kinds = [a.kind for a in new_artifacts]
    assert "ApplyResult" in kinds
    ar = next(a for a in new_artifacts if a.kind == "ApplyResult")
    assert ar.agent == "apply_edits"
    assert ar.payload["applied"] == ["P1"]
    assert ar.payload["rejected"] == []
    assert ar.payload["warnings"] == []


def test_apply_edits_writes_decision_records():
    from agents.apply_edits import apply_edits_node
    from agents.state import new_initial_state
    from core.models import Decision, Proposal, ImpactStats, ScheduleDiff, TaskMutation, Task

    tasks = [Task(id="a", name="A", duration=5, dependencies=[])]
    state = new_initial_state(message="apply", current_tasks=tasks)

    p1 = Proposal(
        id="P1", kind="crash", summary="crash a by 1",
        rationale="...",
        mutations=[TaskMutation(op="update_duration", task_id="a", payload={"duration": 4})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=-1, cost_delta=1000),
        provenance={},
    )
    p2 = Proposal(
        id="P2", kind="split", summary="split a",
        rationale="...",
        mutations=[TaskMutation(op="split", task_id="a", payload={})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=0),
        provenance={},
    )
    state["proposals"] = [p1, p2]
    state["approvals"] = [
        Decision(proposal_id="P1", accepted=True),
        Decision(proposal_id="P2", accepted=False),
    ]

    updates = apply_edits_node(state)

    mem = updates["memory"]
    ids_by_accepted = {d.proposal_id: d.accepted for d in mem.decisions}
    assert ids_by_accepted == {"P1": True, "P2": False}
    p1_rec = next(d for d in mem.decisions if d.proposal_id == "P1")
    assert p1_rec.impact_recorded["duration_delta"] == -1
    assert p1_rec.impact_recorded["cost_delta"] == 1000


def test_apply_edits_subtracts_accepted_crash_cost_from_budget():
    from core.memory import Constraint, WorkingMemory

    tasks = [Task(id="a", name="A", duration=5, dependencies=[])]
    state = new_initial_state(message="apply", current_tasks=tasks)
    state["memory"] = WorkingMemory(constraints=[
        Constraint(
            id="c-budget",
            kind="budget",
            value={"amount": 5_000_000, "currency": "PLN"},
            source_step_id="ui",
            confidence=1.0,
        ),
    ])

    p1 = Proposal(
        id="P1", kind="crash", summary="crash a by 1",
        rationale="...",
        mutations=[TaskMutation(op="update_duration", task_id="a", payload={"duration": 4})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=-1, cost_delta=19_000),
        provenance={},
    )
    state["proposals"] = [p1]
    state["approvals"] = [Decision(proposal_id="P1", accepted=True)]

    updates = apply_edits_node(state)

    budgets = [c for c in updates["memory"].constraints if c.kind == "budget"]
    assert budgets[-1].value["amount"] == 4_981_000
    assert budgets[-1].value["spent"] == 19_000
    apply_result = next(a for a in updates["blackboard"] if a.kind == "ApplyResult")
    assert apply_result.payload["budget_remaining"] == 4_981_000
