import json
import sqlite3
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from gtm_research_agent.core.config import ANALYSIS_MODE_SINGLE_SHOT, Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    AnalysisJobRepository,
    CrawlJobRepository,
    CrawledPageRecord,
    init_connection,
)
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.services.jobs.analysis_job_runner import run_analysis_job


@pytest.fixture
def repositories() -> tuple[CrawlJobRepository, AnalysisJobRepository]:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    crawl_repo = CrawlJobRepository(connection)
    analysis_repo = AnalysisJobRepository(connection)
    yield crawl_repo, analysis_repo
    analysis_repo.close()


def _insert_complete_crawl_with_pages(crawl_repo: CrawlJobRepository) -> str:
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    crawl_repo.insert_pages(
        crawl_job_id,
        [
            CrawledPageRecord(
                id=None,
                job_id=crawl_job_id,
                url="https://example.com/pricing",
                final_url="https://example.com/pricing",
                title="Pricing",
                text=(
                    "Acme pricing plans for mid-market SaaS teams who need automated GTM "
                    "research. Every tier includes account discovery, ICP scoring, and CRM "
                    "sync. Startup, Growth, and Enterprise plans offer transparent monthly "
                    "and annual billing with no hidden fees."
                ),
                text_preview="Acme pricing plans for mid-market SaaS teams...",
                text_length=250,
                priority_score=95,
                depth=1,
                status_code=200,
                fetched_at=fetched_at,
            )
        ],
    )
    crawl_repo.update_job(
        crawl_job_id,
        status=JOB_STATUS_COMPLETE,
        stopped_reason="page_budget_reached",
        stats={"pages_crawled": 1},
        completed_at=fetched_at,
    )
    return crawl_job_id


def test_run_analysis_job_marks_job_complete_and_persists_report(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = _insert_complete_crawl_with_pages(crawl_repo)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_model="muse-spark-1.1",
        analysis_mode=ANALYSIS_MODE_SINGLE_SHOT,
    )
    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research"],
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=report,
    ) as mock_analyze:
        run_analysis_job(
            analysis_job_id,
            settings=settings,
            analysis_repository=analysis_repo,
            crawl_repository=crawl_repo,
        )

    mock_analyze.assert_called_once()
    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_COMPLETE
    assert job.report == report
    assert job.model == "muse-spark-1.1"
    assert job.page_count == 1
    assert job.completed_at is not None


