"""Render analysis reports as readable markdown for GTM users.

The JSON API remains the machine contract; this formatter produces a copy-pasteable
brief an AE/SDR can skim without digging through nested fields.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport

# Leading proper-noun phrase ending before a common company-summary verb or punctuation.
# Allows an optional parenthetical (e.g. ``(NYSE: DIS)``) between name and verb.
_SUMMARY_NAME_RE = re.compile(
    r"^([A-Z][\w&.\-]*(?:\s+[A-Z][\w&.\-]*){0,4})"
    r"(?:\s+\([^)]+\))?"
    r"(?:\s+(?:is|are|builds|built|provides|helps|enables|offers|makes|"
    r"creates|delivers|automates|develops|sells)\b|[,\.])",
)

# Greedy tokenizer for mashed hostname labels (e.g. thewaltdisneycompany).
_DOMAIN_LABEL_WORDS = (
    "corporation",
    "international",
    "company",
    "holdings",
    "studios",
    "disney",
    "global",
    "group",
    "media",
    "world",
    "corp",
    "inc",
    "labs",
    "the",
    "and",
    "of",
    "walt",
)


def format_report_markdown(
    report: AnalysisReport,
    *,
    seed_url: str | None = None,
    model: str | None = None,
    icp_name: str | None = None,
) -> str:
    """Return a human-readable markdown brief for a completed analysis report."""
    lines: list[str] = ["# GTM research brief", ""]

    meta: list[str] = []
    if seed_url:
        meta.append(f"**Account:** {seed_url}")
    if model:
        meta.append(f"**Model:** {model}")
    if icp_name and icp_name.strip():
        meta.append(f"**ICP:** {icp_name.strip()}")
    if meta:
        lines.extend(meta)
        lines.append("")

    if report.qualification is not None:
        lines.extend(_qualification_section(report.qualification))
        lines.append("")

    lines.extend(
        [
            "## Company snapshot",
            "",
            report.company_summary.strip(),
            "",
            "### Positioning",
            "",
            report.positioning.strip(),
            "",
            "### Their ICP",
            "",
            report.icp.strip(),
            "",
            "### Pain points they address",
            "",
        ]
    )
    lines.extend(_bullets(report.pain_points))
    lines.append("")

    if report.evidence:
        lines.extend(["### Supporting evidence", ""])
        lines.extend(_evidence_section(report.evidence))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def format_prospecting_markdown(
    report: ProspectingReport,
    *,
    seed_url: str | None = None,
    model: str | None = None,
    icp_name: str | None = None,
) -> str:
    """Return a human-readable markdown brief for a Clay-first prospecting report."""
    lines: list[str] = ["# Prospecting brief", ""]

    meta: list[str] = []
    if seed_url:
        meta.append(f"**Account:** {seed_url}")
    if model:
        meta.append(f"**Model:** {model}")
    if icp_name and icp_name.strip():
        meta.append(f"**ICP:** {icp_name.strip()}")
    if meta:
        lines.extend(meta)
        lines.append("")

    rating = report.fit_rating.strip().upper() or "UNKNOWN"
    lines.extend(
        [
            "## Light fit",
            "",
            f"**Fit: {rating}**",
            "",
            report.fit_rationale.strip() or "_(no rationale)_",
            "",
        ]
    )
    if report.company_summary.strip():
        lines.extend(
            [
                "### Company summary",
                "",
                report.company_summary.strip(),
                "",
            ]
        )

    lines.extend(["## People to reach", ""])
    if report.people:
        for person in report.people:
            lines.extend(_prospect_person_block(person))
    else:
        lines.append("- _(none)_")
    lines.append("")

    if report.evidence:
        lines.extend(["## Evidence", ""])
        lines.extend(_evidence_section(report.evidence))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _prospect_person_block(person: ProspectPerson) -> list[str]:
    title = f" — {person.title}" if person.title.strip() else ""
    lines = [f"- **{person.name.strip()}**{title}"]
    if person.linkedin_url.strip():
        lines.append(f"  - LinkedIn: {person.linkedin_url.strip()}")
    if person.email.strip():
        lines.append(f"  - Email: {person.email.strip()}")
    if person.rationale.strip():
        lines.append(f"  - Why: {person.rationale.strip()}")
    return lines


def build_deliverable_title(
    *,
    icp_name: str | None = None,
    company_name: str | None = None,
    company_summary: str | None = None,
    seed_url: str | None = None,
    fallback: str = "GTM research",
) -> str:
    """Build a Notion/export title: ``{ICP} <> {prospect}`` (or a clean fallback)."""
    prospect = prospect_display_name(
        company_name=company_name,
        company_summary=company_summary,
        seed_url=seed_url,
    )
    if not prospect:
        prospect = fallback

    seller = _shorten_icp_name(icp_name)
    if seller:
        return f"{seller} <> {prospect}"
    return f"GTM research <> {prospect}"


def _shorten_icp_name(icp_name: str | None) -> str:
    """Use the ICP label before an em dash or `` - `` separator when present."""
    name = (icp_name or "").strip()
    if not name:
        return ""
    for separator in ("—", " - "):
        if separator in name:
            return name.split(separator, 1)[0].strip()
    return name


def prospect_display_name(
    *,
    company_name: str | None = None,
    company_summary: str | None = None,
    seed_url: str | None = None,
) -> str | None:
    """Best-effort human company name for export titles.

    Priority: analysis summary lead-in → explicit name (SEC/Clay) → seed hostname.
    """
    from_summary = _company_name_from_summary(company_summary)
    if from_summary:
        return from_summary

    explicit = (company_name or "").strip()
    if explicit:
        return explicit

    return company_name_from_seed_url(seed_url)


def company_name_from_clay_data(data: object) -> str | None:
    """Extract a display company name from Clay enrichment payload fields."""
    if not isinstance(data, dict):
        return None
    for key in (
        "name",
        "company_name",
        "Company Name",
        "company",
        "organization",
        "Organization",
    ):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def company_name_from_seed_url(seed_url: str | None) -> str | None:
    """Derive a display name from a seed URL hostname (e.g. linear.app → Linear)."""
    if not seed_url or not seed_url.strip():
        return None

    parsed = urlparse(seed_url.strip())
    host = (parsed.hostname or "").lower()
    if not host:
        # Bare hostname without scheme
        host = seed_url.strip().split("/")[0].lower()
        if ":" in host and not host.startswith("["):
            host = host.rsplit(":", 1)[0]

    if not host or host in {"localhost"}:
        return None

    if host.startswith("www."):
        host = host[4:]

    label = host.split(".")[0].strip()
    if not label or label.isdigit():
        return None

    tokenized = _humanize_mashed_domain_label(label)
    if tokenized:
        return tokenized

    return _title_case_label(label)


def _company_name_from_summary(company_summary: str | None) -> str | None:
    if not company_summary or not company_summary.strip():
        return None
    text = company_summary.strip()
    match = _SUMMARY_NAME_RE.match(text)
    if not match:
        return None
    name = match.group(1).strip()
    # Avoid grabbing a whole sentence fragment that's clearly not a brand.
    if len(name) > 60 or len(name.split()) > 5:
        return None
    return name


def _title_case_label(label: str) -> str:
    """Title-case a hostname label, preserving simple hyphenated brands."""
    parts = label.split("-")
    return "-".join(part[:1].upper() + part[1:] if part else part for part in parts)


def _humanize_mashed_domain_label(label: str) -> str | None:
    """Split concatenated hostname labels into a readable company name."""
    lower = label.lower()
    if len(lower) < 12 or "-" in lower:
        return None

    tokens: list[str] = []
    pos = 0
    while pos < len(lower):
        matched: str | None = None
        for word in _DOMAIN_LABEL_WORDS:
            if lower[pos:].startswith(word):
                matched = word
                break
        if matched is None:
            return None
        tokens.append(matched)
        pos += len(matched)

    if len(tokens) < 2:
        return None
    return " ".join(_title_case_label(token) for token in tokens)


def _qualification_section(qualification: QualificationAssessment) -> list[str]:
    rating = qualification.fit_rating.strip().upper()
    lines = [
        "## Qualification",
        "",
        f"**Fit: {rating}**",
        "",
        qualification.fit_rationale.strip(),
        "",
        "### Matched pain points",
        "",
    ]
    lines.extend(_bullets(qualification.matched_pain_points) or ["- _(none)_"])
    lines.extend(["", "### Outreach angles", ""])
    lines.extend(_numbered(qualification.outreach_angles) or ["1. _(none)_"])

    if qualification.target_personas:
        lines.extend(["", "### People to reach", ""])
        for persona in qualification.target_personas:
            lines.extend(_persona_block(persona))

    if qualification.evidence:
        lines.extend(["", "### Evidence", ""])
        lines.extend(_evidence_section(qualification.evidence))

    return lines


def _persona_block(persona: TargetPersona) -> list[str]:
    title = f" — {persona.title}" if persona.title.strip() else ""
    lines = [f"- **{persona.name.strip()}**{title}"]
    if persona.linkedin_url.strip():
        lines.append(f"  - LinkedIn: {persona.linkedin_url.strip()}")
    if persona.rationale.strip():
        lines.append(f"  - Why: {persona.rationale.strip()}")
    return lines


def _evidence_section(citations: list[EvidenceCitation]) -> list[str]:
    lines: list[str] = []
    for index, item in enumerate(citations, start=1):
        claim = item.claim.strip() or f"Evidence {index}"
        snippet = item.snippet.strip()
        url = item.url.strip()
        lines.append(f"{index}. **{claim}**")
        if snippet:
            lines.append(f"   > {snippet}")
        if url:
            lines.append(f"   - Source: {url}")
    return lines or ["- _(none)_"]


def _bullets(items: list[str]) -> list[str]:
    return [f"- {item.strip()}" for item in items if item.strip()]


def _numbered(items: list[str]) -> list[str]:
    return [f"{index}. {item.strip()}" for index, item in enumerate(items, start=1) if item.strip()]
