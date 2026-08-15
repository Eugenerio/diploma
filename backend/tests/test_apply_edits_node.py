from agents.apply_edits import apply_edits_node
from agents.state import new_initial_state
from core.models import (
    Decision, Proposal, ScheduleDiff, ScheduleResult,
    ImpactStats, Task, TaskMutation,
)


def _linear_tasks():
    return [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]


def _proposal(pid: str, op: str, tid: str, payload: dict) -> Proposal:
    return Proposal(
        id=pid, kind="crash", summary=pid, rationale="x",
        mutations=[TaskMutation(op=op, task_id=tid, payload=payload)],
        diff=ScheduleDiff(), impact=ImpactStats(duration_delta=-1),
    )


def test_apply_edits_applies_accepted_only():
    state = new_initial_state(message="x", current_tasks=_linear_tasks())
    state["schedule"] = ScheduleResult(tasks=[], project_duration=8,
                                       critical_path=[], solver="cpm")
    state["proposals"] = [
        _proposal("P1", "update_duration", "a", {"duration": 3}),
        _proposal("P2", "update_duration", "b", {"duration": 1}),
    ]
    state["approvals"] = [
        Decision(proposal_id="P1", accepted=True),
        Decision(proposal_id="P2", accepted=False),
    ]
    updates = apply_edits_node(state)
    a = next(t for t in updates["current_tasks"] if t.id == "a")
    b = next(t for t in updates["current_tasks"] if t.id == "b")
    assert a.duration == 3  # applied
    assert b.duration == 3  # untouched
    assert updates["applied_proposals"] == ["P1"]
    assert updates["rejected_proposals"] == ["P2"]
    assert updates["schedule_pre_edit"] is not None


def test_apply_edits_empty_when_no_approvals_accepted():
    state = new_initial_state(message="x", current_tasks=_linear_tasks())
    state["schedule"] = ScheduleResult(tasks=[], project_duration=8,
                                       critical_path=[], solver="cpm")
    state["proposals"] = [_proposal("P1", "update_duration", "a", {"duration": 1})]
    state["approvals"] = [Decision(proposal_id="P1", accepted=False)]
    updates = apply_edits_node(state)
    assert updates["applied_proposals"] == []
    assert updates["rejected_proposals"] == ["P1"]
