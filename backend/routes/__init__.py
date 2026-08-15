from routes.chat import router as chat_router
from routes.demo import router as demo_router
from routes.memory import router as memory_router
from routes.report import router as report_router
from routes.suggestions import router as suggestions_router
from routes.upload import router as upload_router

__all__ = [
    "demo_router",
    "chat_router",
    "upload_router",
    "report_router",
    "memory_router",
    "suggestions_router",
]
