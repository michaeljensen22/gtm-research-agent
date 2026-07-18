from datetime import UTC, datetime

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import RobotsDisallowedError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_RUNNING,
    CrawlJobRepository,
    CrawledPageRecord,
)
from gtm_research_agent.services.crawler.site_crawler import (
    CrawledPage,
    SiteCrawlStats,
    crawl_site,
)

logger = get_logger(__name__)


def run_crawl_job(
    job_id: str,
    *,
    settings: Settings | None = None,
    repository: CrawlJobRepository | None = None,
    max_depth: int | None = None,
) -> None:
    """Execute a queued crawl job and persist results to SQLite."""
    settings = settings or Settings()
    owns_repository = repository is None
    repository = repository or CrawlJobRepository.from_path(settings.database_path)

    try:
        _execute_crawl_job(
            job_id,
            settings=settings,
            repository=repository,
            max_depth=max_depth,
        )
    finally:
        if owns_repository:
            repository.close()


def _execute_crawl_job(
    job_id: str,
    *,
    settings: Settings,
    repository: CrawlJobRepository,
    max_depth: int | None,
) -> None:
    job = repository.get_job(job_id)
    if job is None:
        logger.warning(
            "crawl job not found",
            extra={"event": "crawl_job_not_found", "job_id": job_id},
        )
        return

    max_depth = settings.max_depth_default if max_depth is None else max_depth

    repository.update_job(job_id, status=JOB_STATUS_RUNNING)
    logger.info(
        "crawl job started",
        extra={
            "event": "crawl_job_started",
            "job_id": job_id,
            "seed_url": job.seed_url,
            "max_pages": job.max_pages,
        },
    )

    try:
        result = crawl_site(
            seed_url=job.seed_url,
            max_pages=job.max_pages,
            max_depth=max_depth,
            settings=settings,
        )
    except RobotsDisallowedError as exc:
        _mark_job_failed(
            repository,
            job_id,
            error_message=str(exc),
            event_detail={"url": exc.url},
        )
        return
    except Exception as exc:
        _mark_job_failed(repository, job_id, error_message=str(exc))
        return

    repository.insert_pages(job_id, [_page_to_record(job_id, page) for page in result.pages])
    completed_at = datetime.now(UTC)
    repository.update_job(
        job_id,
        status=JOB_STATUS_COMPLETE,
        stopped_reason=result.stopped_reason,
        stats=_stats_to_dict(result.stats),
        completed_at=completed_at,
    )
    logger.info(
        "crawl job completed",
        extra={
            "event": "crawl_job_completed",
            "job_id": job_id,
            "page_count": result.stats.pages_crawled,
            "pages_discovered": result.stats.pages_discovered,
            "stopped_reason": result.stopped_reason,
        },
    )


def _mark_job_failed(
    repository: CrawlJobRepository,
    job_id: str,
    *,
    error_message: str,
    event_detail: dict | None = None,
) -> None:
    completed_at = datetime.now(UTC)
    repository.update_job(
        job_id,
        status=JOB_STATUS_FAILED,
        stats={"error": error_message},
        completed_at=completed_at,
    )
    logger.error(
        "crawl job failed",
        extra={
            "event": "crawl_job_failed",
            "job_id": job_id,
            "error": error_message,
            **(event_detail or {}),
        },
    )


def _page_to_record(job_id: str, page: CrawledPage) -> CrawledPageRecord:
    return CrawledPageRecord(
        id=None,
        job_id=job_id,
        url=page.url,
        final_url=page.final_url,
        title=page.title,
        text=page.text,
        text_preview=page.text_preview,
        text_length=page.text_length,
        priority_score=page.priority_score,
        depth=page.depth,
        status_code=page.status_code,
        fetched_at=page.fetched_at,
    )


def _stats_to_dict(stats: SiteCrawlStats) -> dict[str, int]:
    return {
        "pages_crawled": stats.pages_crawled,
        "pages_discovered": stats.pages_discovered,
        "pages_skipped_robots": stats.pages_skipped_robots,
        "pages_skipped_excluded": stats.pages_skipped_excluded,
        "pages_skipped_duplicate": stats.pages_skipped_duplicate,
        "pages_skipped_prefix_cap": stats.pages_skipped_prefix_cap,
        "fetch_errors": stats.fetch_errors,
    }
