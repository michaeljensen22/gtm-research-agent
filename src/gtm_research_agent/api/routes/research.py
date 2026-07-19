from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi.responses import PlainTextResponse

from gtm_research_agent.api.dependencies import (
    get_analysis_job_repository,
    get_app_settings,
    get_crawl_job_repository,
    get_icp_profile_repository,
    get_prospecting_job_repository,
)
from gtm_research_agent.api.mappers import (
    to_analysis_job_response,
    to_analysis_job_status_response,
    to_icp_profile_response,
    to_prospecting_job_response,
    to_prospecting_job_status_response,
    to_site_crawl_job_response,
    to_site_crawl_job_status_response,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import (
    AnalysisJobNotFoundError,
    ClayConfigurationError,
    CrawlJobNotReadyError,
    ICPProfileNotFoundError,
    JobNotFoundError,
    LLMConfigurationError,
    NotionConfigurationError,
    ProspectingJobNotFoundError,
    RobotsDisallowedError,
)
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    AnalysisJobRepository,
    CrawlJobRepository,
    ICPProfileRepository,
    ProspectingJobRepository,
)
from gtm_research_agent.models.requests import (
    AnalyzeRequest,
    CrawlRequest,
    ICPProfileRequest,
    ProspectRequest,
    SiteCrawlRequest,
)
from gtm_research_agent.models.responses import (
    AnalysisJobResponse,
    AnalysisJobStatusResponse,
    CrawlResponse,
    ICPProfileResponse,
    NotionExportResponse,
    ProspectingJobResponse,
    ProspectingJobStatusResponse,
    SiteCrawlJobResponse,
    SiteCrawlJobStatusResponse,
)
from gtm_research_agent.services.analysis.pre_enrichment import domain_from_seed_url
from gtm_research_agent.services.analysis.report_markdown import (
    build_deliverable_title,
    format_prospecting_markdown,
    format_report_markdown,
)
from gtm_research_agent.services.analysis.sec_edgar import company_name_for_seed_domain
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url
from gtm_research_agent.services.crawler.link_extractor import normalize_url
from gtm_research_agent.services.crawler.robots import RobotsChecker
from gtm_research_agent.services.jobs.analysis_job_runner import run_analysis_job
from gtm_research_agent.services.jobs.crawl_job_runner import run_crawl_job
from gtm_research_agent.services.jobs.prospecting_job_runner import run_prospecting_job
from gtm_research_agent.services.notion.client import NotionExporter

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
    "/icp-profiles",
    status_code=status.HTTP_201_CREATED,
    response_model=ICPProfileResponse,
)
def create_icp_profile(
    request: ICPProfileRequest,
    repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> ICPProfileResponse:
    profile = repository.create(
        name=request.name,
        offering=request.offering,
        target_industries=request.target_industries,
        target_company_size=request.target_company_size,
        target_personas=request.target_personas,
        pain_points_solved=request.pain_points_solved,
        disqualifiers=request.disqualifiers,
    )
    logger.info(
        "icp profile created",
        extra={"event": "icp_profile_created", "icp_profile_id": profile.id},
    )
    return to_icp_profile_response(profile)


@router.get("/icp-profiles", response_model=list[ICPProfileResponse])
def list_icp_profiles(
    repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> list[ICPProfileResponse]:
    return [to_icp_profile_response(profile) for profile in repository.list()]


@router.get("/icp-profiles/{profile_id}", response_model=ICPProfileResponse)
def get_icp_profile(
    profile_id: str,
    repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> ICPProfileResponse:
    profile = repository.get(profile_id)
    if profile is None:
        raise ICPProfileNotFoundError(
            f"ICP profile not found: {profile_id}",
            profile_id=profile_id,
        )
    return to_icp_profile_response(profile)


@router.delete("/icp-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_icp_profile(
    profile_id: str,
    repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> Response:
    if not repository.delete(profile_id):
        raise ICPProfileNotFoundError(
            f"ICP profile not found: {profile_id}",
            profile_id=profile_id,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/analyze/{crawl_job_id}",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AnalysisJobResponse,
)
def analyze_crawl_job(
    crawl_job_id: str,
    background_tasks: BackgroundTasks,
    request: AnalyzeRequest | None = None,
    settings: Settings = Depends(get_app_settings),
    crawl_repository: CrawlJobRepository = Depends(get_crawl_job_repository),
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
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

    icp_profile_id = request.icp_profile_id if request else None
    ticker = request.ticker if request else None
    if icp_profile_id is not None and icp_repository.get(icp_profile_id) is None:
        raise ICPProfileNotFoundError(
            f"ICP profile not found: {icp_profile_id}",
            profile_id=icp_profile_id,
        )

    job_id = analysis_repository.create_job(crawl_job_id, icp_profile_id=icp_profile_id)
    background_tasks.add_task(
        run_analysis_job,
        job_id,
        settings=settings,
        icp_profile_id=icp_profile_id,
        ticker=ticker,
    )

    logger.info(
        "analysis job queued",
        extra={
            "event": "analysis_job_queued",
            "job_id": job_id,
            "crawl_job_id": crawl_job_id,
            "icp_profile_id": icp_profile_id,
        },
    )

    return to_analysis_job_response(job_id, crawl_job_id, icp_profile_id=icp_profile_id)


@router.get(
    "/analyze/{job_id}",
    response_model=AnalysisJobStatusResponse,
    response_model_exclude_none=True,
)
def get_analysis_job_status(
    job_id: str,
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> AnalysisJobStatusResponse:
    job = analysis_repository.get_job(job_id)
    if job is None:
        raise AnalysisJobNotFoundError(f"Analysis job not found: {job_id}", job_id=job_id)

    return to_analysis_job_status_response(job, icp_name=_resolve_icp_name(job.icp_profile_id, icp_repository))


@router.get("/analyze/{job_id}/markdown", response_class=PlainTextResponse)
def get_analysis_job_markdown(
    job_id: str,
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
    crawl_repository: CrawlJobRepository = Depends(get_crawl_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> PlainTextResponse:
    """Return a human-readable markdown brief for a completed analysis job."""
    job = analysis_repository.get_job(job_id)
    if job is None:
        raise AnalysisJobNotFoundError(f"Analysis job not found: {job_id}", job_id=job_id)
    if job.status != JOB_STATUS_COMPLETE or job.report is None:
        raise CrawlJobNotReadyError(
            f"Analysis job is not ready: status={job.status}",
            job_id=job_id,
            status=job.status,
        )

    seed_url = None
    crawl_job = crawl_repository.get_job(job.crawl_job_id)
    if crawl_job is not None:
        seed_url = crawl_job.seed_url

    markdown = format_report_markdown(
        job.report,
        seed_url=seed_url,
        model=job.model,
        icp_name=_resolve_icp_name(job.icp_profile_id, icp_repository),
    )
    return PlainTextResponse(content=markdown, media_type="text/markdown; charset=utf-8")


@router.post(
    "/analyze/{job_id}/notion",
    response_model=NotionExportResponse,
)
def export_analysis_job_to_notion(
    job_id: str,
    settings: Settings = Depends(get_app_settings),
    analysis_repository: AnalysisJobRepository = Depends(get_analysis_job_repository),
    crawl_repository: CrawlJobRepository = Depends(get_crawl_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> NotionExportResponse:
    """Publish a completed analysis brief into the configured Notion database."""
    if not settings.is_notion_configured():
        if not settings.enable_notion_export:
            raise NotionConfigurationError(
                "Notion export is disabled (set ENABLE_NOTION_EXPORT=true)"
            )
        if not settings.notion_api_token:
            raise NotionConfigurationError(
                "NOTION_API_TOKEN (or NOTION_TOKEN) is not configured"
            )
        raise NotionConfigurationError("NOTION_DATABASE_ID is not configured")

    job = analysis_repository.get_job(job_id)
    if job is None:
        raise AnalysisJobNotFoundError(f"Analysis job not found: {job_id}", job_id=job_id)
    if job.status != JOB_STATUS_COMPLETE or job.report is None:
        raise CrawlJobNotReadyError(
            f"Analysis job is not ready: status={job.status}",
            job_id=job_id,
            status=job.status,
        )

    seed_url = None
    crawl_job = crawl_repository.get_job(job.crawl_job_id)
    if crawl_job is not None:
        seed_url = crawl_job.seed_url

    icp_name = _resolve_icp_name(job.icp_profile_id, icp_repository)

    markdown = format_report_markdown(
        job.report,
        seed_url=seed_url,
        model=job.model,
        icp_name=icp_name,
    )
    title = build_deliverable_title(
        icp_name=icp_name,
        company_name=company_name_for_seed_domain(seed_url, settings=settings),
        company_summary=job.report.company_summary,
        seed_url=seed_url,
        fallback=job_id,
    )

    with NotionExporter(settings) as exporter:
        result = exporter.export_markdown(
            title=title,
            markdown=markdown,
            account_url=seed_url,
        )

    logger.info(
        "analysis brief exported to notion",
        extra={
            "event": "notion_export_completed",
            "job_id": job_id,
            "page_id": result.page_id,
            "block_count": result.block_count,
            "truncated": result.truncated,
        },
    )

    return NotionExportResponse(
        job_id=job_id,
        page_id=result.page_id,
        page_url=result.page_url,
        block_count=result.block_count,
        truncated=result.truncated,
    )


@router.post(
    "/prospect",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ProspectingJobResponse,
)
def start_prospecting_job(
    request: ProspectRequest,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_app_settings),
    prospecting_repository: ProspectingJobRepository = Depends(get_prospecting_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> ProspectingJobResponse:
    """Clay-first prospecting: light ICP fit + find people (no deep crawl/research)."""
    if not settings.is_llm_configured():
        raise LLMConfigurationError(f"{settings.llm_api_key_env_var()} is not configured")
    if not settings.is_clay_find_people_configured():
        raise ClayConfigurationError("CLAY_FIND_PEOPLE_ROUTINE_ID is not configured")

    icp_profile = icp_repository.get(request.icp_profile_id)
    if icp_profile is None:
        raise ICPProfileNotFoundError(
            f"ICP profile not found: {request.icp_profile_id}",
            profile_id=request.icp_profile_id,
        )

    seed_url = _ensure_seed_url(request.url)
    domain = domain_from_seed_url(seed_url)
    if not domain:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Could not derive a domain from url: {request.url}",
        )

    job_id = prospecting_repository.create_job(
        seed_url=seed_url,
        domain=domain,
        icp_profile_id=request.icp_profile_id,
    )
    background_tasks.add_task(run_prospecting_job, job_id, settings=settings)

    logger.info(
        "prospecting job queued",
        extra={
            "event": "prospecting_job_queued",
            "job_id": job_id,
            "seed_url": seed_url,
            "domain": domain,
            "icp_profile_id": request.icp_profile_id,
        },
    )

    return to_prospecting_job_response(
        job_id,
        seed_url=seed_url,
        domain=domain,
        icp_profile_id=request.icp_profile_id,
    )


@router.get(
    "/prospect/{job_id}",
    response_model=ProspectingJobStatusResponse,
    response_model_exclude_none=True,
)
def get_prospecting_job_status(
    job_id: str,
    prospecting_repository: ProspectingJobRepository = Depends(get_prospecting_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> ProspectingJobStatusResponse:
    job = prospecting_repository.get_job(job_id)
    if job is None:
        raise ProspectingJobNotFoundError(
            f"Prospecting job not found: {job_id}",
            job_id=job_id,
        )
    return to_prospecting_job_status_response(
        job,
        icp_name=_resolve_icp_name(job.icp_profile_id, icp_repository),
    )


@router.get("/prospect/{job_id}/markdown", response_class=PlainTextResponse)
def get_prospecting_job_markdown(
    job_id: str,
    prospecting_repository: ProspectingJobRepository = Depends(get_prospecting_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> PlainTextResponse:
    job = prospecting_repository.get_job(job_id)
    if job is None:
        raise ProspectingJobNotFoundError(
            f"Prospecting job not found: {job_id}",
            job_id=job_id,
        )
    if job.status != JOB_STATUS_COMPLETE or job.report is None:
        raise CrawlJobNotReadyError(
            f"Prospecting job is not ready: status={job.status}",
            job_id=job_id,
            status=job.status,
        )

    markdown = format_prospecting_markdown(
        job.report,
        seed_url=job.seed_url,
        model=job.model,
        icp_name=_resolve_icp_name(job.icp_profile_id, icp_repository),
    )
    return PlainTextResponse(content=markdown, media_type="text/markdown; charset=utf-8")


@router.post(
    "/prospect/{job_id}/notion",
    response_model=NotionExportResponse,
)
def export_prospecting_job_to_notion(
    job_id: str,
    settings: Settings = Depends(get_app_settings),
    prospecting_repository: ProspectingJobRepository = Depends(get_prospecting_job_repository),
    icp_repository: ICPProfileRepository = Depends(get_icp_profile_repository),
) -> NotionExportResponse:
    if not settings.is_notion_configured():
        if not settings.enable_notion_export:
            raise NotionConfigurationError(
                "Notion export is disabled (set ENABLE_NOTION_EXPORT=true)"
            )
        if not settings.notion_api_token:
            raise NotionConfigurationError(
                "NOTION_API_TOKEN (or NOTION_TOKEN) is not configured"
            )
        raise NotionConfigurationError("NOTION_DATABASE_ID is not configured")

    job = prospecting_repository.get_job(job_id)
    if job is None:
        raise ProspectingJobNotFoundError(
            f"Prospecting job not found: {job_id}",
            job_id=job_id,
        )
    if job.status != JOB_STATUS_COMPLETE or job.report is None:
        raise CrawlJobNotReadyError(
            f"Prospecting job is not ready: status={job.status}",
            job_id=job_id,
            status=job.status,
        )

    icp_name = _resolve_icp_name(job.icp_profile_id, icp_repository)
    markdown = format_prospecting_markdown(
        job.report,
        seed_url=job.seed_url,
        model=job.model,
        icp_name=icp_name,
    )
    title = build_deliverable_title(
        icp_name=icp_name,
        company_name=company_name_for_seed_domain(job.seed_url, settings=settings),
        company_summary=job.report.company_summary,
        seed_url=job.seed_url,
        fallback=job_id,
    )

    with NotionExporter(settings) as exporter:
        result = exporter.export_markdown(
            title=title,
            markdown=markdown,
            account_url=job.seed_url,
        )

    logger.info(
        "prospecting brief exported to notion",
        extra={
            "event": "notion_export_completed",
            "job_id": job_id,
            "page_id": result.page_id,
            "block_count": result.block_count,
            "truncated": result.truncated,
        },
    )

    return NotionExportResponse(
        job_id=job_id,
        page_id=result.page_id,
        page_url=result.page_url,
        block_count=result.block_count,
        truncated=result.truncated,
    )


def _ensure_seed_url(url: str) -> str:
    """Normalize a company URL or bare domain into an https seed URL."""
    value = url.strip()
    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"
    return normalize_url(value)


def _resolve_icp_name(
    icp_profile_id: str | None,
    icp_repository: ICPProfileRepository,
) -> str | None:
    if icp_profile_id is None:
        return None
    profile = icp_repository.get(icp_profile_id)
    if profile is None:
        return None
    return profile.name
