import sqlite3
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import RobotsDisallowedError
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    CrawlJobRepository,
    init_connection,
)
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_PAGE_BUDGET_REACHED,
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)
from gtm_research_agent.services.jobs.crawl_job_runner import run_crawl_job


@pytest.fixture
def repository() -> CrawlJobRepository:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    repo = CrawlJobRepository(connection)
    yield repo
    repo.close()


def _sample_result() -> SiteCrawlResult:
    fetched_at = datetime(2026, 7, 10, 12, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 10, 12, 1, tzinfo=UTC)
    return SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/",
                final_url="https://example.com/",
                status_code=200,
                title="Home",
                text="Full homepage text for storage",
                text_preview="Full homepage...",
                text_length=31,
                priority_score=100,
                depth=0,
                fetched_at=fetched_at,
            ),
            CrawledPage(
                url="https://example.com/pricing",
                final_url="https://example.com/pricing",
                status_code=200,
                title="Pricing",
                text="Full pricing text for storage",
                text_preview="Full pricing...",
                text_length=29,
                priority_score=95,
                depth=1,
                fetched_at=fetched_at,
            ),
        ],
        stats=SiteCrawlStats(
            pages_crawled=2,
            pages_discovered=5,
            pages_skipped_robots=1,
            pages_skipped_excluded=1,
            pages_skipped_duplicate=1,
            pages_skipped_prefix_cap=0,
            fetch_errors=0,
        ),
        stopped_reason=STOPPED_PAGE_BUDGET_REACHED,
        completed_at=completed_at,
    )


def test_run_crawl_job_marks_job_complete_and_persists_pages(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=30)
    settings = Settings(max_depth_default=2)

    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_result(),
    ) as mock_crawl:
        run_crawl_job(job_id, settings=settings, repository=repository)

    mock_crawl.assert_called_once_with(
        seed_url="https://example.com/",
        max_pages=30,
        max_depth=2,
        settings=settings,
    )

    job, pages = repository.get_job_with_pages(job_id)
    assert job is not None
    assert job.status == JOB_STATUS_COMPLETE
    assert job.stopped_reason == STOPPED_PAGE_BUDGET_REACHED
    assert job.stats == {
        "pages_crawled": 2,
        "pages_discovered": 5,
        "pages_skipped_robots": 1,
        "pages_skipped_excluded": 1,
        "pages_skipped_duplicate": 1,
        "pages_skipped_prefix_cap": 0,
        "fetch_errors": 0,
    }
    assert job.completed_at is not None
    assert len(pages) == 2
    assert pages[0].final_url == "https://example.com/"
    assert pages[0].priority_score == 100
    assert pages[1].final_url == "https://example.com/pricing"
    assert pages[1].text == "Full pricing text for storage"
    assert pages[1].priority_score == 95


def test_run_crawl_job_leaves_queued_job_unchanged_when_job_missing(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=10)

    with patch("gtm_research_agent.services.jobs.crawl_job_runner.crawl_site") as mock_crawl:
        run_crawl_job("missing-job-id", repository=repository)

    mock_crawl.assert_not_called()

    job = repository.get_job(job_id)
    assert job is not None
    assert job.status == JOB_STATUS_QUEUED


def test_run_crawl_job_marks_job_failed_on_robots_disallowed(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/private/secret", max_pages=10)

    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        side_effect=RobotsDisallowedError(
            "Crawl disallowed by robots.txt: https://example.com/private/secret",
            url="https://example.com/private/secret",
        ),
    ):
        run_crawl_job(job_id, repository=repository)

    job = repository.get_job(job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert job.stats == {
        "error": "Crawl disallowed by robots.txt: https://example.com/private/secret",
    }
    assert job.completed_at is not None
    assert repository.list_pages_for_job(job_id) == []


def test_run_crawl_job_marks_job_failed_on_unexpected_error(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=10)

    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        side_effect=RuntimeError("network partition"),
    ):
        run_crawl_job(job_id, repository=repository)

    job = repository.get_job(job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert job.stats == {"error": "network partition"}
    assert repository.list_pages_for_job(job_id) == []
