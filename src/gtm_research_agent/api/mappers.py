from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    AnalysisJobRecord,
    CrawlJobRecord,
    CrawledPageRecord,
)
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.models.responses import (
    AnalysisJobResponse,
    AnalysisJobStatusResponse,
    AnalysisReportResponse,
    CrawledPageResponse,
    SiteCrawlJobResponse,
    SiteCrawlJobStatusResponse,
    SiteCrawlResponse,
    SiteCrawlStatsResponse,
)
from gtm_research_agent.services.crawler.site_crawler import SiteCrawlResult


def to_site_crawl_response(result: SiteCrawlResult) -> SiteCrawlResponse:
    return SiteCrawlResponse(
        seed_url=result.seed_url,
        pages=[_crawled_page_to_response(page) for page in result.pages],
        stats=_stats_to_response(result.stats),
        stopped_reason=result.stopped_reason,
        completed_at=result.completed_at,
    )


def to_site_crawl_job_response(job_id: str, seed_url: str) -> SiteCrawlJobResponse:
    return SiteCrawlJobResponse(
        job_id=job_id,
        seed_url=seed_url,
    )


def to_site_crawl_job_status_response(
    job: CrawlJobRecord,
    pages: list[CrawledPageRecord] | None = None,
    *,
    include_full_text: bool = False,
) -> SiteCrawlJobStatusResponse:
    pages = pages or []
    response = SiteCrawlJobStatusResponse(
        job_id=job.id,
        status=job.status,
        seed_url=job.seed_url,
        max_pages=job.max_pages,
        pages_crawled=_pages_crawled_for_job(job, pages),
    )

    if job.status == JOB_STATUS_FAILED:
        return response.model_copy(
            update={
                "detail": _failed_job_detail(job),
                "completed_at": job.completed_at,
            }
        )

    if job.status == JOB_STATUS_COMPLETE:
        return response.model_copy(
            update={
                "stopped_reason": job.stopped_reason,
                "stats": _stats_dict_to_response(job.stats),
                "pages": [
                    _page_record_to_response(page, include_full_text=include_full_text)
                    for page in pages
                ],
                "completed_at": job.completed_at,
            }
        )

    return response


def _crawled_page_to_response(page, *, include_full_text: bool = False) -> CrawledPageResponse:
    return CrawledPageResponse(
        url=page.url,
        final_url=page.final_url,
        status_code=page.status_code,
        title=page.title,
        text_preview=page.text_preview,
        text_length=page.text_length,
        text=page.text if include_full_text else None,
        priority_score=page.priority_score,
        depth=page.depth,
        fetched_at=page.fetched_at,
    )


def _page_record_to_response(
    page: CrawledPageRecord,
    *,
    include_full_text: bool = False,
) -> CrawledPageResponse:
    return _crawled_page_to_response(page, include_full_text=include_full_text)


def _stats_to_response(stats) -> SiteCrawlStatsResponse:
    return SiteCrawlStatsResponse(
        pages_crawled=stats.pages_crawled,
        pages_discovered=stats.pages_discovered,
        pages_skipped_robots=stats.pages_skipped_robots,
        pages_skipped_excluded=stats.pages_skipped_excluded,
        pages_skipped_duplicate=stats.pages_skipped_duplicate,
        fetch_errors=stats.fetch_errors,
    )


def _stats_dict_to_response(stats: dict | None) -> SiteCrawlStatsResponse | None:
    if stats is None or "error" in stats:
        return None

    return SiteCrawlStatsResponse(
        pages_crawled=stats["pages_crawled"],
        pages_discovered=stats["pages_discovered"],
        pages_skipped_robots=stats["pages_skipped_robots"],
        pages_skipped_excluded=stats["pages_skipped_excluded"],
        pages_skipped_duplicate=stats["pages_skipped_duplicate"],
        fetch_errors=stats["fetch_errors"],
    )


def _pages_crawled_for_job(job: CrawlJobRecord, pages: list[CrawledPageRecord]) -> int:
    if job.status == JOB_STATUS_COMPLETE and job.stats is not None:
        return job.stats.get("pages_crawled", len(pages))

    return len(pages)


def _failed_job_detail(job: CrawlJobRecord) -> str:
    if job.stats and "error" in job.stats:
        return str(job.stats["error"])
    return "Crawl job failed"


def to_analysis_job_response(job_id: str, crawl_job_id: str) -> AnalysisJobResponse:
    return AnalysisJobResponse(
        job_id=job_id,
        crawl_job_id=crawl_job_id,
    )


def to_analysis_job_status_response(job: AnalysisJobRecord) -> AnalysisJobStatusResponse:
    response = AnalysisJobStatusResponse(
        job_id=job.id,
        status=job.status,
        crawl_job_id=job.crawl_job_id,
    )

    if job.status == JOB_STATUS_FAILED:
        return response.model_copy(
            update={
                "detail": job.error_message or "Analysis job failed",
                "completed_at": job.completed_at,
            }
        )

    if job.status == JOB_STATUS_COMPLETE and job.report is not None:
        return response.model_copy(
            update={
                "report": _analysis_report_to_response(job.report),
                "model": job.model,
                "page_count": job.page_count,
                "completed_at": job.completed_at,
            }
        )

    return response


def _analysis_report_to_response(report: AnalysisReport) -> AnalysisReportResponse:
    return AnalysisReportResponse(
        company_summary=report.company_summary,
        positioning=report.positioning,
        icp=report.icp,
        pain_points=report.pain_points,
    )
