from fastapi import APIRouter, Depends

from gtm_research_agent.api.dependencies import get_app_settings
from gtm_research_agent.api.mappers import to_site_crawl_response
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.models.requests import CrawlRequest, SiteCrawlRequest
from gtm_research_agent.models.responses import CrawlResponse, SiteCrawlResponse
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url
from gtm_research_agent.services.crawler.site_crawler import crawl_site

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


@router.post("/crawl/site", response_model=SiteCrawlResponse)
def crawl_company_site(
    request: SiteCrawlRequest,
    settings: Settings = Depends(get_app_settings),
) -> SiteCrawlResponse:
    url = str(request.url)
    max_pages = request.max_pages or settings.max_pages_default
    max_depth = request.max_depth if request.max_depth is not None else settings.max_depth_default

    logger.info(
        "site crawl started",
        extra={
            "event": "site_crawl_started",
            "url": url,
            "max_pages": max_pages,
            "max_depth": max_depth,
        },
    )

    result = crawl_site(
        seed_url=url,
        max_pages=max_pages,
        max_depth=max_depth,
        settings=settings,
    )
    response = to_site_crawl_response(result)

    logger.info(
        "site crawl completed",
        extra={
            "event": "site_crawl_completed",
            "url": result.seed_url,
            "page_count": result.stats.pages_crawled,
        },
    )

    return response
