from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError
from gtm_research_agent.services.crawler.fetcher import fetch_url


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
SAMPLE_HTML = (FIXTURES_DIR / "sample.html").read_text()


def test_fetch_url_returns_html_and_metadata():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            text=SAMPLE_HTML,
            request=request,
        )

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)

    result = fetch_url("https://example.com", client=client)

    assert result.url == "https://example.com"
    assert result.final_url == "https://example.com"
    assert result.status_code == 200
    assert "Acme Corp" in result.html
    assert result.fetched_at.tzinfo is UTC


def test_fetch_url_raises_fetch_error_on_timeout():
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)

    with pytest.raises(FetchError, match="connection timeout"):
        fetch_url("https://example.com", client=client)


def test_fetch_url_raises_fetch_error_on_http_error_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=404, request=request)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)

    with pytest.raises(FetchError, match="HTTP 404"):
        fetch_url("https://example.com", client=client)


def test_fetch_url_raises_page_too_large_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code=200, content=b"x" * 20, request=request)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    settings = Settings(max_response_bytes=10)

    with pytest.raises(PageTooLargeError, match="exceeds maximum size"):
        fetch_url("https://example.com", settings=settings, client=client)
