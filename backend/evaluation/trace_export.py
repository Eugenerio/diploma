"""Session trace exporter — generates the thesis's step-by-step session material.

Runs one scripted session end-to-end against the real graph with a FakeLLM, and
records, for every node execution: which state fields it **read**, which tools it
called with what arguments, which state fields it **wrote**, which blackboard
artefacts it posted, and how long it took.

Why generated rather than written by hand: a hand-made table drifts from the code
the moment either changes. This one is produced by instrumenting the graph, so it
cannot describe a pipeline that does not exist.

Outputs, into `--out`:

    trace.json            full record, including timings
    trace.csv             flat table, one row per step, no timings
    trace.tex             booktabs table, ready to \\input
    trace.standalone.tex  a minimal document that \\inputs the above, so the
                          table can be compiled on its own
    state_snapshots.json  (--state-snapshots) the shared state after each step

Determinism. `trace.csv`, `trace.tex` and `state_snapshots.json` are
byte-identical across runs: no wall-clock timestamps, every collection sorted or
in graph order, and the blackboard's uuid step ids replaced by stable `a01…`
aliases that preserve the `triggered_by` chain. `trace.json` is byte-identical
too apart from its `elapsed_ms` values, which measure real time; pass
`--strip-timings` to zero them and get a fully diffable JSON as well.

Usage (from the repository root):

    python -m backend.evaluation.trace_export --fixture construction --out docs/traces/

or, equivalently, from `backend/`:

    python -m evaluation.trace_export --fixture construction --out ../docs/traces/

No API key is required or used.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

# Importable both as `backend.evaluation.trace_export` (from the repository root)
# and as `evaluation.trace_export` (from `backend/`). The package's own imports
# are top-level module names, so `backend/` has to be on the path either way.
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from langgraph.errors import GraphInterrupt                   # noqa: E402

from agents.graph import phase_event_for                      # noqa: E402
from evaluation.session import (                              # noqa: E402
    DEFAULT_FIXTURE,
    fixture_names,
    load_fixture,
    replay_script,
    resume_replay,
    run_replay,
)

SCHEMA_VERSION = 1

# The agent that owns each node, for the "agent" column. `quality_a` and
# `quality_b` are one specialist wearing two hats; the trace shows the node so
# the two passes stay distinguishable.
NODE_AGENTS: dict[str, str] = {
    "planner": "Planner",
    "modeler": "Modeler",
    "scheduler": "Scheduler",
    "quality_a": "Quality",
    "sprint_coach": "Sprint Coach",
    "quality_b": "Quality",
    "coach_revise": "Sprint Coach",
    "await_approval": "(human)",
    "apply_edits": "(system)",
    "explainer": "Explainer",
    "summarize_memory": "(system)",
    "persist_memory": "(system)",
}


# ---------------------------------------------------------------------------
# Instrumentation
# ---------------------------------------------------------------------------

class RecordingState(dict):
    """A state mapping that remembers which keys were read.

    LangGraph hands each node a plain dict, so wrapping it is enough to see what
    the node actually looked at — no guesswork, and no list to keep in sync.
    """

    def __init__(self, source: dict):
        super().__init__(source)
        self.read_keys: set[str] = set()

    def __getitem__(self, key):
        self.read_keys.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read_keys.add(key)
        return super().get(key, default)

    def __contains__(self, key):
        self.read_keys.add(key)
        return super().__contains__(key)


class TraceRecorder:
    """Collects one record per node execution, in execution order."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self.segment = "initial"

    def wrapper(self, node_name: str, fn: Callable) -> Callable:
        def wrapped(state):
            recording = RecordingState(state)
            started = time.perf_counter()
            try:
                result = fn(recording)
            except GraphInterrupt:
                # `await_approval` pauses the graph by raising. It is a real step
                # in the session — the one the whole thesis chapter is about — so
                # it is recorded before the interrupt is allowed to propagate.
                self._append(node_name, recording, {}, started)
                raise
            self._append(node_name, recording, result, started)
            return result

        return wrapped

    def _append(self, node_name, recording, result, started) -> None:
        elapsed_ms = int(round((time.perf_counter() - started) * 1000))
        delta = result if isinstance(result, dict) else {}
        self.records.append({
            "node": node_name,
            "segment": self.segment,
            "state_read": sorted(recording.read_keys),
            "state_written": sorted(delta),
            "artifacts": list(delta.get("blackboard") or []),
            "elapsed_ms": elapsed_ms,
            "state_after": _snapshot_keys(recording, delta),
        })


