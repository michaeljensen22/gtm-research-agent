from datetime import UTC, datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from gtm_research_agent.main import create_app
from gtm_research_agent.services.crawler.fetcher import FetchResult


FIXTURE_HTML = """
<!DOCTYPE html>
<html>
<head><title>Example Co</title></head>
<body><p>Example Co builds great products.</p></body>
</html>
"""


client = TestClient(create_app())


def test_crawl_valid_url_returns_200():
    fetch_result = FetchResult(
        url="https://example.com",
        final_url="https://example.com/",
        status_code=200,
        html=FIXTURE_HTML,
        fetched_at=datetime(2026, 6, 29, 12, 0, 0, tzinfo=UTC),
    )

    with patch(
        "gtm_research_agent.api.routes.research.fetch_url",
        return_value=fetch_result,
    ):
        response = client.post("/research/crawl", json={"url": "https://example.com"})

    assert response.status_code == 200
    data = response.json()
    assert data["url"] == "https://example.com"
    assert data["final_url"] == "https://example.com/"
    assert data["status_code"] == 200
    assert data["title"] == "Example Co"
    assert "Example Co builds great products" in data["text_preview"]
    assert data["text_length"] > 0
    assert data["fetched_at"] == "2026-06-29T12:00:00Z"


def test_crawl_invalid_url_returns_422():
    response = client.post("/research/crawl", json={"url": "not-a-url"})

    assert response.status_code == 422


def test_crawl_private_url_returns_422_without_fetching():
    response = client.post("/research/crawl", json={"url": "http://127.0.0.1/admin"})

    assert response.status_code == 422
    assert "non-public" in response.json()["detail"]


def test_crawl_fetch_error_returns_502():
    from gtm_research_agent.core.exceptions import FetchError

    with patch(
        "gtm_research_agent.api.routes.research.fetch_url",
        side_effect=FetchError("Failed to fetch URL: connection timeout", url="https://example.com"),
    ):
        response = client.post("/research/crawl", json={"url": "https://example.com"})

    assert response.status_code == 502
    data = response.json()
    assert data["detail"] == "Failed to fetch URL: connection timeout"
    assert data["url"] == "https://example.com"


def test_crawl_page_too_large_returns_413():
    from gtm_research_agent.core.exceptions import PageTooLargeError

    with patch(
        "gtm_research_agent.api.routes.research.fetch_url",
        side_effect=PageTooLargeError(
            "Response exceeds maximum size of 5000000 bytes",
            url="https://example.com",
            size_bytes=6_000_000,
        ),
    ):
        response = client.post("/research/crawl", json={"url": "https://example.com"})

    assert response.status_code == 413
    data = response.json()
    assert "exceeds maximum size" in data["detail"]
    assert data["url"] == "https://example.com"
    assert data["size_bytes"] == 6_000_000

