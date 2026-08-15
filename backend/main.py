from dotenv import load_dotenv

load_dotenv()

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import setup_logging
from core import persistence
from routes import (
    chat_router,
    demo_router,
    memory_router,
    report_router,
    suggestions_router,
    upload_router,
)

setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # DATABASE_URL (Neon Postgres) wins in deployment; the SQLite path is the
    # local-dev and test fallback. persistence.init_db picks the backend by
    # inspecting the string.
    target = os.environ.get("DATABASE_URL") or os.environ.get(
        "PERSISTENCE_DB_PATH",
        str(Path(__file__).resolve().parent / ".persistence" / "memory.sqlite3"),
    )
    persistence.init_db(target)
    yield
    persistence.close_db()


app = FastAPI(title="LLM Project Scheduler", lifespan=lifespan)

_allowed_origins = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(demo_router)
app.include_router(chat_router)
app.include_router(upload_router)
app.include_router(report_router)
app.include_router(memory_router)
app.include_router(suggestions_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", reload=True, port=8000)
