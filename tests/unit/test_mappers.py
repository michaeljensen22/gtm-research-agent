from datetime import UTC, datetime

from gtm_research_agent.api.mappers import to_site_crawl_response
from gtm_research_agent.services.crawler.site_crawler import (
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


def test_to_site_crawl_response_maps_empty_pages():
    completed_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[],
        stats=SiteCrawlStats(
            pages_crawled=0,
            pages_skipped_robots=1,
            pages_skipped_duplicate=0,
            fetch_errors=0,
        ),
        completed_at=completed_at,
    )

    response = to_site_crawl_response(result)

    assert response.pages == []
    assert response.stats.pages_crawled == 0
    assert response.stats.pages_skipped_robots == 1


def test_to_site_crawl_response_preserves_page_order():
    fetched_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 7, 12, 0, 1, tzinfo=UTC)
    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/",
                final_url="https://example.com/",
                status_code=200,
                title="Home",
                text_preview="Home",
                text_length=4,
                depth=0,
                fetched_at=fetched_at,
            ),
            CrawledPage(
                url="https://example.com/about",
                final_url="https://example.com/about",
                status_code=200,
                title="About",
                text_preview="About",
                text_length=5,
                depth=1,
                fetched_at=fetched_at,
            ),
        ],
        stats=SiteCrawlStats(
            pages_crawled=2,
            pages_skipped_robots=0,
            pages_skipped_duplicate=0,
            fetch_errors=1,
        ),
        completed_at=completed_at,
    )

    response = to_site_crawl_response(result)

    assert [page.title for page in response.pages] == ["Home", "About"]
    assert response.stats.fetch_errors == 1
