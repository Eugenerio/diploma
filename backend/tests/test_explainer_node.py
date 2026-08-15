from agents.explainer import explainer_node
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from core.models import ScheduleResult, ScheduledTask, Task


def test_explainer_sets_reply_from_llm_text():
    state = new_initial_state(
        message="build it",
        current_tasks=[Task(id="a", name="A", duration=3, dependencies=[])],
    )
    state["schedule"] = ScheduleResult(
        tasks=[ScheduledTask(
            id="a", name="A", duration=3, dependencies=[],
            early_start=0, early_finish=3, late_start=0, late_finish=3,
            slack=0, is_critical=True,
        )],
        project_duration=3, critical_path=["a"], solver="cpm",
    )
    script = [ToolCall(name="_final", text="Your plan is 3 days, critical path: A.")]
    updates = explainer_node(state, llm=FakeLLM(script=script))
    assert "3 days" in updates["reply"]


def test_explainer_posts_reply_artifact():
    state = new_initial_state(message="explain please")
    fake = FakeLLM(script=[
        ToolCall(name="_final", text="Plan is 42 days."),
    ])

    updates = explainer_node(state, llm=fake)

    assert updates["reply"] == "Plan is 42 days."
    new_artifacts = updates["blackboard"]
    replies = [a for a in new_artifacts if a.kind == "Reply"]
    assert len(replies) == 1
    assert replies[0].payload["text"] == "Plan is 42 days."
    assert replies[0].agent == "explainer"
