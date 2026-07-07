import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError, RobotsDisallowedError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.services.crawler.extractor import extract_page_content
from gtm_research_agent.services.crawler.fetcher import fetch_url
from gtm_research_agent.services.crawler.link_extractor import extract_links, normalize_url
from gtm_research_agent.services.crawler.robots import RobotsChecker

logger = get_logger(__name__)


@dataclass(frozen=True)
class CrawledPage:
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    depth: int
    fetched_at: datetime


@dataclass(frozen=True)
class SiteCrawlStats:
    pages_crawled: int
    pages_skipped_robots: int
    pages_skipped_duplicate: int
    fetch_errors: int


@dataclass(frozen=True)
class SiteCrawlResult:
    seed_url: str
    pages: list[CrawledPage]
    stats: SiteCrawlStats
    completed_at: datetime


def crawl_site(
    seed_url: str,
    max_pages: int,
    max_depth: int,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> SiteCrawlResult:
    settings = settings or Settings()
    max_pages = min(max_pages, settings.max_pages_limit)

    robots = RobotsChecker(settings=settings, client=client)
    normalized_seed = normalize_url(seed_url)

    if not robots.can_fetch(normalized_seed):
        raise RobotsDisallowedError(
            f"Crawl disallowed by robots.txt: {normalized_seed}",
            url=normalized_seed,
        )

    started_at = time.perf_counter()
    queue: deque[tuple[str, int]] = deque([(normalized_seed, 0)])
    visited: set[str] = {normalized_seed}
    pages: list[CrawledPage] = []
    pages_skipped_robots = 0
    pages_skipped_duplicate = 0
    fetch_errors = 0

    while queue and len(pages) < max_pages:
        url, depth = queue.popleft()

        try:
            fetch_result = fetch_url(url, settings=settings, client=client)
            extracted = extract_page_content(fetch_result.html)
        except (FetchError, PageTooLargeError) as exc:
            fetch_errors += 1
            logger.warning(
                "page fetch failed",
                extra={"event": "page_fetch_error", "url": url, "error": str(exc)},
            )
            continue

        pages.append(
            CrawledPage(
                url=fetch_result.url,
                final_url=fetch_result.final_url,
                status_code=fetch_result.status_code,
                title=extracted.title,
                text_preview=extracted.text_preview,
                text_length=len(extracted.text),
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
                "page_count": len(pages),
            },
        )

        if depth >= max_depth:
            continue

        for link in extract_links(fetch_result.html, fetch_result.final_url):
            if link in visited:
                pages_skipped_duplicate += 1
                continue

            visited.add(link)

            if not robots.can_fetch(link):
                pages_skipped_robots += 1
                logger.info(
                    "link skipped by robots.txt",
                    extra={"event": "page_skipped_robots", "url": link},
                )
                continue

            queue.append((link, depth + 1))

    duration_ms = int((time.perf_counter() - started_at) * 1000)
    logger.info(
        "site crawl completed",
        extra={
            "event": "site_crawl_completed",
            "url": normalized_seed,
            "page_count": len(pages),
            "duration_ms": duration_ms,
        },
    )

    return SiteCrawlResult(
        seed_url=normalized_seed,
        pages=pages,
        stats=SiteCrawlStats(
            pages_crawled=len(pages),
            pages_skipped_robots=pages_skipped_robots,
            pages_skipped_duplicate=pages_skipped_duplicate,
            fetch_errors=fetch_errors,
        ),
        completed_at=datetime.now(UTC),
    )
