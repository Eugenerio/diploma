"""POST /api/report/generate — comprehensive project-report writer.

Takes the current state (tasks, schedule, risks, applied/rejected proposals,
optional resource capacities + people) and asks Gemini to write a structured
Markdown report. No graph, no tools — one LLM call against the REPORT prompt.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from agents.llm import GeminiLLM, _extract_text
from agents.prompts import REPORT
from core import toon
from core.models import Person, Proposal, Risk, ScheduleResult, Task
from scheduling.sprints import compute_sprints


router = APIRouter()
log = logging.getLogger("api.report")

LLM_FACTORY: Callable[[], Any] = lambda: GeminiLLM(temperature=0.4)


class ReportRequest(BaseModel):
    tasks: List[Task] = []
    schedule: Optional[ScheduleResult] = None
    schedule_pre_edit: Optional[ScheduleResult] = None
    risks: List[Risk] = []
    people: Optional[List[Person]] = None
    resource_capacities: Optional[Dict[str, int]] = None
    applied_proposals: List[Proposal] = []
    rejected_proposals: List[Proposal] = []
    language_hint: Optional[str] = None  # "en", "pl", …


def _context_block(body: ReportRequest) -> str:
    lines: list[str] = []
    lines.append("## Tasks")
    lines.append(toon.encode_tasks(body.tasks))

    if body.people:
        lines.append("\n## People")
        lines.append(toon.encode_people(body.people))

    if body.resource_capacities:
        lines.append("\n## Resource capacities")
        for k, v in body.resource_capacities.items():
            lines.append(f"  {k}: {v}")

    lines.append("\n## Schedule")
    lines.append(toon.encode_schedule(body.schedule))

    if body.schedule_pre_edit and body.schedule_pre_edit != body.schedule:
        lines.append("\n## Pre-edit schedule")
        lines.append(toon.encode_schedule(body.schedule_pre_edit))

    if body.risks:
        lines.append("\n## Risks")
        for r in body.risks:
            ids = ", ".join(r.task_ids) if r.task_ids else "-"
            lines.append(
                f"  [{r.severity.upper()}] [{r.kind}] tasks={ids} — {r.message} "
                f"-- mitigation: {r.mitigation}"
            )

    if body.applied_proposals:
        lines.append("\n## Applied proposals")
        for p in body.applied_proposals:
            lines.append(
                f"  {p.id} [{p.kind}] dur_delta={p.impact.duration_delta}d "
                f"cost={p.impact.cost_delta} — {p.summary}"
            )

    if body.rejected_proposals:
        lines.append("\n## Rejected proposals")
        for p in body.rejected_proposals:
            lines.append(f"  {p.id} [{p.kind}] — {p.summary}")

    if body.schedule:
        try:
            sprints = compute_sprints(body.schedule, sprint_days=10)
        except ValueError:
            sprints = []
        if sprints:
            lines.append(
                f"\n## Sprint breakdown (2-week sprints, {len(sprints)} total)"
            )
            for s in sprints:
                top = ", ".join(t["id"] for t in s["tasks"][:5])
                more = "" if len(s["tasks"]) <= 5 else f" (+{len(s['tasks']) - 5})"
                lines.append(
                    f"  sprint {s['sprint']} · d{s['start_day']}–{s['end_day']} "
                    f"({s['task_count']} tasks): {top}{more}"
                )

    return "\n".join(lines)


@router.post("/api/report/generate")
def generate_report(body: ReportRequest) -> dict[str, str]:
    if not body.tasks and body.schedule is None:
        raise HTTPException(
            status_code=400,
            detail="Nothing to report on — no tasks and no schedule.",
        )

    system = REPORT.format(context_block=_context_block(body))
    lang = body.language_hint or "English"
    user_msg = (
        f"Write the comprehensive project report for the attached context. "
        f"Target language: {lang}. Use the exact Markdown headings specified "
        f"in the system prompt. Do not omit required sections."
    )

    log.info("[report] generating  tasks=%d  has_schedule=%s  risks=%d  "
             "applied=%d  rejected=%d",
             len(body.tasks), body.schedule is not None, len(body.risks),
             len(body.applied_proposals), len(body.rejected_proposals))

    llm = LLM_FACTORY()
    # No tools for the report writer — one-shot generation.
    llm.bind_tools([])
    try:
        ai = llm.invoke([SystemMessage(content=system), HumanMessage(content=user_msg)])
    except Exception as e:
        log.exception("[report] LLM invocation failed")
        raise HTTPException(status_code=502, detail=f"LLM error: {e}") from e

    text = _extract_text(ai.content)
    if not text:
        raise HTTPException(status_code=502, detail="LLM returned empty content.")
    return {"markdown": text}