def _snapshot_keys(before: dict, delta: dict) -> dict[str, Any]:
    """Key → a size measure, for the state-growth figure.

    Sizes rather than values: the figure is about the state accumulating, and a
    24-task schedule inlined sixteen times would swamp the file.

    Empty and `None` values are kept, as size 0, and this matters. `apply_edits`
    deliberately invalidates `schedule`, `risks` and `quality_summary` so the
    following nodes recompute them from the mutated tasks. Dropping empty values
    would report those as fields *removed from the state*, which is not what
    happens and would misrepresent exactly the property comment #57 asks about.
    """
    merged: dict[str, Any] = {k: v for k, v in before.items() if k != "blackboard"}
    merged.update({k: v for k, v in delta.items() if k != "blackboard"})
    out: dict[str, Any] = {}
    for key, value in merged.items():
        if value is None:
            out[key] = 0
        elif isinstance(value, (list, tuple, set, dict, str)):
            out[key] = len(value)
        else:
            out[key] = 1
    # The blackboard grows monotonically and is the headline number.
    before_bb = len(before.get("blackboard") or [])
    out["blackboard"] = before_bb + len(delta.get("blackboard") or [])
    return out


# ---------------------------------------------------------------------------
# Trace assembly
# ---------------------------------------------------------------------------

def _artifact_field(artifact: Any, name: str) -> Any:
    if isinstance(artifact, dict):
        return artifact.get(name)
    return getattr(artifact, name, None)


