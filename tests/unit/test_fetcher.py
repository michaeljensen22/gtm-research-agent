from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError, UnsafeURLError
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


def test_redirect_to_private_url_is_rejected_before_request():
    requested_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(
            status_code=302,
            headers={"location": "http://127.0.0.1/admin"},
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))

    with pytest.raises(UnsafeURLError, match="non-public"):
        fetch_url(
            "https://example.com/start",
            client=client,
            resolver=lambda _host: ["93.184.216.34"],
        )

    assert requested_urls == ["https://example.com/start"]


def test_redirects_are_bounded():
    requested_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        next_hop = len(requested_urls)
        return httpx.Response(
            status_code=302,
            headers={"location": f"/hop/{next_hop}"},
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = Settings(max_redirects=2)

    with pytest.raises(FetchError, match="exceeded 2 redirects"):
        fetch_url(
            "https://example.com/start",
            settings=settings,
            client=client,
            resolver=lambda _host: ["93.184.216.34"],
        )

    assert requested_urls == [
        "https://example.com/start",
        "https://example.com/hop/1",
        "https://example.com/hop/2",
    ]


def test_public_redirect_returns_final_response():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.com":
            return httpx.Response(
                status_code=301,
                headers={"location": "https://www.example.com/final"},
                request=request,
            )
        return httpx.Response(status_code=200, text=SAMPLE_HTML, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))

    result = fetch_url(
        "https://example.com/start",
        client=client,
        resolver=lambda _host: ["93.184.216.34"],
    )

    assert result.url == "https://example.com/start"
    assert result.final_url == "https://www.example.com/final"
    assert result.status_code == 200
