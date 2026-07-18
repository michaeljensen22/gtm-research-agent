from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CrawlResponse(BaseModel):
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    fetched_at: datetime


class CrawledPageResponse(BaseModel):
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    text: str | None = None
    priority_score: int = Field(ge=0)
    depth: int = Field(ge=0)
    fetched_at: datetime


class SiteCrawlStatsResponse(BaseModel):
    pages_crawled: int = Field(ge=0)
    pages_discovered: int = Field(ge=0)
    pages_skipped_robots: int = Field(ge=0)
    pages_skipped_excluded: int = Field(ge=0)
    pages_skipped_duplicate: int = Field(ge=0)
    pages_skipped_prefix_cap: int = Field(default=0, ge=0)
    fetch_errors: int = Field(ge=0)


class SiteCrawlResponse(BaseModel):
    seed_url: str
    pages: list[CrawledPageResponse]
    stats: SiteCrawlStatsResponse
    stopped_reason: str
    completed_at: datetime


class SiteCrawlJobResponse(BaseModel):
    """Returned immediately when a crawl job is accepted (HTTP 202)."""

    job_id: str
    status: Literal["queued"] = "queued"
    seed_url: str


class SiteCrawlJobStatusResponse(BaseModel):
    """Returned when polling GET /research/crawl/site/{job_id}."""

    job_id: str
    status: str
    seed_url: str
    max_pages: int = Field(ge=1)
    pages_crawled: int = Field(default=0, ge=0)
    stopped_reason: str | None = None
    stats: SiteCrawlStatsResponse | None = None
    pages: list[CrawledPageResponse] | None = None
    completed_at: datetime | None = None
    detail: str | None = None


class EvidenceCitationResponse(BaseModel):
    url: str
    snippet: str
    claim: str = ""


class TargetPersonaResponse(BaseModel):
    name: str
    title: str = ""
    linkedin_url: str = ""
    rationale: str = ""


class QualificationResponse(BaseModel):
    fit_rating: str
    fit_rationale: str
    matched_pain_points: list[str]
    outreach_angles: list[str]
    evidence: list[EvidenceCitationResponse] = Field(default_factory=list)
    target_personas: list[TargetPersonaResponse] = Field(default_factory=list)


class AnalysisReportResponse(BaseModel):
    company_summary: str
    positioning: str
    icp: str
    pain_points: list[str]
    qualification: QualificationResponse | None = None
    evidence: list[EvidenceCitationResponse] = Field(default_factory=list)


class AnalysisJobResponse(BaseModel):
    """Returned immediately when an analysis job is accepted (HTTP 202)."""

    job_id: str
    status: Literal["queued"] = "queued"
    crawl_job_id: str
    icp_profile_id: str | None = None


class AnalysisJobStatusResponse(BaseModel):
    """Returned when polling GET /research/analyze/{job_id}."""

    job_id: str
    status: str
    crawl_job_id: str
    icp_profile_id: str | None = None
    report: AnalysisReportResponse | None = None
    report_markdown: str | None = None
    model: str | None = None
    page_count: int | None = Field(default=None, ge=0)
    completed_at: datetime | None = None
    detail: str | None = None


class NotionExportResponse(BaseModel):
    """Returned when a completed analysis brief is published to Notion."""

    job_id: str
    page_id: str
    page_url: str
    block_count: int = Field(ge=0)
    truncated: bool = False


class ProspectPersonResponse(BaseModel):
    name: str
    title: str = ""
    linkedin_url: str = ""
    email: str = ""
    rationale: str = ""


class ProspectingReportResponse(BaseModel):
    fit_rating: str
    fit_rationale: str
    people: list[ProspectPersonResponse] = Field(default_factory=list)
    evidence: list[EvidenceCitationResponse] = Field(default_factory=list)
    company_summary: str = ""


class ProspectingJobResponse(BaseModel):
    """Returned immediately when a prospecting job is accepted (HTTP 202)."""

    job_id: str
    status: Literal["queued"] = "queued"
    seed_url: str
    domain: str
    icp_profile_id: str


class ProspectingJobStatusResponse(BaseModel):
    """Returned when polling GET /research/prospect/{job_id}."""

    job_id: str
    status: str
    seed_url: str
    domain: str
    icp_profile_id: str
    report: ProspectingReportResponse | None = None
    report_markdown: str | None = None
    model: str | None = None
    people_count: int | None = Field(default=None, ge=0)
    completed_at: datetime | None = None
    detail: str | None = None


class ICPProfileResponse(BaseModel):
    id: str
    name: str
    offering: str
    target_industries: list[str]
    target_company_size: str
    target_personas: list[str]
    pain_points_solved: list[str]
    disqualifiers: list[str]
    created_at: datetime | None = None

