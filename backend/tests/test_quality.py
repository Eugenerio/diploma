from agents.llm import FakeLLM, ToolCall
from agents.quality import quality_node
from agents.state import new_initial_state
from core.models import ScheduleResult, ScheduledTask, Task


def _schedule():
    st = ScheduledTask(
        id="a", name="A", duration=3, dependencies=[],
        early_start=0, early_finish=3, late_start=0, late_finish=3,
        slack=0, is_critical=True,
    )
    return ScheduleResult(
        tasks=[st], project_duration=3, critical_path=["a"], solver="cpm",
    )


def _mini_schedule():
    return ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=2, dependencies=[],
                             early_start=0, early_finish=2,
                             late_start=0, late_finish=2,
                             slack=0, is_critical=True)],
        project_duration=2,
        critical_path=["a"],
        solver="cpm",
    )


def test_quality_analyzes_and_stores():
    state = new_initial_state(
        message="and the risks?",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    state["schedule"] = _schedule()
    script = [
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="HIGH: a has 0d slack."),
    ]
    updates = quality_node(state, llm=FakeLLM(script=script), mode="risk")
    assert isinstance(updates["risks"], list)
    assert any(r.kind == "zero_slack" for r in updates["risks"])
    # blackboard must contain Risk artifacts
    risk_arts = [a for a in updates["blackboard"] if a.kind == "Risk"]
    assert len(risk_arts) >= 1
    assert all(a.agent == "quality" for a in risk_arts)


def test_quality_posts_risk_artifacts_per_row():
    state = new_initial_state(
        message="flag risks",
        current_tasks=[Task(id="a", name="A", duration=2, dependencies=[])],
    )
    state["schedule"] = _mini_schedule()

    fake = FakeLLM(script=[
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="HIGH: a has zero slack."),
    ])

    updates = quality_node(state, llm=fake, mode="risk")
    new_artifacts = updates["blackboard"]
    risk_arts = [a for a in new_artifacts if a.kind == "Risk"]
    assert len(risk_arts) >= 1
    assert all(a.agent == "quality" for a in risk_arts)
    assert isinstance(updates["risks"], list)


def test_quality_b_skips_when_no_proposals():
    from agents.quality import quality_node
    from agents.state import new_initial_state
    state = new_initial_state(message="critique")
    updates = quality_node(state, mode="critique")
    assert updates == {"blackboard": []}


def test_quality_b_posts_concerns_per_proposal():
    from agents.quality import quality_node
    from agents.state import new_initial_state
    from core.memory import Constraint, WorkingMemory
    from core.models import (
        ImpactStats, Proposal, ScheduleDiff, ScheduleResult, ScheduledTask,
        Task, TaskMutation,
    )

    schedule = ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=5, dependencies=[],
                             early_start=0, early_finish=5, late_start=0, late_finish=5,
                             slack=0, is_critical=True)],
        project_duration=5, critical_path=["a"], solver="cpm",
    )
    proposal = Proposal(
        id="P1", kind="crash", summary="crash a",
        rationale="…", mutations=[TaskMutation(op="update_duration", task_id="a",
                                                payload={"duration": 3})],
        diff=ScheduleDiff(),
        impact=ImpactStats(duration_delta=-2, cost_delta=2000),
        provenance={},
    )

    state = new_initial_state(message="critique proposal",
                              current_tasks=[Task(id="a", name="A", duration=5, dependencies=[])])
    state["schedule"] = schedule
    state["proposals"] = [proposal]
    state["memory"] = WorkingMemory(constraints=[
        Constraint(id="c1", kind="budget",
                   value={"amount": 500, "currency": "PLN"},
                   source_step_id="s1", confidence=0.9)
    ])

    updates = quality_node(state, mode="critique")
    concern_arts = [a for a in updates["blackboard"] if a.kind == "Concern"]
    assert len(concern_arts) >= 1
    assert all(a.agent == "quality" for a in concern_arts)
    # Concerns list is also returned in updates for state propagation.
    assert any(c.rule == "cost_exceeds_budget" for c in updates["concerns"])
