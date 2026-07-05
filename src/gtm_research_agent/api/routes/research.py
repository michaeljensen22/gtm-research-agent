from fastapi import APIRouter, Depends

from gtm_research_agent.api.dependencies import get_app_settings
from gtm_research_agent.core.config import Settings
from gtm_research_agent.models.requests import CrawlRequest
from gtm_research_agent.models.responses import CrawlResponse
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url

router = APIRouter(prefix="/research", tags=["research"])


@router.post("/crawl", response_model=CrawlResponse)
def crawl_company_website(
    request: CrawlRequest,
    settings: Settings = Depends(get_app_settings),
) -> CrawlResponse:
    url = str(request.url)
    fetch_result = fetch_url(url, settings=settings)
    extracted = extract_page_content(fetch_result.html)

    return CrawlResponse(
        url=fetch_result.url,
        final_url=fetch_result.final_url,
        status_code=fetch_result.status_code,
        title=extracted.title,
        text_preview=extracted.text_preview,
        text_length=len(extracted.text),
        fetched_at=fetch_result.fetched_at,
    )
