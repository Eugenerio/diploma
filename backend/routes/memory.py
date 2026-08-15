"""Memory management routes (cross-session persistence admin)."""
from fastapi import APIRouter, HTTPException, Query

from core import persistence

router = APIRouter(prefix="/api/memory")


@router.delete("/all")
def clear_all_memory(user_key: str = Query(..., min_length=1)) -> dict:
    try:
        deleted = persistence.clear_user_preferences(user_key)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {"deleted": deleted}
