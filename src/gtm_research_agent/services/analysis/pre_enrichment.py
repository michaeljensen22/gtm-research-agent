"""Pre-gather high-signal context before the agentic loop starts.

When enabled, runs Clay company enrichment (if configured) and a free job-board
lookup, then formats a compact block injected into the kickoff user message so the
agent starts with firmographics and hiring signal instead of discovering them mid-loop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import urlparse

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentProvider
from gtm_research_agent.services.analysis.job_boards import (
    JobBoardProvider,
    job_result_to_dict,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class PreEnrichmentBundle:
    domain: str
    clay_company: dict | None = None
    job_openings: dict | None = None

    def as_prompt_block(self) -> str:
        parts: list[str] = [
            "Pre-gathered context (already fetched for you — cite these sources "
            "when relevant; do not re-fetch unless you need more detail):",
            f"Domain: {self.domain}",
        ]
        if self.clay_company is not None:
            parts.append("Clay company enrichment:")
            parts.append(json.dumps(self.clay_company, default=str)[:6000])
        if self.job_openings is not None:
            parts.append("Public job openings (Ashby/Greenhouse/Lever):")
            parts.append(json.dumps(self.job_openings, default=str)[:6000])
        if self.clay_company is None and self.job_openings is None:
            parts.append("(no pre-enrichment data available)")
        return "\n".join(parts)


def gather_pre_enrichment(
    seed_url: str,
    *,
    settings: Settings,
    clay_provider: ClayEnrichmentProvider | None = None,
    job_board_provider: JobBoardProvider | None = None,
) -> PreEnrichmentBundle | None:
    """Return a pre-enrichment bundle, or None when the feature is off / no domain."""
    if not settings.enable_pre_enrichment:
        return None
    domain = domain_from_seed_url(seed_url)
    if not domain:
        return None

    clay_payload = None
    if clay_provider is not None:
        result = clay_provider.enrich(domain, "company", [])
        clay_payload = {
            "status": result.status,
            "data": result.data,
            "credits_used": result.credits_used,
            "error": result.error,
        }

    jobs_payload = None
    if job_board_provider is not None:
        jobs = job_board_provider.list_openings(
            domain,
            max_jobs=settings.job_board_max_jobs,
            engineering_only=True,
        )
        jobs_payload = job_result_to_dict(jobs)

    logger.info(
        "pre-enrichment gathered",
        extra={
            "event": "pre_enrichment",
            "domain": domain,
            "status": "ok",
        },
    )
    return PreEnrichmentBundle(
        domain=domain,
        clay_company=clay_payload,
        job_openings=jobs_payload,
    )


def domain_from_seed_url(seed_url: str) -> str:
    host = urlparse(seed_url.strip()).hostname or ""
    return host.removeprefix("www.").lower()
