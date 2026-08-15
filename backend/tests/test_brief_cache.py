"""In-memory brief cache: put/get/delete/size limits."""

import pytest

from core.brief_cache import BriefCache, MAX_BRIEF_BYTES


def test_put_and_get_roundtrip():
    cache = BriefCache()
    brief = cache.put(filename="doc.pdf", mime_type="application/pdf", data=b"%PDF-1.4\n...")
    fetched = cache.get(brief.id)
    assert fetched is not None
    assert fetched.filename == "doc.pdf"
    assert fetched.mime_type == "application/pdf"
    assert fetched.data == b"%PDF-1.4\n..."


def test_get_unknown_returns_none():
    cache = BriefCache()
    assert cache.get("nope") is None


def test_delete_removes_entry():
    cache = BriefCache()
    brief = cache.put(filename="x.pdf", mime_type="application/pdf", data=b"x")
    cache.delete(brief.id)
    assert cache.get(brief.id) is None


def test_put_rejects_oversize():
    cache = BriefCache()
    with pytest.raises(ValueError, match="too large"):
        cache.put(
            filename="big.pdf", mime_type="application/pdf",
            data=b"x" * (MAX_BRIEF_BYTES + 1),
        )


def test_put_rejects_non_pdf_mime():
    cache = BriefCache()
    with pytest.raises(ValueError, match="mime"):
        cache.put(filename="img.png", mime_type="image/png", data=b"x")
