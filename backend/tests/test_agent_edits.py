"""Agents change an existing table only by asking.

Once the user has a table, a change an agent wants to make to it — "add a
testing task after delivery", "rename b", "drop c" — arrives as an `edit`
proposal at the approval gate. Nothing in the table moves until the user
accepts; a rejection leaves it exactly as it was. The very first draft of an
empty table is the one exception: there is nothing to protect yet.

The Planner expresses such changes with `edit_tasks`, a list of typed ops,
instead of re-authoring the whole list — so there is no stale full list to
reconcile, and the proposal names exactly what would change.
"""

import json
from contextlib import contextmanager

from fastapi.testclient import TestClient

from agents.llm import FakeLLM, ToolCall
from agents.planner import planner_node
from agents.state import new_initial_state
from core.models import Task, TaskMutation
from main import app
from routes import chat as chat_route
from scheduling.edits import apply_mutations


# ---------------------------------------------------------------------------
# The two ops a table needs that optimisation never did
# ---------------------------------------------------------------------------

def _tasks():
    return [Task(id="a", name="Task A", duration=3, dependencies=[]),
            Task(id="b", name="Task B", duration=2, dependencies=["a"]),
            Task(id="c", name="Task C", duration=4, dependencies=["b"])]


def test_rename_changes_only_the_name():
    r = apply_mutations(_tasks(), [TaskMutation(op="rename", task_id="b",
                                                payload={"name": "Build it"})])
    b = next(t for t in r.tasks if t.id == "b")
    assert (b.name, b.duration, b.dependencies) == ("Build it", 2, ["a"])
    assert r.applied == [("rename", "b")]


def test_rename_to_nothing_is_refused():
    r = apply_mutations(_tasks(), [TaskMutation(op="rename", task_id="b",
                                                payload={"name": "  "})])
    assert r.applied == []
    assert r.skipped == [("rename", "b", "name must not be empty")]


def test_delete_task_removes_the_row_and_every_edge_to_it():
    r = apply_mutations(_tasks(), [TaskMutation(op="delete_task", task_id="b")])
    assert [t.id for t in r.tasks] == ["a", "c"]
    assert next(t for t in r.tasks if t.id == "c").dependencies == []


def test_deleting_an_unknown_task_is_reported_not_raised():
    r = apply_mutations(_tasks(), [TaskMutation(op="delete_task", task_id="ghost")])
    assert r.skipped == [("delete_task", "ghost", "task not found")]


# ---------------------------------------------------------------------------
# Planner node: an existing table is never written by the model
# ---------------------------------------------------------------------------

def _planner(state, script):
    return planner_node(state, llm=FakeLLM(script=script))


def test_a_chat_edit_becomes_a_proposal_and_leaves_the_table_alone():
    state = new_initial_state(message="add a testing task after c",
                              current_tasks=_tasks())
    updates = _planner(state, [
        ToolCall(name="edit_tasks", args={"edits": [
            {"op": "add_task", "task_id": "testing",
             "payload": {"name": "Testing", "duration": 2, "dependencies": ["c"]}},
        ]}),
        ToolCall(name="_final", text="Proposed adding Testing."),
    ])

    assert "current_tasks" not in updates or \
        [t.id for t in updates["current_tasks"]] == ["a", "b", "c"]
    (p,) = updates["proposals"]
    assert p.kind == "edit"
    assert [(m.op, m.task_id) for m in p.mutations] == [("add_task", "testing")]
    assert p.impact.duration_delta == 2          # 9 days -> 11 days
    assert any(a.kind == "Proposal" for a in updates["blackboard"])


def test_edits_that_cannot_apply_are_left_out_of_the_proposal():
    state = new_initial_state(message="rename ghost and b", current_tasks=_tasks())
    updates = _planner(state, [
        ToolCall(name="edit_tasks", args={"edits": [
            {"op": "rename", "task_id": "ghost", "payload": {"name": "Nope"}},
            {"op": "rename", "task_id": "b", "payload": {"name": "Build it"}},
        ]}),
        ToolCall(name="_final", text="Proposed a rename."),
    ])
    (p,) = updates["proposals"]
    assert [(m.op, m.task_id) for m in p.mutations] == [("rename", "b")]


def test_nothing_applicable_means_no_proposal():
    state = new_initial_state(message="rename ghost", current_tasks=_tasks())
    updates = _planner(state, [
        ToolCall(name="edit_tasks", args={"edits": [
            {"op": "rename", "task_id": "ghost", "payload": {"name": "Nope"}}]}),
        ToolCall(name="_final", text="Could not."),
    ])
    assert not updates.get("proposals")


def test_a_full_list_on_an_existing_table_proposes_only_the_new_rows():
    """If the model re-authors the list anyway, the user's rows stay as they
    are and only rows the table does not have become add_task proposals —
    stale values the model remembers are not proposed back."""
    state = new_initial_state(
        message="I edited the tasks. Re-plan and re-schedule.",
        current_tasks=[Task(id="a", name="Task A", duration=10, dependencies=[]),
                       Task(id="b", name="Task B", duration=2, dependencies=["a"])],
    )
    updates = _planner(state, [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "Task A", "duration": 3, "dependencies": []},
            {"id": "b", "name": "Task B", "duration": 2, "dependencies": ["a"]},
            {"id": "qa", "name": "QA", "duration": 1, "dependencies": ["b"]},
        ]}),
        ToolCall(name="_final", text="Re-planned."),
    ])

    kept = updates.get("current_tasks")
    if kept is not None:
        assert [(t.id, t.duration) for t in kept] == [("a", 10), ("b", 2)]
    (p,) = updates["proposals"]
    assert [(m.op, m.task_id) for m in p.mutations] == [("add_task", "qa")]


