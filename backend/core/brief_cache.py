"""In-memory cache of uploaded PDF briefs.

Briefs are kept for the lifetime of the backend process. Keyed by an
opaque brief_id (uuid4 hex) returned to the frontend. The Planner node
reads the bytes back by id when a chat request carries brief_id.

No persistence, no TTL, no eviction. A single-process FastAPI backend
driving a thesis demo keeps briefs until the server restarts or the
user calls reset (which clears brief_id client-side; the bytes linger
server-side until process death — acceptable for the demo.)
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from threading import Lock
from typing import Optional


MAX_BRIEF_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_MIME = "application/pdf"


@dataclass
class Brief:
    id: str
    filename: str
    mime_type: str
    data: bytes = field(repr=False)


class BriefCache:
    def __init__(self) -> None:
        self._store: dict[str, Brief] = {}
        self._lock = Lock()

    def put(self, *, filename: str, mime_type: str, data: bytes) -> Brief:
        if mime_type != ALLOWED_MIME:
            raise ValueError(f"unsupported mime: {mime_type!r}")
        if len(data) > MAX_BRIEF_BYTES:
            raise ValueError(f"brief too large: {len(data)} > {MAX_BRIEF_BYTES}")
        brief = Brief(
            id=uuid.uuid4().hex,
            filename=filename,
            mime_type=mime_type,
            data=data,
        )
        with self._lock:
            self._store[brief.id] = brief
        return brief

    def get(self, brief_id: str) -> Optional[Brief]:
        with self._lock:
            return self._store.get(brief_id)

    def delete(self, brief_id: str) -> None:
        with self._lock:
            self._store.pop(brief_id, None)


brief_cache = BriefCache()
