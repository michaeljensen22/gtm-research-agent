from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from gtm_research_agent.core.exceptions import (
    AnalysisJobNotFoundError,
    ClayConfigurationError,
    CrawlJobNotReadyError,
    FetchError,
    ICPProfileConflictError,
    ICPProfileNotFoundError,
    JobNotFoundError,
    LLMConfigurationError,
    LLMError,
    NotionConfigurationError,
    NotionError,
    PageTooLargeError,
    ProspectingJobNotFoundError,
    RobotsDisallowedError,
    UnsafeURLError,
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
    @app.exception_handler(UnsafeURLError)
    async def unsafe_url_handler(_request: Request, exc: UnsafeURLError) -> JSONResponse:
        logger.warning(
            "unsafe URL rejected",
            extra={"event": "unsafe_url", "url": exc.url, "error": str(exc)},
        )
        return JSONResponse(
            status_code=422,
            content=_error_content(exc, url=exc.url),
        )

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

    @app.exception_handler(AnalysisJobNotFoundError)
    async def analysis_job_not_found_handler(
        _request: Request,
        exc: AnalysisJobNotFoundError,
    ) -> JSONResponse:
        logger.info(
            "analysis job not found",
            extra={"event": "analysis_job_lookup_missing", "job_id": exc.job_id, "error": str(exc)},
        )
        return JSONResponse(
            status_code=404,
            content=_error_content(exc, job_id=exc.job_id),
        )

    @app.exception_handler(ProspectingJobNotFoundError)
    async def prospecting_job_not_found_handler(
        _request: Request,
        exc: ProspectingJobNotFoundError,
    ) -> JSONResponse:
        logger.info(
            "prospecting job not found",
            extra={
                "event": "prospecting_job_lookup_missing",
                "job_id": exc.job_id,
                "error": str(exc),
            },
        )
        return JSONResponse(
            status_code=404,
            content=_error_content(exc, job_id=exc.job_id),
        )

    @app.exception_handler(ICPProfileNotFoundError)
    async def icp_profile_not_found_handler(
        _request: Request,
        exc: ICPProfileNotFoundError,
    ) -> JSONResponse:
        logger.info(
            "icp profile not found",
            extra={
                "event": "icp_profile_lookup_missing",
                "error": str(exc),
            },
        )
        return JSONResponse(
            status_code=404,
            content=_error_content(exc, profile_id=exc.profile_id),
        )

    @app.exception_handler(ICPProfileConflictError)
    async def icp_profile_conflict_handler(
        _request: Request,
        exc: ICPProfileConflictError,
    ) -> JSONResponse:
        logger.info(
            "icp profile conflict",
            extra={
                "event": "icp_profile_conflict",
                "profile_id": exc.profile_id,
                "name_key": exc.name_key,
                "error": str(exc),
            },
        )
        return JSONResponse(
            status_code=409,
            content=_error_content(exc, profile_id=exc.profile_id, name_key=exc.name_key),
        )

    @app.exception_handler(CrawlJobNotReadyError)
    async def crawl_job_not_ready_handler(
        _request: Request,
        exc: CrawlJobNotReadyError,
    ) -> JSONResponse:
        logger.info(
            "crawl job not ready for analysis",
            extra={
                "event": "crawl_job_not_ready",
                "job_id": exc.job_id,
                "status": exc.status,
                "error": str(exc),
            },
        )
        return JSONResponse(
            status_code=409,
            content=_error_content(exc, job_id=exc.job_id, status=exc.status),
        )

    @app.exception_handler(LLMConfigurationError)
    async def llm_configuration_error_handler(
        _request: Request,
        exc: LLMConfigurationError,
    ) -> JSONResponse:
        logger.warning(
            "llm configuration error",
            extra={"event": "llm_configuration_error", "error": str(exc)},
        )
        return JSONResponse(
            status_code=503,
            content=_error_content(exc),
        )

    @app.exception_handler(ClayConfigurationError)
    async def clay_configuration_error_handler(
        _request: Request,
        exc: ClayConfigurationError,
    ) -> JSONResponse:
        logger.warning(
            "clay configuration error",
            extra={"event": "clay_configuration_error", "error": str(exc)},
        )
        return JSONResponse(
            status_code=503,
            content=_error_content(exc),
        )

    @app.exception_handler(LLMError)
    async def llm_error_handler(_request: Request, exc: LLMError) -> JSONResponse:
        logger.warning(
            "llm error",
            extra={"event": "llm_error", "error": str(exc)},
        )
        return JSONResponse(
            status_code=502,
            content=_error_content(exc),
        )

    @app.exception_handler(NotionConfigurationError)
    async def notion_configuration_error_handler(
        _request: Request,
        exc: NotionConfigurationError,
    ) -> JSONResponse:
        logger.warning(
            "notion configuration error",
            extra={"event": "notion_configuration_error", "error": str(exc)},
        )
        return JSONResponse(
            status_code=503,
            content=_error_content(exc),
        )

    @app.exception_handler(NotionError)
    async def notion_error_handler(_request: Request, exc: NotionError) -> JSONResponse:
        logger.warning(
            "notion error",
            extra={
                "event": "notion_error",
                "error": str(exc),
                "status_code": exc.status_code,
            },
        )
        return JSONResponse(
            status_code=502,
            content=_error_content(exc, status_code=exc.status_code),
        )
