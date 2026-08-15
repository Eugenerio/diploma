"""Task B1 — the session trace exporter.

The output of this exporter is printed in a bachelor's thesis, so the bar is
higher than "it ran": the step sequence must be the real agent order, the files
must be byte-identical across runs, and the LaTeX must be valid. No API key and
no network — the whole session is scripted through FakeLLM.
"""

from __future__ import annotations

import csv
import io
import json
import re

import pytest

from evaluation.session import load_fixture
from evaluation.trace_export import (
    CSV_COLUMNS,
    build_state_snapshots,
    build_trace,
    export,
    latex_escape,
    render_csv,
    render_tex,
    strip_timings,
)

# The agent order a construction session actually runs, both halves of it.
EXPECTED_NODES = [
    "planner", "modeler", "scheduler", "quality_a", "sprint_coach", "quality_b",
    "await_approval",                      # pauses here
    "await_approval",                      # re-entered on resume with decisions
    "apply_edits", "scheduler", "quality_a", "sprint_coach", "quality_b",
    "explainer", "summarize_memory", "persist_memory",
]

EXPECTED_AGENTS = [
    "Planner", "Modeler", "Scheduler", "Quality", "Sprint Coach", "Quality",
    "(human)", "(human)",
    "(system)", "Scheduler", "Quality", "Sprint Coach", "Quality",
    "Explainer", "(system)", "(system)",
]


@pytest.fixture(scope="module")
def trace():
    return build_trace(load_fixture("construction"))


# ---------------------------------------------------------------------------
# The step sequence
# ---------------------------------------------------------------------------

def test_step_sequence_matches_the_expected_agent_order(trace):
    assert [s["node"] for s in trace["steps"]] == EXPECTED_NODES
    assert [s["agent"] for s in trace["steps"]] == EXPECTED_AGENTS


def test_every_step_has_a_non_empty_step_id(trace):
    ids = [s["step_id"] for s in trace["steps"]]
    assert all(ids), "a step with no id cannot be cited from the thesis"
    assert len(set(ids)) == len(ids), "step ids must be unique"
    assert ids == sorted(ids), "step ids must sort into execution order"


def test_the_session_runs_end_to_end_through_the_approval_gate(trace):
    """A trace that stops at the gate would omit apply_edits, the recomputed
    schedule and the Explainer — the half that shows the loop closing."""
    assert trace["paused_at_approval"] is True
    assert trace["completed"] is True
    assert trace["approval_decisions"], "the gate must be decided, not skipped"
    accepted = [d for d in trace["approval_decisions"] if d["accepted"]]
    rejected = [d for d in trace["approval_decisions"] if not d["accepted"]]
    assert accepted and rejected, "both branches of apply_edits should be exercised"

    segments = [s["segment"] for s in trace["steps"]]
    assert "initial" in segments and "after-approval" in segments
    assert trace["final_reply"]


def test_steps_record_reads_tools_writes_and_artifacts(trace):
    by_node = {}
    for step in trace["steps"]:
        by_node.setdefault(step["node"], []).append(step)

    planner = by_node["planner"][0]
    assert "current_tasks" in planner["state_read"]
    assert "blackboard" in planner["state_written"]

    modeler = by_node["modeler"][0]
    assert [t["tool"] for t in modeler["tools_called"]] == ["pick_solver"]
    assert modeler["tools_called"][0]["args"]["kind"] == "rcpsp"
    assert "model_selection" in modeler["state_written"]
    assert "ModelSelection" in modeler["artifact_kinds"]

    scheduler = by_node["scheduler"][0]
    assert [t["tool"] for t in scheduler["tools_called"]] == ["solve_rcpsp"]
    assert "schedule" in scheduler["state_written"]

    quality = by_node["quality_a"][0]
    assert [t["tool"] for t in quality["tools_called"]] == ["analyze_risks"]
    assert "risks" in quality["state_written"]
    assert "Risk" in quality["artifact_kinds"]

    coach = by_node["sprint_coach"][0]
    assert [t["tool"] for t in coach["tools_called"]] == ["propose_edits"]
    assert "proposals" in coach["state_written"]

    assert "reply" in by_node["explainer"][0]["state_written"]


def test_artifact_references_are_stable_aliases_not_uuids(trace):
    refs = [a["ref"] for a in trace["artifacts"]]
    assert refs, "the trace must record the blackboard artefacts"
    assert all(re.fullmatch(r"a\d{2,}", r) for r in refs), refs
    assert refs == sorted(set(refs), key=refs.index), "aliases must be unique"

    # The provenance chain survives aliasing: at least one artefact points at
    # another by its alias.
    chained = [a for a in trace["artifacts"] if a["triggered_by"]]
    assert chained, "triggered_by links must be preserved"
    assert all(a["triggered_by"] in set(refs) for a in chained)


