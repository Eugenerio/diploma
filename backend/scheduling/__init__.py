"""
Scheduling algorithms and shared utilities.

  scheduling.graph    — dependency validation, topological sort
  scheduling.cpm      — Critical Path Method
  scheduling.rcpsp    — Resource-Constrained (OR-Tools CP-SAT)
  scheduling.dispatch — unified compute_schedule() entry point

Usage:
  from scheduling import compute_schedule, compute_schedule_safe
"""

from scheduling.dispatch import compute_schedule, compute_schedule_safe
from scheduling.assign import assign_people_to_tasks
from scheduling.crash import compute_crash_optimization

__all__ = ["compute_schedule", "compute_schedule_safe", "assign_people_to_tasks", "compute_crash_optimization"]
