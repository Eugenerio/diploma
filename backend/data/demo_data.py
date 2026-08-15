from typing import Dict

from core.models import Task

DEMO_TASKS: list[Task] = [
    # Foundations for entire estate
    Task(id="foundations", name="Foundations", duration=50, dependencies=[],
         resources={"workers": 10, "crane": 1, "concrete_mixer": 2}),

    # Block A
    Task(id="a_walls", name="Block A — Walls", duration=60, dependencies=["foundations"],
         resources={"workers": 8, "crane": 1, "concrete_mixer": 1}),
    Task(id="a_roof", name="Block A — Roof", duration=40, dependencies=["a_walls"],
         resources={"workers": 6, "crane": 1}),
    Task(id="a_windows", name="Block A — Windows", duration=20, dependencies=["a_roof"],
         resources={"workers": 4}),
    Task(id="a_finishing", name="Block A — Finishing", duration=70, dependencies=["a_windows"],
         resources={"workers": 5}),

    # Block B
    Task(id="b_walls", name="Block B — Walls", duration=50, dependencies=["foundations"],
         resources={"workers": 8, "crane": 1, "concrete_mixer": 1}),
    Task(id="b_roof", name="Block B — Roof", duration=40, dependencies=["b_walls"],
         resources={"workers": 6, "crane": 1}),
    Task(id="b_windows", name="Block B — Windows", duration=30, dependencies=["b_roof"],
         resources={"workers": 4}),
    Task(id="b_finishing", name="Block B — Finishing", duration=50, dependencies=["b_windows"],
         resources={"workers": 5}),

    # Block C — walls can start after A and B roofs are done
    Task(id="c_walls", name="Block C — Walls", duration=50, dependencies=["a_roof", "b_roof"],
         resources={"workers": 8, "crane": 1, "concrete_mixer": 1}),
    Task(id="c_roof", name="Block C — Roof", duration=40, dependencies=["c_walls"],
         resources={"workers": 6, "crane": 1}),
    Task(id="c_windows", name="Block C — Windows", duration=30, dependencies=["c_roof"],
         resources={"workers": 4}),
    Task(id="c_finishing", name="Block C — Finishing", duration=50, dependencies=["c_windows"],
         resources={"workers": 5}),

    # Block D — walls can start after C roof is done
    Task(id="d_walls", name="Block D — Walls", duration=70, dependencies=["c_roof"],
         resources={"workers": 8, "crane": 1, "concrete_mixer": 1}),
    Task(id="d_roof", name="Block D — Roof", duration=50, dependencies=["d_walls"],
         resources={"workers": 6, "crane": 1}),
    Task(id="d_windows", name="Block D — Windows", duration=30, dependencies=["d_roof"],
         resources={"workers": 4}),
    Task(id="d_finishing", name="Block D — Finishing", duration=30, dependencies=["d_windows"],
         resources={"workers": 5}),

    # Block E — walls can start after C roof is done
    Task(id="e_walls", name="Block E — Walls", duration=70, dependencies=["c_roof"],
         resources={"workers": 8, "crane": 1, "concrete_mixer": 1}),
    Task(id="e_roof", name="Block E — Roof", duration=50, dependencies=["e_walls"],
         resources={"workers": 6, "crane": 1}),
    Task(id="e_windows", name="Block E — Windows", duration=30, dependencies=["e_roof"],
         resources={"workers": 4}),
    Task(id="e_finishing", name="Block E — Finishing", duration=30, dependencies=["e_windows"],
         resources={"workers": 5}),

    # Common area
    Task(id="paths", name="Paths", duration=25, dependencies=[
        "a_finishing", "b_finishing", "c_finishing", "d_windows", "e_windows",
    ], resources={"workers": 6}),
    Task(id="greenery", name="Greenery", duration=20, dependencies=[
        "a_finishing", "b_finishing", "c_finishing", "d_windows", "e_windows",
    ], resources={"workers": 4}),

    # Final acceptance
    Task(id="acceptance", name="Final Acceptance", duration=30, dependencies=["paths", "greenery"],
         resources={"workers": 2}),
]

DEMO_RESOURCE_CAPACITIES: Dict[str, int] = {
    "workers": 15,
    "crane": 1,
    "concrete_mixer": 2,
}
