from datetime import UTC, datetime
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from gtm_research_agent.db.repository import JOB_STATUS_COMPLETE
from gtm_research_agent.main import create_app
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_PAGE_BUDGET_REACHED,
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(
        "gtm_research_agent.services.crawler.url_safety.resolve_hostname",
        lambda _host: ["93.184.216.34"],
    )
    monkeypatch.setattr(
        "gtm_research_agent.services.crawler.robots.RobotsChecker._fetch_robots_txt",
        lambda _self, _origin: None,
    )
    with TestClient(create_app()) as test_client:
        yield test_client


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
                text="Welcome to our homepage with full extracted body text.",
                text_preview="Welcome...",
                text_length=100,
                priority_score=100,
                depth=0,
                fetched_at=fetched_at,
            ),
            CrawledPage(
                url="https://example.com/about",
                final_url="https://example.com/about",
                status_code=200,
                title="About",
                text="About us page with complete extracted content for storage.",
                text_preview="About us...",
                text_length=80,
                priority_score=50,
                depth=1,
                fetched_at=fetched_at,
            ),
        ],
        stats=SiteCrawlStats(
            pages_crawled=2,
            pages_discovered=3,
            pages_skipped_robots=1,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=2,
            pages_skipped_prefix_cap=0,
            fetch_errors=fetch_errors,
        ),
        stopped_reason=STOPPED_PAGE_BUDGET_REACHED,
        completed_at=completed_at,
    )


def test_crawl_site_valid_url_returns_202_and_job_id(client):
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3, "max_depth": 1},
        )

    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "queued"
    assert data["seed_url"] == "https://example.com/"
    assert data["job_id"]


def test_crawl_site_post_and_get_complete_job_flow(client):
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        post_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )
        job_id = post_response.json()["job_id"]
        get_response = client.get(f"/research/crawl/site/{job_id}")

    assert get_response.status_code == 200
    data = get_response.json()
    assert data["status"] == JOB_STATUS_COMPLETE
    assert data["seed_url"] == "https://example.com/"
    assert data["pages_crawled"] == 2
    assert data["stopped_reason"] == STOPPED_PAGE_BUDGET_REACHED
    assert len(data["pages"]) == 2
    assert data["pages"][0]["title"] in {"Home", "About"}
    assert data["stats"]["pages_skipped_robots"] == 1


def test_crawl_site_schedules_background_job_with_limits(client):
    with patch(
        "gtm_research_agent.api.routes.research.run_crawl_job",
    ) as mock_run_job:
        response = client.post("/research/crawl/site", json={"url": "https://example.com"})

    assert response.status_code == 202
    mock_run_job.assert_called_once()
    assert mock_run_job.call_args.args[0] == response.json()["job_id"]
    assert mock_run_job.call_args.kwargs["max_depth"] == 2


def test_crawl_site_passes_explicit_max_depth_zero(client):
    with patch(
        "gtm_research_agent.api.routes.research.run_crawl_job",
    ) as mock_run_job:
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_depth": 0},
        )

    assert response.status_code == 202
    assert mock_run_job.call_args.kwargs["max_depth"] == 0


def test_get_crawl_job_returns_404_for_missing_job(client):
    response = client.get("/research/crawl/site/missing-job-id")

    assert response.status_code == 404
    data = response.json()
    assert data["detail"] == "Crawl job not found: missing-job-id"
    assert data["job_id"] == "missing-job-id"


def test_crawl_site_invalid_url_returns_422(client):
    response = client.post("/research/crawl/site", json={"url": "not-a-url"})

    assert response.status_code == 422


def test_crawl_site_private_seed_returns_422(client):
    response = client.post(
        "/research/crawl/site",
        json={"url": "http://127.0.0.1/admin"},
    )

    assert response.status_code == 422
    assert "non-public" in response.json()["detail"]


def test_crawl_site_rejects_invalid_max_pages(client):
    response = client.post(
        "/research/crawl/site",
        json={"url": "https://example.com", "max_pages": 0},
    )

    assert response.status_code == 422


def test_crawl_site_rejects_negative_max_depth(client):
    response = client.post(
        "/research/crawl/site",
        json={"url": "https://example.com", "max_depth": -1},
    )

    assert response.status_code == 422


def test_crawl_site_robots_disallowed_returns_403(client):
    with patch(
        "gtm_research_agent.api.routes.research.RobotsChecker.can_fetch",
        return_value=False,
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com/private/secret"},
        )

    assert response.status_code == 403
    data = response.json()
    assert "robots.txt" in data["detail"]
    assert data["url"] == "https://example.com/private/secret"


def test_crawl_site_failed_job_returns_detail_on_poll(client):
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        side_effect=RuntimeError("network partition"),
    ):
        post_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 5},
        )
        job_id = post_response.json()["job_id"]
        get_response = client.get(f"/research/crawl/site/{job_id}")

    assert get_response.status_code == 200
    data = get_response.json()
    assert data["status"] == "failed"
    assert data["detail"] == "network partition"
    assert data.get("pages") is None


def test_get_crawl_job_can_include_full_text(client):
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        post_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )
        job_id = post_response.json()["job_id"]
        preview_response = client.get(f"/research/crawl/site/{job_id}")
        full_text_response = client.get(
            f"/research/crawl/site/{job_id}",
            params={"include_full_text": True},
        )

    preview_page = preview_response.json()["pages"][0]
    full_text_page = full_text_response.json()["pages"][0]

    assert "text" not in preview_page
    assert full_text_page["text"] == "Welcome to our homepage with full extracted body text."
    assert len(full_text_page["text"]) > len(full_text_page["text_preview"])


def test_crawl_job_lifecycle_emits_structured_log_events(client, caplog):
    caplog.set_level(logging.INFO)

    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        post_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )
        job_id = post_response.json()["job_id"]
        client.get(f"/research/crawl/site/{job_id}")

    events = [getattr(record, "event", None) for record in caplog.records]
    assert "site_crawl_job_queued" in events
    assert "crawl_job_started" in events
    assert "crawl_job_completed" in events

