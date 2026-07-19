"""Offline tests for pre-enrichment gathering + prompt block formatting."""

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentResult
from gtm_research_agent.services.analysis.job_boards import JobBoardResult, JobOpening
from gtm_research_agent.services.analysis.pre_enrichment import (
    PreEnrichmentBundle,
    gather_pre_enrichment,
)
from gtm_research_agent.services.analysis.sec_edgar import SecEdgarResult, SecFiling


class _FakeClay:
    def enrich(self, domain, entity_type, fields):
        return ClayEnrichmentResult(
            status="ok",
            data={"headcount": 100, "industry": "SaaS"},
            credits_used=3,
        )

    def find_people(self, domain):
        return ClayEnrichmentResult(status="error", error="not configured")

    def enrich_person(self, *, linkedin_url="", email=""):
        return ClayEnrichmentResult(status="error", error="not configured")


class _FakeJobBoard:
    def list_openings(self, domain, *, max_jobs=25, engineering_only=True):
        return JobBoardResult(
            status="ok",
            domain=domain,
            slug="acme",
            jobs=[
                JobOpening(
                    title="Software Engineer",
                    url="https://jobs.example/1",
                    location="Remote",
                    team="Engineering",
                    source="greenhouse",
                )
            ],
            sources_tried=["ashby", "greenhouse", "lever"],
        )


class _FakeSecEdgar:
    def __init__(self, result: SecEdgarResult | None = None, *, by_query: dict | None = None):
        self._result = result
        self._by_query = by_query or {}
        self.calls: list[tuple] = []

    def lookup(self, query, *, max_filings=3, forms=None):
        self.calls.append((query, max_filings, forms))
        if query in self._by_query:
            return self._by_query[query]
        if self._result is not None:
            return self._result
        return SecEdgarResult(status="not_found", query=query)


def test_as_prompt_block_formats_clay_and_jobs():
    block = PreEnrichmentBundle(
        domain="acme.com",
        clay_company={"status": "ok", "data": {"headcount": 50}},
        job_openings={"status": "ok", "jobs": [{"title": "Engineer"}]},
    ).as_prompt_block()

    assert "Pre-gathered context" in block
    assert "acme.com" in block
    assert "Clay company enrichment" in block
    assert "Public job openings" in block
    assert "headcount" in block
    assert "Engineer" in block


def test_as_prompt_block_includes_sec_when_ok():
    block = PreEnrichmentBundle(
        domain="disney.com",
        sec_edgar={
            "status": "ok",
            "query": "disney",
            "ticker": "DIS",
            "filings": [
                {
                    "form": "10-K",
                    "url": "https://www.sec.gov/Archives/edgar/data/1744489/x.htm",
                }
            ],
            "excerpt": "Item 1. Business. The Walt Disney Company...",
        },
    ).as_prompt_block()

    assert "SEC EDGAR filings" in block
    assert "ground material claims" in block
    assert "10-K" in block
    assert "DIS" in block
    assert "no pre-enrichment data available" not in block


def test_as_prompt_block_notes_when_empty():
    block = PreEnrichmentBundle(domain="acme.com").as_prompt_block()

    assert "no pre-enrichment data available" in block


def test_gather_pre_enrichment_disabled_returns_none():
    result = gather_pre_enrichment(
        "https://acme.com/",
        settings=Settings(enable_pre_enrichment=False),
        clay_provider=_FakeClay(),
        job_board_provider=_FakeJobBoard(),
    )

    assert result is None


def test_gather_pre_enrichment_sec_even_when_pre_enrichment_disabled():
    provider = _FakeSecEdgar(
        result=SecEdgarResult(
            status="ok",
            query="DIS",
            ticker="DIS",
            company_name="Walt Disney Co",
            filings=[
                SecFiling(
                    form="10-K",
                    filed_at="2024-11-20",
                    accession="0001744489-24-000001",
                    url="https://www.sec.gov/Archives/edgar/data/1744489/x.htm",
                )
            ],
            excerpt="Business overview...",
        )
    )

    result = gather_pre_enrichment(
        "https://www.disney.com/",
        settings=Settings(enable_pre_enrichment=False, sec_edgar_max_filings=3),
        clay_provider=_FakeClay(),
        job_board_provider=_FakeJobBoard(),
        sec_edgar_provider=provider,
    )

    assert result is not None
    assert result.domain == "disney.com"
    assert result.clay_company is None
    assert result.job_openings is None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "ok"
    assert result.sec_edgar["ticker"] == "DIS"
    assert provider.calls[0][0] == "DIS"
    assert provider.calls[0][2] == ["10-K", "10-Q"]
    block = result.as_prompt_block()
    assert "SEC EDGAR filings" in block
    assert "Business overview" in block


