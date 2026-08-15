"""TOON (Token-Oriented Object Notation) encoder.

Implements TOON v3.0 tabular arrays for project scheduling data.
Uses pipe-delimited fields with comma-separated sub-values.
~40% token reduction vs JSON for structured LLM context.

Spec: https://github.com/toon-format/toon
"""

from typing import Any, Optional


# ---------------------------------------------------------------------------
# Cell-level helpers
# ---------------------------------------------------------------------------

def _encode_cell(value: Any, delimiter: str = "|") -> str:
    """Encode a value for a single tabular cell."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value == int(value):
            return str(int(value))
        return str(value)
    if isinstance(value, list):
        return ",".join(str(v) for v in value) if value else ""
    if isinstance(value, dict):
        return ",".join(f"{k}:{v}" for k, v in value.items()) if value else ""
    s = str(value)
    if delimiter in s or '"' in s or "\n" in s:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


# ---------------------------------------------------------------------------
# Generic tabular encode
# ---------------------------------------------------------------------------

def encode_tabular(
    rows: list[dict],
    name: str = "items",
    fields: Optional[list[str]] = None,
    delimiter: str = "|",
) -> str:
    """Encode a list of dicts as a TOON tabular array.

    Example output (pipe-delimited):
        tasks[3|]{id|name|duration|dependencies}:
          foundations|Foundations|10|
          a_walls|A Walls|15|foundations
          b_roof|B Roof|8|a_walls,foundations
    """
    if not rows:
        return f"{name}[0]:"

    if fields is None:
        fields = list(rows[0].keys())

    delim_mark = delimiter if delimiter != "," else ""
    header = f"{name}[{len(rows)}{delim_mark}]{{{delimiter.join(fields)}}}:"

    lines = [header]
    for row in rows:
        cells = [_encode_cell(row.get(f), delimiter) for f in fields]
        lines.append(f"  {delimiter.join(cells)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Domain: Tasks
# ---------------------------------------------------------------------------

TASK_FIELDS = [
    "id", "name", "duration", "dependencies",
    "resources", "required_skills", "assigned_to",
]


def encode_tasks(tasks: list) -> str:
    """Encode Task objects to TOON tabular format."""
    if not tasks:
        return "(none yet)"
    rows = []
    for t in tasks:
        d = t.model_dump() if hasattr(t, "model_dump") else dict(t)
        rows.append({f: d.get(f) for f in TASK_FIELDS})
    return encode_tabular(rows, "tasks", TASK_FIELDS)


# ---------------------------------------------------------------------------
# Domain: People
# ---------------------------------------------------------------------------

PERSON_FIELDS = ["id", "name", "skills"]


def encode_people(people: list) -> str:
    """Encode Person objects to TOON tabular format."""
    if not people:
        return "(none)"
    rows = []
    for p in people:
        d = p.model_dump() if hasattr(p, "model_dump") else dict(p)
        rows.append({f: d.get(f) for f in PERSON_FIELDS})
    return encode_tabular(rows, "people", PERSON_FIELDS)


# ---------------------------------------------------------------------------
# Domain: Schedule (read-only encoding for system prompts)
# ---------------------------------------------------------------------------

_SCHED_FIELDS = [
    "id", "name", "duration", "ES", "EF", "LS", "LF", "slack", "critical",
]


def encode_schedule(schedule) -> str:
    """Encode a ScheduleResult to TOON for agent prompts."""
    if not schedule:
        return "(no schedule computed yet)"

    lines = [
        f"project_duration: {schedule.project_duration}",
        f"solver: {schedule.solver}",
        f"critical_path[{len(schedule.critical_path)}]: {','.join(schedule.critical_path)}",
    ]

    if schedule.tasks:
        rows = []
        for t in schedule.tasks:
            rows.append({
                "id": t.id,
                "name": t.name,
                "duration": t.duration,
                "ES": t.early_start,
                "EF": t.early_finish,
                "LS": t.late_start,
                "LF": t.late_finish,
                "slack": t.slack,
                "critical": t.is_critical,
            })
        lines.append(encode_tabular(rows, "scheduled", _SCHED_FIELDS))

    return "\n".join(lines)