def test_run_analysis_job_fails_when_all_pages_below_min_length(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    crawl_repo.insert_pages(
        crawl_job_id,
        [
            CrawledPageRecord(
                id=None,
                job_id=crawl_job_id,
                url="https://example.com/",
                final_url="https://example.com/",
                title="Home",
                text="Login Sign up",
                text_preview="Login Sign up",
                text_length=13,
                priority_score=100,
                depth=0,
                status_code=200,
                fetched_at=fetched_at,
            )
        ],
    )
    crawl_repo.update_job(
        crawl_job_id,
        status=JOB_STATUS_COMPLETE,
        stopped_reason="queue_exhausted",
        stats={"pages_crawled": 1},
        completed_at=fetched_at,
    )
    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    # With no external research tools, a thin crawl leaves no evidence to work with.
    run_analysis_job(
        analysis_job_id,
        settings=Settings(
            llm_provider="meta",
            meta_model_api_key="test-key",
            min_page_text_length=200,
            enable_web_search=False,
            enable_fetch_url=False,
            enable_job_boards=False,
            enable_sec_edgar=False,
        ),
        analysis_repository=analysis_repo,
        crawl_repository=crawl_repo,
    )

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert "No crawled pages with usable text" in (job.error_message or "")


def test_run_analysis_job_proceeds_on_thin_crawl_when_web_tools_enabled(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    # Crawl is now one tool among several: with web_search/fetch_url enabled the
    # agentic loop runs even when no crawled page survives the min-text filter.
    from gtm_research_agent.services.analysis.agentic_analyzer import AgenticAnalysisResult

    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    crawl_repo.insert_pages(
        crawl_job_id,
        [
            CrawledPageRecord(
                id=None,
                job_id=crawl_job_id,
                url="https://example.com/",
                final_url="https://example.com/",
                title="Home",
                text="Login Sign up",
                text_preview="Login Sign up",
                text_length=13,
                priority_score=100,
                depth=0,
                status_code=200,
                fetched_at=fetched_at,
            )
        ],
    )
    crawl_repo.update_job(
        crawl_job_id,
        status=JOB_STATUS_COMPLETE,
        stopped_reason="queue_exhausted",
        stats={"pages_crawled": 1},
        completed_at=fetched_at,
    )
    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Automation for RevOps.",
        icp="Mid-market B2B SaaS.",
        pain_points=["Manual research"],
    )
    agentic_result = AgenticAnalysisResult(
        report=report,
        pages_read=0,
        iterations=3,
        tool_calls=3,
        stop_reason="completed",
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages_agentic",
        return_value=agentic_result,
    ) as mock_agentic:
        run_analysis_job(
            analysis_job_id,
            settings=Settings(
                llm_provider="meta",
                meta_model_api_key="test-key",
                min_page_text_length=200,
                enable_web_search=True,
                enable_fetch_url=True,
            ),
            analysis_repository=analysis_repo,
            crawl_repository=crawl_repo,
        )

    # Ran the agentic loop with an empty page set instead of hard-failing.
    mock_agentic.assert_called_once()
    assert mock_agentic.call_args.args[0] == []
    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_COMPLETE
    assert job.report == report


def test_run_analysis_job_marks_job_failed_when_crawl_job_missing(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    _, analysis_repo = repositories
    analysis_job_id = analysis_repo.create_job("missing-crawl-job")

    run_analysis_job(
        analysis_job_id,
        settings=Settings(llm_provider="meta", meta_model_api_key="test-key"),
        analysis_repository=analysis_repo,
        crawl_repository=repositories[0],
    )

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert "Crawl job not found" in (job.error_message or "")


def test_run_analysis_job_marks_job_failed_when_crawl_job_not_complete(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = crawl_repo.create_job("https://example.com/", max_pages=10)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    run_analysis_job(
        analysis_job_id,
        settings=Settings(llm_provider="meta", meta_model_api_key="test-key"),
        analysis_repository=analysis_repo,
        crawl_repository=crawl_repo,
    )

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert "not ready for analysis" in (job.error_message or "")


def test_run_analysis_job_marks_job_failed_on_llm_error(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = _insert_complete_crawl_with_pages(crawl_repo)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        side_effect=LLMError("LLM request timed out"),
    ):
        run_analysis_job(
            analysis_job_id,
            settings=Settings(
                llm_provider="meta",
                meta_model_api_key="test-key",
                analysis_mode=ANALYSIS_MODE_SINGLE_SHOT,
            ),
            analysis_repository=analysis_repo,
            crawl_repository=crawl_repo,
        )

    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_FAILED
    assert job.error_message == "LLM request timed out"


def test_run_analysis_job_leaves_queued_job_unchanged_when_job_missing(
    repositories: tuple[CrawlJobRepository, AnalysisJobRepository],
):
    crawl_repo, analysis_repo = repositories
    crawl_job_id = _insert_complete_crawl_with_pages(crawl_repo)
    analysis_job_id = analysis_repo.create_job(crawl_job_id)

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=AnalysisReport(
            company_summary="Summary",
            positioning="Positioning",
            icp="ICP",
            pain_points=["Pain"],
        ),
    ) as mock_analyze, patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.ICPProfileRepository.from_path"
    ) as mock_icp_from_path:
        run_analysis_job(
            "missing-analysis-job",
            settings=Settings(llm_provider="meta", meta_model_api_key="test-key"),
            analysis_repository=analysis_repo,
            crawl_repository=crawl_repo,
        )

    mock_analyze.assert_not_called()
    mock_icp_from_path.assert_not_called()
    job = analysis_repo.get_job(analysis_job_id)
    assert job is not None
    assert job.status == JOB_STATUS_QUEUED
