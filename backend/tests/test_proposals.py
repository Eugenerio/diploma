"""Tests for propose_edits strategy dispatcher."""

from core.models import Task, Risk, ScheduleResult
from scheduling.proposals import propose_edits
from scheduling.dispatch import compute_schedule


def _linear():
    # 3 tasks sequential; zero-slack candidates
    return [
        Task(id="a", name="A", duration=10, dependencies=[],
             resources={"workers": 4}, required_skills=["eng"], assigned_to=["alice"]),
        Task(id="b", name="B", duration=5, dependencies=["a"],
             resources={"workers": 2}),
        Task(id="c", name="C", duration=4, dependencies=["b"],
             resources={"workers": 2}),
    ]


def test_crash_strategy_returns_proposals():
    tasks = _linear()
    schedule = compute_schedule(tasks)
    proposals = propose_edits(tasks, schedule, risks=[], strategies=["crash"], budget=20000)
    assert proposals, "expected at least one crash proposal"
    for p in proposals:
        assert p.kind == "crash"
        assert p.impact.duration_delta <= 0  # crash should not worsen


def test_split_strategy_on_long_crit_task():
    tasks = _linear()
    schedule = compute_schedule(tasks)
    proposals = propose_edits(tasks, schedule, risks=[], strategies=["split"])
    assert any(p.kind == "split" for p in proposals)


def test_no_strategies_returns_empty():
    tasks = _linear()
    schedule = compute_schedule(tasks)
    assert propose_edits(tasks, schedule, risks=[], strategies=[]) == []


def test_proposal_has_valid_diff_and_impact():
    tasks = _linear()
    schedule = compute_schedule(tasks)
    proposals = propose_edits(tasks, schedule, risks=[], strategies=["crash"], budget=20000)
    assert proposals
    p = proposals[0]
    assert p.diff.before.project_duration == schedule.project_duration
    assert p.diff.after is not None
    assert len(p.mutations) > 0


def test_proposal_ids_are_stable_across_runs():
    """Ids used to come from uuid4, so the same input produced different ids on
    every run: the thesis could not cite a proposal, two screenshots of one
    session disagreed, and the trace exporter had to alias them to stay
    reproducible. They are now derived from the proposal's content."""
    import json
    from pathlib import Path

    from scheduling.dispatch import compute_schedule_safe

    fixture = json.loads(
        (Path(__file__).resolve().parents[1]
         / "evaluation" / "fixtures" / "construction.json").read_text()
    )
    tasks = [Task(**t) for t in fixture["tasks"]]
    schedule = compute_schedule_safe(tasks, fixture["resource_capacities"], [])
    assert schedule is not None

    runs = [
        [p.id for p in propose_edits(
            tasks, schedule, [], strategies=["split", "parallelize", "crash"],
        )]
        for _ in range(3)
    ]
    assert runs[0], "the fixture must produce proposals for this to mean anything"
    assert runs[0] == runs[1] == runs[2], f"ids drifted between runs: {runs}"
    assert all(i.startswith("P-") for i in runs[0])


def test_proposal_ids_are_unique_within_a_batch():
    """A collision would tie two approval decisions together silently."""
    from scheduling.proposals import _disambiguate

    tasks = [
        Task(id="a", name="Long A", duration=20, dependencies=[]),
        Task(id="b", name="Long B", duration=20, dependencies=["a"]),
    ]
    schedule = compute_schedule(tasks)
    proposals = propose_edits(tasks, schedule, [], strategies=["split", "parallelize"])
    ids = [p.id for p in proposals]
    assert len(ids) == len(set(ids))

    # And the guard itself resolves a forced duplicate rather than dropping it.
    if proposals:
        twin = proposals[0].model_copy()
        resolved = _disambiguate([proposals[0], twin])
        assert len({p.id for p in resolved}) == 2
        assert resolved[1].id.endswith("-2")


def test_a_different_proposal_gets_a_different_id():
    tasks = [Task(id="a", name="A", duration=20, dependencies=[])]
    schedule = compute_schedule(tasks)
    split = propose_edits(tasks, schedule, [], strategies=["split"])
    crash = propose_edits(tasks, schedule, [], strategies=["crash"], budget=50_000)
    if split and crash:
        assert split[0].id != crash[0].id
