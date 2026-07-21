import heapq
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError, RobotsDisallowedError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.core.priority_config import CrawlPriorityConfig, load_crawl_priority_config
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url
from gtm_research_agent.services.crawler.link_extractor import extract_links, normalize_url
from gtm_research_agent.services.crawler.robots import RobotsChecker
from gtm_research_agent.services.crawler.sitemap import discover_sitemap_urls
from gtm_research_agent.services.crawler.url_scorer import score_url, should_exclude
from gtm_research_agent.services.crawler.url_safety import (
    Resolver,
    resolver_for_client,
    validate_public_http_url,
)

logger = get_logger(__name__)

STOPPED_PAGE_BUDGET_REACHED = "page_budget_reached"
STOPPED_QUEUE_EXHAUSTED = "queue_exhausted"


@dataclass(frozen=True)
class CrawledPage:
    url: str
    final_url: str
    status_code: int
    title: str
    text: str
    text_preview: str
    text_length: int
    priority_score: int
    depth: int
    fetched_at: datetime


@dataclass(frozen=True)
class SiteCrawlStats:
    pages_crawled: int
    pages_discovered: int
    pages_skipped_robots: int
    pages_skipped_excluded: int
    pages_skipped_duplicate: int
    pages_skipped_prefix_cap: int
    fetch_errors: int


@dataclass(frozen=True)
class SiteCrawlResult:
    seed_url: str
    pages: list[CrawledPage]
    stats: SiteCrawlStats
    stopped_reason: str
    completed_at: datetime


def crawl_site(
    seed_url: str,
    max_pages: int,
    max_depth: int,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    priority_config: CrawlPriorityConfig | None = None,
    resolver: Resolver | None = None,
) -> SiteCrawlResult:
    settings = settings or Settings()
    max_pages = min(max_pages, settings.max_pages_limit)
    priority_config = priority_config or load_crawl_priority_config(settings.crawl_priorities_file)

    active_resolver = resolver_for_client(client, resolver)
    robots = RobotsChecker(settings=settings, client=client, resolver=active_resolver)
    normalized_seed = normalize_url(
        validate_public_http_url(seed_url, resolver=active_resolver)
    )

    if not robots.can_fetch(normalized_seed):
        raise RobotsDisallowedError(
            f"Crawl disallowed by robots.txt: {normalized_seed}",
            url=normalized_seed,
        )

    started_at = time.perf_counter()
    queue: list[tuple[int, int, int, str]] = []
    visited: set[str] = set()
    prefix_counts: dict[str, int] = {}
    enqueue_counter = 0
    pages: list[CrawledPage] = []
    pages_skipped_robots = 0
    pages_skipped_excluded = 0
    pages_skipped_duplicate = 0
    pages_skipped_prefix_cap = 0
    fetch_errors = 0
    prefix_cap = settings.max_urls_per_path_prefix

    def try_enqueue(url: str, depth: int) -> None:
        nonlocal enqueue_counter, pages_skipped_duplicate, pages_skipped_excluded
        nonlocal pages_skipped_robots, pages_skipped_prefix_cap

        normalized = normalize_url(url)

        if normalized in visited:
            pages_skipped_duplicate += 1
            return

        visited.add(normalized)

        if should_exclude(normalized, priority_config):
            pages_skipped_excluded += 1
            logger.debug(
                "link skipped by exclude pattern",
                extra={"event": "page_skipped_excluded", "url": normalized},
            )
            return

        if not robots.can_fetch(normalized):
            pages_skipped_robots += 1
            logger.debug(
                "link skipped by robots.txt",
                extra={"event": "page_skipped_robots", "url": normalized},
            )
            return

        if depth > max_depth:
            return

        prefix = _path_prefix(normalized)
        if prefix_cap and prefix_counts.get(prefix, 0) >= prefix_cap:
            pages_skipped_prefix_cap += 1
            logger.debug(
                "link skipped by path-prefix cap",
                extra={"event": "page_skipped_prefix_cap", "url": normalized, "prefix": prefix},
            )
            return

        priority = score_url(normalized, priority_config)
        heapq.heappush(queue, (-priority, depth, enqueue_counter, normalized))
        prefix_counts[prefix] = prefix_counts.get(prefix, 0) + 1
        enqueue_counter += 1

    try_enqueue(normalized_seed, depth=0)
    for sitemap_url in discover_sitemap_urls(
        normalized_seed,
        settings=settings,
        client=client,
        resolver=active_resolver,
    ):
        try_enqueue(sitemap_url, depth=1)

    while queue and len(pages) < max_pages:
        _, depth, _, url = heapq.heappop(queue)

        try:
            fetch_result = fetch_url(
                url,
                settings=settings,
                client=client,
                resolver=active_resolver,
            )
            extracted = extract_page_content(fetch_result.html)
        except (FetchError, PageTooLargeError) as exc:
            fetch_errors += 1
            logger.warning(
                "page fetch failed",
                extra={"event": "page_fetch_error", "url": url, "error": str(exc)},
            )
            continue

        priority_score = score_url(url, priority_config)
        pages.append(
            CrawledPage(
                url=fetch_result.url,
                final_url=fetch_result.final_url,
                status_code=fetch_result.status_code,
                title=extracted.title,
                text=extracted.text,
                text_preview=extracted.text_preview,
                text_length=len(extracted.text),
                priority_score=priority_score,
                depth=depth,
                fetched_at=fetch_result.fetched_at,
            )
        )
        logger.info(
            "page crawled",
            extra={
                "event": "page_crawled",
                "url": fetch_result.final_url,
                "status_code": fetch_result.status_code,
                "priority_score": priority_score,
                "page_count": len(pages),
            },
        )

        for link in extract_links(fetch_result.html, fetch_result.final_url):
            try_enqueue(link, depth=depth + 1)

    stopped_reason = (
        STOPPED_PAGE_BUDGET_REACHED
        if queue and len(pages) >= max_pages
        else STOPPED_QUEUE_EXHAUSTED
    )

    duration_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "site crawl completed",
        extra={
            "event": "site_crawl_completed",
            "url": normalized_seed,
            "page_count": len(pages),
            "pages_discovered": len(visited),
            "pages_skipped_robots": pages_skipped_robots,
            "pages_skipped_excluded": pages_skipped_excluded,
            "pages_skipped_duplicate": pages_skipped_duplicate,
            "pages_skipped_prefix_cap": pages_skipped_prefix_cap,
            "fetch_errors": fetch_errors,
            "stopped_reason": stopped_reason,
            "duration_ms": duration_ms,
        },
    )

    return SiteCrawlResult(
        seed_url=normalized_seed,
        pages=pages,
        stats=SiteCrawlStats(
            pages_crawled=len(pages),
            pages_discovered=len(visited),
            pages_skipped_robots=pages_skipped_robots,
            pages_skipped_excluded=pages_skipped_excluded,
            pages_skipped_duplicate=pages_skipped_duplicate,
            pages_skipped_prefix_cap=pages_skipped_prefix_cap,
            fetch_errors=fetch_errors,
        ),
        stopped_reason=stopped_reason,
        completed_at=datetime.now(UTC),
    )


def _path_prefix(url: str) -> str:
    """Return the first path segment (e.g. '/referral-partners') used for the discovery cap."""
    path = urlparse(url).path or "/"
    segments = [segment for segment in path.split("/") if segment]
    return f"/{segments[0]}" if segments else "/"
