"""Run a checked-in fixture through the real graph with a FakeLLM.

One place for "replay a scripted session offline", shared by the zero-quota demo
route and the trace exporter. No network, no API key, no `GeminiLLM` anywhere in
the call path.

The fixture files are the *evaluation* inputs, so nothing here writes to them or
depends on fields the harness does not already read — the Chapter 6 numbers must
not move because the demo needed a different message.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from agents.graph import build_graph, make_memory_checkpointer, phase_event_for
from agents.llm import FakeLLM, ToolCall
from agents.state import new_initial_state
from langgraph.types import Command
from core.models import PhaseEvent, Person, Task

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# Fixture stem → the name used in URLs and CLI flags. The construction fixture
# is the professor's 24-task problem and is the default everywhere.
FIXTURE_ALIASES: dict[str, str] = {
    "construction": "construction",
    "event": "event_planning",
    "event_planning": "event_planning",
    "software": "software",
}

DEFAULT_FIXTURE = "construction"


def fixture_names() -> list[str]:
    """Canonical fixture names, in a stable order."""
    return sorted(p.stem for p in FIXTURES_DIR.glob("*.json"))


def load_fixture(name: str) -> dict:
    stem = FIXTURE_ALIASES.get(name, name)
    path = FIXTURES_DIR / f"{stem}.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"unknown fixture {name!r}; available: {', '.join(fixture_names())}"
        )
    with path.open() as f:
        return json.load(f)


def solver_tool_for(fixture: dict) -> str:
    """Which solver the Modeler would commit to for this fixture's shape.

    Derived from the data rather than read out of the fixture's own script, so
    the replay does not silently depend on the ordering of that script.
    """
    return "solve_rcpsp" if fixture.get("resource_capacities") else "compute_cpm"


def replay_message(fixture: dict) -> str:
    """The user turn the replay performs.

    The fixture's own message only asks for a schedule, which never reaches
    `await_approval`. The replay has to exercise the approval gate — that is the
    part the reviewer could not find — so it also asks for alternatives, which
    is what sets `optimize_intent`.
    """
    return f"{fixture['message']} Then propose alternatives to shorten it."


def replay_script(fixture: dict) -> list[ToolCall]:
    """The scripted model turns for a full replay, gate and resume included.

    Entries 1–7 carry the turn up to `await_approval`; the rest are consumed by
    the resumed run after the user decides. Spare `_final` entries at the end are
    harmless — FakeLLM simply never reaches them.
    """
    solver = solver_tool_for(fixture)
    kind = "rcpsp" if solver == "solve_rcpsp" else "cpm"
    why = (
        ["resource capacities are declared, so capacity must constrain the plan"]
        if kind == "rcpsp"
        else ["no resource capacities are declared, so precedence alone governs"]
    )
    rejected = (
        [{"kind": "cpm", "why_rejected": "ignores the declared capacities"}]
        if kind == "rcpsp"
        else [{"kind": "rcpsp", "why_rejected": "no capacities to respect"}]
    )
    return [
        # --- up to the approval gate ---
        ToolCall(name="_final", text="planner: tasks already loaded, passing through"),
        ToolCall(name="pick_solver",
                 args={"kind": kind, "why": why, "alternatives_considered": rejected}),
        ToolCall(name="_final", text=f"modeler: committed to {kind}"),
        ToolCall(name=solver, args={}),
        ToolCall(name="_final", text="scheduler: baseline schedule computed"),
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="quality: risk rules applied"),
        ToolCall(name="propose_edits",
                 args={"strategies": ["split", "parallelize", "crash"], "budget": 0}),
        ToolCall(name="_final", text="sprint_coach: proposing schedule edits"),
        # --- after the user decides ---
        ToolCall(name="analyze_risks", args={}),
        ToolCall(name="_final", text="quality: risks re-checked on the new schedule"),
        ToolCall(name="_final",
                 text="The schedule has been updated with your accepted proposals."),
        # --- spare, in case a node needs one more round ---
        ToolCall(name="_final", text="done"),
        ToolCall(name="_final", text="done"),
    ]


#: How many script entries the pre-approval part of the turn consumes:
#: planner 1 · modeler 2 · scheduler 2 · quality_a 2 · sprint_coach 2.
PRE_APPROVAL_SCRIPT_LENGTH = 9


@dataclass
class ReplaySession:
    """The outcome of a replayed turn."""

    fixture: str
    thread_id: str
    message: str
    values: dict[str, Any]
    interrupted: bool
    phases: list[PhaseEvent] = field(default_factory=list)
    llm: Optional[FakeLLM] = None
    # Kept so a caller can resume the paused turn on the same thread.
    graph: Optional[Any] = None
    config: Optional[dict] = None


def run_replay(
    fixture: dict,
    *,
    thread_id: str,
    checkpointer: Any = None,
    script: Optional[list[ToolCall]] = None,
    node_wrapper: Optional[Any] = None,
) -> ReplaySession:
    """Stream one scripted turn and return the resulting state.

    `checkpointer` should be the shared saver when the caller wants the paused
    thread to be resumable through `/api/chat/resume`; pass None for a throwaway
    in-process one. Some checkpointer is always needed: the interrupt at
    `await_approval` only exists with one, and the final state is read back
    through `graph.get_state`.
    """
    if checkpointer is None:
        checkpointer = make_memory_checkpointer()

    tasks = [Task(**t) for t in fixture["tasks"]]
    people = [Person(**p) for p in fixture.get("people") or []]
    llm = FakeLLM(script=list(script if script is not None else replay_script(fixture)))

    graph = build_graph(
        llm_factory=lambda: llm,
        existing_checkpointer=checkpointer,
        node_wrapper=node_wrapper,
    )
    config = {"configurable": {"thread_id": thread_id}}

    state = new_initial_state(
        message=replay_message(fixture),
        current_tasks=tasks,
        resource_capacities=fixture.get("resource_capacities"),
        people=people,
    )

    phases: list[PhaseEvent] = []
    for mode, chunk in graph.stream(state, config=config, stream_mode=["tasks", "updates"]):
        if mode != "tasks":
            continue
        if "result" in chunk or "error" in chunk:
            continue        # completion, not entry
        event = phase_event_for(str(chunk.get("name") or ""))
        if event is not None:
            phases.append(event)

    snapshot = graph.get_state(config=config)
    return ReplaySession(
        fixture=fixture["name"],
        thread_id=thread_id,
        message=state["input"],
        values=(snapshot.values if snapshot else {}) or {},
        interrupted=bool(snapshot and snapshot.next),
        phases=phases,
        llm=llm,
        graph=graph,
        config=config,
    )


def resume_replay(
    session: ReplaySession,
    decisions: list[dict[str, Any]],
) -> ReplaySession:
    """Continue a session parked at `await_approval` with the given decisions.

    Reuses the session's graph, checkpointer and FakeLLM, so the scripted turns
    carry on from where the paused run left off — the same thing
    `/api/chat/resume` does for a demo thread.
    """
    if session.graph is None or session.config is None:
        raise ValueError("this session cannot be resumed: no graph was retained")

    phases: list[PhaseEvent] = []
    stream = session.graph.stream(
        Command(resume={"approvals": decisions}),
        config=session.config,
        stream_mode=["tasks", "updates"],
    )
    for mode, chunk in stream:
        if mode != "tasks":
            continue
        if "result" in chunk or "error" in chunk:
            continue
        event = phase_event_for(str(chunk.get("name") or ""))
        if event is not None:
            phases.append(event)

    snapshot = session.graph.get_state(config=session.config)
    return ReplaySession(
        fixture=session.fixture,
        thread_id=session.thread_id,
        message=session.message,
        values=(snapshot.values if snapshot else {}) or {},
        interrupted=bool(snapshot and snapshot.next),
        phases=phases,
        llm=session.llm,
        graph=session.graph,
        config=session.config,
    )
