from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    AnalysisJobRecord,
    CrawlJobRecord,
    CrawledPageRecord,
    ProspectingJobRecord,
)
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.models.prospecting import ProspectingReport
from gtm_research_agent.models.responses import (
    AnalysisJobResponse,
    AnalysisJobStatusResponse,
    AnalysisReportResponse,
    CrawledPageResponse,
    EvidenceCitationResponse,
    ICPProfileResponse,
    ProspectingJobResponse,
    ProspectingJobStatusResponse,
    ProspectingReportResponse,
    ProspectPersonResponse,
    QualificationResponse,
    SiteCrawlJobResponse,
    SiteCrawlJobStatusResponse,
    SiteCrawlResponse,
    SiteCrawlStatsResponse,
    TargetPersonaResponse,
)
from gtm_research_agent.services.analysis.report_markdown import (
    format_prospecting_markdown,
    format_report_markdown,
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
        pages_skipped_prefix_cap=stats.pages_skipped_prefix_cap,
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
        pages_skipped_prefix_cap=stats.get("pages_skipped_prefix_cap", 0),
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


def to_analysis_job_response(
    job_id: str,
    crawl_job_id: str,
    *,
    icp_profile_id: str | None = None,
) -> AnalysisJobResponse:
    return AnalysisJobResponse(
        job_id=job_id,
        crawl_job_id=crawl_job_id,
        icp_profile_id=icp_profile_id,
    )


def to_analysis_job_status_response(
    job: AnalysisJobRecord,
    *,
    icp_name: str | None = None,
) -> AnalysisJobStatusResponse:
    response = AnalysisJobStatusResponse(
        job_id=job.id,
        status=job.status,
        crawl_job_id=job.crawl_job_id,
        icp_profile_id=job.icp_profile_id,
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
                "report_markdown": format_report_markdown(
                    job.report,
                    model=job.model,
                    icp_name=icp_name,
                ),
                "model": job.model,
                "page_count": job.page_count,
                "completed_at": job.completed_at,
            }
        )

    return response


def _analysis_report_to_response(report: AnalysisReport) -> AnalysisReportResponse:
    qualification = None
    if report.qualification is not None:
        qualification = QualificationResponse(
            fit_rating=report.qualification.fit_rating,
            fit_rationale=report.qualification.fit_rationale,
            matched_pain_points=report.qualification.matched_pain_points,
            outreach_angles=report.qualification.outreach_angles,
            evidence=[
                EvidenceCitationResponse(
                    url=item.url, snippet=item.snippet, claim=item.claim
                )
                for item in report.qualification.evidence
            ],
            target_personas=[
                TargetPersonaResponse(
                    name=item.name,
                    title=item.title,
                    linkedin_url=item.linkedin_url,
                    rationale=item.rationale,
                )
                for item in report.qualification.target_personas
            ],
        )
    return AnalysisReportResponse(
        company_summary=report.company_summary,
        positioning=report.positioning,
        icp=report.icp,
        pain_points=report.pain_points,
        qualification=qualification,
        evidence=[
            EvidenceCitationResponse(url=item.url, snippet=item.snippet, claim=item.claim)
            for item in report.evidence
        ],
    )


def to_prospecting_job_response(
    job_id: str,
    *,
    seed_url: str,
    domain: str,
    icp_profile_id: str,
) -> ProspectingJobResponse:
    return ProspectingJobResponse(
        job_id=job_id,
        seed_url=seed_url,
        domain=domain,
        icp_profile_id=icp_profile_id,
    )


def to_prospecting_job_status_response(
    job: ProspectingJobRecord,
    *,
    icp_name: str | None = None,
) -> ProspectingJobStatusResponse:
    response = ProspectingJobStatusResponse(
        job_id=job.id,
        status=job.status,
        seed_url=job.seed_url,
        domain=job.domain,
        icp_profile_id=job.icp_profile_id,
    )

    if job.status == JOB_STATUS_FAILED:
        return response.model_copy(
            update={
                "detail": job.error_message or "Prospecting job failed",
                "completed_at": job.completed_at,
            }
        )

    if job.status == JOB_STATUS_COMPLETE and job.report is not None:
        return response.model_copy(
            update={
                "report": _prospecting_report_to_response(job.report),
                "report_markdown": format_prospecting_markdown(
                    job.report,
                    seed_url=job.seed_url,
                    model=job.model,
                    icp_name=icp_name,
                ),
                "model": job.model,
                "people_count": job.people_count,
                "completed_at": job.completed_at,
            }
        )

    return response


def _prospecting_report_to_response(report: ProspectingReport) -> ProspectingReportResponse:
    return ProspectingReportResponse(
        fit_rating=report.fit_rating,
        fit_rationale=report.fit_rationale,
        company_summary=report.company_summary,
        people=[
            ProspectPersonResponse(
                name=person.name,
                title=person.title,
                linkedin_url=person.linkedin_url,
                email=person.email,
                rationale=person.rationale,
            )
            for person in report.people
        ],
        evidence=[
            EvidenceCitationResponse(url=item.url, snippet=item.snippet, claim=item.claim)
            for item in report.evidence
        ],
    )


def to_icp_profile_response(profile: ICPProfile) -> ICPProfileResponse:
    return ICPProfileResponse(
        id=profile.id,
        name=profile.name,
        offering=profile.offering,
        target_industries=profile.target_industries,
        target_company_size=profile.target_company_size,
        target_personas=profile.target_personas,
        pain_points_solved=profile.pain_points_solved,
        disqualifiers=profile.disqualifiers,
        created_at=profile.created_at,
    )
