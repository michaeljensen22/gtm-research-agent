from fastapi import FastAPI

from gtm_research_agent.api.routes import health, research
from gtm_research_agent.core.config import get_settings
from gtm_research_agent.core.error_handlers import register_exception_handlers
from gtm_research_agent.core.logging import setup_logging


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level)

    app = FastAPI(
        title="GTM Research Agent",
        description="Crawl company websites and generate GTM research",
        version="0.1.0",
    )

    app.include_router(health.router)
    app.include_router(research.router)
    register_exception_handlers(app)

    return app


app = create_app()
