from fastapi.testclient import TestClient

from main import app


def test_suggestions_route_fallback_is_grounded(monkeypatch):
    from routes import suggestions as suggestions_route

    def fail(*args, **kwargs):
        raise RuntimeError("no model in test")

    monkeypatch.setattr(suggestions_route, "_call_gemini_suggestions", fail)

    client = TestClient(app)
    response = client.post("/api/suggestions", json={
        "tasks": [
            {"id": "foundations", "name": "Foundations", "duration": 50, "dependencies": []},
            {"id": "a_walls", "name": "Block A Walls", "duration": 60, "dependencies": ["foundations"]},
            {"id": "a_roof", "name": "Block A Roof", "duration": 40, "dependencies": ["a_walls"]},
        ],
        "schedule": {
            "tasks": [
                {
                    "id": "foundations", "name": "Foundations", "duration": 50,
                    "dependencies": [], "early_start": 0, "early_finish": 50,
                    "late_start": 0, "late_finish": 50, "slack": 0,
                    "is_critical": True,
                },
                {
                    "id": "a_walls", "name": "Block A Walls", "duration": 60,
                    "dependencies": ["foundations"], "early_start": 50,
                    "early_finish": 110, "late_start": 100, "late_finish": 160,
                    "slack": 50, "is_critical": False,
                },
                {
                    "id": "a_roof", "name": "Block A Roof", "duration": 40,
                    "dependencies": ["a_walls"], "early_start": 160,
                    "early_finish": 200, "late_start": 160, "late_finish": 200,
                    "slack": 0, "is_critical": True,
                },
            ],
            "project_duration": 200,
            "critical_path": ["foundations", "a_roof"],
            "solver": "rcpsp",
        },
        "resource_capacities": {"crane": 1},
    })

    assert response.status_code == 200
    data = response.json()
    assert data["fallback"] is True
    suggestions = data["suggestions"]
    assert suggestions
    assert "Why is a_walls on the critical path?" not in suggestions
    assert "Why does a_walls have 50d slack?" in suggestions
