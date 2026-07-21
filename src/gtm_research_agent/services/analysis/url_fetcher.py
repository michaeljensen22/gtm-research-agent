"""On-demand single-URL fetch for the agentic researcher.

BFS crawling only reaches pages linked from the seed. ``fetch_url`` lets the agent
pull one specific promising URL it found some other way (e.g. a careers page or a
news article surfaced by ``web_search``). It deliberately reuses the crawler stack
rather than reimplementing fetching/extraction:

- ``RobotsChecker`` — refuse URLs disallowed by robots.txt (same policy as crawl).
- ``fetcher.fetch_url`` — the crawler's HTTP fetch (timeouts, size cap, redirects).
- ``extractor.extract_page_content`` — boilerplate-stripped main-content extraction.

The concrete fetcher sits behind the ``PageFetcher`` protocol so tests inject a fake
and no network is touched offline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import RobotsDisallowedError
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url as http_fetch_url
from gtm_research_agent.services.crawler.robots import RobotsChecker
from gtm_research_agent.services.crawler.url_safety import Resolver


@dataclass(frozen=True)
class FetchedPage:
    url: str
    title: str
    text: str


@runtime_checkable
class PageFetcher(Protocol):
    """Fetches and extracts a single URL on demand.

    Implementations raise ``RobotsDisallowedError`` for disallowed URLs and the
    crawler's ``FetchError`` / ``PageTooLargeError`` on transport/size failures; the
    toolbox catches these and returns a clean error result to the agent.
    """

    def fetch(self, url: str) -> FetchedPage: ...


class CrawlerPageFetcher:
    """``PageFetcher`` built on the existing crawler fetch + extraction stack."""

    def __init__(
        self,
        settings: Settings,
        *,
        robots: RobotsChecker | None = None,
        client: httpx.Client | None = None,
        resolver: Resolver | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._resolver = resolver
        self._robots = robots or RobotsChecker(
            settings=settings,
            client=client,
            resolver=resolver,
        )

    def fetch(self, url: str) -> FetchedPage:
        if not self._robots.can_fetch(url):
            raise RobotsDisallowedError(
                f"Fetch disallowed by robots.txt: {url}", url=url
            )

        result = http_fetch_url(
            url,
            settings=self._settings,
            client=self._client,
            resolver=self._resolver,
        )
        extracted = extract_page_content(result.html)
        return FetchedPage(
            url=result.final_url,
            title=extracted.title,
            text=extracted.text,
        )


def build_page_fetcher(
    settings: Settings, *, client: httpx.Client | None = None
) -> PageFetcher | None:
    """Return a page fetcher when the feature is enabled, else ``None``."""
    if not settings.enable_fetch_url:
        return None
    return CrawlerPageFetcher(settings, client=client)