def build_trace(fixture: dict, *, thread_id: str = "trace") -> dict[str, Any]:
    """Run the session end to end and return the deterministic trace record.

    "End to end" means both halves of a human-in-the-loop session: the turn up to
    the approval gate, and — after a scripted decision — the resumed run through
    apply_edits, the recomputed schedule and the Explainer. Stopping at the gate
    would omit the most interesting half, including whether applying edits
    overwrites anyone else's contribution.
    """
    recorder = TraceRecorder()
    session = run_replay(
        fixture,
        thread_id=thread_id,
        checkpointer=None,
        script=replay_script(fixture),
        node_wrapper=recorder.wrapper,
    )

    # A fixed decision, so the trace is the same on every run: accept the first
    # proposal, reject the rest. That exercises both branches of apply_edits.
    decisions: list[dict[str, Any]] = []
    recorded_decisions: list[dict[str, Any]] = []
    phases = list(session.phases)
    paused_at_approval = session.interrupted
    if session.interrupted:
        proposals = session.values.get("proposals") or []
        for index, proposal in enumerate(proposals):
            pid = proposal.get("id") if isinstance(proposal, dict) else proposal.id
            summary = (
                proposal.get("summary") if isinstance(proposal, dict)
                else proposal.summary
            )
            decisions.append({"proposal_id": pid, "accepted": index == 0})
            # Proposal ids are uuid-derived and differ on every run, so the
            # record carries a stable alias plus the human-readable summary,
            # which is what a reader of the thesis can actually match up.
            recorded_decisions.append({
                "proposal": f"p{index + 1}",
                "summary": summary,
                "accepted": index == 0,
            })
        recorder.segment = "after-approval"
        session = resume_replay(session, decisions)
        phases += list(session.phases)

    # Stable aliases for the blackboard's uuid step ids, assigned in the order
    # the artefacts were posted, so `triggered_by` survives into the record
    # without dragging non-determinism in with it.
    alias: dict[str, str] = {}
    for record in recorder.records:
        for artifact in record["artifacts"]:
            step_id = _artifact_field(artifact, "step_id")
            if step_id and step_id not in alias:
                alias[step_id] = f"a{len(alias) + 1:02d}"

    steps: list[dict[str, Any]] = []
    artifacts_flat: list[dict[str, Any]] = []

    for index, record in enumerate(recorder.records, start=1):
        node = record["node"]
        phase = phase_event_for(node)
        tools: list[dict[str, Any]] = []
        kinds: list[str] = []
        posted: list[dict[str, Any]] = []

        for artifact in record["artifacts"]:
            kind = _artifact_field(artifact, "kind")
            payload = _artifact_field(artifact, "payload") or {}
            ref = alias.get(_artifact_field(artifact, "step_id") or "", "")
            triggered = _artifact_field(artifact, "triggered_by")
            entry = {
                "ref": ref,
                "kind": kind,
                "agent": _artifact_field(artifact, "agent"),
                "triggered_by": alias.get(triggered or "", None),
            }
            posted.append(entry)
            artifacts_flat.append({**entry, "node": node, "step_id": f"s{index:02d}"})
            if kind not in kinds:
                kinds.append(kind)
            if kind == "ToolCall":
                tools.append({
                    "tool": payload.get("tool"),
                    "args": _canonical(payload.get("args") or {}),
                })

        steps.append({
            "step_id": f"s{index:02d}",
            "segment": record["segment"],
            "agent": NODE_AGENTS.get(node, node),
            "node": node,
            "phase": phase.phase if phase else None,
            "label": phase.label if phase else None,
            "state_read": record["state_read"],
            "tools_called": tools,
            "state_written": record["state_written"],
            "artifact_kinds": kinds,
            "artifacts_posted": posted,
            "state_after": record["state_after"],
            "elapsed_ms": record["elapsed_ms"],
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "generator": "backend/evaluation/trace_export.py",
        "fixture": fixture["name"],
        "description": fixture.get("description", ""),
        "message": session.message,
        "task_count": len(fixture.get("tasks") or []),
        "resource_capacities": _canonical(fixture.get("resource_capacities") or {}),
        "paused_at_approval": paused_at_approval,
        "approval_decisions": recorded_decisions,
        "completed": not session.interrupted,
        "final_reply": session.values.get("reply") or "",
        "phases": [
            {"phase": p.phase, "node": p.node, "label": p.label,
             "is_terminal": p.is_terminal}
            for p in phases
        ],
        "steps": steps,
        "artifacts": artifacts_flat,
        "summary": {
            "step_count": len(steps),
            "artifact_count": len(artifacts_flat),
            "agents_visited": sorted({s["agent"] for s in steps}),
            "nodes_visited": [s["node"] for s in steps],
            "tools_called": [t["tool"] for s in steps for t in s["tools_called"]],
            "artifact_kind_counts": _counts(
                a["kind"] for a in artifacts_flat if a["kind"]
            ),
        },
    }


def _canonical(value: Any) -> Any:
    """Sort dict keys recursively so JSON/CSV output cannot depend on insertion
    order."""
    if isinstance(value, dict):
        return {k: _canonical(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


def _counts(items: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in items:
        out[item] = out.get(item, 0) + 1
    return {k: out[k] for k in sorted(out)}


def strip_timings(trace: dict[str, Any]) -> dict[str, Any]:
    """A copy with elapsed_ms zeroed — the fully diffable form."""
    clone = json.loads(json.dumps(trace))
    for step in clone["steps"]:
        step["elapsed_ms"] = 0
    return clone


# ---------------------------------------------------------------------------
# State snapshots (review comment #57)
# ---------------------------------------------------------------------------

def build_state_snapshots(trace: dict[str, Any]) -> dict[str, Any]:
    """The shared state after each step, arranged so its *growth* is visible.

    The claim the thesis figure has to support is that every agent adds its own
    contribution without overwriting anyone else's. Each step therefore records
    which fields it *filled* (gave a value to for the first time), which it
    recomputed, which it deliberately reset, and — the load-bearing one — which
    it removed, which is empty at every step. `first_filled_by` attributes each
    field to the agent that contributed it.
    """
    snapshots: list[dict[str, Any]] = []
    first_filled_by: dict[str, str] = {}
    previous: dict[str, Any] = {}

    for step in trace["steps"]:
        current = step["state_after"]
        added = sorted(set(current) - set(previous))
        removed = sorted(set(previous) - set(current))
        shared = set(current) & set(previous)
        # A field emptied for recomputation is not the same event as a field
        # changed, and neither is a field taken away. Three categories, so the
        # figure can show which is which.
        cleared = sorted(k for k in shared if previous[k] > 0 and current[k] == 0)
        filled = sorted(
            {k for k in shared if previous[k] == 0 and current[k] > 0}
            | {k for k in added if current[k] > 0}
        )
        changed = sorted(
            k for k in shared
            if current[k] != previous[k] and k not in cleared and k not in filled
        )
        # The contribution that matters is the first time a field gets a *value*.
        # AgentState pre-declares every field as empty, so "first key seen" would
        # credit the Planner with all two dozen of them.
        for key in filled:
            first_filled_by.setdefault(key, step["agent"])

        snapshots.append({
            "step_id": step["step_id"],
            "segment": step["segment"],
            "agent": step["agent"],
            "node": step["node"],
            "phase": step["phase"],
            "added_keys": added,
            "filled_keys": filled,
            "changed_keys": changed,
            "cleared_for_recompute_keys": cleared,
            "removed_keys": removed,
            "non_empty_field_count": sum(1 for v in current.values() if v > 0),
            "field_count": len(current),
            "artifact_count": current.get("blackboard", 0),
            "state_sizes": _canonical(current),
        })
        previous = current

    contributions: dict[str, list[str]] = {}
    for key, agent in first_filled_by.items():
        contributions.setdefault(agent, []).append(key)

    return {
        "schema_version": SCHEMA_VERSION,
        "fixture": trace["fixture"],
        "note": (
            "The state's key set only ever grows: removed_keys is empty at every "
            "step, so no agent takes a field away from another. changed_keys are "
            "fields an agent recomputes in place. cleared_for_recompute_keys are "
            "fields deliberately emptied so a later node refills them — "
            "apply_edits invalidates schedule, risks and quality_summary once the "
            "tasks change, and the Scheduler and Quality agent recompute them in "
            "the next two steps. The field is reset, never dropped."
        ),
        "snapshots": snapshots,
        "first_filled_by": _canonical(first_filled_by),
        "contributions_by_agent": _canonical(
            {agent: sorted(keys) for agent, keys in contributions.items()}
        ),
        "growth": [
            {"step_id": s["step_id"], "agent": s["agent"], "node": s["node"],
             "non_empty_field_count": s["non_empty_field_count"],
             "artifact_count": s["artifact_count"]}
            for s in snapshots
        ],
        "no_field_ever_removed": all(not s["removed_keys"] for s in snapshots),
        "field_count_is_monotonic": all(
            b["field_count"] >= a["field_count"]
            for a, b in zip(snapshots, snapshots[1:])
        ),
        "artifact_count_is_monotonic": all(
            b["artifact_count"] >= a["artifact_count"]
            for a, b in zip(snapshots, snapshots[1:])
        ),
    }


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------

CSV_COLUMNS = [
    "step_id", "segment", "agent", "node", "phase",
    "state_read", "tools_called", "state_written", "artifact_kinds",
]


def render_csv(trace: dict[str, Any]) -> str:
    """Flat table. Timings are excluded so the file is byte-stable."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for step in trace["steps"]:
        writer.writerow([
            step["step_id"],
            step["segment"],
            step["agent"],
            step["node"],
            step["phase"] or "",
            " ".join(step["state_read"]),
            " ".join(_tool_signature(t) for t in step["tools_called"]),
            " ".join(step["state_written"]),
            " ".join(step["artifact_kinds"]),
        ])
    return buffer.getvalue()


def _tool_signature(tool: dict[str, Any]) -> str:
    """`solve_rcpsp()` / `pick_solver(kind=rcpsp, ...)` — compact enough for a
    table cell, specific enough to be worth printing."""
    name = tool.get("tool") or "?"
    args = tool.get("args") or {}
    if not args:
        return f"{name}()"
    rendered = ", ".join(f"{k}={_short(v)}" for k, v in args.items())
    return f"{name}({rendered})"


def _short(value: Any, limit: int = 34) -> str:
    """Render an argument value for a table cell.

    Structured values are summarised rather than repr'd: a list of
    `{"kind": ..., "why_rejected": ...}` dicts becomes `[cpm]`, because the
    Python repr's quotes and braces are noise in a printed table.
    """
    if isinstance(value, dict):
        return _clip(_dict_label(value), limit)
    if isinstance(value, (list, tuple)):
        parts = [
            _dict_label(item) if isinstance(item, dict) else str(item)
            for item in value
        ]
        # Clip the contents, then close the bracket, so a truncated list still
        # reads as a list.
        return "[" + _clip(", ".join(parts), limit - 2) + "]"
    return _clip(str(value), limit)


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def _dict_label(value: dict) -> str:
    """The most identifying single field of a dict, for a one-line summary."""
    for key in ("kind", "id", "name", "tool", "op"):
        if key in value:
            return str(value[key])
    return ";".join(f"{k}:{v}" for k, v in list(value.items())[:2])


_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "…": r"\ldots{}",
    "→": r"$\rightarrow$",
    "—": "---",
    "’": "'",
}


def latex_escape(text: str) -> str:
    out: list[str] = []
    for char in str(text):
        out.append(_LATEX_ESCAPES.get(char, char))
    return "".join(out)


def render_tex(trace: dict[str, Any]) -> str:
    """A booktabs table, ready to `\\input`.

    `elapsed_ms` is deliberately absent: a wall-clock number printed in a thesis
    is both meaningless to the reader and different on every run.
    """
    label_fixture = trace["fixture"].replace("_", "-")
    lines = [
        "% Generated by backend/evaluation/trace_export.py — do not edit by hand.",
        f"% Fixture: {trace['fixture']} ({trace['task_count']} tasks)",
        "% Regenerate with:",
        "%   python -m backend.evaluation.trace_export "
        f"--fixture {trace['fixture']} --out docs/traces/",
        "\\begin{table}[htbp]",
        "  \\centering",
        "  \\footnotesize",
        "  \\setlength{\\tabcolsep}{4pt}",
        "  \\caption{Step-by-step trace of one human-in-the-loop session: "
        f"{latex_escape(trace['description'] or trace['fixture'])}. "
        "Each row is one node execution, showing the shared-state fields it "
        "read, the tool it called, the fields it wrote, and the blackboard "
        "artefacts it posted. Generated by "
        "\\texttt{backend/evaluation/trace\\_export.py}.}",
        f"  \\label{{tab:session-trace-{label_fixture}}}",
        "  \\begin{tabular}{@{}l l l p{27mm} p{30mm} p{27mm} p{24mm}@{}}",
        "    \\toprule",
        "    Step & Agent & Phase & Reads & Tool call & Writes & Artefacts \\\\",
        "    \\midrule",
    ]

    segment = None
    for step in trace["steps"]:
        if segment is not None and step["segment"] != segment:
            # The gate, marked in the table itself: everything below this line
            # ran only because the user approved something.
            accepted = sum(1 for d in trace["approval_decisions"] if d["accepted"])
            total = len(trace["approval_decisions"])
            lines += [
                "    \\midrule",
                "    \\multicolumn{7}{@{}l}{\\itshape The graph pauses here. "
                f"The user accepts {accepted} of {total} proposals and submits; "
                "the run continues below.} \\\\",
                "    \\midrule",
            ]
        segment = step["segment"]
        cells = [
            step["step_id"],
            latex_escape(step["agent"]),
            latex_escape(step["phase"] or "--"),
            _tex_list(step["state_read"]),
            _tex_list([_tool_signature(t) for t in step["tools_called"]]),
            _tex_list(step["state_written"]),
            _tex_list(step["artifact_kinds"]),
        ]
        lines.append("    " + " & ".join(cells) + " \\\\")

    lines += [
        "    \\bottomrule",
        "  \\end{tabular}",
        "\\end{table}",
        "",
    ]
    return "\n".join(lines)


def _tex_list(items: list[str]) -> str:
    """Comma-separated, escaped, with `\\allowbreak` so long field lists wrap
    inside a narrow `p{}` column instead of overflowing the line."""
    if not items:
        return "--"
    escaped = [latex_escape(i) for i in items]
    return ",\\allowbreak\\ ".join(escaped)


def render_standalone_tex(trace: dict[str, Any]) -> str:
    """A minimal document so the table can be compiled on its own:

        latexmk -pdf trace.standalone.tex
    """
    return "\n".join([
        "% Generated by backend/evaluation/trace_export.py.",
        "% Compiles trace.tex on its own, for checking it before \\input-ing it",
        "% into the thesis:   latexmk -pdf trace.standalone.tex",
        "\\documentclass[a4paper,10pt]{article}",
        "\\usepackage[margin=15mm,landscape]{geometry}",
        "\\usepackage{booktabs}",
        "\\begin{document}",
        "\\input{trace.tex}",
        "\\end{document}",
        "",
    ])


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def export(
    fixture_name: str,
    out_dir: Path,
    *,
    state_snapshots: bool = False,
    strip_timings_flag: bool = False,
) -> dict[str, Path]:
    """Write the trace files for one fixture; return {name: path}."""
    fixture = load_fixture(fixture_name)
    trace = build_trace(fixture)
    if strip_timings_flag:
        trace = strip_timings(trace)

    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    written["json"] = _write(
        out_dir / "trace.json",
        json.dumps(trace, indent=2, ensure_ascii=False, sort_keys=False) + "\n",
    )
    written["csv"] = _write(out_dir / "trace.csv", render_csv(trace))
    written["tex"] = _write(out_dir / "trace.tex", render_tex(trace))
    written["standalone_tex"] = _write(
        out_dir / "trace.standalone.tex", render_standalone_tex(trace)
    )
    if state_snapshots:
        written["state_snapshots"] = _write(
            out_dir / "state_snapshots.json",
            json.dumps(build_state_snapshots(trace), indent=2,
                       ensure_ascii=False) + "\n",
        )
    return written


def _write(path: Path, text: str) -> Path:
    # newline="\n" so the files are byte-identical on any platform.
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.evaluation.trace_export",
        description="Export a deterministic, offline session trace for the thesis.",
    )
    parser.add_argument(
        "--fixture", default=DEFAULT_FIXTURE,
        help=f"fixture to run (default: {DEFAULT_FIXTURE}; "
             f"available: {', '.join(fixture_names())})",
    )
    parser.add_argument(
        "--out", default="docs/traces/", type=Path,
        help="output directory; a per-fixture subdirectory is created inside it",
    )
    parser.add_argument(
        "--state-snapshots", action="store_true",
        help="also dump the accumulated shared state after each step",
    )
    parser.add_argument(
        "--strip-timings", action="store_true",
        help="zero elapsed_ms so trace.json is byte-identical across runs too",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="export every fixture instead of just --fixture",
    )
    args = parser.parse_args(argv)

    names = fixture_names() if args.all else [args.fixture]
    for name in names:
        # Canonical short name for the directory: `event` reads better than
        # `event_planning` in a path the thesis quotes.
        directory = args.out / _out_name(name)
        written = export(
            name, directory,
            state_snapshots=args.state_snapshots,
            strip_timings_flag=args.strip_timings,
        )
        print(f"{name}: " + ", ".join(str(p) for p in written.values()))
    return 0


def _out_name(fixture_name: str) -> str:
    return "event" if fixture_name == "event_planning" else fixture_name


if __name__ == "__main__":
    raise SystemExit(main())
