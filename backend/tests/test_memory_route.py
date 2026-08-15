"""Integration test for the DELETE /api/memory/all endpoint."""
from fastapi.testclient import TestClient

from core import persistence
from core.memory import Preference


def test_clear_all_memory_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("PERSISTENCE_DB_PATH", str(tmp_path / "mem.sqlite3"))
    persistence.init_db(str(tmp_path / "mem.sqlite3"))
    persistence.upsert_preferences("u1", [
        Preference(id="p1", statement="X", weight=0.8,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
        Preference(id="p2", statement="Y", weight=0.7,
                   evidence_step_ids=["s1"], source="derived_this_thread"),
    ])

    from main import app
    client = TestClient(app)
    resp = client.delete("/api/memory/all", params={"user_key": "u1"})
    assert resp.status_code == 200
    assert resp.json()["deleted"] == 2
    assert persistence.load_preferences("u1") == []

    persistence.close_db()
