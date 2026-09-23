"""The user's task table is the record; the model may add to it, not undo it.

After a table edit the Re-plan button sends "I edited the tasks. Re-plan and
re-schedule.", and the Planner used to answer by re-authoring the FULL list
from a conversation that still held the old values. planner.py wrote that list
over the table, so a rename, a new duration, a changed dependency or a row the
user added was silently reverted on the very turn meant to apply it.

The rule enforced here: for a row the user posted, the user's name, duration,
dependencies and assignees win; a row the user added survives even if the model
leaves it out; a row only the model has is genuinely new work and is kept.
"""

import json
from contextlib import contextmanager

from fastapi.testclient import TestClient

from agents.llm import FakeLLM, ToolCall
from agents.state import with_user_values
from core.models import PertEstimate, Task
from main import app
from routes import chat as chat_route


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
    llm = FakeLLM(script=script)
    chat_route.LLM_FACTORY = lambda: llm
    try:
        yield
    finally:
        chat_route.LLM_FACTORY = original


def _script(planner):
    return (
        planner
        + [ToolCall(name="_final", text="modeler done")]
        + [ToolCall(name="compute_cpm", args={}), ToolCall(name="_final", text="scheduled")]
        + [ToolCall(name="analyze_risks", args={}), ToolCall(name="_final", text="no risks")]
        + [ToolCall(name="_final", text="Plan ready.")]
    )


def _proposes(tasks):
    return [ToolCall(name="propose_tasks", args={"tasks": tasks}),
            ToolCall(name="_final", text="drafted")]


_PASSES_THROUGH = [ToolCall(name="_final", text="No task changes - passing through.")]


def _turn(client, body, planner):
    with _override_llm_factory(_script(planner)):
        with client.stream("POST", "/api/chat/stream", json=body) as response:
            events = list(_read_sse(response))
    return next(d for e, d in events if e in ("complete", "awaiting_approval"))


ORIGINAL = [
    {"id": "a", "name": "Task A", "duration": 3, "dependencies": []},
    {"id": "b", "name": "Task B", "duration": 2, "dependencies": ["a"]},
    {"id": "c", "name": "Task C", "duration": 4, "dependencies": ["b"]},
]


def _replan_after(edited, model_emits=ORIGINAL):
    """Turn 1 drafts ORIGINAL; turn 2 posts `edited` and the Planner re-emits
    `model_emits` — by default the stale original, as the real model did."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan it", "history": [], "current_tasks": []},
                  _proposes(ORIGINAL))
    return _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.",
        "history": [], "thread_id": first["thread_id"], "current_tasks": edited,
    }, _proposes(model_emits))


def _row(frame, tid):
    return next(t for t in frame["tasks"] if t["id"] == tid)


# ---------------------------------------------------------------------------
# Route level — each edit the table can make, against a model re-emitting the
# stale list
# ---------------------------------------------------------------------------

def test_a_rename_survives_replan():
    edited = [dict(ORIGINAL[0]), {**ORIGINAL[1], "name": "Renamed by the user"}, dict(ORIGINAL[2])]
    final = _replan_after(edited)
    assert _row(final, "b")["name"] == "Renamed by the user"


def test_a_new_duration_survives_replan_and_reaches_the_schedule():
    edited = [{**ORIGINAL[0], "duration": 10}, dict(ORIGINAL[1]), dict(ORIGINAL[2])]
    final = _replan_after(edited)
    assert _row(final, "a")["duration"] == 10
    assert final["schedule"]["project_duration"] == 16      # 10 + 2 + 4, not 9


def test_a_changed_dependency_survives_replan():
    edited = [dict(ORIGINAL[0]), dict(ORIGINAL[1]), {**ORIGINAL[2], "dependencies": ["a"]}]
    final = _replan_after(edited)
    assert _row(final, "c")["dependencies"] == ["a"]


def test_a_row_the_user_added_survives_when_the_model_leaves_it_out():
    added = {"id": "task_4", "name": "New task", "duration": 1, "dependencies": []}
    final = _replan_after(ORIGINAL + [added])
    assert [t["id"] for t in final["tasks"]] == ["a", "b", "c", "task_4"]


def test_genuinely_new_work_from_the_model_is_offered_not_applied():
    """New rows still arrive — as a proposal at the gate, since the user asked
    that agents never change an existing table without their say-so."""
    new = {"id": "testing", "name": "Testing", "duration": 2, "dependencies": ["c"]}
    gate = _replan_after(ORIGINAL, model_emits=ORIGINAL + [new])
    (p,) = gate["proposals"]
    assert p["kind"] == "edit"
    assert [(m["op"], m["task_id"]) for m in p["mutations"]] == [("add_task", "testing")]


def test_an_edit_still_holds_on_later_turns():
    """The table is posted on every turn, so an edit is defended on every turn
    — not only the one that carried it, which is how deletions used to leak."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan it", "history": [], "current_tasks": []},
                  _proposes(ORIGINAL))
    edited = [{**ORIGINAL[0], "duration": 10}, dict(ORIGINAL[1]), dict(ORIGINAL[2])]
    second = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.", "history": [],
        "thread_id": first["thread_id"], "current_tasks": edited,
    }, _proposes(ORIGINAL))
    third = _turn(client, {
        "message": "I edited the tasks. Re-plan and re-schedule.", "history": [],
        "thread_id": first["thread_id"], "current_tasks": second["tasks"],
    }, _proposes(ORIGINAL))
    assert _row(third, "a")["duration"] == 10


