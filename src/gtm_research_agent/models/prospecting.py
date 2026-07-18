from dataclasses import dataclass, field

from gtm_research_agent.models.analysis import EvidenceCitation


@dataclass(frozen=True)
class ProspectPerson:
    """A person at the account suitable for outreach."""

    name: str
    title: str = ""
    linkedin_url: str = ""
    email: str = ""
    rationale: str = ""


@dataclass(frozen=True)
class ProspectingReport:
    """Clay-first prospecting output: light ICP fit + people to reach."""

    fit_rating: str
    fit_rationale: str
    people: list[ProspectPerson]
    evidence: list[EvidenceCitation] = field(default_factory=list)
    company_summary: str = ""
