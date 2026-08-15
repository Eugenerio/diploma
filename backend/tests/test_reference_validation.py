"""Validation of the scheduling kernels against the course reference material.

Both source documents publish their own answers, which makes them external
ground truth rather than self-recorded output:

1. ``planowanie_harmonogramu.ipynb`` — a 10-task CPM exercise solved as a linear
   programme. Cell 30 records ``MINOS 5.51: optimal solution found. 3
   iterations, objective 37`` and cell 34 prints
   ``Min. czas trwania projektu = 37.0``.

2. ``Planowanie przedsiewziec - problem do rozwazenia 1.pdf`` — the 24-task
   construction exercise. Page 2 publishes the answer verbatim:
   *"Odp. Skrocenia - Blok A, sciany: 3 dni, Blok B, sciany: 1 dzien, Blok C,
   sciany: 10 dni; Blok A, dach: 8 dni, Blok C, dach: 8 dni. W sumie 30 dni
   krocej, ale caly projekt skrocil sie o 29 dni (421 zamiast 450)."*
   That gives a baseline makespan of 450 days and a crashed makespan of 421.

Both instances are reconstructed here from the source documents rather than
loaded from ``evaluation/fixtures/``, so these tests validate the kernels
against the exercises themselves and stay valid independently of how the
fixtures are encoded.
"""

from core.models import Task
from scheduling.cpm import compute_cpm
from scheduling.crash import compute_crash_optimization


# ---------------------------------------------------------------------------
# 1. The notebook's CPM exercise (AMPL/MINOS optimum = 37)
# ---------------------------------------------------------------------------

def _notebook_tasks():
    """The 10 activities of planowanie_harmonogramu.ipynb, cell 10.

    The notebook wraps them in artificial start/end nodes P and K with zero
    duration; those only exist to give the LP a single objective variable and
    are omitted here because compute_cpm derives the makespan directly.
    """
    durations = {
        "a": 12, "b": 5, "c": 14, "d": 8, "e": 7,
        "f": 5, "g": 15, "h": 2, "i": 10, "j": 10,
    }
    predecessors = {
        "a": [], "b": ["g"], "c": [], "d": ["i"], "e": [],
        "f": ["b", "h"], "g": ["a", "e"], "h": ["d"], "i": ["e"], "j": ["g", "i"],
    }
    return [
        Task(id=tid, name=tid.upper(), duration=durations[tid],
             dependencies=predecessors[tid])
        for tid in sorted(durations)
    ]


def test_cpm_reproduces_the_notebook_ampl_optimum():
    _, duration, _ = compute_cpm(_notebook_tasks())
    assert duration == 37


# ---------------------------------------------------------------------------
# 2. The construction exercise (published baseline = 450, crashed = 421)
# ---------------------------------------------------------------------------

# Durations and worker counts from the two tables on page 1 of the exercise:
# blocks are grouped A / B,C / D,E across the four phases.
_PHASES = ("walls", "roof", "windows", "finishing")
_DURATIONS = {
    "A": (60, 40, 20, 70),
    "B": (50, 40, 30, 50),
    "C": (50, 40, 30, 50),
    "D": (70, 50, 30, 30),
    "E": (70, 50, 30, 30),
}
_WORKERS = {
    "A": (25, 15, 20, 15),
    "B": (10, 25, 30, 25),
    "C": (10, 25, 30, 25),
    "D": (20, 25, 30, 20),
    "E": (20, 25, 30, 20),
}


