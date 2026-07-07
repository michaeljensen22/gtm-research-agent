from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from gtm_research_agent.api.mappers import to_site_crawl_response
from gtm_research_agent.models.requests import SiteCrawlRequest
from gtm_research_agent.services.crawler.site_crawler import (
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


def test_site_crawl_request_accepts_url_only():
    request = SiteCrawlRequest(url="https://example.com")

    assert str(request.url) == "https://example.com/"
    assert request.max_pages is None
    assert request.max_depth is None


def test_site_crawl_request_accepts_optional_limits():
    request = SiteCrawlRequest(url="https://example.com", max_pages=5, max_depth=2)

    assert request.max_pages == 5
    assert request.max_depth == 2


def test_site_crawl_request_rejects_invalid_max_pages():
    with pytest.raises(ValidationError):
        SiteCrawlRequest(url="https://example.com", max_pages=0)


def test_site_crawl_request_rejects_negative_max_depth():
    with pytest.raises(ValidationError):
        SiteCrawlRequest(url="https://example.com", max_depth=-1)


def test_site_crawl_response_from_result_maps_all_fields():
    fetched_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 7, 12, 0, 5, tzinfo=UTC)

    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/",
                final_url="https://example.com/",
                status_code=200,
                title="Home",
                text_preview="Welcome...",
                text_length=100,
                depth=0,
                fetched_at=fetched_at,
            ),
            CrawledPage(
                url="https://example.com/about",
                final_url="https://example.com/about",
                status_code=200,
                title="About",
                text_preview="About us...",
                text_length=80,
                depth=1,
                fetched_at=fetched_at,
            ),
        ],
        stats=SiteCrawlStats(
            pages_crawled=2,
            pages_skipped_robots=1,
            pages_skipped_duplicate=3,
            fetch_errors=0,
        ),
        completed_at=completed_at,
    )

    response = to_site_crawl_response(result)

    assert response.seed_url == "https://example.com/"
    assert len(response.pages) == 2
    assert response.pages[0].title == "Home"
    assert response.pages[0].depth == 0
    assert response.pages[1].depth == 1
    assert response.stats.pages_crawled == 2
    assert response.stats.pages_skipped_robots == 1
    assert response.stats.pages_skipped_duplicate == 3
    assert response.completed_at == completed_at
