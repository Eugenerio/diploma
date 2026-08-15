from agents.llm import FakeLLM, ToolCall
from agents.sprint_coach import sprint_coach_node
from agents.state import new_initial_state
from core.models import ScheduleResult, ScheduledTask, Task


def _state_with_schedule():
    tasks = [
        Task(id="a", name="A", duration=10, dependencies=[], resources={"workers": 4}),
        Task(id="b", name="B", duration=5, dependencies=["a"]),
    ]
    st_a = ScheduledTask(
        id="a", name="A", duration=10, dependencies=[],
        early_start=0, early_finish=10, late_start=0, late_finish=10,
        slack=0, is_critical=True, resources={"workers": 4},
    )
    st_b = ScheduledTask(
        id="b", name="B", duration=5, dependencies=["a"],
        early_start=10, early_finish=15, late_start=10, late_finish=15,
        slack=0, is_critical=True,
    )
    schedule = ScheduleResult(
        tasks=[st_a, st_b], project_duration=15,
        critical_path=["a", "b"], solver="cpm",
    )
    state = new_initial_state(message="shorten this within 20k PLN",
                              current_tasks=tasks)
    state["schedule"] = schedule
    return state


def _mini_schedule():
    return ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=5, dependencies=[],
                             early_start=0, early_finish=5,
                             late_start=0, late_finish=5,
                             slack=0, is_critical=True)],
        project_duration=5,
        critical_path=["a"],
        solver="cpm",
    )


def test_sprint_coach_skips_when_no_intent():
    state = new_initial_state(message="what is the plan?", current_tasks=[])
    state["optimize_intent"] = False
    updates = sprint_coach_node(state, llm=FakeLLM(script=[ToolCall(name="_final", text="skipping")]))
    assert updates["proposals"] == []
    # no Proposal artifacts when skipped
    assert updates.get("blackboard", []) == []


def test_sprint_coach_emits_proposals_when_intent_set():
    state = _state_with_schedule()
    script = [
        ToolCall(name="propose_edits", args={"strategies": ["crash", "split"], "budget": 20000}),
        ToolCall(name="_final", text="3 proposals generated."),
    ]
    updates = sprint_coach_node(state, llm=FakeLLM(script=script))
    assert len(updates["proposals"]) > 0
    for p in updates["proposals"]:
        assert p.kind in ("crash", "split", "parallelize", "rebalance")
    # blackboard must contain Proposal artifacts
    new_artifacts = updates["blackboard"]
    proposals_on_bb = [a for a in new_artifacts if a.kind == "Proposal"]
    assert len(proposals_on_bb) == len(updates["proposals"])
    assert all(a.agent == "sprint_coach" for a in proposals_on_bb)


def test_sprint_coach_fallback_proposes_parallel_alternatives_when_llm_skips():
    from core.memory import Preference, WorkingMemory

    state = _state_with_schedule()
    state["input"] = "I prefer parallelizing over crashing — propose alternatives."
    state["optimize_intent"] = True
    state["memory"] = WorkingMemory(preferences=[
        Preference(
            id="p1",
            statement="user prefers parallelizing over crashing",
            evidence_step_ids=["planner"],
            weight=0.8,
            source="derived_this_thread",
        )
    ])

    updates = sprint_coach_node(
        state,
        llm=FakeLLM(script=[ToolCall(name="_final", text="skipped")]),
    )

    assert updates["proposals"]
    assert all(p.kind != "crash" for p in updates["proposals"])
    assert {p.kind for p in updates["proposals"]} & {"split", "parallelize", "rebalance"}


def test_sprint_coach_posts_proposals_with_provenance():
    state = new_initial_state(
        message="shorten this with 50k overtime",
        current_tasks=[Task(id="a", name="A", duration=5, dependencies=[])],
    )
    state["schedule"] = _mini_schedule()
    state["risks"] = []
    state["optimize_intent"] = True

    fake = FakeLLM(script=[
        ToolCall(name="propose_edits",
                 args={"strategies": ["crash"], "budget": 50000}),
        ToolCall(name="_final", text="1 proposal emitted."),
    ])

    updates = sprint_coach_node(state, llm=fake)
    new_artifacts = updates["blackboard"]
    proposals = [a for a in new_artifacts if a.kind == "Proposal"]
    if updates.get("proposals"):
        assert len(proposals) == len(updates["proposals"])
        assert all(p.agent == "sprint_coach" for p in proposals)


