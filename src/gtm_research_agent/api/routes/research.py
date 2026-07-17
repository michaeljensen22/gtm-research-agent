from fastapi import APIRouter, BackgroundTasks, Depends, status

from gtm_research_agent.api.dependencies import (
    get_analysis_job_repository,
    get_app_settings,
    get_crawl_job_repository,
)
from gtm_research_agent.api.mappers import (
    to_analysis_job_response,
    to_analysis_job_status_response,
    to_site_crawl_job_response,
    to_site_crawl_job_status_response,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import (
    AnalysisJobNotFoundError,
    CrawlJobNotReadyError,
    JobNotFoundError,
    LLMConfigurationError,
    RobotsDisallowedError,
)
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    AnalysisJobRepository,
    CrawlJobRepository,
)
from gtm_research_agent.models.requests import CrawlRequest, SiteCrawlRequest
from gtm_research_agent.models.responses import (
    AnalysisJobResponse,
    AnalysisJobStatusResponse,
    CrawlResponse,
    SiteCrawlJobResponse,
    SiteCrawlJobStatusResponse,
)
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url
from gtm_research_agent.services.crawler.link_extractor import normalize_url
from gtm_research_agent.services.crawler.robots import RobotsChecker
from gtm_research_agent.services.jobs.analysis_job_runner import run_analysis_job
from gtm_research_agent.services.jobs.crawl_job_runner import run_crawl_job

router = APIRouter(prefix="/research", tags=["research"])
logger = get_logger(__name__)


@router.post("/crawl", response_model=CrawlResponse)
def crawl_company_website(
    request: CrawlRequest,
    settings: Settings = Depends(get_app_settings),
) -> CrawlResponse:
    url = str(request.url)
    logger.info("single-page crawl started", extra={"event": "crawl_started", "url": url})

    fetch_result = fetch_url(url, settings=settings)
    extracted = extract_page_content(fetch_result.html)

    logger.info(
        "single-page crawl completed",
        extra={
            "event": "crawl_completed",
            "url": fetch_result.final_url,
            "status_code": fetch_result.status_code,
        },
    )

    return CrawlResponse(
        url=fetch_result.url,
        final_url=fetch_result.final_url,
        status_code=fetch_result.status_code,
        title=extracted.title,
        text_preview=extracted.text_preview,
        text_length=len(extracted.text),
        fetched_at=fetch_result.fetched_at,
    )


@router.post(
    "/crawl/site",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=SiteCrawlJobResponse,
)
def crawl_company_site(
    request: SiteCrawlRequest,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_app_settings),
    repository: CrawlJobRepository = Depends(get_crawl_job_repository),
) -> SiteCrawlJobResponse:
    url = str(request.url)
    normalized_url = normalize_url(url)
    max_pages = min(
        request.max_pages or settings.max_pages_default,
        settings.max_pages_limit,
    )
    max_depth = request.max_depth if request.max_depth is not None else settings.max_depth_default

    robots = RobotsChecker(settings=settings)
    if not robots.can_fetch(normalized_url):
        raise RobotsDisallowedError(
            f"Crawl disallowed by robots.txt: {normalized_url}",
            url=normalized_url,
        )

    job_id = repository.create_job(normalized_url, max_pages=max_pages)
    background_tasks.add_task(
        run_crawl_job,
        job_id,
        settings=settings,
        max_depth=max_depth,
    )

    logger.info(
        "site crawl job queued",
        extra={
            "event": "site_crawl_job_queued",
            "job_id": job_id,
            "url": normalized_url,
            "max_pages": max_pages,
            "max_depth": max_depth,
        },
    )

    return to_site_crawl_job_response(job_id, normalized_url)


@router.get(
    "/crawl/site/{job_id}",
    response_model=SiteCrawlJobStatusResponse,
    response_model_exclude_none=True,
)
def get_crawl_job_status(
    job_id: str,
    include_full_text: bool = False,
    repository: CrawlJobRepository = Depends(get_crawl_job_repository),
) -> SiteCrawlJobStatusResponse:
    result = repository.get_job_with_pages(job_id)
    if result is None:
        raise JobNotFoundError(f"Crawl job not found: {job_id}", job_id=job_id)

    job, pages = result
    return to_site_crawl_job_status_response(
        job,
        pages=pages,
        include_full_text=include_full_text,
    )


@router.post(
    "/analyze/{crawl_job_id}",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnalysisJobResponse,
)
def analyze_crawl_job(
    crawl_job_id: str,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_app_settings),
    crawl_repository: CrawlJobRepository = Depends(get_crawl_job_repository),
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
) -> AnalysisJobResponse:
    crawl_job = crawl_repository.get_job(crawl_job_id)
    if crawl_job is None:
        raise JobNotFoundError(f"Crawl job not found: {crawl_job_id}", job_id=crawl_job_id)

    if crawl_job.status != JOB_STATUS_COMPLETE:
        raise CrawlJobNotReadyError(
            f"Crawl job is not ready for analysis: status={crawl_job.status}",
            job_id=crawl_job_id,
            status=crawl_job.status,
        )

    if not settings.is_llm_configured():
        raise LLMConfigurationError(f"{settings.llm_api_key_env_var()} is not configured")

    job_id = analysis_repository.create_job(crawl_job_id)
    background_tasks.add_task(
        run_analysis_job,
        job_id,
        settings=settings,
    )

    logger.info(
        "analysis job queued",
        extra={
            "event": "analysis_job_queued",
            "job_id": job_id,
            "crawl_job_id": crawl_job_id,
        },
    )

    return to_analysis_job_response(job_id, crawl_job_id)


@router.get(
    "/analyze/{job_id}",
    response_model=AnalysisJobStatusResponse,
    response_model_exclude_none=True,
)
def get_analysis_job_status(
    job_id: str,
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
) -> AnalysisJobStatusResponse:
    job = analysis_repository.get_job(job_id)
    if job is None:
        raise AnalysisJobNotFoundError(f"Analysis job not found: {job_id}", job_id=job_id)

    return to_analysis_job_status_response(job)
