"""Experiment configuration — sample sizes, paths, parameters."""

from pathlib import Path

ROOT = Path(__file__).parent.parent
DATA = ROOT / "data"
RESULTS = ROOT / "experiments" / "results"

# How many instances to evaluate per subset (set low for dev, high for thesis)
SAMPLE_SIZES = {
    "psplib_j30": 50,
    "psplib_j60": 20,
    "psplib_j120": 10,
    "jsp_small": 30,
    "jsp_medium": 10,
    "jsp_large": 5,
    "natural_plan_projects": 50,
    "natural_plan_meetings": 50,
    "natural_plan_queries": 100,
    "planbench_ordering": 50,
    "planbench_allocation": 50,
    "planbench_logistics": 50,
}

GEMINI_MODEL = "gemini-2.5-flash"
SOLVER_TIMEOUT_SECONDS = 30
