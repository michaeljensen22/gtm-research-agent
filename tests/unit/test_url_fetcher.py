"""Offline tests for the on-demand single-URL fetcher.

``CrawlerPageFetcher`` reuses the crawler's fetch + extraction + robots stack. Here
the HTTP layer is faked with an ``httpx.MockTransport`` so no live request is made.
"""

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, RobotsDisallowedError
from gtm_research_agent.services.analysis.url_fetcher import (
    CrawlerPageFetcher,
    build_page_fetcher,
)


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _settings() -> Settings:
    return Settings(respect_robots_txt=True)


def test_fetch_extracts_title_and_main_text():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        html = "<html><head><title>Careers</title></head><body><main>We are hiring engineers.</main></body></html>"
        return httpx.Response(200, text=html)

    with _client(handler) as client:
        fetcher = CrawlerPageFetcher(_settings(), client=client)
        page = fetcher.fetch("https://acme.example/careers")

    assert page.title == "Careers"
    assert "hiring engineers" in page.text
    assert page.url == "https://acme.example/careers"


def test_fetch_refuses_robots_disallowed_url():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, text="<html><body>secret</body></html>")

    with _client(handler) as client:
        fetcher = CrawlerPageFetcher(_settings(), client=client)
        with pytest.raises(RobotsDisallowedError):
            fetcher.fetch("https://acme.example/private/data")


def test_fetch_propagates_fetch_error_on_http_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(500)

    with _client(handler) as client:
        fetcher = CrawlerPageFetcher(_settings(), client=client)
        with pytest.raises(FetchError):
            fetcher.fetch("https://acme.example/broken")


def test_build_page_fetcher_respects_feature_flag():
    assert build_page_fetcher(Settings(enable_fetch_url=False)) is None
    assert build_page_fetcher(Settings(enable_fetch_url=True)) is not None
