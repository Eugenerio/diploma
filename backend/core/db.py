"""Shared Postgres (Neon) connection pool.

One pool serves both the LangGraph checkpointer and the preference store, so a
deploy holds a single small set of connections against Neon's limit.

The pool is configured to LangGraph's `PostgresSaver` requirements:
`autocommit=True`, `prepare_threshold=0`, `row_factory=dict_row`. Because
autocommit is on, any caller needing a multi-statement transaction must open
one explicitly with `with conn.transaction():`.

If DATABASE_URL is unset the application falls back to SQLite on local disk —
that is what the test suite and local dev use, and it needs no pool.
"""

from __future__ import annotations

import threading
from typing import Optional
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


_lock = threading.RLock()
_pool: Optional[ConnectionPool] = None


def is_postgres_dsn(value: str) -> bool:
    """True if `value` is a Postgres connection string rather than a file path."""
    return value.startswith(("postgres://", "postgresql://"))


def normalize_dsn(dsn: str) -> str:
    """Ensure TLS is requested — Neon rejects plaintext connections.

    Neon's copy-paste string already carries `sslmode=require`, but a hand-written
    or trimmed URL may not, and the resulting error is opaque.
    """
    parsed = urlparse(dsn)
    query = dict(parse_qsl(parsed.query))
    query.setdefault("sslmode", "require")
    return urlunparse(parsed._replace(query=urlencode(query)))


def init_pool(dsn: str, *, max_size: int = 5) -> ConnectionPool:
    """Open the shared pool. Idempotent — re-initializing closes the old pool.

    `min_size=0` so a cold instance holds no connections; Neon's free tier
    auto-suspends an idle database and the first query pays the wake-up cost.
    """
    global _pool
    with _lock:
        if _pool is not None:
            close_pool()
        _pool = ConnectionPool(
            conninfo=normalize_dsn(dsn),
            min_size=0,
            max_size=max_size,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
            open=True,
        )
        return _pool


def get_pool() -> ConnectionPool:
    with _lock:
        if _pool is None:
            raise RuntimeError(
                "Postgres pool not initialized — call core.db.init_pool(DATABASE_URL) first."
            )
        return _pool


def has_pool() -> bool:
    with _lock:
        return _pool is not None


def close_pool() -> None:
    global _pool
    with _lock:
        if _pool is not None:
            try:
                _pool.close()
            except Exception:
                pass
        _pool = None
