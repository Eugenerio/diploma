"""Helpers for resource-capacity constraints and task demand inference."""

from __future__ import annotations

import re
from typing import Iterable, Optional

from core.memory import Constraint, WorkingMemory
from core.models import Person, Task


_RESOURCE_ALIASES = {
    "engineer": {
        "api", "architecture", "backend", "ci", "code", "core", "database",
        "dev", "developer", "development", "devops", "engine", "engineer",
        "engineering", "frontend", "implementation", "launch", "ops",
        "packaging", "pipeline", "python", "qa", "security", "software",
        "test", "testing", "vulnerability",
    },
    "writer": {
        "author", "content", "copy", "doc", "docs", "documentation",
        "editor", "guide", "manual", "technical_writing", "tutorial",
        "tutorials", "write", "writer", "writing",
    },
}


def normalize_resource_name(label: str) -> str:
    low = re.sub(r"[^a-z0-9_ -]+", "", (label or "").lower()).strip()
    low = re.sub(r"\s+", "_", low)
    if any(x in low for x in ("engineer", "engineering", "developer", "devs")):
        return "engineer"
    if low in {"dev", "backend_dev", "frontend_dev", "software_dev"}:
        return "engineer"
    if any(x in low for x in ("writer", "writing", "documentation")):
        return "writer"
    if low.endswith("s") and len(low) > 3:
        low = low[:-1]
    return low


def _positive_int(value) -> Optional[int]:
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return None
    return ivalue if ivalue > 0 else None


def normalize_resource_capacities(
    capacities: Optional[dict[str, int]],
) -> dict[str, int]:
    normalized: dict[str, int] = {}
    for key, value in (capacities or {}).items():
        cap = _positive_int(value)
        if cap is None:
            continue
        normalized[normalize_resource_name(str(key))] = cap
    return normalized


def resource_capacities_from_constraints(
    constraints: Optional[Iterable[Constraint]],
) -> dict[str, int]:
    caps: dict[str, int] = {}
    for c in constraints or []:
        if getattr(c, "kind", None) != "resource_cap":
            continue
        value = getattr(c, "value", None)
        if not isinstance(value, dict):
            continue
        resource = value.get("resource")
        capacity = value.get("capacity")
        cap = _positive_int(capacity)
        if not resource or cap is None:
            continue
        caps[normalize_resource_name(str(resource))] = cap
    return caps


def resource_capacities_from_memory(memory: Optional[WorkingMemory]) -> dict[str, int]:
    if memory is None:
        return {}
    return resource_capacities_from_constraints(memory.constraints)


def infer_task_resources(
    tasks: list[Task],
    capacities: Optional[dict[str, int]],
    people: Optional[list[Person]] = None,
) -> list[Task]:
    """Add resource demand to tasks when caps exist but tasks lack demand.

    Existing task.resources values win. Missing capped resources are inferred
    from task ids/names, required skills, assignees, and people skills.
    """
    if not tasks or not capacities:
        return tasks

    normalized_caps = normalize_resource_capacities(capacities)
    if not normalized_caps:
        return tasks

    people_by_id = {p.id: p for p in (people or [])}
    out: list[Task] = []
    changed = False
    for task in tasks:
        resources = {
            normalize_resource_name(k): cap
            for k, v in (task.resources or {}).items()
            if (cap := _positive_int(v)) is not None
        }
        text = _task_resource_text(task, people_by_id)

        for resource in normalized_caps:
            if resource in resources:
                continue
            if _resource_matches_task(resource, text):
                resources[resource] = 1

        if not resources and "engineer" in normalized_caps and _looks_like_work_task(task):
            resources["engineer"] = 1

        if resources != (task.resources or {}):
            changed = True
            out.append(task.model_copy(update={"resources": resources or None}))
        else:
            out.append(task)

    return out if changed else tasks


def _task_resource_text(task: Task, people_by_id: dict[str, Person]) -> str:
    bits = [task.id, task.name]
    bits.extend(task.required_skills or [])
    for pid in task.assigned_to or []:
        person = people_by_id.get(pid)
        if person:
            bits.append(person.name)
            bits.extend(person.skills)
    return " ".join(bits).lower().replace("-", "_")


def _resource_matches_task(resource: str, text: str) -> bool:
    normalized = normalize_resource_name(resource)
    if normalized and normalized in text:
        return True

    tokens = set(re.findall(r"[a-z0-9_]+", text))
    aliases = _RESOURCE_ALIASES.get(normalized, {normalized})

    if normalized == "engineer" and tokens & _RESOURCE_ALIASES["writer"]:
        engineering_tokens = tokens & _RESOURCE_ALIASES["engineer"]
        return bool(engineering_tokens - {"engineering", "qa"})

    return bool(tokens & aliases)


def _looks_like_work_task(task: Task) -> bool:
    return task.duration > 0 and task.id not in {"start", "end", "milestone"}
