"""A task the user deleted must stay deleted.

The bug these pin: the "Re-plan" button sends "I edited the tasks. Re-plan and
re-schedule.", which prompts.py tells the Planner to answer by calling
propose_tasks with the FULL list. The model re-authors that list from its
context — which still holds the previous Explainer reply naming every task by
id — so a task the user had just deleted came back, and planner.py wrote it
over the authoritative list with no reconciliation.

The rule enforced here: the client states which ids it deleted, the thread
remembers them for as long as the conversation that keeps naming them, and the
Planner may not write one back. A deletion is only forgiven when the client
sends that id again, which is what re-adding the task does.

The server never INFERS a deletion from a missing id. The checkpoint is not
what the browser is holding: a turn whose result never arrived (dropped stream,
error frame) leaves the two disagreeing, and inferring there would delete work
the user never touched.
"""

import json
from contextlib import contextmanager

from fastapi.testclient import TestClient

from agents.llm import FakeLLM, ToolCall
from agents.planner import planner_node
from agents.state import new_initial_state
from core.models import ScheduledTask, ScheduleResult, Task
from main import app
from routes import chat as chat_route


def _fake_factory(script):
    llm = FakeLLM(script=script)
    return lambda: llm


def _read_sse(response):
    buf = ""
    for chunk in response.iter_bytes():
        buf += chunk.decode()
        while "\n\n" in buf:
            frame, buf = buf.split("\n\n", 1)
            event = None
            data = None
            for line in frame.split("\n"):
                if line.startswith("event: "):
                    event = line[len("event: "):]
                elif line.startswith("data: "):
                    data = line[len("data: "):]
            if event and data is not None:
                yield event, json.loads(data)


@contextmanager
def _override_llm_factory(script):
    original = chat_route.LLM_FACTORY
    chat_route.LLM_FACTORY = _fake_factory(script)
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def _abc():
    return [
        {"id": "a", "name": "Task A", "duration": 3, "dependencies": []},
        {"id": "b", "name": "Task B", "duration": 2, "dependencies": ["a"]},
        {"id": "c", "name": "Task C", "duration": 4, "dependencies": ["b"]},
    ]


# ---------------------------------------------------------------------------
# Node level — the write site
# ---------------------------------------------------------------------------

def test_planner_drops_a_task_the_user_deleted():
    """The model re-emits 'c'; the user deleted it; it must not survive."""
    script = [
        ToolCall(name="propose_tasks", args={"tasks": _abc()}),
        ToolCall(name="_final", text="Re-planned."),
    ]
    state = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=[]),
                       Task(id="b", name="Task B", duration=2, dependencies=["a"])],
        deleted_task_ids=["c"],
    )

    updates = planner_node(state, llm=FakeLLM(script=script))

    assert [t.id for t in updates["current_tasks"]] == ["a", "b"]
    assert [t.id for t in updates["draft_tasks"]] == ["a", "b"]
    draft = next(a for a in updates["blackboard"] if a.kind == "Draft")
    assert [t.id for t in draft.payload["tasks"]] == ["a", "b"]


def test_planner_still_adds_genuinely_new_tasks():
    """The guard is narrow: only deleted ids are blocked, not new work."""
    script = [
        ToolCall(name="propose_tasks", args={"tasks": _abc() + [
            {"id": "d", "name": "Task D", "duration": 1, "dependencies": ["b"]}]}),
        ToolCall(name="_final", text="Added D."),
    ]
    state = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=[])],
        deleted_task_ids=["c"],
    )

    updates = planner_node(state, llm=FakeLLM(script=script))

    # New work on an existing table is asked for, not applied: the table keeps
    # its one row, and b and d arrive as a proposal — 'c' is not among them.
    assert [t.id for t in updates["current_tasks"]] == ["a"]
    (p,) = updates["proposals"]
    assert [(m.op, m.task_id) for m in p.mutations] == [("add_task", "b"), ("add_task", "d")]


def test_a_dependency_on_a_deleted_task_is_dropped_too():
    """Keeping 'c' in b.dependencies would break the scheduler's topo sort."""
    script = [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "Task A", "duration": 3, "dependencies": []},
            {"id": "c", "name": "Task C", "duration": 4, "dependencies": ["a"]},
            {"id": "b", "name": "Task B", "duration": 2, "dependencies": ["a", "c"]},
        ]}),
        ToolCall(name="_final", text="Re-planned."),
    ]
    state = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=[])],
        deleted_task_ids=["c"],
    )

    updates = planner_node(state, llm=FakeLLM(script=script))

    assert [t.id for t in updates["current_tasks"]] == ["a"]
    (p,) = updates["proposals"]
    (add_b,) = p.mutations
    assert (add_b.op, add_b.task_id) == ("add_task", "b")
    assert add_b.payload["dependencies"] == ["a"]