def test_the_first_draft_of_an_empty_table_applies_directly():
    state = new_initial_state(message="plan a small project")
    updates = _planner(state, [
        ToolCall(name="propose_tasks", args={"tasks": [
            {"id": "a", "name": "Task A", "duration": 3, "dependencies": []}]}),
        ToolCall(name="_final", text="Drafted."),
    ])
    assert [t.id for t in updates["current_tasks"]] == ["a"]
    assert not updates.get("proposals")


# ---------------------------------------------------------------------------
# Route level — the whole ask-first loop, through the approval gate
# ---------------------------------------------------------------------------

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
def _llm(script):
    original = chat_route.LLM_FACTORY
    llm = FakeLLM(script=script)
    chat_route.LLM_FACTORY = lambda: llm
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


_TABLE = [
    {"id": "a", "name": "Task A", "duration": 3, "dependencies": []},
    {"id": "b", "name": "Task B", "duration": 2, "dependencies": ["a"]},
    {"id": "c", "name": "Task C", "duration": 4, "dependencies": ["b"]},
]

_ASK_FOR_TESTING = (
    [ToolCall(name="edit_tasks", args={"edits": [
        {"op": "add_task", "task_id": "testing",
         "payload": {"name": "Testing", "duration": 2, "dependencies": ["c"]}}]}),
     ToolCall(name="_final", text="Proposed adding Testing.")]
    + [ToolCall(name="_final", text="modeler done")]
    + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduled")]
    + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
)

# After the gate: Scheduler re-runs deterministically, then Quality-A and the
# Explainer speak once more.
_AFTER_GATE = (
    [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
    + [ToolCall(name="_final", text="Done.")]
)


def _ask(client):
    with client.stream("POST", "/api/chat/stream", json={
        "message": "add a testing task after c", "history": [],
        "current_tasks": _TABLE,
    }) as response:
        return list(_read_sse(response))


def _decide(client, thread_id, proposal_id, accepted):
    with client.stream("POST", "/api/chat/resume", json={
        "thread_id": thread_id,
        "decisions": [{"proposal_id": proposal_id, "accepted": accepted}],
    }) as response:
        return list(_read_sse(response))


def _ask_then_decide(accepted):
    """Both legs run on one scripted model: the resume builds its graph from
    the same factory, so it must still be the fake one."""
    client = TestClient(app)
    with _llm(_ASK_FOR_TESTING + _AFTER_GATE):
        gate = next(d for e, d in _ask(client) if e == "awaiting_approval")
        after = _decide(client, gate["thread_id"], gate["proposals"][0]["id"], accepted)
    return gate, next(d for e, d in after if e == "complete")


def test_a_chat_request_to_change_the_table_waits_at_the_gate():
    with _llm(_ASK_FOR_TESTING):
        events = _ask(TestClient(app))

    assert "complete" not in [e for e, _ in events]
    gate = next(d for e, d in events if e == "awaiting_approval")
    (p,) = gate["proposals"]
    assert p["kind"] == "edit"
    assert [m["task_id"] for m in p["mutations"]] == ["testing"]


def test_accepting_the_edit_puts_it_in_the_table():
    gate, final = _ask_then_decide(True)

    assert [t["id"] for t in final["tasks"]] == ["a", "b", "c", "testing"]
    assert final["schedule"]["project_duration"] == 11
    assert final["applied_proposals"] == [gate["proposals"][0]["id"]]


def test_rejecting_the_edit_leaves_the_table_exactly_as_it_was():
    gate, final = _ask_then_decide(False)

    assert [t["id"] for t in final["tasks"]] == ["a", "b", "c"]
    assert final["rejected_proposals"] == [gate["proposals"][0]["id"]]


def test_an_approved_deletion_is_remembered_like_a_table_deletion():
    """Once the user accepts "remove c", the Planner must not be able to slip
    it back in on a later turn — the same tombstone a table delete leaves."""
    from agents.apply_edits import apply_edits_node
    from core.models import Decision, ImpactStats, Proposal, ScheduleDiff

    p = Proposal(id="P-del", kind="edit", summary="remove c", rationale="",
                 mutations=[TaskMutation(op="delete_task", task_id="c")],
                 diff=ScheduleDiff(), impact=ImpactStats(duration_delta=-4))
    state = new_initial_state(message="remove c", current_tasks=_tasks())
    state["proposals"] = [p]
    state["approvals"] = [Decision(proposal_id="P-del", accepted=True)]

    updates = apply_edits_node(state)

    assert [t.id for t in updates["current_tasks"]] == ["a", "b"]
    assert updates["deleted_task_ids"] == ["c"]
