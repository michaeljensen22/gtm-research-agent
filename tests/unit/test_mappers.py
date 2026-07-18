from datetime import UTC, datetime

from gtm_research_agent.api.mappers import (
    to_analysis_job_response,
    to_analysis_job_status_response,
    to_icp_profile_response,
    to_site_crawl_job_response,
    to_site_crawl_job_status_response,
    to_site_crawl_response,
)
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    AnalysisJobRecord,
    CrawlJobRecord,
    CrawledPageRecord,
)
from gtm_research_agent.models.analysis import AnalysisReport, QualificationAssessment
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_QUEUE_EXHAUSTED,
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


def test_to_site_crawl_response_maps_empty_pages():
    completed_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[],
        stats=SiteCrawlStats(
            pages_crawled=0,
            pages_discovered=1,
            pages_skipped_robots=1,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=0,
            pages_skipped_prefix_cap=0,
            fetch_errors=0,
        ),
        stopped_reason=STOPPED_QUEUE_EXHAUSTED,
        completed_at=completed_at,
    )

    response = to_site_crawl_response(result)

    assert response.pages == []
    assert response.stats.pages_crawled == 0
    assert response.stats.pages_discovered == 1
    assert response.stats.pages_skipped_robots == 1
    assert response.stopped_reason == STOPPED_QUEUE_EXHAUSTED


def test_to_site_crawl_response_preserves_page_order():
    fetched_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 7, 12, 0, 1, tzinfo=UTC)
    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/",
                final_url="https://example.com/",
                status_code=200,
                title="Home",
                text="Home About Product Private",
                text_preview="Home",
                text_length=len("Home About Product Private"),
                priority_score=100,
                depth=0,
                fetched_at=fetched_at,
            ),
            CrawledPage(
                url="https://example.com/about",
                final_url="https://example.com/about",
                status_code=200,
                title="About",
                text="About Product About page content",
                text_preview="About",
                text_length=len("About Product About page content"),
                priority_score=50,
                depth=1,
                fetched_at=fetched_at,
            ),
        ],
        stats=SiteCrawlStats(
            pages_crawled=2,
            pages_discovered=4,
            pages_skipped_robots=0,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=0,
            pages_skipped_prefix_cap=0,
            fetch_errors=1,
        ),
        stopped_reason=STOPPED_QUEUE_EXHAUSTED,
        completed_at=completed_at,
    )

    response = to_site_crawl_response(result)

    assert [page.title for page in response.pages] == ["Home", "About"]
    assert response.pages[0].priority_score == 100
    assert response.stats.fetch_errors == 1
    assert response.pages[0].text is None
    assert "text" not in response.model_dump(exclude_none=True)["pages"][0]


def test_to_site_crawl_response_omits_full_text():
    fetched_at = datetime(2026, 7, 7, 12, 0, 0, tzinfo=UTC)
    long_text = "word " * 100
    result = SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/pricing",
                final_url="https://example.com/pricing",
                status_code=200,
                title="Pricing",
                text=long_text,
                text_preview=f"{long_text[:200]}...",
                text_length=len(long_text),
                priority_score=95,
                depth=1,
                fetched_at=fetched_at,
            )
        ],
        stats=SiteCrawlStats(
            pages_crawled=1,
            pages_discovered=1,
            pages_skipped_robots=0,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=0,
            pages_skipped_prefix_cap=0,
            fetch_errors=0,
        ),
        stopped_reason=STOPPED_QUEUE_EXHAUSTED,
        completed_at=fetched_at,
    )

    response = to_site_crawl_response(result)

    assert response.pages[0].text_preview.endswith("...")
    assert response.pages[0].text_length == len(long_text)
    assert response.pages[0].priority_score == 95
    assert response.pages[0].text is None
    assert "text" not in response.model_dump(exclude_none=True)["pages"][0]


def _sample_job(*, status: str = JOB_STATUS_QUEUED, stats: dict | None = None) -> CrawlJobRecord:
    return CrawlJobRecord(
        id="job-123",
        seed_url="https://example.com/",
        status=status,
        max_pages=30,
        stopped_reason=None,
        stats=stats,
        created_at=datetime(2026, 7, 10, 12, 0, tzinfo=UTC),
        completed_at=None,
    )


