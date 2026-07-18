import sqlite3
from datetime import UTC, datetime

import pytest

from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    AnalysisJobRepository,
    CrawlJobRepository,
    init_connection,
)
from gtm_research_agent.models.analysis import AnalysisReport, QualificationAssessment


@pytest.fixture
def repositories() -> tuple[CrawlJobRepository, AnalysisJobRepository]:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    crawl_repo = CrawlJobRepository(connection)
    analysis_repo = AnalysisJobRepository(connection)
    yield crawl_repo, analysis_repo
    analysis_repo.close()


def test_create_analysis_job_persists_queued_job(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)

    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    job = analysis_repo.get_job(analysis_job_id)

    assert job is not None
    assert job.id == analysis_job_id
    assert job.crawl_job_id == crawl_job_id
    assert job.status == JOB_STATUS_QUEUED
    assert job.report is None
    assert job.error_message is None
    assert job.model is None
    assert job.page_count is None
    assert job.completed_at is None
    assert job.created_at.tzinfo is not None


def test_get_analysis_job_returns_none_for_missing_id(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    _, analysis_repo = repositories

    assert analysis_repo.get_job("missing-job-id") is None


def test_update_analysis_job_persists_report_and_metadata(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)
    completed_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    report = AnalysisReport(
        company_summary="Acme builds workflow automation for mid-market SaaS teams.",
        positioning="The fastest way for RevOps teams to automate GTM workflows.",
        icp="Mid-market B2B SaaS companies with 50-500 employees and a dedicated RevOps function.",
        pain_points=[
            "Manual handoffs between sales and marketing",
            "Limited visibility into account research",
        ],
    )

    analysis_repo.update_job(analysis_job_id, status=JOB_STATUS_RUNNING)
    analysis_repo.update_job(
        analysis_job_id,
        status=JOB_STATUS_COMPLETE,
        report=report,
        model="gpt-4o-mini",
        page_count=8,
        completed_at=completed_at,
    )

    job = analysis_repo.get_job(analysis_job_id)

    assert job is not None
    assert job.status == JOB_STATUS_COMPLETE
    assert job.model == "gpt-4o-mini"
    assert job.page_count == 8
    assert job.completed_at == completed_at
    assert job.report == report


def test_create_analysis_job_persists_icp_profile_id(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)

    analysis_job_id = analysis_repo.create_job(crawl_job_id, icp_profile_id="icp-123")

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.icp_profile_id == "icp-123"


def test_create_analysis_job_defaults_icp_profile_id_to_none(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)

    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.icp_profile_id is None


def test_update_analysis_job_round_trips_qualification(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)
    report = AnalysisReport(
        company_summary="Acme builds workflow automation.",
        positioning="Fastest automation for RevOps.",
        icp="Mid-market B2B SaaS.",
        pain_points=["Manual handoffs"],
        qualification=QualificationAssessment(
            fit_rating="strong",
            fit_rationale="They run RevOps and mention manual handoffs.",
            matched_pain_points=["Manual handoffs"],
            outreach_angles=["Lead with the handoff automation story"],
        ),
    )

    analysis_repo.update_job(
        analysis_job_id,
        status=JOB_STATUS_COMPLETE,
        report=report,
    )

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.report == report
    assert job.report.qualification is not None
    assert job.report.qualification.fit_rating == "strong"


def test_update_analysis_job_persists_failure(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)
    completed_at = datetime(2026, 7, 16, 20, 5, tzinfo=UTC)

    analysis_repo.update_job(
        analysis_job_id,
        status=JOB_STATUS_FAILED,
        error_message="LLM request timed out",
        completed_at=completed_at,
    )

    job = analysis_repo.get_job(analysis_job_id)

    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert job.error_message == "LLM request timed out"
    assert job.report is None
    assert job.completed_at == completed_at
