from dataclasses import dataclass
from datetime import UTC, datetime

from gtm_research_agent.core.config import (
    ANALYSIS_MODE_AGENTIC,
    ANALYSIS_MODE_SINGLE_SHOT,
    Settings,
)
from gtm_research_agent.core.exceptions import LLMConfigurationError, LLMError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_RUNNING,
    AnalysisJobRepository,
    CrawlJobRepository,
    ICPProfileRepository,
)
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.agentic_analyzer import analyze_company_pages_agentic
from gtm_research_agent.services.analysis.analyzer import analyze_company_pages
from gtm_research_agent.services.analysis.clay_enrich import (
    build_clay_provider,
    is_clay_company_enrich_ready,
)
from gtm_research_agent.services.analysis.job_boards import build_job_board_provider
from gtm_research_agent.services.analysis.page_selector import select_pages_for_analysis
from gtm_research_agent.services.analysis.sec_edgar import build_sec_edgar_provider
from gtm_research_agent.services.analysis.url_fetcher import build_page_fetcher
from gtm_research_agent.services.analysis.web_search import build_search_provider

logger = get_logger(__name__)


@dataclass(frozen=True)
class _AnalysisOutcome:
    report: AnalysisReport
    page_count: int
    mode: str


def run_analysis_job(
    job_id: str,
    *,
    settings: Settings | None = None,
    icp_profile_id: str | None = None,
    ticker: str | None = None,
    analysis_repository: AnalysisJobRepository | None = None,
    crawl_repository: CrawlJobRepository | None = None,
    icp_repository: ICPProfileRepository | None = None,
) -> None:
    """Execute a queued analysis job against stored crawl pages."""
    settings = settings or Settings()
    owns_analysis_repository = analysis_repository is None
    owns_crawl_repository = crawl_repository is None
    owns_icp_repository = icp_repository is None and icp_profile_id is not None
    analysis_repository = analysis_repository or AnalysisJobRepository.from_path(settings.database_path)
    crawl_repository = crawl_repository or CrawlJobRepository.from_path(settings.database_path)
    if icp_repository is None and icp_profile_id is not None:
        icp_repository = ICPProfileRepository.from_path(settings.database_path)

    try:
        _execute_analysis_job(
            job_id,
            settings=settings,
            icp_profile_id=icp_profile_id,
            ticker=ticker,
            analysis_repository=analysis_repository,
            crawl_repository=crawl_repository,
            icp_repository=icp_repository,
        )
    finally:
        if owns_analysis_repository:
            analysis_repository.close()
        if owns_crawl_repository:
            crawl_repository.close()
        if owns_icp_repository and icp_repository is not None:
            icp_repository.close()


def _execute_analysis_job(
    job_id: str,
    *,
    settings: Settings,
    icp_profile_id: str | None,
    ticker: str | None,
    analysis_repository: AnalysisJobRepository,
    crawl_repository: CrawlJobRepository,
    icp_repository: ICPProfileRepository | None,
) -> None:
    job = analysis_repository.get_job(job_id)
    if job is None:
        logger.warning(
            "analysis job not found",
            extra={"event": "analysis_job_not_found", "job_id": job_id},
        )
        return

    icp_profile: ICPProfile | None = None
    if icp_profile_id is not None:
        if icp_repository is None:
            raise RuntimeError("ICP repository is required when an ICP profile is requested")
        icp_profile = icp_repository.get(icp_profile_id)
        if icp_profile is None:
            _mark_job_failed(
                analysis_repository,
                job_id,
                error_message=f"ICP profile not found: {icp_profile_id}",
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
    min_length = settings.min_page_text_length
    usable_pages = [page for page in pages if len(page.text.strip()) >= min_length]
    if not usable_pages and not _external_tools_available(settings):
        # Crawl is now one tool among several: only hard-fail on a thin crawl when
        # the agent has no external way (web_search/fetch_url) to gather evidence.
        _mark_job_failed(
            analysis_repository,
            job_id,
            error_message=(
                "No crawled pages with usable text were available for analysis "
                f"(min_page_text_length={min_length})"
            ),
        )
        return
    logger.info(
        "analysis pages filtered",
        extra={
            "event": "analysis_pages_filtered",
            "job_id": job_id,
            "page_count": len(usable_pages),
            "pages_discovered": len(pages),
        },
    )

    try:
        outcome = _run_analysis(
            usable_pages,
            seed_url=crawl_job.seed_url,
            settings=settings,
            icp_profile=icp_profile,
            ticker=ticker,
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
        report=outcome.report,
        model=settings.llm_model,
        page_count=outcome.page_count,
        completed_at=completed_at,
    )
    logger.info(
        "analysis job completed",
        extra={
            "event": "analysis_job_completed",
            "job_id": job_id,
            "crawl_job_id": job.crawl_job_id,
            "page_count": outcome.page_count,
            "model": settings.llm_model,
            "analysis_mode": outcome.mode,
            "icp_profile_id": icp_profile_id,
        },
    )


def _run_analysis(
    usable_pages: list,
    *,
    seed_url: str,
    settings: Settings,
    icp_profile: ICPProfile | None = None,
    ticker: str | None = None,
) -> _AnalysisOutcome:
    """Dispatch to the agentic loop or the single-shot analyzer based on config."""
    if settings.analysis_mode == ANALYSIS_MODE_SINGLE_SHOT:
        selected_pages = select_pages_for_analysis(
            usable_pages,
            max_pages=settings.llm_max_pages_for_analysis,
        )
        report = analyze_company_pages(
            selected_pages,
            seed_url=seed_url,
            settings=settings,
            icp_profile=icp_profile,
        )
        return _AnalysisOutcome(
            report=report,
            page_count=len(selected_pages),
            mode=ANALYSIS_MODE_SINGLE_SHOT,
        )

    # Build external research providers once here (out of the hot loop) so they are
    # injected into the toolbox. Each is None when its feature flag is off, which
    # drops the corresponding tool from the agent's schema.
    result = analyze_company_pages_agentic(
        usable_pages,
        seed_url=seed_url,
        settings=settings,
        icp_profile=icp_profile,
        search_provider=build_search_provider(settings),
        page_fetcher=build_page_fetcher(settings),
        clay_provider=build_clay_provider(settings),
        job_board_provider=build_job_board_provider(settings),
        sec_edgar_provider=build_sec_edgar_provider(settings),
        clay_company_enrich_enabled=is_clay_company_enrich_ready(settings),
        clay_find_people_enabled=bool(settings.clay_find_people_routine_id.strip()),
        clay_enrich_person_enabled=bool(settings.clay_enrich_person_routine_id.strip()),
        ticker=ticker,
    )
    logger.info(
        "agentic analysis finished",
        extra={
            "event": "agentic_analysis_finished",
            "pages_read": result.pages_read,
            "iterations": result.iterations,
            "tool_calls": result.tool_calls,
            "stop_reason": result.stop_reason,
        },
    )
    return _AnalysisOutcome(
        report=result.report,
        page_count=result.pages_read,
        mode=settings.analysis_mode,
    )


def _external_tools_available(settings: Settings) -> bool:
    """Whether the agentic loop has a non-crawl way to gather evidence.

    Only the agentic mode can use web_search/fetch_url/job boards/SEC EDGAR; single-shot
    analysis still depends entirely on the crawled pages. Job boards or EDGAR alone are
    enough to proceed on a thin crawl (hiring or filing signal without crawl text).
    """
    return settings.analysis_mode == ANALYSIS_MODE_AGENTIC and (
        settings.enable_web_search
        or settings.enable_fetch_url
        or settings.enable_job_boards
        or settings.enable_sec_edgar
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
