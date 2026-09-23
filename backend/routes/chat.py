"""SSE endpoints for the 5-agent graph.

POST /api/chat/stream — start a new turn. Returns SSE with artifact + complete |
                         awaiting_approval events.
POST /api/chat/resume — resume a paused graph with user decisions.

SSE frame format:
    event: <type>\n
    data: <json>\n\n

The graph runs in a background thread. Its `stream` iterator yields LangGraph
updates per-node; we repackage each update's `blackboard` delta as `artifact`
events. A seen-set of step_ids ensures the same artifact is never re-emitted
across consecutive deltas. If the graph hits an interrupt, we emit
`awaiting_approval` with the thread_id + proposals. When the graph finishes,
we emit `complete`.

Two additive frame kinds sit alongside those:
    phase — one per node *entry*, mapping the node onto a user-facing phase, so
            the UI can always say what the system is doing and, above all, when
            it has paused for a decision.
    error — a typed LLMErrorEvent for a model-provider failure, naming the node
            it happened at. The turn continues afterwards where it can.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from typing import Any, AsyncGenerator, Callable

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from langgraph.types import Command

from agents.graph import build_graph, get_shared_checkpointer, phase_event_for
from agents.llm import GeminiLLM, LLMError, is_llm_error_payload, llm_error_event
from agents.state import new_initial_state
from core.memory import WorkingMemory
from core.models import (
    ChatRequest,
    ChatResumeRequest,
    LLMErrorEvent,
    TurnUsage,
    summarize_usage_records,
)

router = APIRouter()
log = logging.getLogger("api.chat")


# Module-level LLM factory so tests can monkeypatch.
LLM_FACTORY: Callable[[], Any] = lambda: GeminiLLM()


def _frame(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n".encode()


def _serialize_memory(mem: Any) -> dict:
    """Serialize a WorkingMemory to a plain dict, handling both the model
    instance and the raw-dict form that the checkpointer may return."""
    if mem is None:
        return WorkingMemory().model_dump()
    if isinstance(mem, dict):
        return WorkingMemory(**mem).model_dump()
    # WorkingMemory instance
    return mem.model_dump()


def _dump(x: Any) -> Any:
    """Serialize a Pydantic model to a dict; pass through dicts/None unchanged
    (the checkpointer may return either form)."""
    return x.model_dump() if hasattr(x, "model_dump") else x


def summarize_turn_usage(records: list[dict]) -> TurnUsage:
    """Total this turn's model calls. Thin alias over the shared summariser so
    the demo route can reuse it without importing this module."""
    return summarize_usage_records(records)


def _run_graph_in_thread(
    *,
    graph: Any,
    invoker: Callable[[], Any],
    thread_id: str,
    queue: asyncio.Queue,
    loop: asyncio.AbstractEventLoop,
):
    """Run graph.stream() in a thread; push events into the asyncio queue."""
    try:
        seen_artifact_ids: set[str] = set()
        seen_task_ids: set[str] = set()
        final_state: dict = {}
        # Accumulated from the artefacts THIS stream emits. The blackboard in
        # state accumulates across the whole thread, so totalling that would
        # count earlier turns again.
        turn_usage: list[dict] = []

        for mode, chunk in invoker():
            # stream_mode=["tasks", "updates"] yields (mode, chunk) pairs.
            #
            # "tasks" fires twice per node — once on entry (no "result" key yet)
            # and once on completion. The entry chunk is what makes the phase
            # visible *while* the node runs; "updates" only arrives after it has
            # finished, which is too late to say "Computing the schedule".
            if mode == "tasks":
                if "result" in chunk or "error" in chunk:
                    continue        # completion, not entry
                task_id = str(chunk.get("id") or "")
                if task_id and task_id in seen_task_ids:
                    continue        # LangGraph retried the task; one event only
                seen_task_ids.add(task_id)
                event = phase_event_for(str(chunk.get("name") or ""))
                if event is not None:
                    loop.call_soon_threadsafe(
                        queue.put_nowait, ("phase", event.model_dump()),
                    )
                continue

            update = chunk
            # LangGraph stream_mode="updates" yields {node_name: {state_delta}}
            for node_name, delta in update.items():
                if not isinstance(delta, dict):
                    continue
                for k, v in delta.items():
                    final_state[k] = v

                # Emit artifact events for newly-appended blackboard entries
                for art in delta.get("blackboard", []) or []:
                    # art may be a dict (after checkpointer serialize/deserialize)
                    # or an Artifact instance
                    step_id = art.get("step_id") if isinstance(art, dict) else art.step_id
                    if not step_id:
                        log.warning("blackboard artifact missing step_id, skipping: %r", art)
                        continue
                    if step_id in seen_artifact_ids:
                        continue
                    seen_artifact_ids.add(step_id)
                    payload = art if isinstance(art, dict) else art.model_dump(mode="json")
                    loop.call_soon_threadsafe(queue.put_nowait, ("artifact", {"artifact": payload}))

                    # A typed Error artifact means an agent's model call failed
                    # while the graph carried on. Re-emit it as an `error`
                    # frame so the client can say so, stamped with the node
                    # LangGraph actually ran (the agent name alone cannot
                    # distinguish quality_a from quality_b).
                    usage = payload.get("usage") if isinstance(payload, dict) else None
                    if usage:
                        # The node is known here even when the LLM layer could
                        # not name it.
                        usage = {**usage, "node": usage.get("node") or str(node_name)}
                        turn_usage.append(usage)

                    art_payload = payload.get("payload") if isinstance(payload, dict) else None
                    if payload.get("kind") == "Error" and is_llm_error_payload(art_payload):
                        event = LLMErrorEvent(**{**art_payload,
                                                 "failed_at_node": str(node_name)})
                        loop.call_soon_threadsafe(
                            queue.put_nowait, ("error", event.model_dump()),
                        )

        # Read the authoritative state from the checkpointer. Using the
        # accumulated deltas misses any field that wasn't re-emitted on this
        # turn (e.g. current_tasks when the Planner passes through), which
        # would cause the client to lose tasks between turns.
        snapshot = graph.get_state(config={"configurable": {"thread_id": thread_id}})
        is_interrupted = bool(snapshot and snapshot.next)
        state_values = (snapshot.values if snapshot else {}) or final_state

        if is_interrupted:
            proposals = [_dump(p) for p in state_values.get("proposals", []) or []]
            loop.call_soon_threadsafe(queue.put_nowait, (
                "awaiting_approval",
                {
                    "thread_id": thread_id,
                    "proposals": proposals,
                    "memory": _serialize_memory(state_values.get("memory")),
                    # A paused turn has already spent its tokens, so the total
                    # is reported here too rather than only on `complete`.
                    "token_usage": summarize_turn_usage(turn_usage).model_dump(),
                },
            ))
        else:
            ms = state_values.get("model_selection")
            sr = state_values.get("stochastic_result")

            # Pull the most recent CrashResult artifact from the blackboard for the summary shape.
            crash_summary = None
            bb_list = state_values.get("blackboard") or []
            for art in reversed(bb_list):
                kind = art["kind"] if isinstance(art, dict) else art.kind
                if kind == "CrashResult":
                    crash_summary = art["payload"] if isinstance(art, dict) else art.payload
                    break

            loop.call_soon_threadsafe(queue.put_nowait, (
                "complete",
                {
                    "thread_id": thread_id,
                    "reply": state_values.get("reply", ""),
                    "tasks": [_dump(t) for t in state_values.get("current_tasks", []) or []],
                    "schedule": (state_values.get("schedule").model_dump()
                                 if state_values.get("schedule") else None),
                    "schedule_pre_edit": (state_values.get("schedule_pre_edit").model_dump()
                                          if state_values.get("schedule_pre_edit") else None),
                    "risks": [_dump(r) for r in state_values.get("risks", []) or []],
                    "applied_proposals": state_values.get("applied_proposals", []) or [],
                    "rejected_proposals": state_values.get("rejected_proposals", []) or [],
                    "people": [_dump(p) for p in state_values.get("people", []) or []],
                    "memory": _serialize_memory(state_values.get("memory")),
                    "model_selection": _dump(ms),
                    "stochastic_result": _dump(sr),
                    "crash_result": crash_summary,
                    "token_usage": summarize_turn_usage(turn_usage).model_dump(),
                },
            ))
    except LLMError as e:
        # A model failure that escaped the agent layer — in practice a missing
        # or rejected API key, raised while *constructing* the client and so
        # never seen by call_agent's handler. Reported in the same typed shape
        # as an in-turn failure, so the client has one thing to render.
        log.error("Graph execution failed on a model call at node %s: %s", e.node, e)
        event = llm_error_event(e, node=e.node or "unknown")
        loop.call_soon_threadsafe(queue.put_nowait, ("error", event.model_dump()))
    except Exception as e:
        # A genuine defect, not a provider problem. Say so without leaking the
        # exception text, which the UI would print verbatim.
        log.exception("Graph execution failed")
        event = LLMErrorEvent(
            kind="unknown",
            message="Something went wrong while preparing the plan. Please try again.",
            is_transient=False,
            failed_at_node=getattr(e, "node", None) or "unknown",
        )
        loop.call_soon_threadsafe(queue.put_nowait, ("error", event.model_dump()))
    finally:
        loop.call_soon_threadsafe(queue.put_nowait, None)


async def _drain_queue(queue: asyncio.Queue) -> AsyncGenerator[bytes, None]:
    while True:
        item = await queue.get()
        if item is None:
            break
        event, data = item
        yield _frame(event, data)


def _graph() -> Any:
    return build_graph(llm_factory=LLM_FACTORY,
                       existing_checkpointer=get_shared_checkpointer())


def _tombstones(graph: Any, config: dict, body: ChatRequest) -> list[str]:
    """Every id the user has deleted on this thread, minus any they brought back.

    Deletions must outlive the turn that made them. The reply that named the
    task stays in the thread's message history for good, so the model keeps
    re-proposing it; a tombstone that expired after one turn let the task
    return on the next edit.

    Only the client's own `deleted_task_ids` create one. The checkpoint is not
    what the browser is holding — a turn whose result never arrived leaves them
    disagreeing — so an id merely missing from `current_tasks` means "this
    client is out of date", never "delete it".

    Sending the id back in `current_tasks` forgives it: that is what re-adding
    the task in the table looks like from here.
    """
    try:
        snapshot = graph.get_state(config=config)
    except Exception:
        log.warning("could not read prior state for %s", config, exc_info=True)
        snapshot = None
    prior = (snapshot.values if snapshot else {}) or {}
    remembered = {str(tid) for tid in (prior.get("deleted_task_ids") or [])}
    remembered |= {str(tid) for tid in (body.deleted_task_ids or [])}
    alive = {_task_id(t) for t in (body.current_tasks or [])}
    return sorted(tid for tid in remembered - alive if tid)


def _task_id(task: Any) -> str:
    """Task id from either a model or the dict shape the checkpointer stores."""
    if isinstance(task, dict):
        return str(task.get("id") or "")
    return str(getattr(task, "id", "") or "")


@router.post("/api/chat/stream")
async def chat_stream(body: ChatRequest):
    graph = _graph()
    thread_id = body.thread_id or f"t-{uuid.uuid4().hex[:12]}"
    config = {"configurable": {"thread_id": thread_id}}

    initial = new_initial_state(
        message=body.message,
        history=body.history,
        current_tasks=body.current_tasks,
        schedule=body.schedule,
        resource_capacities=body.resource_capacities,
        people=body.people,
        brief_id=body.brief_id,
        user_key=body.user_key,
        deleted_task_ids=await asyncio.to_thread(_tombstones, graph, config, body),
    )

    # A request that says nothing about the table is not a request to empty
    # it. current_tasks defaults to [] in the schema, so without this an
    # omitted list would overwrite the thread's plan whenever the Planner
    # passes through. An explicit [] still means empty.
    if "current_tasks" not in body.model_fields_set:
        initial.pop("current_tasks", None)

    # If the UI sent an editable crash budget, write it into WorkingMemory as
    # the most recent budget constraint. Sprint Coach's tool wrapper picks
    # this up automatically — no extra plumbing needed.
    if body.budget_pln is not None and body.budget_pln > 0:
        from core.memory import Constraint
        mem = initial.get("memory") or WorkingMemory()
        mem.constraints.append(Constraint(
            id=f"ui-budget-{uuid.uuid4().hex[:6]}",
            kind="budget",
            value={"amount": float(body.budget_pln), "currency": "PLN"},
            source_step_id="ui",
            confidence=1.0,
        ))
        initial["memory"] = mem

    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def invoker():
        return graph.stream(initial, config=config, stream_mode=["tasks", "updates"])

    thread = threading.Thread(
        target=_run_graph_in_thread,
        kwargs={"graph": graph, "invoker": invoker, "thread_id": thread_id,
                "queue": queue, "loop": loop},
        daemon=True,
    )
    thread.start()

    return StreamingResponse(_drain_queue(queue), media_type="text/event-stream")


@router.post("/api/chat/resume")
async def chat_resume(body: ChatResumeRequest):
    # A demo-replay thread finishes with the same scripted substitute that
    # produced it, so completing the approval flow costs no quota and works
    # with no API key. Ordinary threads are unaffected.
    from routes.demo import demo_llm_factory

    demo_factory = demo_llm_factory(body.thread_id)
    if demo_factory is not None:
        log.info("Resuming demo thread %s offline", body.thread_id)
        graph = build_graph(llm_factory=demo_factory,
                            existing_checkpointer=get_shared_checkpointer())
    else:
        graph = _graph()
    config = {"configurable": {"thread_id": body.thread_id}}

    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def invoker():
        return graph.stream(
            Command(resume={"approvals": [d.model_dump() for d in body.decisions]}),
            config=config,
            stream_mode=["tasks", "updates"],
        )

    thread = threading.Thread(
        target=_run_graph_in_thread,
        kwargs={"graph": graph, "invoker": invoker, "thread_id": body.thread_id,
                "queue": queue, "loop": loop},
        daemon=True,
    )
    thread.start()

    return StreamingResponse(_drain_queue(queue), media_type="text/event-stream")