# ---------------------------------------------------------------------------
# Route level — the user's actual sequence, over two turns on one thread
# ---------------------------------------------------------------------------

def _replan_script(tasks):
    """A full turn's LLM script whose Planner re-emits `tasks` verbatim."""
    return (
        [ToolCall(name="propose_tasks", args={"tasks": tasks}),
         ToolCall(name="_final", text="drafted")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduled")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Plan ready: Task C (`c`, 4d).")]
    )


def _turn(client, body, model_tasks):
    """The turn's terminal frame: `complete`, or `awaiting_approval` when the
    Planner asked to change an existing table."""
    with _override_llm_factory(_replan_script(model_tasks)):
        with client.stream("POST", "/api/chat/stream", json=body) as response:
            events = list(_read_sse(response))
    return next(d for e, d in events if e in ("complete", "awaiting_approval"))


def test_a_deleted_task_does_not_come_back_after_replan():
    """Turn 1 drafts a/b/c. The user deletes 'c' and hits Re-plan. The Planner
    re-emits all three, the way the real model did. The client must not be
    told the deleted task exists."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan a small project", "history": [],
                           "current_tasks": []}, _abc())
    assert [t["id"] for t in first["tasks"]] == ["a", "b", "c"]

    final = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [],
        "thread_id": first["thread_id"],
        "current_tasks": _abc()[:2],
        "deleted_task_ids": ["c"],
    }, _abc())

    assert [t["id"] for t in final["tasks"]] == ["a", "b"]
    assert [t["id"] for t in final["schedule"]["tasks"]] == ["a", "b"]


def test_the_deletion_still_holds_on_later_turns():
    """The reply naming Task C stays in the thread forever, so the model keeps
    re-emitting it. The tombstone has to outlive the turn that created it —
    the first version of this guard forgot after one turn and the task came
    back on the next edit."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan a small project", "history": [],
                           "current_tasks": []}, _abc())
    thread_id = first["thread_id"]

    second = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [], "thread_id": thread_id,
        "current_tasks": _abc()[:2], "deleted_task_ids": ["c"],
    }, _abc())
    assert [t["id"] for t in second["tasks"]] == ["a", "b"]

    # An ordinary edit turn afterwards: nothing deleted this time.
    third = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [], "thread_id": thread_id,
        "current_tasks": second["tasks"],
    }, _abc())
    assert [t["id"] for t in third["tasks"]] == ["a", "b"]


def test_re_adding_the_task_forgives_the_deletion():
    """Deleting is not a life sentence. Putting the id back in the table is
    how the user says they want it again."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan a small project", "history": [],
                           "current_tasks": []}, _abc())
    thread_id = first["thread_id"]

    _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [], "thread_id": thread_id,
        "current_tasks": _abc()[:2], "deleted_task_ids": ["c"],
    }, _abc())

    restored = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [], "thread_id": thread_id,
        "current_tasks": _abc(),
    }, _abc())

    assert [t["id"] for t in restored["tasks"]] == ["a", "b", "c"]


def test_a_turn_the_client_never_received_does_not_delete_anything():
    """The checkpoint is not the browser. If a turn's result never lands, the
    client's next request is missing tasks the server has — and that must
    read as "out of date", never as "the user deleted them". Inferring here
    was a regression: the retry silently dropped the work."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan a small project", "history": [],
                           "current_tasks": []}, _abc())

    # The client still holds its pre-turn list and says nothing about deletions.
    retry = _turn(client, {
        "message": "retry",
        "history": [], "thread_id": first["thread_id"],
        "current_tasks": _abc()[:2],
    }, _abc())

    # 'c' is not treated as deleted: it comes back to the user as work to
    # accept, rather than vanishing or being forced into a table that never
    # showed it.
    (p,) = retry["proposals"]
    assert [(m["op"], m["task_id"]) for m in p["mutations"]] == [("add_task", "c")]


