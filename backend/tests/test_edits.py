"""Tests for apply_mutations — deterministic task-list mutator."""

import pytest

from core.models import Task, TaskMutation
from scheduling.edits import apply_mutations, MutationResult


def _make_tasks():
    return [
        Task(id="a", name="A", duration=5, dependencies=[]),
        Task(id="b", name="B", duration=4, dependencies=["a"]),
        Task(id="c", name="C", duration=3, dependencies=["b"]),
    ]


def test_update_duration():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="update_duration", task_id="b", payload={"duration": 2}),
    ])
    assert result.skipped == []
    new_b = next(t for t in result.tasks if t.id == "b")
    assert new_b.duration == 2


def test_add_dependency():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="add_dependency", task_id="c", payload={"dep": "a"}),
    ])
    new_c = next(t for t in result.tasks if t.id == "c")
    assert "a" in new_c.dependencies
    assert "b" in new_c.dependencies


def test_remove_dependency():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="remove_dependency", task_id="b", payload={"dep": "a"}),
    ])
    new_b = next(t for t in result.tasks if t.id == "b")
    assert new_b.dependencies == []


def test_add_task():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="add_task", task_id="d", payload={
            "name": "D", "duration": 2, "dependencies": ["c"],
        }),
    ])
    assert len(result.tasks) == 4
    assert any(t.id == "d" and t.duration == 2 for t in result.tasks)


def test_split_creates_two_parallel_halves():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="split", task_id="a", payload={"n_crews": 2}),
    ])
    # Original 'a' removed, two halves created: a_1 + a_2 depend on same upstream,
    # 'b' now depends on both halves.
    ids = {t.id for t in result.tasks}
    assert "a" not in ids
    assert "a_1" in ids and "a_2" in ids
    a1 = next(t for t in result.tasks if t.id == "a_1")
    a2 = next(t for t in result.tasks if t.id == "a_2")
    assert a1.duration == 3  # ceil(5/2)
    assert a2.duration == 3
    b = next(t for t in result.tasks if t.id == "b")
    assert set(b.dependencies) == {"a_1", "a_2"}


def test_reassign():
    tasks = _make_tasks()
    tasks[0].assigned_to = ["alice"]
    result = apply_mutations(tasks, [
        TaskMutation(op="reassign", task_id="a", payload={"assigned_to": ["bob"]}),
    ])
    new_a = next(t for t in result.tasks if t.id == "a")
    assert new_a.assigned_to == ["bob"]


def test_orphan_mutation_skipped():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="update_duration", task_id="nonexistent", payload={"duration": 9}),
    ])
    assert result.skipped == [("update_duration", "nonexistent", "task not found")]
    assert result.tasks == tasks  # unchanged


def test_add_task_with_unknown_dep_skipped_with_reason():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="add_task", task_id="d", payload={
            "name": "D", "duration": 2, "dependencies": ["ghost"],
        }),
    ])
    assert result.skipped == [("add_task", "d", "unknown dep 'ghost'")]
    assert len(result.tasks) == 3


def test_noop_dependency_mutations_recorded_as_skipped():
    tasks = _make_tasks()
    result = apply_mutations(tasks, [
        TaskMutation(op="add_dependency", task_id="b", payload={"dep": "a"}),
        TaskMutation(op="remove_dependency", task_id="b", payload={"dep": "c"}),
    ])
    assert ("add_dependency", "b", "no-op: dep 'a' already present") in result.skipped
    assert ("remove_dependency", "b", "no-op: dep 'c' not present") in result.skipped
    assert result.applied == []


def test_cycle_introducing_mutation_rejected():
    tasks = _make_tasks()
    # adding dep 'c -> a' to 'a' would form a cycle (a -> b -> c -> a)
    result = apply_mutations(tasks, [
        TaskMutation(op="add_dependency", task_id="a", payload={"dep": "c"}),
    ])
    assert any("cycle" in reason for _, _, reason in result.skipped)
