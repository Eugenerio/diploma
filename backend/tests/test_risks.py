"""Tests for the deterministic risk rule engine."""

from core.models import Task, Person, ScheduledTask, ScheduleResult
from scheduling.risks import analyze_risks


def _sched(tid, es, ef, slack, critical=False, duration=None):
    return ScheduledTask(
        id=tid, name=tid, duration=duration or (ef - es),
        dependencies=[], early_start=es, early_finish=ef,
        late_start=es + slack, late_finish=ef + slack,
        slack=slack, is_critical=critical,
    )


def test_zero_slack_flagged_high():
    tasks = [Task(id="a", name="A", duration=3, dependencies=[])]
    schedule = ScheduleResult(
        tasks=[_sched("a", 0, 3, 0, critical=True)],
        project_duration=3, critical_path=["a"], solver="cpm",
    )
    risks = analyze_risks(schedule, tasks)
    assert any(r.kind == "zero_slack" and r.severity == "high" for r in risks)


def test_zero_slack_1day_task_not_flagged():
    # duration < 2 days is not a HIGH risk
    tasks = [Task(id="a", name="A", duration=1, dependencies=[])]
    schedule = ScheduleResult(
        tasks=[_sched("a", 0, 1, 0, critical=True)],
        project_duration=1, critical_path=["a"], solver="cpm",
    )
    risks = analyze_risks(schedule, tasks)
    assert not any(r.kind == "zero_slack" for r in risks)


def test_long_crit_task_flagged_medium():
    # project_duration 50, task 10d critical → 20% > 10% threshold
    tasks = [Task(id="a", name="A", duration=10, dependencies=[])]
    schedule = ScheduleResult(
        tasks=[_sched("a", 0, 10, 0, critical=True, duration=10)],
        project_duration=50, critical_path=["a"], solver="cpm",
    )
    risks = analyze_risks(schedule, tasks)
    assert any(r.kind == "long_crit_task" and r.severity == "medium" for r in risks)


def test_spof_on_critical_flagged_high():
    tasks = [
        Task(id="a", name="A", duration=5, dependencies=[], assigned_to=["alice"]),
    ]
    people = [Person(id="alice", name="Alice", skills=[])]
    schedule = ScheduleResult(
        tasks=[_sched("a", 0, 5, 0, critical=True)],
        project_duration=5, critical_path=["a"], solver="cpm", people=people,
    )
    risks = analyze_risks(schedule, tasks)
    assert any(r.kind == "spof" and r.severity == "high" for r in risks)


def test_spof_off_critical_not_flagged():
    tasks = [Task(id="a", name="A", duration=5, dependencies=[], assigned_to=["alice"])]
    people = [Person(id="alice", name="Alice", skills=[])]
    schedule = ScheduleResult(
        tasks=[_sched("a", 0, 5, 3, critical=False)],  # has slack → not critical
        project_duration=8, critical_path=[], solver="cpm", people=people,
    )
    risks = analyze_risks(schedule, tasks)
    assert not any(r.kind == "spof" for r in risks)


def test_no_risks_empty_result():
    schedule = ScheduleResult(tasks=[], project_duration=0, critical_path=[], solver="cpm")
    assert analyze_risks(schedule, []) == []