def _sample_page_record() -> CrawledPageRecord:
    return CrawledPageRecord(
        id=1,
        job_id="job-123",
        url="https://example.com/pricing",
        final_url="https://example.com/pricing",
        title="Pricing",
        text="Full pricing text stored in SQLite",
        text_preview="Full pricing...",
        text_length=33,
        priority_score=95,
        depth=1,
        status_code=200,
        fetched_at=datetime(2026, 7, 10, 12, 1, tzinfo=UTC),
    )


def test_to_site_crawl_job_response_maps_created_job():
    response = to_site_crawl_job_response("job-123", "https://example.com/")

    assert response.job_id == "job-123"
    assert response.status == "queued"
    assert response.seed_url == "https://example.com/"


def test_to_site_crawl_job_status_response_maps_running_job():
    response = to_site_crawl_job_status_response(_sample_job(status=JOB_STATUS_RUNNING))

    assert response.status == "running"
    assert response.max_pages == 30
    assert response.pages_crawled == 0
    assert response.pages is None
    assert response.stats is None
    assert response.detail is None


def test_to_site_crawl_job_status_response_maps_complete_job():
    completed_at = datetime(2026, 7, 10, 12, 5, tzinfo=UTC)
    job = CrawlJobRecord(
        id="job-123",
        seed_url="https://example.com/",
        status=JOB_STATUS_COMPLETE,
        max_pages=30,
        stopped_reason="page_budget_reached",
        stats={
            "pages_crawled": 2,
            "pages_discovered": 10,
            "pages_skipped_robots": 1,
            "pages_skipped_excluded": 2,
            "pages_skipped_duplicate": 1,
            "fetch_errors": 0,
        },
        created_at=datetime(2026, 7, 10, 12, 0, tzinfo=UTC),
        completed_at=completed_at,
    )

    response = to_site_crawl_job_status_response(job, pages=[_sample_page_record()])

    assert response.status == "complete"
    assert response.pages_crawled == 2
    assert response.stopped_reason == "page_budget_reached"
    assert response.stats is not None
    assert response.stats.pages_discovered == 10
    assert len(response.pages) == 1
    assert response.pages[0].title == "Pricing"
    assert response.pages[0].text is None
    assert "text" not in response.model_dump(exclude_none=True)["pages"][0]
    assert response.completed_at == completed_at


def test_to_site_crawl_job_status_response_maps_failed_job():
    completed_at = datetime(2026, 7, 10, 12, 2, tzinfo=UTC)
    job = CrawlJobRecord(
        id="job-123",
        seed_url="https://example.com/",
        status=JOB_STATUS_FAILED,
        max_pages=30,
        stopped_reason=None,
        stats={"error": "network partition"},
        created_at=datetime(2026, 7, 10, 12, 0, tzinfo=UTC),
        completed_at=completed_at,
    )

    response = to_site_crawl_job_status_response(job)

    assert response.status == "failed"
    assert response.detail == "network partition"
    assert response.pages is None
    assert response.stats is None
    assert response.completed_at == completed_at


def test_to_analysis_job_response_maps_created_job():
    response = to_analysis_job_response("analysis-123", "crawl-456")

    assert response.job_id == "analysis-123"
    assert response.status == "queued"
    assert response.crawl_job_id == "crawl-456"


def test_to_analysis_job_status_response_maps_complete_job():
    completed_at = datetime(2026, 7, 16, 20, 5, tzinfo=UTC)
    job = AnalysisJobRecord(
        id="analysis-123",
        crawl_job_id="crawl-456",
        status=JOB_STATUS_COMPLETE,
        report=AnalysisReport(
            company_summary="Summary",
            positioning="Positioning",
            icp="ICP",
            pain_points=["Pain A"],
        ),
        error_message=None,
        model="gpt-4o-mini",
        page_count=3,
        icp_profile_id=None,
        created_at=datetime(2026, 7, 16, 20, 0, tzinfo=UTC),
        completed_at=completed_at,
    )

    response = to_analysis_job_status_response(job)

    assert response.status == "complete"
    assert response.report is not None
    assert response.report.company_summary == "Summary"
    assert response.page_count == 3
    assert response.model == "gpt-4o-mini"
    assert response.completed_at == completed_at
    assert response.report_markdown is not None
    assert "# GTM research brief" in response.report_markdown
    assert "Summary" in response.report_markdown
    assert "Pages read" not in response.report_markdown