def test_gather_pre_enrichment_sec_skipped_when_no_ticker_resolved():
    provider = _FakeSecEdgar(
        result=SecEdgarResult(status="not_found", query="privatestartup")
    )

    result = gather_pre_enrichment(
        "https://privatestartup.io/",
        settings=Settings(enable_pre_enrichment=False, sec_edgar_max_filings=2),
        sec_edgar_provider=provider,
    )

    assert result is not None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "skipped"
    assert result.sec_edgar["reason"] == "no_ticker_resolved"
    assert provider.calls == []


def test_gather_pre_enrichment_sec_uses_explicit_ticker():
    provider = _FakeSecEdgar(
        result=SecEdgarResult(status="ok", query="DIS", ticker="DIS")
    )

    result = gather_pre_enrichment(
        "https://thewaltdisneycompany.com/",
        settings=Settings(enable_pre_enrichment=False),
        sec_edgar_provider=provider,
        ticker="dis",
    )

    assert result is not None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "ok"
    assert provider.calls == [("DIS", 3, ["10-K", "10-Q"])]


def test_gather_pre_enrichment_sec_thewaltdisneycompany_resolves_via_map():
    provider = _FakeSecEdgar(
        result=SecEdgarResult(status="ok", query="DIS", ticker="DIS")
    )

    result = gather_pre_enrichment(
        "https://www.thewaltdisneycompany.com/",
        settings=Settings(enable_pre_enrichment=False),
        sec_edgar_provider=provider,
    )

    assert result is not None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "ok"
    assert provider.calls[0][0] == "DIS"


def test_gather_pre_enrichment_sec_uses_clay_ticker_between_map_and_label():
    class _ClayWithTicker(_FakeClay):
        def enrich(self, domain, entity_type, fields):
            return ClayEnrichmentResult(
                status="ok",
                data={"ticker": "MSFT", "industry": "Software"},
                credits_used=1,
            )

    provider = _FakeSecEdgar(
        result=SecEdgarResult(status="ok", query="MSFT", ticker="MSFT")
    )

    result = gather_pre_enrichment(
        "https://contoso.example/",
        settings=Settings(enable_pre_enrichment=True),
        clay_provider=_ClayWithTicker(),
        clay_company_enrich_enabled=True,
        sec_edgar_provider=provider,
    )

    assert result is not None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "ok"
    assert provider.calls[0][0] == "MSFT"


def test_gather_pre_enrichment_runs_clay_for_sec_when_pre_enrichment_disabled():
    class _ClayWithTicker(_FakeClay):
        def enrich(self, domain, entity_type, fields):
            return ClayEnrichmentResult(
                status="ok",
                data={"stock_ticker": "CRM"},
                credits_used=2,
            )

    provider = _FakeSecEdgar(
        result=SecEdgarResult(status="ok", query="CRM", ticker="CRM")
    )

    result = gather_pre_enrichment(
        "https://salesforce.example/",
        settings=Settings(enable_pre_enrichment=False),
        clay_provider=_ClayWithTicker(),
        clay_company_enrich_enabled=True,
        sec_edgar_provider=provider,
    )

    assert result is not None
    assert result.clay_company is None
    assert result.sec_edgar is not None
    assert result.sec_edgar["status"] == "ok"
    assert provider.calls[0][0] == "CRM"


def test_gather_pre_enrichment_with_fake_providers():
    result = gather_pre_enrichment(
        "https://www.acme.com/about",
        settings=Settings(enable_pre_enrichment=True, job_board_max_jobs=10),
        clay_provider=_FakeClay(),
        job_board_provider=_FakeJobBoard(),
    )

    assert result is not None
    assert result.domain == "acme.com"
    assert result.clay_company is not None
    assert result.clay_company["status"] == "ok"
    assert result.clay_company["data"]["headcount"] == 100
    assert result.job_openings is not None
    assert result.job_openings["status"] == "ok"
    assert result.job_openings["jobs"][0]["title"] == "Software Engineer"
    assert result.sec_edgar is None