def test_an_omitted_task_list_never_wipes_the_plan():
    """current_tasks defaults to [] in the schema. An absent list means the
    client said nothing, not that every task is gone."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan a small project", "history": [],
                           "current_tasks": []}, _abc())

    # The Planner stays quiet, as it usually does. An earlier version of this
    # test scripted it to re-propose everything, which hid the wipe.
    quiet = (
        [ToolCall(name="_final", text="No task changes - passing through.")]
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduled")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Here you go.")]
    )
    with _override_llm_factory(quiet):
        with client.stream("POST", "/api/chat/stream", json={
            "message": "re-plan it", "history": [], "thread_id": first["thread_id"],
        }) as response:
            events = list(_read_sse(response))
    after = next(d for e, d in events if e == "complete")

    assert [t["id"] for t in after["tasks"]] == ["a", "b", "c"]


def test_the_planner_never_writes_an_empty_list_because_of_the_guard():
    """If the filter removes everything the model proposed, the turn passes
    through with the plan the user already had. Writing [] would clear the
    table and the schedule at once."""
    # 'c' stands alone here: with its real dependency on 'b' the tool would
    # reject the list for a dangling edge and the guard would never run, so
    # the test would pass without testing anything.
    script = [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "c", "name": "Task C", "duration": 4, "dependencies": []}]}),
        ToolCall(name="_final", text="Re-planned."),
    ]
    # With a table posted, the user's rows always survive the merge, so the
    # write can only ever be their table — never less.
    state = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=[])],
        deleted_task_ids=["c"],
    )
    updates = planner_node(state, llm=FakeLLM(script=list(script)))
    assert [t.id for t in updates["current_tasks"]] == ["a"]

    # With no table posted there is nothing to fall back on, and the filter
    # leaves nothing: the Planner must write nothing rather than [].
    bare = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        deleted_task_ids=["c"],
    )
    updates = planner_node(bare, llm=FakeLLM(script=list(script)))
    assert "current_tasks" not in updates
    assert updates.get("draft_tasks") is None


# ---------------------------------------------------------------------------
# The same click, second defect: the client posts a schedule it did not prune
# ---------------------------------------------------------------------------

def _stale_schedule():
    """The schedule the client posts after deleting 'c' from the table: it
    still holds 'c', and 'b' still depends on it."""
    return ScheduleResult(
        tasks=[ScheduledTask(id="a", name="Task A", duration=3, dependencies=[],
                             early_start=0, early_finish=3, late_start=0,
                             late_finish=3, slack=0, is_critical=True),
               ScheduledTask(id="c", name="Task C", duration=4, dependencies=["a"],
                             early_start=3, early_finish=7, late_start=3,
                             late_finish=7, slack=0, is_critical=True),
               ScheduledTask(id="b", name="Task B", duration=2, dependencies=["c"],
                             early_start=7, early_finish=9, late_start=7,
                             late_finish=9, slack=0, is_critical=True)],
        project_duration=9,
        critical_path=["a", "c", "b"],
        solver="cpm",
    )


def _live_tasks():
    return [Task(id="a", name="Task A", duration=3, dependencies=[]),
            Task(id="b", name="Task B", duration=2, dependencies=["a"])]


def test_a_stale_posted_schedule_is_recomputed_not_half_pruned():
    """deleteTask never touches schedule.tasks, so the request carries a
    schedule that still holds the deleted task. Dropping the row alone leaves
    a ScheduleResult whose own numbers disagree with its rows — and a Q&A turn
    renders that, telling the user a 5-day plan takes 9."""
    state = new_initial_state(
        message="what is the critical path?",
        current_tasks=_live_tasks(),
        schedule=_stale_schedule(),
    )

    pruned = state["schedule"]
    assert [t.id for t in pruned.tasks] == ["a", "b"]
    assert pruned.critical_path == ["a", "b"]
    assert pruned.project_duration == 5          # not the stale 9
    assert all("c" not in t.dependencies for t in pruned.tasks)


def test_an_unedited_schedule_is_left_alone():
    """The recompute must not disturb the ordinary case, where the posted
    schedule already matches the posted tasks — including a solver whose
    numbers CPM would not reproduce."""
    rcpsp = ScheduleResult(
        tasks=[ScheduledTask(id="a", name="Task A", duration=3, dependencies=[],
                             early_start=0, early_finish=3, late_start=0,
                             late_finish=3, slack=0, is_critical=True),
               ScheduledTask(id="b", name="Task B", duration=2, dependencies=[],
                             early_start=3, early_finish=5, late_start=3,
                             late_finish=5, slack=0, is_critical=True)],
        project_duration=5,          # resource-constrained: CPM would say 3
        critical_path=["a", "b"],
        solver="rcpsp",
    )

    state = new_initial_state(
        message="what is the critical path?",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=[]),
                       Task(id="b", name="Task B", duration=2, dependencies=[])],
        schedule=rcpsp,
    )

    assert state["schedule"] == rcpsp
    assert state["schedule"].project_duration == 5
    assert state["schedule"].solver == "rcpsp"


def test_a_schedule_that_cannot_be_recomputed_is_dropped():
    """Better no schedule than a wrong one: if the surviving tasks do not form
    a solvable graph, the stale object must not be handed on."""
    broken = _stale_schedule()
    state = new_initial_state(
        message="what is the critical path?",
        current_tasks=[Task(id="a", name="Task A", duration=3, dependencies=["ghost"])],
        schedule=broken,
    )

    assert state["schedule"] is None
