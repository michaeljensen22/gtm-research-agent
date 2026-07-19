"""Pre-gather high-signal context before the agentic loop starts.

When enabled, runs Clay company enrichment (if configured) and a free job-board
lookup. Separately, when an SEC EDGAR provider is injected, always pulls recent
10-K / 10-Q filings for public companies. Results are formatted into a compact
block injected into the kickoff user message so the agent starts with
firmographics, hiring signal, and grounded filing excerpts instead of discovering
them mid-loop.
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
from gtm_research_agent.services.analysis.sec_edgar import (
    HttpSecEdgarProvider,
    SecEdgarProvider,
    load_domain_tickers,
    resolve_sec_ticker,
    sec_result_to_dict,
    ticker_from_clay_data,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class PreEnrichmentBundle:
    domain: str
    clay_company: dict | None = None
    job_openings: dict | None = None
    sec_edgar: dict | None = None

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
        if self.sec_edgar is not None:
            parts.append(
                "SEC EDGAR filings (public company — ground material claims in "
                "these 10-K/10-Q excerpts and cite filing URLs; if status is "
                "not_found the company may be private):"
            )
            parts.append(json.dumps(self.sec_edgar, default=str)[:6000])
        if (
            self.clay_company is None
            and self.job_openings is None
            and self.sec_edgar is None
        ):
            parts.append("(no pre-enrichment data available)")
        return "\n".join(parts)


def gather_pre_enrichment(
    seed_url: str,
    *,
    settings: Settings,
    clay_provider: ClayEnrichmentProvider | None = None,
    job_board_provider: JobBoardProvider | None = None,
    sec_edgar_provider: SecEdgarProvider | None = None,
    ticker: str | None = None,
) -> PreEnrichmentBundle | None:
    """Return a pre-enrichment bundle, or None when nothing is enabled / no domain.

    Clay/jobs run only when ``enable_pre_enrichment`` is on. SEC EDGAR runs whenever
    ``sec_edgar_provider`` is injected (independent of the Clay/jobs flag).
    """
    if not settings.enable_pre_enrichment and sec_edgar_provider is None:
        return None
    domain = domain_from_seed_url(seed_url)
    if not domain:
        return None

    clay_payload = None
    jobs_payload = None
    if settings.enable_pre_enrichment:
        if clay_provider is not None:
            result = clay_provider.enrich(domain, "company", [])
            clay_payload = {
                "status": result.status,
                "data": result.data,
                "credits_used": result.credits_used,
                "error": result.error,
            }

        if job_board_provider is not None:
            jobs = job_board_provider.list_openings(
                domain,
                max_jobs=settings.job_board_max_jobs,
                engineering_only=True,
            )
            jobs_payload = job_result_to_dict(jobs)

    sec_payload = None
    if sec_edgar_provider is not None:
        domain_tickers = load_domain_tickers(settings.domain_tickers_file)
        ticker_index: dict[str, str] | None = None
        if isinstance(sec_edgar_provider, HttpSecEdgarProvider):
            try:
                ticker_index = sec_edgar_provider.known_ticker_index()
            except Exception:  # noqa: BLE001 - index is optional for resolution step (c)
                ticker_index = None

        resolved_ticker = resolve_sec_ticker(
            domain,
            ticker=ticker,
            domain_tickers=domain_tickers,
            ticker_index=None,
        )
        if resolved_ticker is None and clay_payload is not None:
            clay_data = clay_payload.get("data")
            resolved_ticker = resolve_sec_ticker(
                domain,
                domain_tickers=domain_tickers,
                clay_ticker=ticker_from_clay_data(clay_data),
                ticker_index=None,
            )
        if resolved_ticker is None:
            resolved_ticker = resolve_sec_ticker(
                domain,
                domain_tickers=domain_tickers,
                ticker_index=ticker_index,
            )

        if resolved_ticker is None:
            sec_payload = {
                "status": "skipped",
                "reason": "no_ticker_resolved",
                "query": None,
                "cik": None,
                "ticker": None,
                "company_name": None,
                "filings": [],
                "excerpt": None,
                "error": None,
            }
        else:
            sec_result = sec_edgar_provider.lookup(
                resolved_ticker,
                max_filings=settings.sec_edgar_max_filings,
                forms=["10-K", "10-Q"],
            )
            sec_payload = sec_result_to_dict(sec_result)

        logger.info(
            "pre-enrichment sec edgar",
            extra={
                "event": "pre_enrichment",
                "domain": domain,
                "status": (sec_payload or {}).get("status", "skipped"),
                "ticker": resolved_ticker,
                "source": "sec_edgar",
            },
        )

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
        sec_edgar=sec_payload,
    )


def domain_from_seed_url(seed_url: str) -> str:
    host = urlparse(seed_url.strip()).hostname or ""
    return host.removeprefix("www.").lower()
