from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisReport:
    """Structured GTM research output produced from crawled page text."""

    company_summary: str
    positioning: str
    icp: str
    pain_points: list[str]
