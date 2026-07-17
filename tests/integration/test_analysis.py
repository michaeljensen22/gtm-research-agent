from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from gtm_research_agent.db.repository import JOB_STATUS_COMPLETE
from gtm_research_agent.main import create_app
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_PAGE_BUDGET_REACHED,
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("LLM_PROVIDER", "meta")
    monkeypatch.setenv("MODEL_API_KEY", "test-key")
    with TestClient(create_app()) as test_client:
        yield test_client


def _sample_crawl_result() -> SiteCrawlResult:
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 16, 20, 1, tzinfo=UTC)
    return SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/pricing",
                final_url="https://example.com/pricing",
                status_code=200,
                title="Pricing",
                text="Plans for mid-market SaaS teams with full extracted text.",
                text_preview="Plans...",
                text_length=55,
                priority_score=95,
                depth=1,
                fetched_at=fetched_at,
            )
        ],
        stats=SiteCrawlStats(
            pages_crawled=1,
            pages_discovered=2,
            pages_skipped_robots=0,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=0,
            fetch_errors=0,
        ),
        stopped_reason=STOPPED_PAGE_BUDGET_REACHED,
        completed_at=completed_at,
    )


def _complete_crawl_job(client: TestClient) -> str:
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )

    assert response.status_code == 202
    return response.json()["job_id"]


def test_analyze_crawl_job_returns_202_and_job_id(client):
    crawl_job_id = _complete_crawl_job(client)
    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research"],
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=report,
    ):
        response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "queued"
    assert data["crawl_job_id"] == crawl_job_id
    assert "job_id" in data


def test_get_analysis_job_status_returns_complete_report(client):
    crawl_job_id = _complete_crawl_job(client)
    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research"],
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=report,
    ):
        create_response = client.post(f"/research/analyze/{crawl_job_id}")

    analysis_job_id = create_response.json()["job_id"]
    status_response = client.get(f"/research/analyze/{analysis_job_id}")

    assert status_response.status_code == 200
    data = status_response.json()
    assert data["status"] == JOB_STATUS_COMPLETE
    assert data["report"]["company_summary"] == "Acme automates GTM workflows."
    assert data["page_count"] == 1
    assert data["model"] == "muse-spark-1.1"


def test_analyze_missing_crawl_job_returns_404(client):
    response = client.post("/research/analyze/missing-crawl-job")

    assert response.status_code == 404
    assert response.json()["job_id"] == "missing-crawl-job"


def test_analyze_incomplete_crawl_job_returns_409(client):
    with patch("gtm_research_agent.api.routes.research.run_crawl_job"):
        create_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )

    crawl_job_id = create_response.json()["job_id"]
    response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 409
    assert response.json()["status"] == "queued"


def test_analyze_without_llm_api_key_returns_503(client, monkeypatch):
    monkeypatch.delenv("MODEL_API_KEY", raising=False)

    crawl_job_id = _complete_crawl_job(client)

    response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 503
    assert "MODEL_API_KEY" in response.json()["detail"]


def test_get_missing_analysis_job_returns_404(client):
    response = client.get("/research/analyze/missing-analysis-job")

    assert response.status_code == 404
    assert response.json()["job_id"] == "missing-analysis-job"
