def test_explainer_qa_uses_why_tool():
    from agents.explainer import explainer_node
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state
    from core.models import ScheduledTask, ScheduleResult, Task

    state = new_initial_state(message="why is b on the critical path?")
    state["current_tasks"] = [Task(id="a", name="A", duration=3, dependencies=[]),
                              Task(id="b", name="B", duration=4, dependencies=["a"])]
    state["schedule"] = ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=3, dependencies=[],
                             early_start=0, early_finish=3, late_start=0, late_finish=3,
                             slack=0, is_critical=True),
               ScheduledTask(id="b", name="B", duration=4, dependencies=["a"],
                             early_start=3, early_finish=7, late_start=3, late_finish=7,
                             slack=0, is_critical=True)],
        project_duration=7, critical_path=["a", "b"], solver="cpm",
    )
    state["qa_intent"] = True

    fake = FakeLLM(script=[
        ToolCall(name="explain_critical_path", args={"task_id": "b"}),
        ToolCall(name="_final", text="b is on the CP because a has zero slack."),
    ])

    updates = explainer_node(state, llm=fake)
    kinds = [a.kind for a in updates["blackboard"]]
    assert "Reply" in kinds
    reply = next(a for a in updates["blackboard"] if a.kind == "Reply")
    # Either the provenance chain is populated OR it's None (if no upstream artifact existed)
    # Here we expect some trigger from the tool-call artifact chain.
    assert "provenance" in reply.payload


def test_explainer_synthesis_unchanged_for_no_qa_intent():
    from agents.explainer import explainer_node
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state

    state = new_initial_state(message="thanks")
    state["qa_intent"] = False
    fake = FakeLLM(script=[ToolCall(name="_final", text="You're welcome.")])
    updates = explainer_node(state, llm=fake)
    assert updates["reply"] == "You're welcome."


def test_explainer_simulate_change_accepts_json_string_payload():
    from agents.explainer import explainer_node
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state
    from core.models import ModelSelection, ScheduledTask, ScheduleResult, Task

    state = new_initial_state(message="what if a takes 3 days?")
    state["current_tasks"] = [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    state["schedule"] = ScheduleResult(
        tasks=[
            ScheduledTask(id="a", name="A", duration=5, dependencies=[],
                          early_start=0, early_finish=5, late_start=0, late_finish=5,
                          slack=0, is_critical=True),
            ScheduledTask(id="b", name="B", duration=3, dependencies=["a"],
                          early_start=5, early_finish=8, late_start=5, late_finish=8,
                          slack=0, is_critical=True),
        ],
        project_duration=8,
        critical_path=["a", "b"],
        solver="cpm",
    )
    state["model_selection"] = ModelSelection(kind="cpm", why=[], alternatives_considered=[])
    state["qa_intent"] = True

    fake = FakeLLM(script=[
        ToolCall(
            name="simulate_change",
            args={"task_id": "a", "op": "update_duration", "payload": '{"duration": 3}'},
        ),
        ToolCall(name="_final", text="The project would finish in 6 days."),
    ])

    updates = explainer_node(state, llm=fake)

    tool_results = [a for a in updates["blackboard"] if a.kind == "ToolResult"]
    assert tool_results
    result = tool_results[0].payload["result"]
    assert result["duration_delta"] == -2
    assert "error" not in result


def test_explainer_simulate_change_derives_model_selection_from_schedule():
    from agents.explainer import explainer_node
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state
    from core.models import ScheduledTask, ScheduleResult, Task

    state = new_initial_state(message="what if a takes 3 days?")
    state["current_tasks"] = [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=3, dependencies=["a"]),
    ]
    state["schedule"] = ScheduleResult(
        tasks=[
            ScheduledTask(id="a", name="A", duration=5, dependencies=[],
                          early_start=0, early_finish=5, late_start=0, late_finish=5,
                          slack=0, is_critical=True),
            ScheduledTask(id="b", name="B", duration=3, dependencies=["a"],
                          early_start=5, early_finish=8, late_start=5, late_finish=8,
                          slack=0, is_critical=True),
        ],
        project_duration=8,
        critical_path=["a", "b"],
        solver="cpm",
    )
    state["model_selection"] = None
    state["qa_intent"] = True

    fake = FakeLLM(script=[
        ToolCall(
            name="simulate_change",
            args={"task_id": "a", "op": "update_duration", "payload": {"duration": 3}},
        ),
        ToolCall(name="_final", text="The project would finish in 6 days."),
    ])

    updates = explainer_node(state, llm=fake)

    tool_results = [a for a in updates["blackboard"] if a.kind == "ToolResult"]
    assert tool_results[0].payload["result"]["duration_delta"] == -2


def test_explainer_simulate_change_returns_deterministic_what_if_summary():
    from agents.explainer import explainer_node
    from agents.llm import FakeLLM, ToolCall
    from agents.state import new_initial_state
    from core.models import ModelSelection, ScheduleResult, Task
    from scheduling.cpm import compute_cpm

    tasks = [
        Task(id="api_design", name="API Design", duration=4, dependencies=[]),
        Task(
            id="core_engine_dev",
            name="Core Engine Development",
            duration=12,
            dependencies=["api_design"],
        ),
        Task(id="official_launch", name="Official Launch", duration=1,
             dependencies=["core_engine_dev"]),
    ]
    scheduled, duration, critical = compute_cpm(tasks)

    state = new_initial_state(
        message="What if core_engine takes 50% longer than planned?",
        current_tasks=tasks,
    )
    state["schedule"] = ScheduleResult(
        tasks=scheduled,
        project_duration=duration,
        critical_path=critical,
        solver="cpm",
    )
    state["model_selection"] = ModelSelection(kind="cpm", why=[], alternatives_considered=[])
    state["qa_intent"] = True

    fake = FakeLLM(script=[
        ToolCall(
            name="simulate_change",
            args={
                "task_id": "core_engine",
                "op": "update_duration",
                "payload": {"percent": 50},
            },
        ),
        ToolCall(name="_final", text=""),
    ])

    updates = explainer_node(state, llm=fake)

    assert "What-if only" in updates["reply"]
    assert "committed schedule" in updates["reply"]
    assert "projected duration is 23 days" in updates["reply"]
    assert "Risk count changes" in updates["reply"]
    what_if = next(a for a in updates["blackboard"] if a.kind == "WhatIf")
    assert what_if.payload["task_id"] == "core_engine_dev"
    assert what_if.payload["before_project_duration"] == 17
    assert what_if.payload["after_project_duration"] == 23
    assert what_if.payload["duration_delta"] == 6
    assert what_if.payload["committed_schedule_mutated"] is False
    assert "risk_delta" in what_if.payload