def _construction_tasks():
    """The 24 activities of the construction exercise, per its prose rules.

    Precedence, as stated on page 1:
      - foundations for the whole estate come first (50 days);
      - each block runs walls -> roof -> windows -> finishing;
      - block C may start only once A and B are roofed;
      - blocks D and E may start only once C is roofed;
      - the common area (paths and greenery, concurrent) starts once all work
        on A, B and C is done and the windows are in on D and E;
      - a final 30-day acceptance closes the project.
    """
    tasks = [
        Task(id="foundations", name="Foundations", duration=50,
             dependencies=[], resources={"workers": 0}),
    ]

    for block in "ABCDE":
        if block == "C":
            entry = ["A_roof", "B_roof"]
        elif block in "DE":
            entry = ["C_roof"]
        else:
            entry = ["foundations"]

        for i, phase in enumerate(_PHASES):
            tasks.append(Task(
                id=f"{block}_{phase}",
                name=f"Block {block} — {phase}",
                duration=_DURATIONS[block][i],
                dependencies=entry if i == 0 else [f"{block}_{_PHASES[i - 1]}"],
                resources={"workers": _WORKERS[block][i]},
            ))

    common_area_ready = [
        "A_finishing", "B_finishing", "C_finishing", "D_windows", "E_windows",
    ]
    tasks.append(Task(id="paths", name="Paths", duration=25,
                      dependencies=common_area_ready, resources={"workers": 10}))
    tasks.append(Task(id="greenery", name="Greenery", duration=20,
                      dependencies=common_area_ready, resources={"workers": 10}))
    tasks.append(Task(
        id="acceptance", name="Final acceptance", duration=30,
        # The closing works follow the common area *and* the last block
        # finishing; D and E finish at 420 while the paths finish at 415.
        dependencies=["paths", "greenery", "D_finishing", "E_finishing"],
        resources={"workers": 0},
    ))
    return tasks


def test_construction_exercise_has_twenty_four_activities():
    assert len(_construction_tasks()) == 24


def test_cpm_reproduces_the_published_construction_baseline():
    _, duration, _ = compute_cpm(_construction_tasks())
    assert duration == 450


# The exercise fixes these: 505,000 PLN of overtime budget, 1,000 PLN per day
# per worker on the task being shortened, no task cut by more than 20% of its
# nominal duration, and neither the foundations nor the final acceptance may be
# crashed at all.
_CRASH_BUDGET = 505_000.0
_COST_PER_DAY_PER_WORKER = 1_000.0
_MAX_REDUCTION_PCT = 0.20
_NON_CRASHABLE = ["foundations", "acceptance"]


def _crash_construction():
    return compute_crash_optimization(
        _construction_tasks(),
        budget=_CRASH_BUDGET,
        cost_per_day_per_worker=_COST_PER_DAY_PER_WORKER,
        max_reduction_pct=_MAX_REDUCTION_PCT,
        non_crashable_ids=_NON_CRASHABLE,
    )


def test_crash_reproduces_the_published_construction_optimum():
    result, crash_dict, total_cost = _crash_construction()

    assert result.project_duration == 421          # "421 zamiast 450"
    assert total_cost <= _CRASH_BUDGET
    assert sum(crash_dict.values()) == 30          # "W sumie 30 dni krocej"
    assert not set(crash_dict) & set(_NON_CRASHABLE)


def test_crash_reproduces_the_published_crash_plan():
    """The exercise also publishes *which* activities to shorten.

    An LP may in principle have several optima of equal cost and makespan, so
    this is asserted separately from the makespan above: if a future solver
    version returns a different equally-optimal plan, the headline result stays
    green and only this test needs revisiting.
    """
    _, crash_dict, _ = _crash_construction()
    non_zero = {tid: days for tid, days in crash_dict.items() if days}

    assert non_zero == {
        "A_walls": 3,    # "Blok A, sciany: 3 dni"
        "B_walls": 1,    # "Blok B, sciany: 1 dzien"
        "C_walls": 10,   # "Blok C, sciany: 10 dni"
        "A_roof": 8,     # "Blok A, dach: 8 dni"
        "C_roof": 8,     # "Blok C, dach: 8 dni"
    }


def test_published_crash_respects_the_twenty_percent_cap():
    _, crash_dict, _ = _crash_construction()
    nominal = {t.id: t.duration for t in _construction_tasks()}
    for tid, days in crash_dict.items():
        assert days <= nominal[tid] * _MAX_REDUCTION_PCT
