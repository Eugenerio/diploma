"""AI-generated follow-up suggestions for the chat UI."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Optional

from fastapi import APIRouter
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from config import SUGGESTION_MODEL, suggestions_enabled
from core.models import Risk, ScheduleResult, Task

router = APIRouter()
log = logging.getLogger("api.suggestions")


class SuggestionRequest(BaseModel):
    tasks: list[Task] = Field(default_factory=list)
    schedule: Optional[ScheduleResult] = None
    resource_capacities: Optional[dict[str, int]] = None
    risks: list[Risk] = Field(default_factory=list)
    history_tail: list[str] = Field(default_factory=list)
    count: int = 7


class SuggestionResponse(BaseModel):
    suggestions: list[str]
    model: str
    fallback: bool = False


@router.post("/api/suggestions", response_model=SuggestionResponse)
async def generate_suggestions(body: SuggestionRequest) -> SuggestionResponse:
    count = max(3, min(body.count, 8))
    fallback = _fallback_suggestions(body, count=count)

    if not suggestions_enabled():
        # SUGGESTIONS_ENABLED=false — skip the model call entirely. The grounded
        # local suggestions are what the UI would fall back to anyway.
        return SuggestionResponse(
            suggestions=fallback[:count],
            model=SUGGESTION_MODEL,
            fallback=True,
        )

    try:
        suggestions = await asyncio.to_thread(
            _call_gemini_suggestions, body, fallback=fallback, count=count
        )
        if suggestions:
            return SuggestionResponse(
                suggestions=suggestions[:count],
                model=SUGGESTION_MODEL,
                fallback=False,
            )
    except Exception as e:
        log.warning("suggestion generation failed; using fallback: %s", e)

    return SuggestionResponse(
        suggestions=fallback[:count],
        model=SUGGESTION_MODEL,
        fallback=True,
    )


def _call_gemini_suggestions(
    body: SuggestionRequest,
    *,
    fallback: list[str],
    count: int,
) -> list[str]:
    from langchain_google_genai import ChatGoogleGenerativeAI

    llm = ChatGoogleGenerativeAI(model=SUGGESTION_MODEL, temperature=0.5)
    response = llm.invoke([
        SystemMessage(content=_system_prompt(count)),
        HumanMessage(content=_user_context(body, fallback=fallback)),
    ])
    return _parse_suggestions(response.content)


def _system_prompt(count: int) -> str:
    return f"""\
Generate {count} concise follow-up chat suggestions for a project scheduling UI.
Return ONLY a JSON array of strings. No markdown, no object wrapper.

Rules:
- Ground every suggestion in the supplied schedule/task context.
- Do not claim a task is critical unless its id is in critical_path.
- If a task has slack, suggest asking about slack or resource contention instead.
- Prefer actionable prompts: risks, critical path, slack, what-if changes,
  resource smoothing, approval/optimization next steps.
- Keep each suggestion under 70 characters.
- Do not repeat the user's last question.
"""


def _user_context(body: SuggestionRequest, *, fallback: list[str]) -> str:
    sched = body.schedule
    task_by_id = {t.id: t for t in body.tasks}
    if sched:
        critical = [
            f"{tid}({task_by_id.get(tid).name if task_by_id.get(tid) else tid})"
            for tid in sched.critical_path
        ]
        slack_rows = sorted(
            ((t.id, t.slack) for t in sched.tasks if t.slack > 0),
            key=lambda x: x[1],
            reverse=True,
        )[:8]
        schedule_block = {
            "solver": sched.solver,
            "project_duration": sched.project_duration,
            "critical_path": critical,
            "noncritical_slack": slack_rows,
        }
    else:
        schedule_block = None

    tasks = [
        {
            "id": t.id,
            "name": t.name,
            "duration": t.duration,
            "dependencies": t.dependencies,
            "resources": t.resources or {},
        }
        for t in body.tasks[:40]
    ]
    risks = [
        {"severity": r.severity, "kind": r.kind, "task_ids": r.task_ids, "message": r.message}
        for r in body.risks[:8]
    ]
    return json.dumps({
        "schedule": schedule_block,
        "tasks": tasks,
        "resource_capacities": body.resource_capacities or {},
        "risks": risks,
        "recent_messages": body.history_tail[-6:],
        "fallback_examples": fallback,
    }, ensure_ascii=False)


def _parse_suggestions(content) -> list[str]:
    text = _content_to_text(content)
    if not text:
        return []
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[[\s\S]*\]", text)
        if not match:
            return []
        raw = json.loads(match.group(0))
    if not isinstance(raw, list):
        return []

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        s = " ".join(item.strip().split())
        if not s or len(s) > 90:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(s)
    return cleaned


def _content_to_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text", "")))
            elif isinstance(part, str):
                parts.append(part)
        return " ".join(parts).strip()
    return str(content or "").strip()


def _fallback_suggestions(body: SuggestionRequest, *, count: int) -> list[str]:
    sched = body.schedule
    suggestions: list[str] = []

    if sched:
        by_id = {t.id: t for t in sched.tasks}
        critical = [by_id[tid] for tid in sched.critical_path if tid in by_id]
        longest_critical = sorted(critical, key=lambda t: t.duration, reverse=True)[:2]
        slackiest = sorted(
            (t for t in sched.tasks if t.slack > 0),
            key=lambda t: t.slack,
            reverse=True,
        )[:2]

        suggestions.append("Where are the biggest risks?")
        suggestions.append("What's on the critical path and why?")
        for task in longest_critical:
            suggestions.append(f"Why is {task.id} on the critical path?")
        for task in slackiest:
            suggestions.append(f"Why does {task.id} have {task.slack}d slack?")
        if body.resource_capacities:
            suggestions.append("Reassign resources to smooth the workload.")
        if longest_critical:
            suggestions.append(f"What if we shorten {longest_critical[0].id} by 5 days?")
        suggestions.append("Which tasks have the most slack?")
    elif body.tasks:
        suggestions = [
            "Build me a schedule and flag the risks.",
            "Plan this and highlight the critical path.",
            "Assign people to tasks, then schedule.",
        ]
    else:
        suggestions = [
            "Help me plan a software sprint.",
            "Load a demo and show the schedule.",
            "What project formats can I import?",
        ]

    cleaned: list[str] = []
    seen: set[str] = set()
    for suggestion in suggestions:
        key = suggestion.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(suggestion)
    return cleaned[:count]
