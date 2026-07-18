import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime


def icp_name_dedupe_key(name: str) -> str:
    """Normalize an ICP name into a stable dedupe key.

    Collapses unicode dashes and whitespace, lowercases, then keeps the label
    before an em/en/ascii dash separator so near-duplicates like
    ``Cognition (Devin) — AI software engineers`` and
    ``Cognition (Devin) - AI coding agents`` share one key.
    """
    text = unicodedata.normalize("NFKC", (name or "").strip()).lower()
    for dash in ("\u2014", "\u2013", "\u2212"):
        text = text.replace(dash, "-")
    text = re.sub(r"\s+", " ", text).strip()
    if " - " in text:
        text = text.split(" - ", 1)[0].strip()
    return text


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
