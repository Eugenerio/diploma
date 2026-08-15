"""Deterministic constraint + preference extraction from natural-language
user input. Called by the Planner node via the `extract_constraints` tool.

This module uses regex heuristics — no LLM. The Planner's LLM-driven tool
loop decides WHEN to call this; this function decides WHAT it finds.
"""

from __future__ import annotations

import re
import uuid
from typing import Optional

from core.memory import Constraint, Preference
from scheduling.resources import normalize_resource_name


_BUDGET_PATTERNS = [
    (re.compile(r"(\d+(?:[,.\s]\d+)*)\s*k?\s*(PLN|zł|zl|złoty|zloty)", re.I),     "PLN"),
    (re.compile(r"(\d+(?:[,.\s]\d+)*)\s*k?\s*(EUR|€|euro)", re.I),                "EUR"),
    (re.compile(r"€\s*(\d+(?:[,.\s]\d+)*)\s*k?", re.I),                            "EUR"),
    (re.compile(r"(\d+(?:[,.\s]\d+)*)\s*k?\s*(USD|dollars?)", re.I),               "USD"),
    (re.compile(r"\$\s*(\d+(?:[,.\s]\d+)*)\s*k?", re.I),                           "USD"),
]

# Number + multi-letter "million" marker WITHOUT an explicit currency. Users
# routinely write "5 kk" (PL/RU slang for 5 mln) or "5 mln" when extending a
# budget the system already knows about — the currency is inherited from the
# most recent budget constraint (defaulting to PLN). Multi-letter suffixes
# only — bare "k" or "M" stays in the explicit-currency loop to avoid false
# positives on things like "5 M lines of code".
_BUDGET_MULTIPLIER_PATTERNS: list[tuple[re.Pattern, int]] = [
    (re.compile(r"(\d+(?:[,.\s]\d+)*)\s*kk\b",                              re.I), 1_000_000),
    (re.compile(r"(\d+(?:[,.\s]\d+)*)\s*(?:mln|mil|millions?)\b",           re.I), 1_000_000),
]

_DEADLINE_PATTERN = re.compile(
    r"by\s+day\s+(\d+)|within\s+(\d+)\s+days|(\d+)[- ]?day\s+deadline",
    re.I,
)

_RESOURCE_LIMIT_HINT = re.compile(
    r"\b("
    r"resource\s+limits?|resource\s+caps?|capacity|capacities|"
    r"concurrent(?:ly)?|simultaneously|at\s+most|max(?:imum)?|"
    r"no\s+more\s+than|cap(?:ped)?|limit(?:ed)?"
    r")\b",
    re.I,
)

_RESOURCE_CAP_PAIR = re.compile(
    r"(?:\bat\s+most\b|\bmax(?:imum)?\b|\bno\s+more\s+than\b|"
    r"\bcap(?:ped)?(?:\s+at)?\b|\blimit(?:ed)?(?:\s+to)?\b)?"
    r"\s*(\d+)\s+([a-z][a-z_ -]*?)"
    r"(?=,|\band\b|\.|;|\bconcurrent(?:ly)?\b|\bsimultaneously\b|"
    r"\bat\s+a\s+time\b|$)",
    re.I,
)

_PREFERENCE_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"prefer\s+to\s+paralleliz", re.I),
     "user prefers parallelizing over crashing"),
    (re.compile(r"prefer(?:s|red|ring)?\s+(?:\w+\s+){0,3}paralleliz\w*\s+over\s+crash\w*", re.I),
     "user prefers parallelizing over crashing"),
    (re.compile(r"(parallel|parallelize).*rather\s+than\s+(crash|shorten)", re.I),
     "user prefers parallelizing over crashing"),
    (re.compile(r"paralleliz\w*\s+over\s+crash\w*", re.I),
     "user prefers parallelizing over crashing"),
    (re.compile(r"avoid\s+overtime|no\s+overtime", re.I),
     "user prefers avoiding overtime"),
    (re.compile(r"keep\s+cost\s+low|minimi[sz]e\s+cost", re.I),
     "user prefers minimizing cost over speed"),
]


def _parse_quantity(raw: str) -> float:
    """Parse '50', '50k', '1.5', '1,5', '50,000', '1.500' -> numeric value.

    A single '.'/',' followed by 1-2 trailing digits is a decimal separator;
    everything else is treated as grouping and stripped. A trailing 'k'
    multiplies by 1000. Returns an unrounded float so callers can apply
    further multipliers (mln/kk) before rounding."""
    s = raw.lower().replace(" ", "")
    multiplier = 1
    if s.endswith("k"):
        s, multiplier = s[:-1], 1000
    m = re.fullmatch(r"(\d+)[.,](\d{1,2})", s)
    if m:
        return float(f"{m.group(1)}.{m.group(2)}") * multiplier
    try:
        return float(int(s.replace(",", "").replace(".", ""))) * multiplier
    except ValueError:
        return 0.0


def _last_used_currency(existing_constraints: Optional[list[Constraint]]) -> str:
    """Return the currency of the most recently committed budget constraint,
    falling back to PLN. Used when the user types a shorthand amount ("5 kk")
    without re-stating the currency — we honour what they already committed."""
    for c in reversed(existing_constraints or []):
        if getattr(c, "kind", None) == "budget":
            v = getattr(c, "value", None)
            if isinstance(v, dict):
                cur = v.get("currency")
                if cur:
                    return cur
    return "PLN"


