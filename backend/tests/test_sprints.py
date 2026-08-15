"""Sprint slicing: group a ScheduleResult into fixed windows."""

import pytest

from core.models import ScheduleResult, ScheduledTask
from scheduling.sprints import compute_sprints


def _st(id_, start, finish, critical=False):
    return ScheduledTask(
        id=id_, name=id_.upper(),
        duration=finish - start,
        dependencies=[],
        early_start=start, early_finish=finish,
        late_start=start, late_finish=finish,
        slack=0, is_critical=critical,
    )


def _schedule(tasks, duration):
    return ScheduleResult(
        tasks=tasks,
        project_duration=duration,
        critical_path=[t.id for t in tasks if t.is_critical],
        solver="cpm",
    )


def test_single_sprint_contains_everything():
    sched = _schedule([_st("a", 0, 5), _st("b", 0, 3)], duration=5)
    sprints = compute_sprints(sched, sprint_days=10)
    assert len(sprints) == 1
    assert sprints[0]["task_count"] == 2
    assert sprints[0]["end_day"] == 5  # clamped to project duration


def test_multiple_sprints_split_by_window():
    sched = _schedule(
        [_st("a", 0, 10), _st("b", 10, 20), _st("c", 5, 15)],
        duration=20,
    )
    sprints = compute_sprints(sched, sprint_days=10)
    assert len(sprints) == 2
    s1_ids = {t["id"] for t in sprints[0]["tasks"]}
    s2_ids = {t["id"] for t in sprints[1]["tasks"]}
    assert "a" in s1_ids
    assert "b" in s2_ids
    # c spans both sprints
    assert "c" in s1_ids and "c" in s2_ids


def test_overlap_days_reported():
    sched = _schedule([_st("x", 5, 25)], duration=25)
    sprints = compute_sprints(sched, sprint_days=10)
    # sprint 1 (0-10) overlaps 5-10 = 5d
    # sprint 2 (10-20) overlaps 10-20 = 10d
    # sprint 3 (20-25) overlaps 20-25 = 5d
    assert [s["tasks"][0]["overlap_days"] for s in sprints] == [5, 10, 5]


def test_rejects_invalid_sprint_length():
    sched = _schedule([_st("a", 0, 5)], duration=5)
    with pytest.raises(ValueError, match="sprint_days"):
        compute_sprints(sched, sprint_days=0)


def test_empty_schedule_returns_empty():
    sched = _schedule([], duration=0)
    assert compute_sprints(sched, sprint_days=10) == []
