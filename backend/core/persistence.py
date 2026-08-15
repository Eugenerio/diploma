"""Cross-session memory store — Postgres (Neon) in production, SQLite locally.

Stores preferences + thread snapshots keyed by `user_key` (local-device UUID,
no auth). Preferences are promoted from thread-local to cross-session when
weight crosses 0.7; decayed when not reinforced.

Backend selection is by the string handed to `init_db`:
  * `postgres://...` / `postgresql://...` -> Neon, via the shared pool in core.db
  * anything else                          -> a SQLite file at that path

Both backends yield rows that support key access (`row["statement"]`), and all
SQL is written once with `?` placeholders — `_q` rewrites them to `%s` for
Postgres. That keeps a single copy of every query so the dialects cannot drift.
No ORM.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from core import db
from core.memory import Preference
from core.memory import WorkingMemory
from core.models import ScheduleResult


_SCHEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS user_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    statement TEXT NOT NULL,
    weight REAL NOT NULL DEFAULT 0.5,
    evidence TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_key, statement)
);
CREATE INDEX IF NOT EXISTS idx_user_prefs_key ON user_preferences(user_key);

CREATE TABLE IF NOT EXISTS thread_snapshots (
    thread_id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    working_memory TEXT NOT NULL,
    final_schedule TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_touched TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

# Same shape, Postgres types: IDENTITY instead of AUTOINCREMENT, DOUBLE
# PRECISION instead of REAL, and real TIMESTAMPTZ columns (CURRENT_TIMESTAMP
# will not implicitly cast into a TEXT column on Postgres).
_SCHEMA_POSTGRES = """
CREATE TABLE IF NOT EXISTS user_preferences (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_key TEXT NOT NULL,
    statement TEXT NOT NULL,
    weight DOUBLE PRECISION NOT NULL DEFAULT 0.5,
    evidence TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(user_key, statement)
);
CREATE INDEX IF NOT EXISTS idx_user_prefs_key ON user_preferences(user_key);

