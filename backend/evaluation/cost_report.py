"""What a session costs, in tokens — and in money only if prices were supplied.

Runs each checked-in fixture through the offline harness and the session
exporter, collects the per-call token usage recorded by `agents.llm`, and writes:

    calls.csv        one row per model call
    summary.json     per-fixture totals, per-agent split, per-segment split
    cost-summary.tex a booktabs table for the thesis

Three segments are measured, because they are billed separately in practice:

    plan        the fixture's own turn — plan, schedule, explain, no gate
    reach gate  the optimisation turn up to `await_approval`
    apply       the resumed run after the user's decision

**This script never invents a price.** `evaluation/pricing.json` ships with null
prices; until the repository owner fills them in from the provider's pricing
page, the report prints token columns and says costs are unavailable. It also
never invents a *token count*: a call the provider reported no usage for is
recorded as null and counted separately, never estimated from text length.

Offline by default — the scripted substitute answers every call, so no API key
and no network are involved. `--live` runs against the real provider instead,
which costs quota and needs a key; that is the only way to obtain real token
counts, because a substitute has no usage metadata to report.

    cd backend
    python -m evaluation.cost_report                     # offline, all fixtures
    python -m evaluation.cost_report --out ../docs/cost/ # elsewhere
    python -m evaluation.cost_report --live              # spends quota
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from evaluation.harness import run_plain_turn                     # noqa: E402
from evaluation.session import (                                  # noqa: E402
    fixture_names,
    load_fixture,
    replay_script,
    resume_replay,
    run_replay,
)
from evaluation.trace_export import latex_escape                  # noqa: E402

PRICING_PATH = Path(__file__).resolve().parent / "pricing.json"
DEFAULT_OUT = _BACKEND_DIR.parent / "docs" / "cost"

SEGMENTS = ("plan", "reach gate", "apply")


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

@dataclass
class CallRecord:
    """One logical model call. A retried call is one record — see
    `core.blackboard.TokenUsage`."""

    fixture: str
    segment: str
    step_id: str
    agent: str
    node: Optional[str]
    model: Optional[str]
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    reasoning_tokens: Optional[int]
    cached_input_tokens: Optional[int]
    attempts: int
    round_kind: str
    duration_ms: int
    reported: bool
    # Exact characters sent/received. NOT tokens — see core.blackboard.TokenUsage.
    prompt_chars: Optional[int]
    completion_chars: Optional[int]


CSV_COLUMNS = [
    "fixture", "segment", "step_id", "agent", "node", "model",
    "input_tokens", "output_tokens", "reasoning_tokens", "cached_input_tokens",
    "attempts", "round_kind", "duration_ms", "reported",
    "prompt_chars", "completion_chars",
]


def _usage_of(artifact: Any) -> Optional[dict]:
    usage = artifact.get("usage") if isinstance(artifact, dict) else getattr(artifact, "usage", None)
    if usage is None:
        return None
    return usage if isinstance(usage, dict) else usage.model_dump()


def _field(artifact: Any, name: str) -> Any:
    return artifact.get(name) if isinstance(artifact, dict) else getattr(artifact, name, None)


def _records_from(artifacts: Iterable[Any], *, fixture: str, segment: str) -> list[CallRecord]:
    out: list[CallRecord] = []
    for artifact in artifacts or []:
        usage = _usage_of(artifact)
        if usage is None:
            continue                      # not produced by a model call
        out.append(CallRecord(
            fixture=fixture,
            segment=segment,
            step_id=str(_field(artifact, "step_id") or ""),
            agent=str(usage.get("agent") or _field(artifact, "agent") or ""),
            node=usage.get("node"),
            model=usage.get("model"),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            reasoning_tokens=usage.get("reasoning_tokens"),
            cached_input_tokens=usage.get("cached_input_tokens"),
            attempts=int(usage.get("attempts") or 1),
            round_kind=str(usage.get("round_kind") or ""),
            duration_ms=int(usage.get("duration_ms") or 0),
            reported=bool(usage.get("reported", False)),
            prompt_chars=usage.get("prompt_chars"),
            completion_chars=usage.get("completion_chars"),
        ))
    return out


def collect_calls(fixture_name: str, *, live: bool = False) -> list[CallRecord]:
    """Every model call the three segments make, for one fixture."""
    fixture = load_fixture(fixture_name)
    name = fixture["name"]
    llm_factory = _live_factory() if live else None
    records: list[CallRecord] = []

    # 1. plan — the fixture's own turn, through the offline harness.
    state, _ = run_plain_turn(fixture, llm_factory=llm_factory)
    records += _records_from(state.get("blackboard"), fixture=name, segment="plan")

    # 2/3. reach gate + apply — through the session exporter's replay.
    before = len(records)
    session = run_replay(
        fixture, thread_id=f"cost-{name}",
        script=None if live else replay_script(fixture),
    )
    gate_artifacts = session.values.get("blackboard") or []
    records += _records_from(gate_artifacts, fixture=name, segment="reach gate")
    seen = {r.step_id for r in records[before:]}

    if session.interrupted:
        proposals = session.values.get("proposals") or []
        decisions = [
            {"proposal_id": (p.get("id") if isinstance(p, dict) else p.id),
             "accepted": index == 0}
            for index, p in enumerate(proposals)
        ]
        resumed = resume_replay(session, decisions)
        # The blackboard accumulates, so the resumed segment is whatever is new.
        after = [
            a for a in (resumed.values.get("blackboard") or [])
            if str(_field(a, "step_id")) not in seen
        ]
        records += _records_from(after, fixture=name, segment="apply")

    return records


def _live_factory():
    """A real Gemini client. Only reached with --live."""
    from agents.llm import GeminiLLM
    return lambda: GeminiLLM()


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------

def load_pricing(path: Path = PRICING_PATH) -> dict:
    if not path.is_file():
        return {"currency": None, "models": {}}
    with path.open() as f:
        return json.load(f)


def priced_models(pricing: dict) -> dict[str, dict]:
    """Only the entries that actually carry both prices."""
    out: dict[str, dict] = {}
    for model, entry in (pricing.get("models") or {}).items():
        if entry.get("input_per_1m") is not None and entry.get("output_per_1m") is not None:
            out[model] = entry
    return out


def cost_of(records: Iterable[CallRecord], pricing: dict) -> Optional[float]:
    """Money for these calls, or None if any needed price is missing.

    All-or-nothing on purpose: a total that silently skips the calls it has no
    price for is worse than no total, because it looks complete.
    """
    priced = priced_models(pricing)
    if not priced:
        return None
    total = 0.0
    for record in records:
        if not record.reported:
            continue
        entry = priced.get(record.model or "")
        if entry is None:
            return None
        cached = record.cached_input_tokens or 0
        plain_input = (record.input_tokens or 0) - cached
        cached_rate = entry.get("cached_input_per_1m")
        total += plain_input / 1_000_000 * float(entry["input_per_1m"])
        total += cached / 1_000_000 * float(
            cached_rate if cached_rate is not None else entry["input_per_1m"]
        )
        # output_tokens already includes reasoning tokens, and the provider
        # bills them at the output rate — so they are priced once, here.
        total += (record.output_tokens or 0) / 1_000_000 * float(entry["output_per_1m"])
    return round(total, 6)


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

def _totals(records: list[CallRecord]) -> dict[str, Any]:
    reported = [r for r in records if r.reported]
    return {
        "calls": len(records),
        "calls_missing_usage": len(records) - len(reported),
        "input_tokens": sum(r.input_tokens or 0 for r in reported) or None if reported else None,
        "output_tokens": sum(r.output_tokens or 0 for r in reported) or None if reported else None,
        "reasoning_tokens": sum(r.reasoning_tokens or 0 for r in reported) or None if reported else None,
        "duration_ms": sum(r.duration_ms for r in records),
        # Character totals are always available, even offline. They describe the
        # SHAPE of the calls and are never a substitute for token counts.
        "prompt_chars": sum(r.prompt_chars or 0 for r in records),
        "completion_chars": sum(r.completion_chars or 0 for r in records),
    }


def summarize(records: list[CallRecord], pricing: dict) -> dict[str, Any]:
    fixtures: dict[str, Any] = {}
    for fixture in sorted({r.fixture for r in records}):
        rows = [r for r in records if r.fixture == fixture]
        by_agent = {
            agent: _totals([r for r in rows if r.agent == agent])
            for agent in sorted({r.agent for r in rows})
        }
        by_segment = {
            segment: {**_totals([r for r in rows if r.segment == segment]),
                      "cost": cost_of([r for r in rows if r.segment == segment], pricing)}
            for segment in SEGMENTS
            if any(r.segment == segment for r in rows)
        }
        fixtures[fixture] = {
            **_totals(rows),
            "cost": cost_of(rows, pricing),
            "by_agent": by_agent,
            "by_segment": by_segment,
        }

    models = sorted({r.model for r in records if r.model})
    unpriced = [m for m in models if m not in priced_models(pricing)]
    return {
        "fixtures": fixtures,
        "models_seen": models,
        "models_without_a_price": unpriced,
        "currency": pricing.get("currency"),
        "costs_available": bool(priced_models(pricing)) and not unpriced,
        "calls_missing_usage_total": sum(1 for r in records if not r.reported),
        "total_calls": len(records),
    }


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------

def render_csv(records: list[CallRecord]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for record in records:
        writer.writerow(asdict(record))
    return buffer.getvalue()


def _cell(value: Any) -> str:
    """`--` for a missing measurement. Never 0, which would read as measured."""
    if value is None:
        return "--"
    if isinstance(value, float):
        return f"{value:.4f}"
    return f"{value:,}".replace(",", "\\,") if isinstance(value, int) else latex_escape(str(value))


def render_tex(summary: dict[str, Any]) -> str:
    costs = summary["costs_available"]
    currency = summary.get("currency") or ""
    lines = [
        "% Generated by backend/evaluation/cost_report.py — do not edit by hand.",
        "% Regenerate with:  cd backend && python -m evaluation.cost_report",
        "\\begin{table}[htbp]",
        "  \\centering",
        "  \\footnotesize",
        "  \\setlength{\\tabcolsep}{5pt}",
        "  \\caption{Token usage per session segment. "
        + ("Costs are priced from \\texttt{backend/evaluation/pricing.json}."
           if costs else
           "Costs are omitted: no prices have been supplied in "
           "\\texttt{backend/evaluation/pricing.json}, and the tooling does not "
           "guess a rate.")
        + "}",
        "  \\label{tab:token-cost}",
        "  \\begin{tabular}{@{}l l r r r r"
        + (" r" if costs else "") + "@{}}",
        "    \\toprule",
        "    Fixture & Segment & Calls & Input & Output & Reasoning"
        + (f" & Cost ({latex_escape(currency)})" if costs else "") + " \\\\",
        "    \\midrule",
    ]
    for fixture, data in summary["fixtures"].items():
        for segment, seg in data["by_segment"].items():
            row = [
                latex_escape(fixture), latex_escape(segment),
                _cell(seg["calls"]), _cell(seg["input_tokens"]),
                _cell(seg["output_tokens"]), _cell(seg["reasoning_tokens"]),
            ]
            if costs:
                row.append(_cell(seg["cost"]))
            lines.append("    " + " & ".join(row) + " \\\\")
        row = [
            f"\\textbf{{{latex_escape(fixture)}}}", "\\textbf{total}",
            _cell(data["calls"]), _cell(data["input_tokens"]),
            _cell(data["output_tokens"]), _cell(data["reasoning_tokens"]),
        ]
        if costs:
            row.append(_cell(data["cost"]))
        lines.append("    " + " & ".join(row) + " \\\\")
        lines.append("    \\midrule")
    lines[-1] = "    \\bottomrule"

    note = (
        "Output tokens include reasoning tokens, following the provider's own "
        "accounting. "
    )
    if summary["calls_missing_usage_total"]:
        note += (
            f"{summary['calls_missing_usage_total']} of {summary['total_calls']} "
            "calls carried no usage metadata and contribute nothing to these "
            "totals, which are therefore a lower bound."
        )
    lines += [
        "  \\end{tabular}",
        f"  \\par\\smallskip\\footnotesize {latex_escape(note)}",
        "\\end{table}",
        "",
    ]
    return "\n".join(lines)


def render_console(summary: dict[str, Any]) -> str:
    out: list[str] = []
    for fixture, data in summary["fixtures"].items():
        out.append(f"{fixture}: {data['calls']} calls, "
                   f"input={data['input_tokens'] or '--'}, "
                   f"output={data['output_tokens'] or '--'}, "
                   f"prompt_chars={data['prompt_chars']:,}")
        for segment, seg in data["by_segment"].items():
            out.append(f"    {segment:<11} calls={seg['calls']:<3} "
                       f"input={seg['input_tokens'] or '--':<8} "
                       f"output={seg['output_tokens'] or '--':<8} "
                       f"prompt_chars={seg['prompt_chars']:,}")
        out.append("    by agent (calls / prompt chars):")
        for agent, agg in sorted(data["by_agent"].items(),
                                 key=lambda kv: -kv[1]["prompt_chars"]):
            out.append(f"      {agent:<14} {agg['calls']:>2} calls  "
                       f"{agg['prompt_chars']:>9,} chars in  "
                       f"{agg['completion_chars']:>7,} chars out")
    out.append("")
    if summary["calls_missing_usage_total"] == summary["total_calls"]:
        out.append(
            "TOKENS UNAVAILABLE: no call reported usage metadata. The scripted "
            "substitute has none to report — re-run with --live against the real "
            "provider to obtain token counts. Nothing has been estimated."
        )
    elif summary["calls_missing_usage_total"]:
        out.append(
            f"PARTIAL: {summary['calls_missing_usage_total']} of "
            f"{summary['total_calls']} calls reported no usage; totals are a "
            "lower bound."
        )
    if not summary["costs_available"]:
        out.append(
            "COSTS UNAVAILABLE: no prices supplied in evaluation/pricing.json. "
            "Fill in the input and output price per million tokens (with source "
            "and retrieved_on) and re-run. No rate has been guessed."
        )
        if summary["models_without_a_price"]:
            out.append("  models needing a price: "
                       + ", ".join(summary["models_without_a_price"]))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build(out_dir: Path, *, live: bool = False,
          fixtures: Optional[list[str]] = None) -> dict[str, Any]:
    records: list[CallRecord] = []
    for name in (fixtures or fixture_names()):
        records += collect_calls(name, live=live)

    pricing = load_pricing()
    summary = summarize(records, pricing)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "calls.csv").write_text(render_csv(records), encoding="utf-8", newline="\n")
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    (out_dir / "cost-summary.tex").write_text(
        render_tex(summary), encoding="utf-8", newline="\n")
    return summary


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evaluation.cost_report",
        description="Token usage, and cost only if prices were supplied.",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--fixture", action="append", dest="fixtures",
                        help="limit to one fixture (repeatable)")
    parser.add_argument(
        "--live", action="store_true",
        help="call the real provider instead of the scripted substitute. "
             "Needs GEMINI_API_KEY and spends quota; it is the only way to get "
             "real token counts.",
    )
    args = parser.parse_args(argv)

    summary = build(args.out, live=args.live, fixtures=args.fixtures)
    print(render_console(summary))
    print(f"\nwrote {args.out / 'calls.csv'}, "
          f"{args.out / 'summary.json'}, {args.out / 'cost-summary.tex'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
