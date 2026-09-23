"""Apply TaskMutations to a task list.

Pure function. Validates each mutation; skips orphans and cycle-introducing ones
with a reason. Used by the apply_edits graph node after human approval.
"""

from dataclasses import dataclass, field
from math import ceil
from typing import List, Tuple

from core.models import Task, TaskMutation
from scheduling.graph import validate_and_topo_sort


@dataclass
class MutationResult:
    tasks: List[Task]
    applied: List[Tuple[str, str]] = field(default_factory=list)            # (op, task_id)
    skipped: List[Tuple[str, str, str]] = field(default_factory=list)       # (op, task_id, reason)


def _clone(tasks: List[Task]) -> List[Task]:
    return [t.model_copy(deep=True) for t in tasks]


def _no_cycle(tasks: List[Task]) -> bool:
    try:
        validate_and_topo_sort(tasks)
        return True
    except ValueError:
        return False


def apply_mutations(tasks: List[Task], mutations: List[TaskMutation]) -> MutationResult:
    current = _clone(tasks)
    result = MutationResult(tasks=current)

    for m in mutations:
        if m.op == "add_task":
            tid = m.task_id
            if any(t.id == tid for t in current):
                result.skipped.append((m.op, tid, "task already exists"))
                continue
            payload = m.payload
            deps = list(payload.get("dependencies", []))
            existing_ids = {t.id for t in current}
            # Self-dependency (d == tid) falls through to the _no_cycle check
            # so it is reported accurately as "cycle introduced".
            unknown = [d for d in deps if d not in existing_ids and d != tid]
            if unknown:
                result.skipped.append((m.op, tid, f"unknown dep '{unknown[0]}'"))
                continue
            new_task = Task(
                id=tid,
                name=payload.get("name", tid),
                duration=int(payload.get("duration", 1)),
                dependencies=deps,
                resources=payload.get("resources"),
                required_skills=list(payload.get("required_skills", [])),
                assigned_to=payload.get("assigned_to"),
            )
            snapshot = _clone(current)
            current.append(new_task)
            if not _no_cycle(current):
                current[:] = snapshot
                result.skipped.append((m.op, tid, "cycle introduced"))
                continue
            result.applied.append((m.op, tid))
            continue

        idx = next((i for i, t in enumerate(current) if t.id == m.task_id), None)
        if idx is None:
            result.skipped.append((m.op, m.task_id, "task not found"))
            continue

        t = current[idx]

        if m.op == "update_duration":
            dur = int(m.payload.get("duration", t.duration))
            if dur < 1:
                result.skipped.append((m.op, m.task_id, "duration must be >= 1"))
                continue
            current[idx] = t.model_copy(update={"duration": dur})
            result.applied.append((m.op, m.task_id))

        elif m.op == "add_dependency":
            dep = m.payload.get("dep")
            if not dep or not any(x.id == dep for x in current):
                result.skipped.append((m.op, m.task_id, f"unknown dep '{dep}'"))
                continue
            if dep in t.dependencies:
                result.skipped.append((m.op, m.task_id, f"no-op: dep '{dep}' already present"))
                continue
            new_deps = t.dependencies + [dep]
            snapshot = _clone(current)
            current[idx] = t.model_copy(update={"dependencies": new_deps})
            if not _no_cycle(current):
                current[:] = snapshot
                result.skipped.append((m.op, m.task_id, "cycle introduced"))
                continue
            result.applied.append((m.op, m.task_id))

        elif m.op == "remove_dependency":
            dep = m.payload.get("dep")
            if dep not in t.dependencies:
                result.skipped.append((m.op, m.task_id, f"no-op: dep '{dep}' not present"))
                continue
            new_deps = [d for d in t.dependencies if d != dep]
            current[idx] = t.model_copy(update={"dependencies": new_deps})
            result.applied.append((m.op, m.task_id))

        elif m.op == "rename":
            name = str(m.payload.get("name") or "").strip()
            if not name:
                result.skipped.append((m.op, m.task_id, "name must not be empty"))
                continue
            current[idx] = t.model_copy(update={"name": name})
            result.applied.append((m.op, m.task_id))

        elif m.op == "delete_task":
            # Every edge into the removed task goes with it, or the topo sort
            # would reject the whole list over one dangling dependency.
            current[:] = [
                x if m.task_id not in x.dependencies
                else x.model_copy(update={
                    "dependencies": [d for d in x.dependencies if d != m.task_id]})
                for x in current if x.id != m.task_id
            ]
            result.applied.append((m.op, m.task_id))

        elif m.op == "reassign":
            ppl = m.payload.get("assigned_to")
            current[idx] = t.model_copy(update={"assigned_to": list(ppl) if ppl else None})
            result.applied.append((m.op, m.task_id))

        elif m.op == "split":
            n = int(m.payload.get("n_crews", 2))
            if n < 2:
                result.skipped.append((m.op, m.task_id, "n_crews must be >= 2"))
                continue
            if t.duration < n:
                result.skipped.append((m.op, m.task_id, "duration too small to split"))
                continue
            half = ceil(t.duration / n)
            parts = []
            for k in range(1, n + 1):
                parts.append(Task(
                    id=f"{t.id}_{k}",
                    name=f"{t.name} (crew {k})",
                    duration=half,
                    dependencies=list(t.dependencies),
                    resources=t.resources,
                    required_skills=list(t.required_skills),
                    assigned_to=list(t.assigned_to) if t.assigned_to else None,
                ))
            # rewrite successors: any task depending on t.id now depends on all parts
            new_current = []
            part_ids = [p.id for p in parts]
            for x in current:
                if x.id == t.id:
                    continue
                if t.id in x.dependencies:
                    new_deps = [d for d in x.dependencies if d != t.id] + part_ids
                    new_current.append(x.model_copy(update={"dependencies": new_deps}))
                else:
                    new_current.append(x)
            new_current.extend(parts)
            if not _no_cycle(new_current):
                result.skipped.append((m.op, m.task_id, "split introduced cycle"))
                continue
            current[:] = new_current
            result.applied.append((m.op, m.task_id))

        else:
            result.skipped.append((m.op, m.task_id, f"unknown op '{m.op}'"))

    result.tasks = current
    return result