def test_to_analysis_job_status_response_maps_failed_job():
    completed_at = datetime(2026, 7, 16, 20, 2, tzinfo=UTC)
    job = AnalysisJobRecord(
        id="analysis-123",
        crawl_job_id="crawl-456",
        status=JOB_STATUS_FAILED,
        report=None,
        error_message="LLM request timed out",
        model=None,
        page_count=None,
        icp_profile_id=None,
        created_at=datetime(2026, 7, 16, 20, 0, tzinfo=UTC),
        completed_at=completed_at,
    )

    response = to_analysis_job_status_response(job)

    assert response.status == "failed"
    assert response.detail == "LLM request timed out"
    assert response.report is None
    assert response.report_markdown is None
    assert response.completed_at == completed_at


def test_to_analysis_job_status_response_includes_qualification_and_profile_id():
    job = AnalysisJobRecord(
        id="analysis-123",
        crawl_job_id="crawl-456",
        status=JOB_STATUS_COMPLETE,
        report=AnalysisReport(
            company_summary="Summary",
            positioning="Positioning",
            icp="ICP",
            pain_points=["Pain A"],
            qualification=QualificationAssessment(
                fit_rating="strong",
                fit_rationale="Clear ICP overlap.",
                matched_pain_points=["Pain A"],
                outreach_angles=["Angle 1"],
            ),
        ),
        error_message=None,
        model="muse-spark-1.1",
        page_count=3,
        icp_profile_id="icp-789",
        created_at=datetime(2026, 7, 16, 20, 0, tzinfo=UTC),
        completed_at=datetime(2026, 7, 16, 20, 5, tzinfo=UTC),
    )

    response = to_analysis_job_status_response(
        job,
        icp_name="Cognition (Devin) — AI software engineers",
    )

    assert response.icp_profile_id == "icp-789"
    assert response.report is not None
    assert response.report.qualification is not None
    assert response.report.qualification.fit_rating == "strong"
    assert response.report.qualification.outreach_angles == ["Angle 1"]
    assert response.report_markdown is not None
    assert "**ICP:** Cognition (Devin) — AI software engineers" in response.report_markdown


def test_to_analysis_job_status_response_omits_icp_line_without_name():
    job = AnalysisJobRecord(
        id="analysis-123",
        crawl_job_id="crawl-456",
        status=JOB_STATUS_COMPLETE,
        report=AnalysisReport(
            company_summary="Summary",
            positioning="Positioning",
            icp="ICP",
            pain_points=["Pain A"],
        ),
        error_message=None,
        model="gpt-4o-mini",
        page_count=3,
        icp_profile_id=None,
        created_at=datetime(2026, 7, 16, 20, 0, tzinfo=UTC),
        completed_at=datetime(2026, 7, 16, 20, 5, tzinfo=UTC),
    )

    response = to_analysis_job_status_response(job)

    assert response.report_markdown is not None
    assert "**ICP:**" not in response.report_markdown


def test_to_icp_profile_response_maps_all_fields():
    profile = ICPProfile(
        id="icp-1",
        name="Transcend privacy",
        offering="Privacy automation platform",
        target_industries=["SaaS", "Fintech"],
        target_company_size="mid-market",
        target_personas=["CISO"],
        pain_points_solved=["Manual DSAR"],
        disqualifiers=["No EU customers"],
        created_at=datetime(2026, 7, 16, 20, 0, tzinfo=UTC),
    )

    response = to_icp_profile_response(profile)

    assert response.id == "icp-1"
    assert response.name == "Transcend privacy"
    assert response.target_industries == ["SaaS", "Fintech"]
    assert response.disqualifiers == ["No EU customers"]