CREATE TABLE IF NOT EXISTS thread_snapshots (
    thread_id TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    working_memory TEXT NOT NULL,
    final_schedule TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_touched TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_PROMOTE_THRESHOLD = 0.7
_DELETE_BELOW = 0.1

# RLock guards the SQLite connection, which is shared between the event loop,
# FastAPI's threadpool, and per-request graph threads. Postgres needs no such
# lock — psycopg's pool is thread-safe and hands each thread its own connection.
_lock = threading.RLock()
_conn: Optional[sqlite3.Connection] = None
_mode: str = "sqlite"


# ---------------------------------------------------------------------------
# Dialect plumbing
# ---------------------------------------------------------------------------

def _q(sql: str) -> str:
    """Rewrite `?` placeholders to `%s` when running on Postgres."""
    return sql.replace("?", "%s") if _mode == "postgres" else sql


@contextmanager
def _cursor() -> Iterator[Any]:
    """Yield a cursor whose rows support key access, in either backend."""
    if _mode == "postgres":
        with db.get_pool().connection() as conn:
            with conn.cursor() as cur:
                yield cur
    else:
        with _lock:
            conn = _sqlite_conn()
            cur = conn.cursor()
            try:
                yield cur
            finally:
                cur.close()


@contextmanager
def _transaction() -> Iterator[Any]:
    """Yield a cursor inside an atomic transaction, in either backend."""
    if _mode == "postgres":
        # The shared pool runs autocommit=True (PostgresSaver requires it), so
        # a multi-statement write needs an explicit transaction block.
        with db.get_pool().connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    yield cur
    else:
        with _lock:
            conn = _sqlite_conn()
            with conn:
                cur = conn.cursor()
                try:
                    yield cur
                finally:
                    cur.close()


def _split_statements(schema: str) -> list[str]:
    """Split a DDL script into single statements.

    psycopg uses the extended query protocol, which rejects more than one
    command per execute ("cannot insert multiple commands into a prepared
    statement") — SQLite's executescript has no such restriction. Safe to split
    naively on `;` here because the schema contains no function bodies or
    quoted semicolons.
    """
    return [s.strip() for s in schema.split(";") if s.strip()]


def _sqlite_conn() -> sqlite3.Connection:
    if _conn is None:
        default = os.environ.get(
            "PERSISTENCE_DB_PATH",
            os.path.join(os.path.dirname(__file__), "..", ".persistence", "memory.sqlite3"),
        )
        init_db(default)
    return _conn  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

def init_db(target: str) -> None:
    """Initialize the store. `target` is a Postgres DSN or a SQLite file path."""
    global _conn, _mode
    with _lock:
        if db.is_postgres_dsn(target):
            if _conn is not None:
                try:
                    _conn.close()
                except Exception:
                    pass
                _conn = None
            _mode = "postgres"
            db.init_pool(target)
            with db.get_pool().connection() as conn:
                for statement in _split_statements(_SCHEMA_POSTGRES):
                    conn.execute(statement)
            return

        _mode = "sqlite"
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        _conn = sqlite3.connect(target, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(_SCHEMA_SQLITE)
        _conn.commit()


def close_db() -> None:
    global _conn, _mode
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = None
        if _mode == "postgres":
            db.close_pool()
        _mode = "sqlite"


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------

def load_preferences(user_key: str) -> list[Preference]:
    with _cursor() as cur:
        cur.execute(
            _q("SELECT id, statement, weight, evidence FROM user_preferences WHERE user_key=?"),
            (user_key,),
        )
        rows = cur.fetchall()

    out: list[Preference] = []
    for row in rows:
        evidence_ids = json.loads(row["evidence"]) if row["evidence"] else []
        out.append(Preference(
            id=f"p-store-{row['id']}",
            statement=row["statement"],
            evidence_step_ids=evidence_ids if isinstance(evidence_ids, list) else [],
            weight=float(row["weight"]),
            source="prior_sessions",
        ))
    return out


def upsert_preferences(user_key: str, prefs: list[Preference]) -> None:
    with _transaction() as cur:
        for p in prefs:
            cur.execute(
                _q("""INSERT INTO user_preferences (user_key, statement, weight, evidence)
                      VALUES (?, ?, ?, ?)
                      ON CONFLICT(user_key, statement) DO UPDATE SET
                        weight = excluded.weight,
                        evidence = excluded.evidence,
                        updated_at = CURRENT_TIMESTAMP"""),
                (user_key, p.statement, float(p.weight),
                 json.dumps(list(p.evidence_step_ids) or [])),
            )


def promote_preferences(user_key: str, thread_prefs: list[Preference]) -> int:
    """Promote (upsert) prefs with weight >= threshold OR already stored."""
    with _lock:
        # Existing statements for this user — any pref already stored is re-promoted to refresh weight.
        existing = {p.statement for p in load_preferences(user_key)}
        to_store = [p for p in thread_prefs
                    if p.weight >= _PROMOTE_THRESHOLD or p.statement in existing]
        if not to_store:
            return 0
        upsert_preferences(user_key, to_store)
        return len(to_store)


def decay_stale_preferences(user_key: str, active_statements: set[str],
                            decay_factor: float = 0.9) -> int:
    """Multiply weight by decay_factor for prefs NOT in active_statements.

    DELETE rows whose weight falls below _DELETE_BELOW. Returns number of rows
    affected (decayed + deleted).
    """
    with _lock:
        with _cursor() as cur:
            cur.execute(
                _q("SELECT statement, weight FROM user_preferences WHERE user_key=?"),
                (user_key,),
            )
            rows = [(r["statement"], r["weight"]) for r in cur.fetchall()]

        affected = 0
        with _transaction() as cur:
            for statement, weight in rows:
                if statement in active_statements:
                    continue
                new_weight = float(weight) * decay_factor
                if new_weight < _DELETE_BELOW:
                    cur.execute(
                        _q("DELETE FROM user_preferences WHERE user_key=? AND statement=?"),
                        (user_key, statement),
                    )
                else:
                    cur.execute(
                        _q("UPDATE user_preferences SET weight=?, updated_at=CURRENT_TIMESTAMP "
                           "WHERE user_key=? AND statement=?"),
                        (new_weight, user_key, statement),
                    )
                affected += 1
        return affected


def clear_user_preferences(user_key: str) -> int:
    with _transaction() as cur:
        cur.execute(_q("DELETE FROM user_preferences WHERE user_key=?"), (user_key,))
        return cur.rowcount


# ---------------------------------------------------------------------------
# Thread snapshots
# ---------------------------------------------------------------------------

def save_thread_snapshot(
    thread_id: str, user_key: str,
    memory: WorkingMemory, schedule: Optional[ScheduleResult],
) -> None:
    with _transaction() as cur:
        cur.execute(
            _q("""INSERT INTO thread_snapshots (thread_id, user_key, working_memory, final_schedule)
                  VALUES (?, ?, ?, ?)
                  ON CONFLICT(thread_id) DO UPDATE SET
                    working_memory = excluded.working_memory,
                    final_schedule = excluded.final_schedule,
                    last_touched = CURRENT_TIMESTAMP"""),
            (thread_id, user_key,
             json.dumps(memory.model_dump(), default=str),
             json.dumps(schedule.model_dump(), default=str) if schedule else None),
        )
