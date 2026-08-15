"""Task C3 — the OpenAPI dump and the generated endpoint table.

Review comment #42. The value of generating the table is that it cannot drift, so
these tests check the two ways it could: an endpoint the table describes but the
API no longer exposes, and committed files that were never regenerated.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from scripts.export_openapi import (
    DEFAULT_OUT,
    DOCUMENTED_ENDPOINTS,
    build_schema,
    endpoint_rows,
    main,
    render_json,
    render_tex,
    undocumented,
)

# Quoted from IMPLEMENTATION_SPEC.md C3: the endpoints the thesis must cover.
REQUIRED_BY_SPEC = [
    "/api/chat/stream",
    "/api/chat/resume",
    "/api/demo",
    "/api/memory/all",
    "/api/report/generate",
    "/api/suggestions",
    "/api/upload/brief",
]


@pytest.fixture(scope="module")
def schema():
    return build_schema()


def test_every_endpoint_the_spec_requires_is_in_the_api(schema):
    paths = set(schema["paths"])
    missing = [p for p in REQUIRED_BY_SPEC if p not in paths]
    assert not missing, missing


def test_every_endpoint_the_spec_requires_is_in_the_table():
    documented = {path for _, path, _ in DOCUMENTED_ENDPOINTS}
    missing = [p for p in REQUIRED_BY_SPEC if p not in documented]
    assert not missing, missing


def test_no_endpoint_is_exposed_without_being_documented(schema):
    """A route added without a table entry should be noticed here, not in the
    thesis."""
    assert undocumented(schema) == []


def test_rows_read_their_models_out_of_the_schema(schema):
    rows = {(r["method"], r["path"]): r for r in endpoint_rows(schema)}

    stream = rows[("POST", "/api/chat/stream")]
    assert stream["request"] == "ChatRequest"

    resume = rows[("POST", "/api/chat/resume")]
    assert resume["request"] == "ChatResumeRequest"

    replay = rows[("GET", "/api/demo/replay")]
    assert replay["response"] == "DemoReplayResponse"

    fixtures = rows[("GET", "/api/demo/fixtures")]
    assert fixtures["response"] == "DemoFixture[]"

    suggestions = rows[("POST", "/api/suggestions")]
    assert suggestions["request"] == "SuggestionRequest"
    assert suggestions["response"] == "SuggestionResponse"

    # A multipart upload gets a readable label, not FastAPI's synthesised
    # Body_upload_brief_api_upload_brief_post.
    upload = rows[("POST", "/api/upload/brief")]
    assert upload["request"] == "multipart form"


def test_a_documented_endpoint_that_vanishes_is_an_error(schema):
    broken = {**schema, "paths": {
        p: ops for p, ops in schema["paths"].items() if p != "/api/suggestions"
    }}
    with pytest.raises(SystemExit) as caught:
        endpoint_rows(broken)
    assert "/api/suggestions" in str(caught.value)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def test_tex_table_is_valid_booktabs(schema):
    tex = render_tex(schema)
    assert tex.count(r"\begin{table}") == tex.count(r"\end{table}") == 1
    assert tex.count(r"\begin{tabular}") == tex.count(r"\end{tabular}") == 1
    assert r"\toprule" in tex and r"\bottomrule" in tex and r"\midrule" in tex
    assert r"\label{tab:http-api}" in tex

    rows = [
        line.strip() for line in tex.splitlines()
        if line.strip().startswith(r"\texttt{") and line.strip().endswith(r"\\")
    ]
    assert len(rows) == len(DOCUMENTED_ENDPOINTS)
    for row in rows:
        separators = len(re.findall(r"(?<!\\)&", row[:-2]))
        assert separators == 4, f"expected 5 columns in: {row}"


def test_tex_escapes_underscores_in_paths_and_model_names(schema):
    tex = render_tex(schema)
    for line in tex.splitlines():
        if line.lstrip().startswith("%"):
            continue
        assert not re.search(r"(?<!\\)_", line), f"unescaped _ in: {line}"


def test_json_dump_is_deterministic(schema):
    assert render_json(schema) == render_json(build_schema())
    parsed = json.loads(render_json(schema))
    assert parsed["paths"].keys() == schema["paths"].keys()
    assert "openapi" in parsed and "info" in parsed


def test_json_dump_has_no_timestamp(schema):
    text = render_json(schema)
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", text)


# ---------------------------------------------------------------------------
# The CLI, and the committed copies
# ---------------------------------------------------------------------------

def test_cli_writes_both_files(tmp_path):
    assert main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "openapi.json").is_file()
    assert (tmp_path / "endpoints.tex").is_file()
    json.loads((tmp_path / "openapi.json").read_text())


def test_cli_check_mode_passes_on_freshly_written_files(tmp_path):
    main(["--out", str(tmp_path)])
    assert main(["--out", str(tmp_path), "--check"]) == 0


def test_cli_check_mode_fails_on_stale_files(tmp_path):
    main(["--out", str(tmp_path)])
    (tmp_path / "endpoints.tex").write_text("stale\n")
    assert main(["--out", str(tmp_path), "--check"]) == 1


def test_the_committed_files_are_up_to_date():
    """The committed table must match the current API, or the thesis would quote
    a stale one. If this fails: cd backend && python scripts/export_openapi.py"""
    out = Path(DEFAULT_OUT)
    assert (out / "openapi.json").is_file(), "run the exporter and commit its output"
    assert main(["--out", str(out), "--check"]) == 0
