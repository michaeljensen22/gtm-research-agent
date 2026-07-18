"""Render analysis reports as readable markdown for GTM users.

The JSON API remains the machine contract; this formatter produces a copy-pasteable
brief an AE/SDR can skim without digging through nested fields.
"""

from __future__ import annotations

from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)


def format_report_markdown(
    report: AnalysisReport,
    *,
    seed_url: str | None = None,
    model: str | None = None,
    page_count: int | None = None,
) -> str:
    """Return a human-readable markdown brief for a completed analysis report."""
    lines: list[str] = ["# GTM research brief", ""]

    meta: list[str] = []
    if seed_url:
        meta.append(f"**Account:** {seed_url}")
    if model:
        meta.append(f"**Model:** {model}")
    if page_count is not None:
        meta.append(f"**Pages read:** {page_count}")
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
