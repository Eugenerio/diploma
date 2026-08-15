"""SQLite persistence unit tests."""
import tempfile
import os
from pathlib import Path

import pytest

from core.memory import Preference
from core.models import ScheduleResult, ScheduledTask
from core.memory import WorkingMemory
from core import persistence


@pytest.fixture
def tmp_db(tmp_path):
    db_path = tmp_path / "test.sqlite3"
    persistence.init_db(str(db_path))
    yield str(db_path)
    persistence.close_db()


def _pref(statement, weight=0.5, pid="p1", source="derived_this_thread"):
    return Preference(
        id=pid, statement=statement, evidence_step_ids=["s1"],
        weight=weight, source=source,
    )


def test_init_db_creates_tables(tmp_db):
    # Re-init is idempotent
    persistence.init_db(tmp_db)
    # load_preferences on an empty store returns []
    assert persistence.load_preferences("u1") == []


def test_upsert_and_load(tmp_db):
    prefs = [_pref("user prefers parallel", weight=0.7, pid="p1"),
             _pref("user avoids overtime", weight=0.6, pid="p2")]
    persistence.upsert_preferences("u1", prefs)
    loaded = persistence.load_preferences("u1")
    assert len(loaded) == 2
    assert all(p.source == "prior_sessions" for p in loaded)
    statements = {p.statement for p in loaded}
    assert "user prefers parallel" in statements


def test_upsert_updates_weight_on_conflict(tmp_db):
    persistence.upsert_preferences("u1", [_pref("X", weight=0.5)])
    persistence.upsert_preferences("u1", [_pref("X", weight=0.9)])
    loaded = persistence.load_preferences("u1")
    assert len(loaded) == 1
    assert loaded[0].weight == 0.9


def test_promote_preferences_threshold(tmp_db):
    prefs = [
        _pref("strong", weight=0.75, pid="p1"),
        _pref("weak", weight=0.3, pid="p2"),
        _pref("exactly_threshold", weight=0.7, pid="p3"),
    ]
    n = persistence.promote_preferences("u1", prefs)
    assert n == 2
    statements = {p.statement for p in persistence.load_preferences("u1")}
    assert "strong" in statements and "exactly_threshold" in statements
    assert "weak" not in statements


def test_decay_stale_lowers_weight(tmp_db):
    persistence.upsert_preferences("u1", [
        _pref("kept", weight=0.8, pid="p1"),
        _pref("stale", weight=0.5, pid="p2"),
    ])
    # Only "kept" is in the active set this round
    persistence.decay_stale_preferences("u1", active_statements={"kept"}, decay_factor=0.5)
    loaded = {p.statement: p.weight for p in persistence.load_preferences("u1")}
    assert loaded["kept"] == 0.8
    assert loaded["stale"] == pytest.approx(0.25)


def test_decay_drops_preferences_below_threshold(tmp_db):
    persistence.upsert_preferences("u1", [_pref("nearly_dead", weight=0.15)])
    persistence.decay_stale_preferences("u1", active_statements=set(), decay_factor=0.5)
    loaded = persistence.load_preferences("u1")
    assert loaded == []   # weight dropped to 0.075, below the 0.1 delete threshold


def test_thread_snapshot_round_trip(tmp_db):
    mem = WorkingMemory(preferences=[_pref("X", weight=0.8)])
    sched = ScheduleResult(
        tasks=[ScheduledTask(id="a", name="A", duration=2, dependencies=[],
                             early_start=0, early_finish=2, late_start=0, late_finish=2,
                             slack=0, is_critical=True)],
        project_duration=2, critical_path=["a"], solver="cpm",
    )
    persistence.save_thread_snapshot("t1", "u1", mem, sched)
    # Sanity read directly — no public loader yet (not in scope), so query via
    # the internal cursor helper. Key access works on both backends.
    with persistence._cursor() as cur:
        cur.execute(
            persistence._q("SELECT thread_id, user_key FROM thread_snapshots WHERE thread_id=?"),
            ("t1",),
        )
        row = cur.fetchone()
    assert (row["thread_id"], row["user_key"]) == ("t1", "u1")


def test_clear_user_preferences(tmp_db):
    persistence.upsert_preferences("u1", [_pref("X"), _pref("Y", pid="p2")])
    persistence.upsert_preferences("u2", [_pref("Z", pid="p3")])
    deleted = persistence.clear_user_preferences("u1")
    assert deleted == 2
    assert persistence.load_preferences("u1") == []
    assert len(persistence.load_preferences("u2")) == 1
