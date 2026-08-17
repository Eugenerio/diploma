"""Demo endpoints.

GET /api/demo                — the 24-task construction task list (unchanged).
GET /api/demo/fixtures       — which sessions can be replayed.
GET /api/demo/replay         — a complete pre-computed session, paused at the
                               approval gate, with **zero model calls**.

The replay exists so the system can be evaluated without spending API quota, and
in particular so the human-in-the-loop approval gate can be reached with no key
configured at all. It runs the real graph — same nodes, same tools, same
interrupt — against a checked-in fixture with a scripted model substitute, so
what the reviewer sees is a real session rather than a mock-up.

The paused thread is registered here so `/api/chat/resume` can finish it with the
same substitute: pressing Accept on a demo proposal must not turn into a live
model call. Follow-up *messages* on a demo thread are ordinary turns and do use
the model.
"""

from __future__ import annotations

import logging
import uuid
from collections import OrderedDict
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Query

from agents.graph import get_shared_checkpointer
from agents.llm import FakeLLM, ToolCall
from core.memory import WorkingMemory
from core.models import DemoFixture, DemoReplayResponse, summarize_usage_records
from data import DEMO_RESOURCE_CAPACITIES, DEMO_TASKS
from evaluation.session import (
    DEFAULT_FIXTURE,
    PRE_APPROVAL_SCRIPT_LENGTH,
    fixture_names,
    load_fixture,
    replay_script,
    run_replay,
)

router = APIRouter()
log = logging.getLogger("api.demo")

# thread_id → the remaining scripted turns for that thread's resume. Bounded so
# a long-lived server cannot accumulate demo sessions indefinitely.
_MAX_TRACKED_DEMO_THREADS = 32
_demo_threads: "OrderedDict[str, list[ToolCall]]" = OrderedDict()


def register_demo_thread(thread_id: str, resume_script: list[ToolCall]) -> None:
    _demo_threads[thread_id] = list(resume_script)
    _demo_threads.move_to_end(thread_id)
    while len(_demo_threads) > _MAX_TRACKED_DEMO_THREADS:
        _demo_threads.popitem(last=False)


def demo_llm_factory(thread_id: Optional[str]) -> Optional[Callable[[], Any]]:
    """A scripted LLM for a demo thread, or None for an ordinary thread.

    `routes/chat.py` consults this before resuming, so completing the approval
    flow on a demo session stays offline.
    """
    if not thread_id:
        return None
    script = _demo_threads.get(thread_id)
    if script is None:
        return None
    llm = FakeLLM(script=list(script))
    return lambda: llm


def _reset_demo_threads() -> None:
    """Test hook — drop all tracked demo threads."""
    _demo_threads.clear()


@router.get("/api/demo")
def get_demo():
    log.info("Loading demo project: %d tasks", len(DEMO_TASKS))
    return {
        "tasks": [t.model_dump() for t in DEMO_TASKS],
        "resource_capacities": DEMO_RESOURCE_CAPACITIES,
    }


@router.get("/api/demo/fixtures", response_model=list[DemoFixture])
def get_demo_fixtures() -> list[DemoFixture]:
    out: list[DemoFixture] = []
    for name in fixture_names():
        fixture = load_fixture(name)
        out.append(DemoFixture(
            name=name,
            description=fixture.get("description", ""),
            task_count=len(fixture.get("tasks") or []),
        ))
    return out


@router.get("/api/demo/replay", response_model=DemoReplayResponse)
def get_demo_replay(
    fixture: str = Query(DEFAULT_FIXTURE, description="Fixture name to replay"),
) -> DemoReplayResponse:
    try:
        data = load_fixture(fixture)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    thread_id = f"demo-{uuid.uuid4().hex[:12]}"
    script = replay_script(data)

    log.info("Replaying fixture %s on thread %s (no model calls)", fixture, thread_id)
    session = run_replay(
        data,
        thread_id=thread_id,
        checkpointer=get_shared_checkpointer(),
        script=script,
    )

    # Whatever the paused turn did not consume is what the resumed run needs.
    consumed = min(PRE_APPROVAL_SCRIPT_LENGTH, len(script))
    register_demo_thread(thread_id, script[consumed:])

    values = session.values
    memory = values.get("memory")
    if isinstance(memory, dict):
        memory = WorkingMemory(**memory)

    return DemoReplayResponse(
        fixture=data["name"],
        description=data.get("description", ""),
        message=session.message,
        reply=values.get("reply") or _gate_reply(values),
        thread_id=thread_id,
        awaiting_approval=session.interrupted,
        used_live_model=False,
        tasks=values.get("current_tasks") or [],
        people=values.get("people") or [],
        resource_capacities=(
            values.get("resource_capacities") or data.get("resource_capacities") or {}
        ),
        schedule=values.get("schedule"),
        schedule_pre_edit=values.get("schedule_pre_edit"),
        risks=values.get("risks") or [],
        proposals=values.get("proposals") or [],
        concerns=values.get("concerns") or [],
        artifacts=values.get("blackboard") or [],
        phases=session.phases,
        memory=memory or WorkingMemory(),
        model_selection=values.get("model_selection"),
        stochastic_result=values.get("stochastic_result"),
        token_usage=summarize_usage_records(_usage_records(values)),
    )


def _usage_records(values: dict) -> list[dict]:
    """The usage of every model call in the replayed turn."""
    out: list[dict] = []
    for artifact in values.get("blackboard") or []:
        usage = artifact.get("usage") if isinstance(artifact, dict) else getattr(artifact, "usage", None)
        if usage is None:
            continue
        out.append(usage if isinstance(usage, dict) else usage.model_dump())
    return out


def _gate_reply(values: dict) -> str:
    """What the assistant says while paused. The Explainer has not run yet — the
    graph is parked at the interrupt — so the gate needs its own line."""
    count = len(values.get("proposals") or [])
    schedule = values.get("schedule")
    duration = getattr(schedule, "project_duration", None)
    head = (
        f"Baseline schedule: {duration} days."
        if isinstance(duration, int) else "Baseline schedule computed."
    )
    return (
        f"{head} Sprint Coach proposed {count} change"
        f"{'' if count == 1 else 's'} — accept or reject each one below. "
        "Nothing is applied until you submit."
    )