def test_summary_counts_agree_with_the_steps(trace):
    assert trace["summary"]["step_count"] == len(trace["steps"])
    assert trace["summary"]["artifact_count"] == len(trace["artifacts"])
    assert trace["task_count"] == 24
    assert trace["summary"]["nodes_visited"] == EXPECTED_NODES


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------

def test_running_it_twice_produces_byte_identical_output(tmp_path):
    first = export("construction", tmp_path / "a",
                   state_snapshots=True, strip_timings_flag=True)
    second = export("construction", tmp_path / "b",
                    state_snapshots=True, strip_timings_flag=True)

    assert set(first) == set(second)
    for name in first:
        assert first[name].read_bytes() == second[name].read_bytes(), (
            f"{name} differs between runs"
        )


def test_the_deterministic_outputs_are_identical_even_with_timings_kept(tmp_path):
    """elapsed_ms measures real time, so only trace.json can move — and only in
    that field."""
    first = export("construction", tmp_path / "a", state_snapshots=True)
    second = export("construction", tmp_path / "b", state_snapshots=True)

    for name in ("csv", "tex", "standalone_tex", "state_snapshots"):
        assert first[name].read_bytes() == second[name].read_bytes(), name

    a = strip_timings(json.loads(first["json"].read_text()))
    b = strip_timings(json.loads(second["json"].read_text()))
    assert a == b


def test_strip_timings_zeroes_every_elapsed_value(trace):
    stripped = strip_timings(trace)
    assert all(s["elapsed_ms"] == 0 for s in stripped["steps"])
    # …and changes nothing else.
    assert [s["node"] for s in stripped["steps"]] == [s["node"] for s in trace["steps"]]


def test_no_wall_clock_timestamp_leaks_into_the_deterministic_files(trace):
    text = render_csv(trace) + render_tex(trace)
    text += json.dumps(build_state_snapshots(trace))
    # ISO dates and 10-digit epoch seconds are the two shapes that would leak.
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", text)
    assert not re.search(r"\b1[6-9]\d{8}\.\d+\b", text)


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

def test_csv_is_a_flat_table_with_one_row_per_step(trace):
    rows = list(csv.reader(io.StringIO(render_csv(trace))))
    assert rows[0] == CSV_COLUMNS
    assert len(rows) == len(trace["steps"]) + 1
    for row, step in zip(rows[1:], trace["steps"]):
        assert len(row) == len(CSV_COLUMNS)
        assert row[0] == step["step_id"]


def test_csv_carries_no_timings(trace):
    assert "elapsed" not in render_csv(trace)


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------

TEX_COLUMNS = 7


def _data_rows(tex: str) -> list[str]:
    return [
        line.strip() for line in tex.splitlines()
        if line.strip().startswith("s") and line.strip().endswith(r"\\")
    ]


def test_tex_is_a_booktabs_table(trace):
    tex = render_tex(trace)
    assert tex.count(r"\begin{table}") == 1
    assert tex.count(r"\end{table}") == 1
    assert tex.count(r"\begin{tabular}") == 1
    assert tex.count(r"\end{tabular}") == 1
    assert r"\toprule" in tex
    assert r"\bottomrule" in tex
    assert tex.count(r"\midrule") >= 1
    assert r"\label{tab:session-trace-construction}" in tex
    assert r"\caption{" in tex


def test_every_tex_row_has_the_declared_number_of_columns(trace):
    tex = render_tex(trace)
    rows = _data_rows(tex)
    assert len(rows) == len(trace["steps"])
    for row in rows:
        body = row[:-2]                       # drop the trailing \\
        # An unescaped & inside a cell would silently shift every later column.
        separators = len(re.findall(r"(?<!\\)&", body))
        assert separators == TEX_COLUMNS - 1, f"{separators + 1} columns in: {row}"


def test_tex_escapes_every_latex_special_character(trace):
    tex = render_tex(trace)
    for line in tex.splitlines():
        if line.lstrip().startswith("%"):
            continue                          # a comment line
        # Underscores are everywhere in field names; a bare one is a hard error.
        assert not re.search(r"(?<!\\)_", line), f"unescaped _ in: {line}"
        assert not re.search(r"(?<!\\)%", line), f"unescaped % in: {line}"
        assert not re.search(r"(?<!\\)#", line), f"unescaped # in: {line}"
    # $ only ever appears as a matched pair around a math symbol.
    assert len(re.findall(r"(?<!\\)\$", tex)) % 2 == 0


def test_tex_marks_where_the_graph_paused_for_the_user(trace):
    tex = render_tex(trace)
    assert r"\multicolumn{7}" in tex
    assert "The graph pauses here" in tex
    assert "accepts 1 of 4 proposals" in tex


