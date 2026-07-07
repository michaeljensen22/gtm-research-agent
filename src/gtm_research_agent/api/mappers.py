from gtm_research_agent.models.responses import (
    CrawledPageResponse,
    SiteCrawlResponse,
    SiteCrawlStatsResponse,
)
from gtm_research_agent.services.crawler.site_crawler import SiteCrawlResult


def to_site_crawl_response(result: SiteCrawlResult) -> SiteCrawlResponse:
    return SiteCrawlResponse(
        seed_url=result.seed_url,
        pages=[
            CrawledPageResponse(
                url=page.url,
                final_url=page.final_url,
                status_code=page.status_code,
                title=page.title,
                text_preview=page.text_preview,
                text_length=page.text_length,
                depth=page.depth,
                fetched_at=page.fetched_at,
            )
            for page in result.pages
        ],
        stats=SiteCrawlStatsResponse(
            pages_crawled=result.stats.pages_crawled,
            pages_skipped_robots=result.stats.pages_skipped_robots,
            pages_skipped_duplicate=result.stats.pages_skipped_duplicate,
            fetch_errors=result.stats.fetch_errors,
        ),
        completed_at=result.completed_at,
    )