def test_an_omitted_task_list_keeps_the_threads_plan_when_the_planner_is_quiet():
    """The Planner passing through is the common case. A request that says
    nothing about the table must not be read as "the table is now empty"."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan it", "history": [], "current_tasks": []},
                  _proposes(ORIGINAL))
    after = _turn(client, {"message": "what is the critical path?", "history": [],
                           "thread_id": first["thread_id"]}, _PASSES_THROUGH)
    assert [t["id"] for t in after["tasks"]] == ["a", "b", "c"]


def test_an_explicitly_empty_table_is_still_empty():
    """The other half of the distinction: [] sent on purpose means empty."""
    client = TestClient(app)
    first = _turn(client, {"message": "plan it", "history": [], "current_tasks": []},
                  _proposes(ORIGINAL))
    after = _turn(client, {"message": "what now?", "history": [],
                           "thread_id": first["thread_id"], "current_tasks": []},
                  _PASSES_THROUGH)
    assert after["tasks"] == []


# ---------------------------------------------------------------------------
# The merge rule itself
# ---------------------------------------------------------------------------

def _t(tid, **kw):
    base = {"id": tid, "name": f"Task {tid}", "duration": 3, "dependencies": []}
    return Task(**{**base, **kw})


def test_the_users_row_order_is_kept_and_new_rows_follow_it():
    posted = [_t("b"), _t("a")]
    model = [_t("a"), _t("new"), _t("b")]
    assert [t.id for t in with_user_values(model, posted)] == ["b", "a", "new"]


def test_the_users_assignees_win():
    posted = [_t("a", assigned_to=["p_bob"])]
    model = [_t("a", assigned_to=["p_alice"])]
    assert with_user_values(model, posted)[0].assigned_to == ["p_bob"]


def test_an_agent_owned_estimate_is_kept_when_the_duration_agrees():
    """The table never shows the PERT estimate the Scheduler stamps, so the
    posted row lacks it. Dropping it would silently flip the solver."""
    est = PertEstimate(optimistic=2, most_likely=3, pessimistic=5)
    posted = [_t("a", duration=3)]
    model = [_t("a", duration=3, duration_estimate=est)]
    assert with_user_values(model, posted)[0].duration_estimate == est


def test_an_estimate_for_a_duration_the_user_changed_is_dropped():
    """An estimate built around 3 days contradicts the user's 10; keeping it
    would let PERT schedule the old duration behind the user's back."""
    est = PertEstimate(optimistic=2, most_likely=3, pessimistic=5)
    posted = [_t("a", duration=10)]
    model = [_t("a", duration=3, duration_estimate=est)]
    merged = with_user_values(model, posted)[0]
    assert merged.duration == 10
    assert merged.duration_estimate is None


def test_nothing_posted_means_the_model_list_stands():
    """A first draft, or a client that sent no table: nothing to defend."""
    model = [_t("a"), _t("b")]
    assert with_user_values(model, []) == model
