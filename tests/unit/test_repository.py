import sqlite3
from datetime import UTC, datetime

import pytest

from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    CrawlJobRepository,
    CrawledPageRecord,
    init_connection,
    init_database,
)


@pytest.fixture
def repository() -> CrawlJobRepository:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    repo = CrawlJobRepository(connection)
    yield repo
    repo.close()


def test_init_database_creates_tables(tmp_path):
    db_path = tmp_path / "nested" / "gtm_research.db"

    init_database(str(db_path))

    connection = sqlite3.connect(db_path)
    tables = {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    connection.close()

    assert db_path.exists()
    assert {"crawl_jobs", "crawled_pages", "analysis_jobs"}.issubset(tables)


def test_create_job_persists_queued_job(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=30)

    job = repository.get_job(job_id)

    assert job is not None
    assert job.id == job_id
    assert job.seed_url == "https://example.com/"
    assert job.status == JOB_STATUS_QUEUED
    assert job.max_pages == 30
    assert job.stopped_reason is None
    assert job.stats is None
    assert job.completed_at is None
    assert job.created_at.tzinfo is not None


def test_get_job_returns_none_for_missing_id(repository: CrawlJobRepository):
    assert repository.get_job("missing-job-id") is None


def test_update_job_persists_status_and_metadata(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=10)
    completed_at = datetime(2026, 7, 10, 12, 0, tzinfo=UTC)
    stats = {
        "pages_crawled": 10,
        "pages_discovered": 42,
        "pages_skipped_robots": 1,
        "pages_skipped_excluded": 2,
        "fetch_errors": 0,
    }

    repository.update_job(
        job_id,
        status=JOB_STATUS_RUNNING,
    )
    repository.update_job(
        job_id,
        status=JOB_STATUS_COMPLETE,
        stopped_reason="page_budget_reached",
        stats=stats,
        completed_at=completed_at,
    )

    job = repository.get_job(job_id)

    assert job is not None
    assert job.status == JOB_STATUS_COMPLETE
    assert job.stopped_reason == "page_budget_reached"
    assert job.stats == stats
    assert job.completed_at == completed_at


def test_insert_pages_and_list_pages_for_job(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=2)
    fetched_at = datetime(2026, 7, 10, 12, 30, tzinfo=UTC)
    pages = [
        CrawledPageRecord(
            id=None,
            job_id=job_id,
            url="https://example.com/blog",
            final_url="https://example.com/blog",
            title="Blog",
            text="Full blog text",
            text_preview="Blog preview",
            text_length=15,
            priority_score=20,
            depth=1,
            status_code=200,
            fetched_at=fetched_at,
        ),
        CrawledPageRecord(
            id=None,
            job_id=job_id,
            url="https://example.com/pricing",
            final_url="https://example.com/pricing",
            title="Pricing",
            text="Full pricing text",
            text_preview="Pricing preview",
            text_length=18,
            priority_score=95,
            depth=1,
            status_code=200,
            fetched_at=fetched_at,
        ),
    ]

    repository.insert_pages(job_id, pages)
    stored_pages = repository.list_pages_for_job(job_id)

    assert len(stored_pages) == 2
    assert stored_pages[0].url == "https://example.com/pricing"
    assert stored_pages[0].priority_score == 95
    assert stored_pages[0].text == "Full pricing text"
    assert stored_pages[1].url == "https://example.com/blog"


def test_get_job_with_pages_returns_job_and_ordered_pages(repository: CrawlJobRepository):
    job_id = repository.create_job("https://example.com/", max_pages=1)
    fetched_at = datetime(2026, 7, 10, 12, 30, tzinfo=UTC)
    repository.insert_pages(
        job_id,
        [
            CrawledPageRecord(
                id=None,
                job_id=job_id,
                url="https://example.com/",
                final_url="https://example.com/",
                title="Home",
                text="Homepage text",
                text_preview="Home preview",
                text_length=13,
                priority_score=100,
                depth=0,
                status_code=200,
                fetched_at=fetched_at,
            )
        ],
    )

    result = repository.get_job_with_pages(job_id)

    assert result is not None
    job, pages = result
    assert job.id == job_id
    assert len(pages) == 1
    assert pages[0].title == "Home"


def test_repository_persists_full_text_from_crawl_page(repository: CrawlJobRepository):
    from datetime import UTC, datetime

    from gtm_research_agent.services.crawler.site_crawler import CrawledPage

    job_id = repository.create_job("https://example.com/", max_pages=1)
    full_text = "Pricing details " * 50
    page = CrawledPage(
        url="https://example.com/pricing",
        final_url="https://example.com/pricing",
        status_code=200,
        title="Pricing",
        text=full_text,
        text_preview=f"{full_text[:200]}...",
        text_length=len(full_text),
        priority_score=95,
        depth=1,
        fetched_at=datetime(2026, 7, 10, 12, 30, tzinfo=UTC),
    )

    repository.insert_pages(
        job_id,
        [
            CrawledPageRecord(
                id=None,
                job_id=job_id,
                url=page.url,
                final_url=page.final_url,
                title=page.title,
                text=page.text,
                text_preview=page.text_preview,
                text_length=page.text_length,
                priority_score=95,
                depth=page.depth,
                status_code=page.status_code,
                fetched_at=page.fetched_at,
            )
        ],
    )

    stored = repository.list_pages_for_job(job_id)[0]

    assert stored.text == full_text
    assert stored.text_preview.endswith("...")
    assert len(stored.text) > len(stored.text_preview)


def test_get_job_with_pages_returns_none_for_missing_job(repository: CrawlJobRepository):
    assert repository.get_job_with_pages("missing-job-id") is None
