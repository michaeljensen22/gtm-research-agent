from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from gtm_research_agent.api.routes import health, research
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError


def create_app() -> FastAPI:
    app = FastAPI(
        title="GTM Research Agent",
        description="Crawl company websites and generate GTM research",
        version="0.1.0",
    )

    app.include_router(health.router)
    app.include_router(research.router)

    @app.exception_handler(FetchError)
    async def fetch_error_handler(_request: Request, exc: FetchError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"detail": str(exc)},
        )

    @app.exception_handler(PageTooLargeError)
    async def page_too_large_handler(_request: Request, exc: PageTooLargeError) -> JSONResponse:
        return JSONResponse(
            status_code=413,
            content={"detail": str(exc)},
        )

    return app


app = create_app()
