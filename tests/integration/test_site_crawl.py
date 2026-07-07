from datetime import UTC, datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from gtm_research_agent.main import create_app
from gtm_research_agent.services.crawler.site_crawler import (
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


client = TestClient(create_app())


def _sample_crawl_result(*, fetch_errors: int = 0) -> SiteCrawlResult:
    fetched_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 7, 12, 0, 5, tzinfo=UTC)
    return SiteCrawlResult(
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
            pages_skipped_duplicate=2,
            fetch_errors=fetch_errors,
        ),
        completed_at=completed_at,
    )


def test_crawl_site_valid_url_returns_200():
    with patch(
        "gtm_research_agent.api.routes.research.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3, "max_depth": 1},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["seed_url"] == "https://example.com/"
    assert len(data["pages"]) == 2
    assert data["pages"][0]["title"] == "Home"
    assert data["pages"][1]["title"] == "About"
    assert data["stats"]["pages_skipped_robots"] == 1
    assert data["stats"]["pages_skipped_duplicate"] == 2
    assert data["completed_at"] == "2026-07-07T12:00:05Z"


def test_crawl_site_uses_default_limits_when_omitted():
    with patch(
        "gtm_research_agent.api.routes.research.crawl_site",
        return_value=_sample_crawl_result(),
    ) as mock_crawl:
        response = client.post("/research/crawl/site", json={"url": "https://example.com"})

    assert response.status_code == 200
    mock_crawl.assert_called_once_with(
        seed_url="https://example.com/",
        max_pages=10,
        max_depth=2,
        settings=mock_crawl.call_args.kwargs["settings"],
    )


def test_crawl_site_passes_explicit_max_depth_zero():
    with patch(
        "gtm_research_agent.api.routes.research.crawl_site",
        return_value=_sample_crawl_result(),
    ) as mock_crawl:
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_depth": 0},
        )

    assert response.status_code == 200
    assert mock_crawl.call_args.kwargs["max_depth"] == 0


def test_crawl_site_invalid_url_returns_422():
    response = client.post("/research/crawl/site", json={"url": "not-a-url"})

    assert response.status_code == 422


def test_crawl_site_rejects_invalid_max_pages():
    response = client.post(
        "/research/crawl/site",
        json={"url": "https://example.com", "max_pages": 0},
    )

    assert response.status_code == 422


def test_crawl_site_rejects_negative_max_depth():
    response = client.post(
        "/research/crawl/site",
        json={"url": "https://example.com", "max_depth": -1},
    )

    assert response.status_code == 422


def test_crawl_site_robots_disallowed_returns_403():
    from gtm_research_agent.core.exceptions import RobotsDisallowedError

    with patch(
        "gtm_research_agent.api.routes.research.crawl_site",
        side_effect=RobotsDisallowedError(
            "Crawl disallowed by robots.txt: https://example.com/private/secret",
            url="https://example.com/private/secret",
        ),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com/private/secret"},
        )

    assert response.status_code == 403
    data = response.json()
    assert "robots.txt" in data["detail"]
    assert data["url"] == "https://example.com/private/secret"


def test_crawl_site_returns_fetch_error_stats_without_http_error():
    with patch(
        "gtm_research_agent.api.routes.research.crawl_site",
        return_value=_sample_crawl_result(fetch_errors=2),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 5},
        )

    assert response.status_code == 200
    assert response.json()["stats"]["fetch_errors"] == 2
