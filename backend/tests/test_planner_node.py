"""Planner node produces draft_tasks when the user describes a project."""

from agents.planner import planner_node
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.models import Task


def test_planner_emits_tasks_when_user_describes_project():
    script = [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 3, "dependencies": []},
            {"id": "b", "name": "B", "duration": 2, "dependencies": ["a"]},
        ]}),
        ToolCall(name="_final", text="Drafted 2 tasks."),
    ]
    state = new_initial_state(message="plan a 5-day sprint")
    updates = planner_node(state, llm=FakeLLM(script=script))
    assert updates["draft_tasks"] is not None
    assert len(updates["draft_tasks"]) == 2
    assert updates["draft_tasks"][0].id == "a"
    kinds = [a.kind for a in updates["blackboard"]]
    assert "ToolCall" in kinds  # tool_call + tool_result + message
    assert "ToolResult" in kinds
    assert "Message" in kinds


def test_planner_passes_through_when_no_changes():
    script = [
        ToolCall(name="_final", text="No task changes — passing through."),
    ]
    state = new_initial_state(
        message="what is the critical path?",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    updates = planner_node(state, llm=FakeLLM(script=script))
    assert updates.get("draft_tasks") is None
    assert any(a.kind == "Message" for a in updates["blackboard"])


def test_planner_returns_blackboard_new_with_draft_artifact():
    state = new_initial_state(message="plan a simple house")
    fake = FakeLLM(script=[
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "foundations", "name": "Foundations", "duration": 5, "dependencies": []},
            {"id": "walls",       "name": "Walls",       "duration": 7, "dependencies": ["foundations"]},
        ]}),
        ToolCall(name="_final", text="Drafted."),
    ])

    updates = planner_node(state, llm=fake)

    assert "blackboard" in updates
    new_artifacts = updates["blackboard"]
    kinds = [a.kind for a in new_artifacts]
    assert "Draft" in kinds
    assert "ToolCall" in kinds
    assert "ToolResult" in kinds
    assert "Message" in kinds

    draft = next(a for a in new_artifacts if a.kind == "Draft")
    assert draft.agent == "planner"
    assert [t.id for t in draft.payload["tasks"]] == ["foundations", "walls"]

    assert len(updates["current_tasks"]) == 2


def test_planner_extracts_and_persists_constraints():
    from agents.llm import FakeLLM, ToolCall
    from agents.planner import planner_node
    from agents.state import new_initial_state
    from core.memory import WorkingMemory

    state = new_initial_state(message="shorten with 50k PLN overtime budget by day 60")
    fake = FakeLLM(script=[
        ToolCall(name="extract_constraints", args={
            "user_message": "shorten with 50k PLN overtime budget by day 60",
            "source_step_id": "user",
        }),
        ToolCall(name="_final", text="Noted constraints."),
    ])

    updates = planner_node(state, llm=fake)

    assert "memory" in updates
    new_mem: WorkingMemory = updates["memory"]
    kinds = {c.kind for c in new_mem.constraints}
    assert "budget" in kinds
    assert "deadline" in kinds

    new_artifacts = updates["blackboard"]
    ce = [a for a in new_artifacts if a.kind == "ConstraintExtraction"]
    assert len(ce) == 1
    assert ce[0].agent == "planner"


def test_planner_extracts_constraints_even_when_llm_skips_tool():
    """Regression: user typed 'change the budget to 5kk' and the Planner LLM
    decided it was a pass-through turn — never called extract_constraints —
    so memory.constraints stayed empty and the TopBar budget badge never
    updated. Planner must always run extract_constraints deterministically
    on state['input'] regardless of LLM behaviour."""
    from agents.llm import FakeLLM, ToolCall
    from agents.planner import planner_node
    from agents.state import new_initial_state
    from core.memory import WorkingMemory

    state = new_initial_state(
        message="change the budget to 5kk",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    # LLM treats the message as pass-through — emits no tool calls beyond _final.
    fake = FakeLLM(script=[
        ToolCall(name="_final", text="No task changes — passing through."),
    ])

    updates = planner_node(state, llm=fake)

    assert "memory" in updates, "planner must update memory even on pass-through turns"
    new_mem: WorkingMemory = updates["memory"]
    budgets = [c for c in new_mem.constraints if c.kind == "budget"]
    assert len(budgets) == 1
    assert budgets[0].value["amount"] == 5_000_000
    assert budgets[0].value["currency"] == "PLN"

    ce = [a for a in updates["blackboard"] if a.kind == "ConstraintExtraction"]
    assert len(ce) == 1


def test_planner_extracts_resource_caps_even_when_llm_skips_tool():
    state = new_initial_state(
        message="Add resource limits: at most 2 engineers and 1 writer concurrently.",
        current_tasks=[Task(id="api_design", name="API Design", duration=10, dependencies=[])],
    )
    fake = FakeLLM(script=[
        ToolCall(name="_final", text="No task changes — passing through."),
    ])

    updates = planner_node(state, llm=fake)

    assert updates["resource_capacities"] == {"engineer": 2, "writer": 1}
    caps = [c for c in updates["memory"].constraints if c.kind == "resource_cap"]
    assert {c.value["resource"]: c.value["capacity"] for c in caps} == {
        "engineer": 2,
        "writer": 1,
    }


def test_planner_does_not_apply_optimization_alternatives_directly():
    current = [Task(id="a", name="A", duration=10, dependencies=[])]
    state = new_initial_state(
        message="I prefer parallelizing over crashing — propose alternatives.",
        current_tasks=current,
    )
    fake = FakeLLM(script=[
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "A", "duration": 5, "dependencies": []},
        ]}),
        ToolCall(name="_final", text="I changed the plan."),
    ])

    updates = planner_node(state, llm=fake)

    assert updates.get("current_tasks") is None
    assert updates.get("draft_tasks") is None
    assert updates["memory"].preferences
    draft = next(a for a in updates["blackboard"] if a.kind == "Draft")
    assert draft.payload["passthrough"] is True
