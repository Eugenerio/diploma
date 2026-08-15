"""Dump the OpenAPI schema and render the thesis's endpoint table from it.

Addresses review comment #42. FastAPI already derives the schema from the route
signatures and response models, so nothing new is described here — the point is
that §4.2's endpoint table stops being maintained by hand and starts being
generated from the same source as the API itself.

    python scripts/export_openapi.py                      # both outputs
    python scripts/export_openapi.py --out docs/api/      # elsewhere
    python scripts/export_openapi.py --check              # verify, write nothing

Outputs:
    openapi.json    the schema as FastAPI generates it
    endpoints.tex   a booktabs table of the documented endpoints, ready to \\input

Deterministic: keys are sorted and no timestamp is written, so re-running
produces no diff unless the API actually changed. `--check` exits non-zero when
the committed files are stale, which is what makes the table trustworthy.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

# Reuse the exporter's LaTeX escaping rather than writing a second one.
from evaluation.trace_export import latex_escape          # noqa: E402

DEFAULT_OUT = _BACKEND_DIR.parent / "docs" / "api"

# The endpoints the thesis documents, in the order it should present them, with
# the one-line purpose the schema cannot infer. An endpoint missing from the API
# is an error, not a silent omission — see `endpoint_rows`.
DOCUMENTED_ENDPOINTS: tuple[tuple[str, str, str], ...] = (
    ("POST", "/api/chat/stream",
     "Start a turn. Streams phase, artifact and awaiting\\_approval / complete / error events."),
    ("POST", "/api/chat/resume",
     "Resume a turn paused at the approval gate, with the user's decisions."),
    ("GET", "/api/demo",
     "The 24-task construction task list."),
    ("GET", "/api/demo/replay",
     "A complete pre-computed session, approval gate included, with no model calls."),
    ("GET", "/api/demo/fixtures",
     "Which sessions can be replayed."),
    ("DELETE", "/api/memory/all",
     "Erase a user's cross-session preferences."),
    ("POST", "/api/report/generate",
     "Render the current plan as a Markdown report."),
    ("POST", "/api/suggestions",
     "Follow-up prompt suggestions grounded in the current schedule."),
    ("POST", "/api/upload/brief",
     "Accept a PDF brief; returns an id the Planner reads it back by."),
)


def build_schema() -> dict[str, Any]:
    from main import app
    return app.openapi()


def render_json(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _operation(schema: dict[str, Any], method: str, path: str) -> Optional[dict]:
    return (schema.get("paths", {}).get(path) or {}).get(method.lower())


def _request_model(operation: dict) -> str:
    body = (operation.get("requestBody") or {}).get("content") or {}
    # Multipart first: FastAPI synthesises a body model named after the route
    # ("Body_upload_brief_api_upload_brief_post"), which is noise in a table.
    for media in body:
        if media.startswith("multipart/"):
            return "multipart form"
    for spec in body.values():
        ref = (spec.get("schema") or {}).get("$ref")
        if ref:
            return ref.rsplit("/", 1)[-1]
    return "--"


def _response_model(operation: dict) -> str:
    for code in ("200", "201"):
        content = ((operation.get("responses") or {}).get(code) or {}).get("content") or {}
        for spec in content.values():
            schema = spec.get("schema") or {}
            ref = schema.get("$ref")
            if ref:
                return ref.rsplit("/", 1)[-1]
            if schema.get("type") == "array":
                item = (schema.get("items") or {}).get("$ref")
                if item:
                    return f"{item.rsplit('/', 1)[-1]}[]"
            if schema:
                return "JSON"
        if content:
            return "JSON"
    return "--"


def endpoint_rows(schema: dict[str, Any]) -> list[dict[str, str]]:
    """One row per documented endpoint, with models read out of the schema.

    Raises if a documented endpoint is absent from the API: a table that quietly
    describes a route that no longer exists is the failure mode this replaces.
    """
    missing = [
        f"{method} {path}" for method, path, _ in DOCUMENTED_ENDPOINTS
        if _operation(schema, method, path) is None
    ]
    if missing:
        raise SystemExit(
            "these documented endpoints are not in the API: " + ", ".join(missing)
        )

    rows: list[dict[str, str]] = []
    for method, path, purpose in DOCUMENTED_ENDPOINTS:
        operation = _operation(schema, method, path) or {}
        rows.append({
            "method": method,
            "path": path,
            "request": _request_model(operation),
            "response": _response_model(operation),
            "purpose": purpose,
        })
    return rows


def undocumented(schema: dict[str, Any]) -> list[str]:
    """Endpoints the API exposes but the table does not mention."""
    documented = {(m.lower(), p) for m, p, _ in DOCUMENTED_ENDPOINTS}
    out: list[str] = []
    for path, operations in schema.get("paths", {}).items():
        for method in operations:
            if (method.lower(), path) not in documented:
                out.append(f"{method.upper()} {path}")
    return sorted(out)


def render_tex(schema: dict[str, Any]) -> str:
    rows = endpoint_rows(schema)
    lines = [
        "% Generated by backend/scripts/export_openapi.py — do not edit by hand.",
        "% Regenerate with:  cd backend && python scripts/export_openapi.py",
        "\\begin{table}[htbp]",
        "  \\centering",
        "  \\footnotesize",
        "  \\setlength{\\tabcolsep}{4pt}",
        "  \\caption{HTTP API. Request and response models are read from the "
        "OpenAPI schema FastAPI derives from the route signatures, so this table "
        "cannot drift from the implementation.}",
        "  \\label{tab:http-api}",
        "  \\begin{tabular}{@{}l l l l p{52mm}@{}}",
        "    \\toprule",
        "    Method & Path & Request & Response & Purpose \\\\",
        "    \\midrule",
    ]
    for row in rows:
        lines.append(
            "    "
            + " & ".join([
                f"\\texttt{{{latex_escape(row['method'])}}}",
                f"\\texttt{{{latex_escape(row['path'])}}}",
                f"\\texttt{{{latex_escape(row['request'])}}}"
                if row["request"] != "--" else "--",
                f"\\texttt{{{latex_escape(row['response'])}}}"
                if row["response"] != "--" else "--",
                row["purpose"],
            ])
            + " \\\\"
        )
    lines += [
        "    \\bottomrule",
        "  \\end{tabular}",
        "\\end{table}",
        "",
    ]
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python scripts/export_openapi.py",
        description="Dump openapi.json and render the thesis's endpoint table.",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help=f"output directory (default: {DEFAULT_OUT})")
    parser.add_argument("--check", action="store_true",
                        help="fail if the committed files are out of date; write nothing")
    args = parser.parse_args(argv)

    schema = build_schema()
    files = {"openapi.json": render_json(schema), "endpoints.tex": render_tex(schema)}

    extra = undocumented(schema)
    if extra:
        print("note: exposed but not in the endpoint table: " + ", ".join(extra))

    if args.check:
        stale = [
            name for name, text in files.items()
            if not (args.out / name).is_file()
            or (args.out / name).read_text(encoding="utf-8") != text
        ]
        if stale:
            print("out of date: " + ", ".join(stale)
                  + "\nrun: python scripts/export_openapi.py")
            return 1
        print("openapi.json and endpoints.tex are up to date")
        return 0

    args.out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {args.out / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
