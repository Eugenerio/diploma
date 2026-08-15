"""When brief_id is set, the first human message the Planner sees is
a multimodal content list (text + PDF bytes), not a plain string."""

from agents.planner import planner_node
from agents.llm import FakeLLM, ToolCall, LLMProtocol
from agents.state import new_initial_state
from core.brief_cache import brief_cache


class RecordingLLM(LLMProtocol):
    """Captures the conversation passed to invoke() for inspection."""

    def __init__(self, script):
        self._fake = FakeLLM(script=script)
        self.last_conversation = None

    def bind_tools(self, tool_specs):
        self._fake.bind_tools(tool_specs)

    def invoke(self, messages):
        self.last_conversation = list(messages)
        return self._fake.invoke(messages)


def test_planner_sees_multimodal_when_brief_attached():
    brief = brief_cache.put(
        filename="brief.pdf",
        mime_type="application/pdf",
        data=b"%PDF-1.4\nHELLO",
    )
    try:
        script = [ToolCall(name="_final", text="Read the brief.")]
        llm = RecordingLLM(script=script)
        state = new_initial_state(
            message="plan this project",
            brief_id=brief.id,
        )

        planner_node(state, llm=llm)

        assert llm.last_conversation is not None
        human = llm.last_conversation[-1]
        assert isinstance(human.content, list), (
            f"expected multimodal list, got {type(human.content)!r}"
        )
        kinds = [part.get("type") for part in human.content]
        assert "text" in kinds
        assert "media" in kinds
        media = next(p for p in human.content if p.get("type") == "media")
        assert media["mime_type"] == "application/pdf"
        assert media["data"] == brief.data
    finally:
        brief_cache.delete(brief.id)


def test_planner_sees_plain_string_when_no_brief():
    script = [ToolCall(name="_final", text="No brief.")]
    llm = RecordingLLM(script=script)
    state = new_initial_state(message="plan this project")

    planner_node(state, llm=llm)

    human = llm.last_conversation[-1]
    assert isinstance(human.content, str)
    assert human.content == "plan this project"