def _extract_budgets(
    msg: str,
    source_step_id: str,
    existing_constraints: Optional[list[Constraint]] = None,
) -> list[Constraint]:
    seen: set[tuple[int, str]] = set()
    out: list[Constraint] = []
    for pattern, currency in _BUDGET_PATTERNS:
        for m in pattern.finditer(msg):
            raw = next((g for g in m.groups() if g and not re.match(r"^(PLN|EUR|USD|dollar|euro|€|\$|zł|zl)", g, re.I)), None)
            if not raw:
                continue
            match_text = m.group(0).lower()
            if "k" in match_text and not raw.lower().endswith("k"):
                raw = raw + "k"
            amount = int(round(_parse_quantity(raw)))
            if amount == 0:
                continue
            key = (amount, currency)
            if key in seen:
                continue
            seen.add(key)
            out.append(Constraint(
                id=f"c-{uuid.uuid4().hex[:6]}",
                kind="budget",
                value={"amount": amount, "currency": currency},
                source_step_id=source_step_id,
                confidence=0.9,
            ))

    inherited_currency = _last_used_currency(existing_constraints)
    for pattern, multiplier in _BUDGET_MULTIPLIER_PATTERNS:
        for m in pattern.finditer(msg):
            num = _parse_quantity(m.group(1))
            if num == 0:
                continue
            amount = int(round(num * multiplier))
            key = (amount, inherited_currency)
            if key in seen:
                continue
            seen.add(key)
            out.append(Constraint(
                id=f"c-{uuid.uuid4().hex[:6]}",
                kind="budget",
                value={"amount": amount, "currency": inherited_currency},
                source_step_id=source_step_id,
                confidence=0.85,
            ))
    return out


def _extract_deadlines(msg: str, source_step_id: str) -> list[Constraint]:
    out: list[Constraint] = []
    for m in _DEADLINE_PATTERN.finditer(msg):
        day_str = next((g for g in m.groups() if g), None)
        if not day_str:
            continue
        try:
            day = int(day_str)
        except ValueError:
            continue
        out.append(Constraint(
            id=f"c-{uuid.uuid4().hex[:6]}",
            kind="deadline",
            value={"day": day},
            source_step_id=source_step_id,
            confidence=0.85,
        ))
    return out


def _extract_resource_caps(msg: str, source_step_id: str) -> list[Constraint]:
    if not _RESOURCE_LIMIT_HINT.search(msg):
        return []

    out: list[Constraint] = []
    seen: set[str] = set()
    for m in _RESOURCE_CAP_PAIR.finditer(msg):
        capacity = int(_parse_quantity(m.group(1)))
        if capacity == 0:
            continue
        raw_resource = re.sub(
            r"\b(concurrent(?:ly)?|simultaneously|available|resources?|people|"
            r"team\s+members?|tasks?|concurrently)\b",
            "",
            m.group(2),
            flags=re.I,
        ).strip(" -_")
        if not raw_resource:
            continue
        resource = normalize_resource_name(raw_resource)
        if resource in {"day", "days", "budget", "pln", "eur", "usd"}:
            continue
        if resource in seen:
            continue
        seen.add(resource)
        out.append(Constraint(
            id=f"c-{uuid.uuid4().hex[:6]}",
            kind="resource_cap",
            value={"resource": resource, "capacity": capacity},
            source_step_id=source_step_id,
            confidence=0.8,
        ))
    return out


def _extract_preferences(msg: str, source_step_id: str) -> list[Preference]:
    out: list[Preference] = []
    seen_statements: set[str] = set()
    for pattern, statement in _PREFERENCE_PATTERNS:
        if pattern.search(msg) and statement not in seen_statements:
            seen_statements.add(statement)
            out.append(Preference(
                id=f"p-{uuid.uuid4().hex[:6]}",
                statement=statement,
                evidence_step_ids=[source_step_id],
                weight=0.85,
                source="derived_this_thread",
            ))
    return out


def _dedup(new: list[Constraint], existing: list[Constraint]) -> list[Constraint]:
    existing_keys = {(c.kind, tuple(sorted(c.value.items()))) for c in existing}
    filtered: list[Constraint] = []
    for c in new:
        key = (c.kind, tuple(sorted(c.value.items())))
        if key in existing_keys:
            continue
        existing_keys.add(key)
        filtered.append(c)
    return filtered


def extract_constraints(
    user_message: str,
    source_step_id: str,
    existing_constraints: Optional[list[Constraint]] = None,
    existing_preferences: Optional[list[Preference]] = None,
) -> dict:
    """Extract typed Constraint + Preference records from a user message.

    Returns {"constraints": list[Constraint], "preferences": list[Preference]}.
    Deduplicates against `existing_*` so the Planner doesn't re-emit.
    """
    raw_constraints = _extract_budgets(
        user_message, source_step_id, existing_constraints=existing_constraints,
    )
    raw_constraints.extend(_extract_deadlines(user_message, source_step_id))
    raw_constraints.extend(_extract_resource_caps(user_message, source_step_id))
    constraints = _dedup(raw_constraints, existing_constraints or [])

    raw_prefs = _extract_preferences(user_message, source_step_id)
    existing_statements = {p.statement for p in (existing_preferences or [])}
    preferences = [p for p in raw_prefs if p.statement not in existing_statements]

    return {"constraints": constraints, "preferences": preferences}
