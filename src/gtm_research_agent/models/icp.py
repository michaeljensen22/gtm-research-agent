from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class ICPProfile:
    """A reusable seller profile the analysis stage can qualify accounts against.

    Captures who the seller is and who they sell to, so the agent can assess
    whether a crawled account is a fit and produce tailored outreach angles.
    """

    id: str
    name: str
    offering: str
    target_industries: list[str] = field(default_factory=list)
    target_company_size: str = ""
    target_personas: list[str] = field(default_factory=list)
    pain_points_solved: list[str] = field(default_factory=list)
    disqualifiers: list[str] = field(default_factory=list)
    created_at: datetime | None = None