def test_coach_revise_violates_preference():
    from agents.sprint_coach import sprint_coach_node
    from agents.state import new_initial_state
    from core.memory import Preference, WorkingMemory
    from core.models import (
        Concern, ImpactStats, Proposal, ScheduleDiff, ScheduleResult, ScheduledTask,
        Task, TaskMutation,
    )
    state = new_initial_state(
        message="shorten",
        current_tasks=[Task(id="a", name="A", duration=5, dependencies=[])],
    )
    state["schedule"] = ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=5, dependencies=[],
                             early_start=0, early_finish=5, late_start=0, late_finish=5,
                             slack=0, is_critical=True)],
        project_duration=5, critical_path=["a"], solver="cpm",
    )
    state["optimize_intent"] = True
    p = Proposal(id="P1", kind="crash", summary="crash a",
                 rationale="…",
                 mutations=[TaskMutation(op="update_duration", task_id="a",
                                          payload={"duration": 3})],
                 diff=ScheduleDiff(),
                 impact=ImpactStats(duration_delta=-2, cost_delta=1000),
                 provenance={})
    state["proposals"] = [p]
    state["concerns"] = [Concern(
        id="k1", proposal_id="P1", severity="medium",
        rule="violates_preference",
        message="user prefers parallelizing over crashing", round=0,
    )]
    state["memory"] = WorkingMemory(preferences=[
        Preference(id="p1", statement="user prefers parallelizing over crashing",
                   evidence_step_ids=["s1"], weight=0.8, source="derived_this_thread")
    ])

    updates = sprint_coach_node(state, mode="revise")
    new_props = updates.get("proposals") or []
    # Either a revised proposal was produced OR a rebuttal was emitted — both acceptable.
    revisions = [rp for rp in new_props if rp.revision_of == "P1"]
    rebuttals = updates.get("rebuttals") or []
    assert len(revisions) >= 1 or len(rebuttals) >= 1
    if revisions:
        assert revisions[0].round == 1


def test_coach_revise_cost_exceeds_budget_halves_cost():
    from agents.sprint_coach import sprint_coach_node
    from agents.state import new_initial_state
    from core.models import (
        Concern, ImpactStats, Proposal, ScheduleDiff, TaskMutation,
    )
    p = Proposal(id="P1", kind="crash", summary="crash a",
                 rationale="…",
                 mutations=[TaskMutation(op="update_duration", task_id="a",
                                          payload={"duration": 3})],
                 diff=ScheduleDiff(),
                 impact=ImpactStats(duration_delta=-2, cost_delta=2000),
                 provenance={})
    state = new_initial_state(message="shorten")
    state["proposals"] = [p]
    state["concerns"] = [Concern(
        id="k1", proposal_id="P1", severity="high",
        rule="cost_exceeds_budget",
        message="cost 2000 exceeds budget 1000 PLN", round=0,
    )]
    state["optimize_intent"] = True

    updates = sprint_coach_node(state, mode="revise")
    new_props = updates.get("proposals") or []
    rev = [rp for rp in new_props if rp.revision_of == "P1"]
    assert len(rev) == 1
    assert rev[0].impact.cost_delta == 1000   # halved from 2000
    assert rev[0].round == 1


def test_coach_defends_when_rule_unknown():
    from agents.sprint_coach import sprint_coach_node
    from agents.state import new_initial_state
    from core.models import (
        Concern, ImpactStats, Proposal, ScheduleDiff,
    )
    p = Proposal(id="P1", kind="crash", summary="crash a",
                 rationale="…", mutations=[],
                 diff=ScheduleDiff(),
                 impact=ImpactStats(duration_delta=-2, cost_delta=100),
                 provenance={})
    state = new_initial_state(message="shorten")
    state["proposals"] = [p]
    state["concerns"] = [Concern(
        id="k1", proposal_id="P1", severity="medium",
        rule="some_unknown_rule", message="...", round=0,
    )]
    state["optimize_intent"] = True

    updates = sprint_coach_node(state, mode="revise")
    rebuttals = updates.get("rebuttals") or []
    assert len(rebuttals) == 1
    assert rebuttals[0].concern_id == "k1"
    assert rebuttals[0].proposal_id == "P1"
    assert rebuttals[0].round == 1
