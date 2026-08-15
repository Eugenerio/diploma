from agents.llm import FakeLLM, ToolCall
from agents.modeler import modeler_node
from agents.state import new_initial_state
from core.models import PertEstimate, Task


def test_modeler_picks_cpm_for_simple_tasks():
    state = new_initial_state(
        message="plan a simple sequence",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    fake = FakeLLM(script=[
        ToolCall(name="pick_solver", args={
            "kind": "cpm",
            "why": ["no resources", "no duration_estimate", "no budget/deadline constraint"],
            "alternatives_considered": [],
        }),
        ToolCall(name="_final", text="picked CPM"),
    ])
    updates = modeler_node(state, llm=fake)
    assert "model_selection" in updates
    assert updates["model_selection"].kind == "cpm"

    kinds = [a.kind for a in updates["blackboard"]]
    assert "ModelSelection" in kinds


def test_modeler_picks_pert_when_estimates_present():
    tasks = [Task(id="a", name="A", duration=5, dependencies=[],
                  duration_estimate=PertEstimate(optimistic=3, most_likely=5, pessimistic=10))]
    state = new_initial_state(message="weather risk on outdoor", current_tasks=tasks)
    fake = FakeLLM(script=[
        ToolCall(name="pick_solver", args={
            "kind": "pert",
            "why": ["task a carries a PertEstimate (a=3,m=5,b=10)"],
            "alternatives_considered": [{"kind": "cpm", "why_rejected": "ignores variance"}],
        }),
        ToolCall(name="_final", text="picked PERT"),
    ])
    updates = modeler_node(state, llm=fake)
    assert updates["model_selection"].kind == "pert"
