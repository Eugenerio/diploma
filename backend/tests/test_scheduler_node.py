from agents.llm import FakeLLM, ToolCall
from agents.scheduler import scheduler_node
from agents.state import new_initial_state
from core.models import Task


def _tasks():
    return [
        Task(id="a", name="A", duration=3, dependencies=[], resources={"workers": 2}),
        Task(id="b", name="B", duration=2, dependencies=["a"], resources={"workers": 1}),
    ]


def test_scheduler_runs_cpm_when_no_capacities():
    state = new_initial_state(message="run it", current_tasks=_tasks())
    state["resource_capacities"] = None
    script = [
        ToolCall(name="compute_cpm", args={}),
        ToolCall(name="_final", text="CPM: 5 days."),
    ]
    updates = scheduler_node(state, llm=FakeLLM(script=script))
    assert updates["schedule"].project_duration == 5
    assert updates["schedule"].solver == "cpm"
    # Blackboard must contain a Schedule artifact
    kinds = [a.kind for a in updates["blackboard"]]
    assert "Schedule" in kinds


def test_scheduler_runs_rcpsp_when_capacities_set():
    state = new_initial_state(message="run it", current_tasks=_tasks())
    state["resource_capacities"] = {"workers": 3}
    script = [
        ToolCall(name="solve_rcpsp", args={}),
        ToolCall(name="_final", text="RCPSP: 5 days."),
    ]
    updates = scheduler_node(state, llm=FakeLLM(script=script))
    assert updates["schedule"].project_duration == 5
    assert updates["schedule"].solver in ("rcpsp", "cpm_fallback")
    # Blackboard must contain a Schedule artifact
    kinds = [a.kind for a in updates["blackboard"]]
    assert "Schedule" in kinds


def test_scheduler_infers_resource_demand_when_caps_are_tool_supplied():
    tasks = [
        Task(id="api_design", name="API Design and Specification", duration=10, dependencies=[]),
        Task(id="documentation", name="Technical Documentation", duration=15, dependencies=[]),
    ]
    state = new_initial_state(message="Add resource limits: at most 2 engineers and 1 writer", current_tasks=tasks)
    script = [
        ToolCall(name="solve_rcpsp", args={"resource_capacities": {"engineers": 2, "writer": 1}}),
        ToolCall(name="_final", text="RCPSP: resources capped."),
    ]

    updates = scheduler_node(state, llm=FakeLLM(script=script))

    assert updates["resource_capacities"] == {"engineer": 2, "writer": 1}
    scheduled_resources = {t.id: t.resources for t in updates["schedule"].tasks}
    assert scheduled_resources["api_design"] == {"engineer": 1}
    assert scheduled_resources["documentation"] == {"writer": 1}


def test_scheduler_ignores_llm_supplied_injected_rcpsp_args():
    tasks = [
        Task(id="api_design", name="API Design and Specification", duration=10, dependencies=[]),
        Task(id="documentation", name="Technical Documentation", duration=15, dependencies=[]),
    ]
    state = new_initial_state(
        message="Add resource limits: at most 2 engineers and 1 writer",
        current_tasks=tasks,
    )
    state["resource_capacities"] = {"engineer": 2, "writer": 1}
    script = [
        ToolCall(name="solve_rcpsp", args={
            "tasks": [{"id": "wrong", "name": "Wrong", "duration": 99, "dependencies": []}],
            "resource_capacities": {"engineers": 2, "writer": 1},
        }),
        ToolCall(name="_final", text="RCPSP: resources capped."),
    ]

    updates = scheduler_node(state, llm=FakeLLM(script=script))

    assert {t.id for t in updates["schedule"].tasks} == {"api_design", "documentation"}
    assert updates["resource_capacities"] == {"engineer": 2, "writer": 1}


