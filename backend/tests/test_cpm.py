"""Unit tests for compute_cpm (forward/backward pass over the activity graph).

Every expected value here is hand-computed from the task graph defined in the
test itself, so a regression in the kernel fails against arithmetic rather than
against a previously-recorded output.
"""

import pytest

from core.models import Task
from scheduling.cpm import compute_cpm


def _by_id(scheduled):
    return {t.id: t for t in scheduled}


def test_cpm_empty_task_list():
    assert compute_cpm([]) == ([], 0, [])


def test_cpm_single_task_is_wholly_critical():
    scheduled, duration, critical = compute_cpm(
        [Task(id="a", name="A", duration=5)]
    )
    assert duration == 5
    assert critical == ["a"]
    assert scheduled[0].early_start == 0
    assert scheduled[0].early_finish == 5
    assert scheduled[0].slack == 0


def test_cpm_linear_chain_sums_durations():
    # a(3) -> b(4) -> c(2); no parallelism, so every task is critical.
    tasks = [
        Task(id="a", name="A", duration=3),
        Task(id="b", name="B", duration=4, dependencies=["a"]),
        Task(id="c", name="C", duration=2, dependencies=["b"]),
    ]
    scheduled, duration, critical = compute_cpm(tasks)

    assert duration == 9
    assert critical == ["a", "b", "c"]
    assert all(t.slack == 0 for t in scheduled)

    s = _by_id(scheduled)
    assert (s["a"].early_start, s["a"].early_finish) == (0, 3)
    assert (s["b"].early_start, s["b"].early_finish) == (3, 7)
    assert (s["c"].early_start, s["c"].early_finish) == (7, 9)


def test_cpm_parallel_branches_assign_slack_to_the_shorter_one():
    # a(2) -> {b(5), c(3)} -> d(4).
    # Forward:  a 0-2, b 2-7, c 2-5, d starts max(7,5)=7 -> ends 11.
    # Backward: d LS=7; b LS=2 (slack 0); c LS=4 (slack 2); a LS=0.
    tasks = [
        Task(id="a", name="A", duration=2),
        Task(id="b", name="B", duration=5, dependencies=["a"]),
        Task(id="c", name="C", duration=3, dependencies=["a"]),
        Task(id="d", name="D", duration=4, dependencies=["b", "c"]),
    ]
    scheduled, duration, critical = compute_cpm(tasks)
    s = _by_id(scheduled)

    assert duration == 11
    assert critical == ["a", "b", "d"]

    assert s["c"].slack == 2
    assert (s["c"].late_start, s["c"].late_finish) == (4, 7)
    assert s["c"].is_critical is False

    for tid in ("a", "b", "d"):
        assert s[tid].slack == 0
        assert s[tid].is_critical is True


def test_cpm_independent_tasks_take_the_longest():
    # Two tasks with no relation at all: makespan is the longer one, and the
    # shorter one carries the whole difference as slack.
    tasks = [
        Task(id="short", name="Short", duration=3),
        Task(id="long", name="Long", duration=7),
    ]
    scheduled, duration, critical = compute_cpm(tasks)
    s = _by_id(scheduled)

    assert duration == 7
    assert critical == ["long"]
    assert s["short"].slack == 4
    assert s["long"].slack == 0


def test_cpm_rejects_a_cycle():
    tasks = [
        Task(id="a", name="A", duration=1, dependencies=["b"]),
        Task(id="b", name="B", duration=1, dependencies=["a"]),
    ]
    with pytest.raises(ValueError):
        compute_cpm(tasks)


def test_cpm_rejects_a_dangling_dependency():
    tasks = [Task(id="a", name="A", duration=1, dependencies=["ghost"])]
    with pytest.raises(ValueError):
        compute_cpm(tasks)