def test_tex_excludes_timings(trace):
    tex = render_tex(trace)
    assert "elapsed" not in tex
    assert "ms" not in tex.replace("mm}", "").replace("\\midrule", "")


def test_standalone_document_inputs_the_table(tmp_path):
    written = export("construction", tmp_path)
    standalone = written["standalone_tex"].read_text()
    assert r"\documentclass" in standalone
    assert r"\usepackage{booktabs}" in standalone
    assert r"\input{trace.tex}" in standalone
    assert (tmp_path / "trace.tex").is_file(), "the \\input target must exist"


@pytest.mark.parametrize("raw,expected", [
    ("current_tasks", r"current\_tasks"),
    ("100% & more", r"100\% \& more"),
    ("a#b", r"a\#b"),
    ("{x}", r"\{x\}"),
    ("a~b", r"a\textasciitilde{}b"),
])
def test_latex_escape(raw, expected):
    assert latex_escape(raw) == expected


# ---------------------------------------------------------------------------
# State snapshots (review comment #57)
# ---------------------------------------------------------------------------

def test_state_snapshots_show_the_state_growing_and_never_shrinking(trace):
    snapshots = build_state_snapshots(trace)

    assert snapshots["no_field_ever_removed"] is True
    assert snapshots["field_count_is_monotonic"] is True
    assert snapshots["artifact_count_is_monotonic"] is True

    growth = snapshots["growth"]
    assert len(growth) == len(trace["steps"])
    assert growth[0]["artifact_count"] < growth[-1]["artifact_count"], (
        "the blackboard must visibly accumulate"
    )


def test_each_agent_contributes_its_own_fields(trace):
    """Comment #57: the figure must show each agent adding its own contribution
    without overwriting anyone else's."""
    contributions = build_state_snapshots(trace)["contributions_by_agent"]

    assert "current_tasks" in contributions["Planner"]
    assert contributions["Modeler"] == ["model_selection"]
    assert contributions["Scheduler"] == ["schedule"]
    assert sorted(contributions["Quality"]) == ["quality_summary", "risks"]
    assert contributions["Sprint Coach"] == ["proposals"]
    assert contributions["Explainer"] == ["reply"]
    assert contributions["(human)"] == ["approvals"]

    # No field is claimed by two agents.
    owners = [key for keys in contributions.values() for key in keys]
    assert len(owners) == len(set(owners))


def test_invalidated_fields_are_reported_as_resets_not_removals(trace):
    """apply_edits empties schedule / risks / quality_summary so the following
    nodes recompute them. That is a reset, and the record must say so rather
    than implying an agent deleted another's work."""
    snapshots = build_state_snapshots(trace)["snapshots"]
    apply_step = next(s for s in snapshots if s["node"] == "apply_edits")

    assert sorted(apply_step["cleared_for_recompute_keys"]) == [
        "quality_summary", "risks", "schedule",
    ]
    assert apply_step["removed_keys"] == []

    # …and the next two steps refill them.
    after = snapshots[snapshots.index(apply_step) + 1:]
    refilled = {k for s in after for k in s["filled_keys"]}
    assert {"schedule", "risks", "quality_summary"} <= refilled


# ---------------------------------------------------------------------------
# All three fixtures
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fixture,tasks", [
    ("construction", 24),
    ("event_planning", 12),
    ("software", 16),
])
def test_every_fixture_exports_offline(fixture, tasks, tmp_path):
    written = export(fixture, tmp_path / fixture, state_snapshots=True)
    trace = json.loads(written["json"].read_text())
    assert trace["task_count"] == tasks
    assert trace["completed"] is True
    assert trace["steps"]
    assert all(s["step_id"] for s in trace["steps"])
    for name in ("csv", "tex", "standalone_tex", "state_snapshots"):
        assert written[name].read_text().strip()


# ---------------------------------------------------------------------------
# Offline
# ---------------------------------------------------------------------------

def test_the_exporter_never_touches_the_live_model(monkeypatch, tmp_path):
    """"It runs with no API key" asserted against a spy, not inferred from the
    absence of a crash."""
    from agents import llm as llm_module

    constructed: list[int] = []

    class SpyLLM:
        def __init__(self, *args, **kwargs):
            constructed.append(1)

        def bind_tools(self, tool_specs):
            raise AssertionError("the exporter must not bind tools on a live client")

        def invoke(self, messages):
            raise AssertionError("the exporter must not call the model")

    monkeypatch.setattr(llm_module, "GeminiLLM", SpyLLM)
    export("construction", tmp_path, state_snapshots=True)
    assert constructed == [], "the real Gemini client was constructed"