def test_scheduler_falls_back_when_llm_skips_solver_tool():
    from core.models import ModelSelection

    state = new_initial_state(message="why is b critical?", current_tasks=_tasks())
    state["resource_capacities"] = {"workers": 3}
    state["model_selection"] = ModelSelection(
        kind="rcpsp",
        why=["tasks use constrained workers"],
        alternatives_considered=[],
    )

    updates = scheduler_node(
        state,
        llm=FakeLLM(script=[ToolCall(name="_final", text="scheduler done")]),
    )

    assert updates["schedule"].project_duration == 5
    assert updates["schedule"].solver in ("rcpsp", "cpm_fallback")
    assert "Schedule" in [a.kind for a in updates["blackboard"]]


def test_scheduler_posts_schedule_artifact():
    tasks = [
        Task(id="a", name="A", duration=2, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    state = new_initial_state(message="schedule this", current_tasks=tasks)

    fake = FakeLLM(script=[
        ToolCall(name="compute_cpm", args={}),
        ToolCall(name="_final", text="CPM: 5 days."),
    ])

    updates = scheduler_node(state, llm=fake)
    new_artifacts = updates["blackboard"]
    kinds = [a.kind for a in new_artifacts]
    assert "Schedule" in kinds
    schedule_art = next(a for a in new_artifacts if a.kind == "Schedule")
    assert schedule_art.agent == "scheduler"
    assert schedule_art.payload["project_duration"] == 5
    assert updates["schedule"].project_duration == 5


def test_scheduler_runs_pert_when_selected():
    from agents.llm import FakeLLM, ToolCall
    from agents.scheduler import scheduler_node
    from agents.state import new_initial_state
    from core.models import ModelSelection, PertEstimate, Task

    tasks = [
        Task(id="a", name="A", duration=4, dependencies=[],
             duration_estimate=PertEstimate(optimistic=2, most_likely=4, pessimistic=9)),
        Task(id="b", name="B", duration=3, dependencies=["a"],
             duration_estimate=PertEstimate(optimistic=1, most_likely=3, pessimistic=7)),
    ]
    state = new_initial_state(message="plan this stochastically", current_tasks=tasks)
    state["model_selection"] = ModelSelection(kind="pert", why=["variance"], alternatives_considered=[])

    fake = FakeLLM(script=[
        ToolCall(name="compute_pert", args={}),
        ToolCall(name="_final", text="PERT: expected 7.8 days"),
    ])

    updates = scheduler_node(state, llm=fake)
    art_kinds = [a.kind for a in updates["blackboard"]]
    assert "StochasticResult" in art_kinds
    assert updates["stochastic_result"].expected_project_duration > 0
    assert "Schedule" in art_kinds


def test_scheduler_synthesizes_pert_estimates_from_percentage_instruction():
    from core.models import ModelSelection

    tasks = [
        Task(id="cad_design", name="CAD Design & Simulation", duration=20, dependencies=[]),
        Task(id="procurement", name="Long-lead Item Procurement", duration=12, dependencies=[]),
        Task(id="engine_test", name="Engine Bench Testing", duration=10, dependencies=["cad_design"]),
    ]
    state = new_initial_state(
        message=(
            "Re-plan with three-point duration estimates - assume 20% optimism "
            "and 50% pessimism on engineering tasks."
        ),
        current_tasks=tasks,
    )
    state["model_selection"] = ModelSelection(
        kind="pert",
        why=["three-point duration estimates requested"],
        alternatives_considered=[],
    )

    fake = FakeLLM(script=[
        ToolCall(name="compute_pert", args={}),
        ToolCall(name="_final", text="PERT done."),
    ])

    updates = scheduler_node(state, llm=fake)

    assert updates["stochastic_result"].std_dev > 0
    assert updates["schedule"].solver == "pert"
    updated = {t.id: t for t in updates["current_tasks"]}
    assert updated["cad_design"].duration_estimate.optimistic == 16
    assert updated["cad_design"].duration_estimate.most_likely == 20
    assert updated["cad_design"].duration_estimate.pessimistic == 30
    assert updated["procurement"].duration_estimate is None
