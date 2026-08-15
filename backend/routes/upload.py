"""POST /api/upload/brief — accept a PDF project brief.

Stashes the raw bytes in the in-memory BriefCache, returns an opaque
brief_id the frontend attaches to subsequent chat requests. Only the
Planner node reads the bytes back.
"""

import logging

from fastapi import APIRouter, File, HTTPException, UploadFile

from core.brief_cache import ALLOWED_MIME, MAX_BRIEF_BYTES, brief_cache

router = APIRouter()
log = logging.getLogger("api.upload")


@router.post("/api/upload/brief")
async def upload_brief(file: UploadFile = File(...)):
    data = await file.read()

    if file.content_type != ALLOWED_MIME:
        raise HTTPException(
            status_code=415,
            detail=f"unsupported content type: {file.content_type!r}; expected application/pdf",
        )
    if len(data) > MAX_BRIEF_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"brief too large: {len(data)} bytes (max {MAX_BRIEF_BYTES})",
        )

    brief = brief_cache.put(
        filename=file.filename or "brief.pdf",
        mime_type=file.content_type,
        data=data,
    )
    log.info("[upload] cached brief %s (%d bytes, %s)",
             brief.id, len(data), brief.filename)

    return {
        "brief_id": brief.id,
        "filename": brief.filename,
        "page_count": None,
    }
