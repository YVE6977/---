from fastapi import FastAPI

from app.api.routes.chat import router as chat_router
from app.api.routes.assessment import router as assessment_router
from app.api.routes.health import router as health_router
from app.api.routes.knowledge import router as knowledge_router
from app.config.settings import get_settings
from app.database import models as database_models  # noqa: F401


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="ESG AI equipment emission-source identification backend.",
    )
    application.include_router(health_router)
    application.include_router(chat_router)
    application.include_router(knowledge_router)
    application.include_router(assessment_router)
    return application


app = create_app()
