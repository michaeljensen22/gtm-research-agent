from datetime import UTC, datetime

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_RUNNING,
    AnalysisJobRepository,
    CrawlJobRepository,
)
from gtm_research_agent.services.analysis.analyzer import analyze_company_pages
from gtm_research_agent.services.analysis.page_selector import select_pages_for_analysis

logger = get_logger(__name__)


def run_analysis_job(
    job_id: str,
    *,
    settings: Settings | None = None,
    analysis_repository: AnalysisJobRepository | None = None,
    crawl_repository: CrawlJobRepository | None = None,
) -> None:
    """Execute a queued analysis job against stored crawl pages."""
    settings = settings or Settings()
    owns_analysis_repository = analysis_repository is None
    owns_crawl_repository = crawl_repository is None
    analysis_repository = analysis_repository or AnalysisJobRepository.from_path(settings.database_path)
    crawl_repository = crawl_repository or CrawlJobRepository.from_path(settings.database_path)

    try:
        _execute_analysis_job(
            job_id,
            settings=settings,
            analysis_repository=analysis_repository,
            crawl_repository=crawl_repository,
        )
    finally:
        if owns_analysis_repository:
            analysis_repository.close()
        if owns_crawl_repository:
            crawl_repository.close()


def _execute_analysis_job(
    job_id: str,
    *,
    settings: Settings,
    analysis_repository: AnalysisJobRepository,
    crawl_repository: CrawlJobRepository,
) -> None:
    job = analysis_repository.get_job(job_id)
    if job is None:
        logger.warning(
            "analysis job not found",
            extra={"event": "analysis_job_not_found", "job_id": job_id},
        )
        return

    analysis_repository.update_job(job_id, status=JOB_STATUS_RUNNING)
    logger.info(
        "analysis job started",
        extra={
            "event": "analysis_job_started",
            "job_id": job_id,
            "crawl_job_id": job.crawl_job_id,
        },
    )

    crawl_job = crawl_repository.get_job(job.crawl_job_id)
    if crawl_job is None:
        _mark_job_failed(
            analysis_repository,
            job_id,
            error_message=f"Crawl job not found: {job.crawl_job_id}",
        )
        return

    if crawl_job.status != JOB_STATUS_COMPLETE:
        _mark_job_failed(
            analysis_repository,
            job_id,
            error_message=(
                f"Crawl job is not ready for analysis: status={crawl_job.status}"
            ),
        )
        return

    pages = crawl_repository.list_pages_for_job(job.crawl_job_id)
    selected_pages = select_pages_for_analysis(
        pages,
        max_pages=settings.llm_max_pages_for_analysis,
    )
    if not selected_pages:
        _mark_job_failed(
            analysis_repository,
            job_id,
            error_message="No crawled pages with usable text were available for analysis",
        )
        return

    try:
        report = analyze_company_pages(
            selected_pages,
            seed_url=crawl_job.seed_url,
            settings=settings,
        )
    except LLMConfigurationError as exc:
        _mark_job_failed(analysis_repository, job_id, error_message=str(exc))
        return
    except LLMError as exc:
        _mark_job_failed(analysis_repository, job_id, error_message=str(exc))
        return
    except Exception as exc:
        _mark_job_failed(analysis_repository, job_id, error_message=str(exc))
        return

    completed_at = datetime.now(UTC)
    analysis_repository.update_job(
        job_id,
        status=JOB_STATUS_COMPLETE,
        report=report,
        model=settings.llm_model,
        page_count=len(selected_pages),
        completed_at=completed_at,
    )
    logger.info(
        "analysis job completed",
        extra={
            "event": "analysis_job_completed",
            "job_id": job_id,
            "crawl_job_id": job.crawl_job_id,
            "page_count": len(selected_pages),
            "model": settings.llm_model,
        },
    )


def _mark_job_failed(
    repository: AnalysisJobRepository,
    job_id: str,
    *,
    error_message: str,
) -> None:
    completed_at = datetime.now(UTC)
    repository.update_job(
        job_id,
        status=JOB_STATUS_FAILED,
        error_message=error_message,
        completed_at=completed_at,
    )
    logger.error(
        "analysis job failed",
        extra={
            "event": "analysis_job_failed",
            "job_id": job_id,
            "error": error_message,
        },
    )
