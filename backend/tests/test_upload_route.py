"""POST /api/upload/brief — happy path + error codes."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.brief_cache import brief_cache
from main import app


FIXTURE = Path(__file__).parent / "fixtures" / "tiny.pdf"


@pytest.fixture(autouse=True)
def _clear_cache():
    brief_cache._store.clear()
    yield
    brief_cache._store.clear()


def test_upload_pdf_happy_path():
    client = TestClient(app)
    with FIXTURE.open("rb") as fp:
        resp = client.post(
            "/api/upload/brief",
            files={"file": ("brief.pdf", fp, "application/pdf")},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert "brief_id" in body
    assert body["filename"] == "brief.pdf"
    cached = brief_cache.get(body["brief_id"])
    assert cached is not None
    assert cached.mime_type == "application/pdf"


def test_upload_rejects_non_pdf_mime():
    client = TestClient(app)
    resp = client.post(
        "/api/upload/brief",
        files={"file": ("image.png", b"\x89PNG\r\n", "image/png")},
    )
    assert resp.status_code == 415


def test_upload_rejects_oversize():
    client = TestClient(app)
    big = b"%PDF-1.4\n" + (b"x" * (10 * 1024 * 1024 + 1))
    resp = client.post(
        "/api/upload/brief",
        files={"file": ("big.pdf", big, "application/pdf")},
    )
    assert resp.status_code == 413
