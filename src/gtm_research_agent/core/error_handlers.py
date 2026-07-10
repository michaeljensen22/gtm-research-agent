from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from gtm_research_agent.core.exceptions import (
    FetchError,
    JobNotFoundError,
    PageTooLargeError,
    RobotsDisallowedError,
)
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)


def _error_content(exc: Exception, **fields: str | int | None) -> dict[str, str | int]:
    content: dict[str, str | int] = {"detail": str(exc)}
    for key, value in fields.items():
        if value is not None:
            content[key] = value
    return content


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(FetchError)
    async def fetch_error_handler(_request: Request, exc: FetchError) -> JSONResponse:
        logger.warning(
            "fetch error",
            extra={"event": "fetch_error", "url": exc.url, "error": str(exc)},
        )
        return JSONResponse(
            status_code=502,
            content=_error_content(exc, url=exc.url),
        )

    @app.exception_handler(PageTooLargeError)
    async def page_too_large_handler(_request: Request, exc: PageTooLargeError) -> JSONResponse:
        logger.warning(
            "page too large",
            extra={
                "event": "page_too_large",
                "url": exc.url,
                "error": str(exc),
                "size_bytes": exc.size_bytes,
            },
        )
        return JSONResponse(
            status_code=413,
            content=_error_content(exc, url=exc.url, size_bytes=exc.size_bytes),
        )

    @app.exception_handler(RobotsDisallowedError)
    async def robots_disallowed_handler(_request: Request, exc: RobotsDisallowedError) -> JSONResponse:
        logger.warning(
            "robots.txt disallowed crawl",
            extra={"event": "robots_disallowed", "url": exc.url, "error": str(exc)},
        )
        return JSONResponse(
            status_code=403,
            content=_error_content(exc, url=exc.url),
        )

    @app.exception_handler(JobNotFoundError)
    async def job_not_found_handler(_request: Request, exc: JobNotFoundError) -> JSONResponse:
        logger.info(
            "crawl job not found",
            extra={"event": "crawl_job_lookup_missing", "job_id": exc.job_id, "error": str(exc)},
        )
        return JSONResponse(
            status_code=404,
            content=_error_content(exc, job_id=exc.job_id),
        )
