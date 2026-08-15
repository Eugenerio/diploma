"""Task C1 — keep the repository shareable.

The audit in docs/findings/secret-audit.md was a point-in-time check of git
history. These tests are the standing guard on the working tree: they fail if a
credential-shaped string is committed, if `.gitignore` stops covering the files
that would leak one, or if the code starts reading an environment variable that
no `.env.example` documents.

That last check is the one that earns its keep: it derives the variable names
from the source, so it cannot drift.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"

# Real credential formats. Deliberately not "anything long and random": the point
# is to catch a pasted key, not to fight false positives forever.
CREDENTIAL_PATTERNS = {
    "Google/Gemini API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "OpenAI API key": re.compile(r"sk-[A-Za-z0-9]{32,}"),
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9\-_]{24,}"),
    "AWS access key id": re.compile(r"AKIA[0-9A-Z]{16}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    "Slack token": re.compile(r"xox[baprs]-[0-9A-Za-z\-]{12,}"),
    "PEM private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}

SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".ico", ".woff", ".woff2",
    ".ttf", ".otf", ".zip", ".gz", ".tar", ".sqlite3", ".db", ".lock",
}


def _shareable_paths() -> list[Path]:
    """Files a clone would contain, plus files staged to join it.

    Scope matters here. A developer's own gitignored `.env` legitimately holds a
    real key — that is what `.env` is for. What must never contain one is a file
    that git would hand to someone else, so the scan covers exactly the tracked
    files plus the untracked-and-not-ignored ones.
    """
    listings = (
        ["git", "ls-files", "-z"],
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
    )
    out: list[Path] = []
    for command in listings:
        result = subprocess.run(
            command, cwd=REPO_ROOT, capture_output=True, check=True,
        )
        for name in result.stdout.decode().split("\0"):
            if name:
                out.append(REPO_ROOT / name)
    return out


def _text_files():
    for path in _shareable_paths():
        if not path.is_file():
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        if path.stat().st_size > 2_000_000:
            continue
        try:
            yield path, path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def test_no_credential_shaped_string_in_the_working_tree():
    offenders: list[str] = []
    for path, text in _text_files():
        # This file necessarily contains the patterns themselves.
        if path.name == "test_secret_hygiene.py":
            continue
        for label, pattern in CREDENTIAL_PATTERNS.items():
            if pattern.search(text):
                # The file and the kind, never the value: a failure message can
                # end up in a CI log.
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {label}")
    assert not offenders, "credential-shaped strings found:\n" + "\n".join(offenders)


def test_no_env_file_is_tracked_outside_the_examples():
    """A `.env` on disk is fine and expected — it must simply never be tracked."""
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.decode().split("\0")
    env_files = [
        name for name in tracked
        if name and Path(name).name.startswith(".env")
    ]
    assert all(name.endswith(".env.example") for name in env_files), (
        f"a non-example .env file is tracked: {env_files}"
    )

    ignore_text = (REPO_ROOT / ".gitignore").read_text()
    assert ".env" in ignore_text
    assert ".env.*" in ignore_text
    assert "!.env.example" in ignore_text


@pytest.mark.parametrize("rule", ["*.db", "*.sqlite3", ".persistence/"])
def test_gitignore_covers_local_databases(rule):
    """A dev database was committed once — see docs/findings/secret-audit.md."""
    assert rule in (REPO_ROOT / ".gitignore").read_text()


# ---------------------------------------------------------------------------
# Every environment variable the code reads must be documented
# ---------------------------------------------------------------------------

_PY_ENV_RE = re.compile(r"""os\.(?:getenv|environ\.get)\(\s*["']([A-Z0-9_]+)["']""")
_PY_ENV_INDEX_RE = re.compile(r"""os\.environ\[\s*["']([A-Z0-9_]+)["']""")
_TS_ENV_RE = re.compile(r"""process\.env\.([A-Z0-9_]+)""")
_FLAG_RE = re.compile(r"""_flag\(\s*["']([A-Z0-9_]+)["']""")

# Names that are read but must not be documented as configuration.
_NOT_CONFIGURATION = {
    # Read only to be removed in tests/conftest.py.
    "GOOGLE_APPLICATION_CREDENTIALS",
}


def _declared_env_vars() -> set[str]:
    found: set[str] = set()
    for path, text in _text_files():
        parts = path.parts
        if "tests" in parts or path.name.endswith(".test.tsx") or path.name.endswith(".test.ts"):
            continue
        if path.suffix == ".py":
            found |= set(_PY_ENV_RE.findall(text))
            found |= set(_PY_ENV_INDEX_RE.findall(text))
            found |= set(_FLAG_RE.findall(text))
        elif path.suffix in (".ts", ".tsx", ".js", ".mjs"):
            found |= set(_TS_ENV_RE.findall(text))
    return {v for v in found if v not in _NOT_CONFIGURATION and v != "NODE_ENV"}


def test_every_env_var_the_code_reads_is_documented_in_the_root_example():
    documented = (REPO_ROOT / ".env.example").read_text()
    missing = sorted(v for v in _declared_env_vars() if v not in documented)
    assert not missing, (
        "these variables are read by the code but absent from .env.example: "
        f"{missing}"
    )


def test_the_variables_the_task_requires_are_all_present():
    """Quoted from IMPLEMENTATION_SPEC.md C1 §4."""
    documented = (REPO_ROOT / ".env.example").read_text()
    for name in (
        "GEMINI_API_KEY", "GEMINI_MODEL", "SUGGESTION_MODEL",
        "PERSISTENCE_DB_PATH", "ALLOWED_ORIGINS", "SUGGESTIONS_ENABLED",
    ):
        assert name in documented, f"{name} is undocumented"


def test_env_examples_contain_no_real_looking_values():
    """A placeholder must look like a placeholder."""
    for name in (".env.example", "backend/.env.example", "frontend/.env.example"):
        text = (REPO_ROOT / name).read_text()
        for label, pattern in CREDENTIAL_PATTERNS.items():
            assert not pattern.search(text), f"{name} contains a {label}"
        # The one Postgres URL present must be an obvious sample.
        for line in text.splitlines():
            if "postgres" in line and "://" in line:
                assert "user:pass" in line, f"{name}: suspicious DB URL: {line!r}"
