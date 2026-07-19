from pydantic import BaseModel, Field, HttpUrl


class CrawlRequest(BaseModel):
    url: HttpUrl


class SiteCrawlRequest(BaseModel):
    url: HttpUrl
    max_pages: int | None = Field(default=None, ge=1, description="Maximum pages to crawl")
    max_depth: int | None = Field(default=None, ge=0, description="Maximum link depth from seed URL")


class ICPProfileRequest(BaseModel):
    """Create a reusable seller profile to qualify accounts against."""

    name: str = Field(min_length=1, description="Human-friendly label for this profile")
    offering: str = Field(min_length=1, description="What the seller sells / their value proposition")
    target_industries: list[str] = Field(default_factory=list)
    target_company_size: str = Field(default="", description="e.g. 'mid-market', '200-2000 employees'")
    target_personas: list[str] = Field(default_factory=list, description="Buyer roles to sell into")
    pain_points_solved: list[str] = Field(default_factory=list)
    disqualifiers: list[str] = Field(default_factory=list, description="Signals this account is not a fit")


class AnalyzeRequest(BaseModel):
    """Optional body for POST /research/analyze/{crawl_job_id}."""

    icp_profile_id: str | None = Field(
        default=None,
        description="When set, condition the analysis on this stored ICP profile",
    )
    ticker: str | None = Field(
        default=None,
        description=(
            "Optional SEC stock ticker (e.g. DIS) for deterministic EDGAR pre-enrichment"
        ),
    )


class ProspectRequest(BaseModel):
    """Body for POST /research/prospect — Clay-first people prospecting."""

    url: str = Field(
        min_length=1,
        description="Company URL or bare domain (scheme added if missing)",
    )
    icp_profile_id: str = Field(
        min_length=1,
        description="Required ICP profile used for light fit + persona ranking",
    )
