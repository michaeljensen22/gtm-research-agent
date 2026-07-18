from dataclasses import dataclass, field


@dataclass(frozen=True)
class EvidenceCitation:
    """A single grounded claim with a source URL and supporting snippet.

    Used so qualification/outreach is auditable — every important claim should
    point at crawled text, a fetched page, a job posting, or Clay enrichment.
    """

    url: str
    snippet: str
    claim: str = ""


@dataclass(frozen=True)
class TargetPersona:
    """A named persona at the account suitable for outreach."""

    name: str
    title: str = ""
    linkedin_url: str = ""
    rationale: str = ""


@dataclass(frozen=True)
class QualificationAssessment:
    """Seller-oriented qualification produced when analysis is conditioned on an ICP.

    Answers "is this account a fit for this seller, and how would I approach it?"
    grounded in the crawled evidence.
    """

    fit_rating: str
    fit_rationale: str
    matched_pain_points: list[str]
    outreach_angles: list[str]
    evidence: list[EvidenceCitation] = field(default_factory=list)
    target_personas: list[TargetPersona] = field(default_factory=list)


@dataclass(frozen=True)
class AnalysisReport:
    """Structured GTM research output produced from crawled page text."""

    company_summary: str
    positioning: str
    icp: str
    pain_points: list[str]
    qualification: QualificationAssessment | None = None
    evidence: list[EvidenceCitation] = field(default_factory=list)
