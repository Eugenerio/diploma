"""Unit tests for explain_critical_path + explain_slack."""
from core.models import ScheduleResult, ScheduledTask
from scheduling.explain import explain_critical_path, explain_slack


def _sched():
    tasks = [
        ScheduledTask(id="a", name="A", duration=3, dependencies=[],
                      early_start=0, early_finish=3, late_start=0, late_finish=3,
                      slack=0, is_critical=True),
        ScheduledTask(id="b", name="B", duration=4, dependencies=["a"],
                      early_start=3, early_finish=7, late_start=3, late_finish=7,
                      slack=0, is_critical=True),
        ScheduledTask(id="c", name="C", duration=2, dependencies=["b"],
                      early_start=7, early_finish=9, late_start=7, late_finish=9,
                      slack=0, is_critical=True),
        ScheduledTask(id="d", name="D", duration=2, dependencies=["a"],
                      early_start=3, early_finish=5, late_start=5, late_finish=7,
                      slack=2, is_critical=False),
    ]
    return ScheduleResult(tasks=tasks, project_duration=9, critical_path=["a", "b", "c"], solver="cpm")


def test_explain_critical_path_traces_ancestors():
    r = explain_critical_path(schedule=_sched(), task_id="c")
    assert r["task_id"] == "c"
    assert r["predecessors_on_cp"] == ["a", "b"]
    assert r["slack"] == 0
    assert "zero slack" in r["reason"].lower()


def test_explain_critical_path_on_non_cp_task():
    r = explain_critical_path(schedule=_sched(), task_id="d")
    assert r["task_id"] == "d"
    assert r["slack"] == 2
    assert "not on critical" in r["reason"].lower()


def test_explain_slack_identifies_consumers():
    r = explain_slack(schedule=_sched(), task_id="d")
    assert r["task_id"] == "d"
    assert r["slack_days"] == 2
    assert isinstance(r["consumed_by"], list)


def test_explain_slack_on_cp_task_returns_zero():
    r = explain_slack(schedule=_sched(), task_id="b")
    assert r["slack_days"] == 0
    assert r["consumed_by"] == []
