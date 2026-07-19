"""Offline tests for SEC EDGAR lookups (MockTransport, no network)."""

import json

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis.research_tools import (
    LOOKUP_SEC_FILINGS_TOOL,
    ResearchToolbox,
)
from gtm_research_agent.services.analysis.sec_edgar import (
    HttpSecEdgarProvider,
    SecEdgarResult,
    SecFiling,
    build_sec_edgar_provider,
    company_name_for_seed_domain,
    load_domain_tickers,
    resolve_sec_ticker,
    sec_query_candidates_from_domain,
    sec_result_to_dict,
    ticker_from_clay_data,
)


def _settings(**overrides) -> Settings:
    base = {
        "enable_sec_edgar": True,
        "http_timeout_seconds": 5.0,
        "sec_edgar_max_filings": 3,
        "sec_edgar_excerpt_chars": 5000,
        "sec_edgar_user_agent": "GTM-Research-Agent-Test/0.1.0",
    }
    base.update(overrides)
    return Settings(**base)


def _tickers_payload():
    return {
        "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
        "1": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"},
        "2": {
            "cik_str": 1652044,
            "ticker": "GOOGL",
            "title": "Alphabet Inc.",
        },
        "3": {
            "cik_str": 1018724,
            "ticker": "AMZN",
            "title": "AMAZON COM INC",
        },
    }


def _submissions_payload():
    return {
        "cik": "0000320193",
        "name": "Apple Inc.",
        "filings": {
            "recent": {
                "form": ["4", "8-K", "10-Q", "10-K", "10-K/A", "S-8"],
                "filingDate": [
                    "2024-06-01",
                    "2024-05-02",
                    "2024-05-01",
                    "2024-11-01",
                    "2024-12-01",
                    "2023-01-01",
                ],
                "accessionNumber": [
                    "0000320193-24-000001",
                    "0000320193-24-000002",
                    "0000320193-24-000003",
                    "0000320193-24-000004",
                    "0000320193-24-000005",
                    "0000320193-23-000001",
                ],
                "primaryDocument": [
                    "xslF345X05/primary_doc.xml",
                    "aapl-20240502.htm",
                    "aapl-20240501.htm",
                    "aapl-20241101.htm",
                    "aapl-20241201.htm",
                    "aapl-s8.htm",
                ],
            }
        },
    }


def test_build_sec_edgar_provider_respects_flag():
    assert build_sec_edgar_provider(_settings(enable_sec_edgar=False)) is None
    assert build_sec_edgar_provider(_settings(enable_sec_edgar=True)) is not None


def test_lookup_ticker_match_shapes_filings_and_excerpt():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert request.headers.get("user-agent") == "GTM-Research-Agent-Test/0.1.0"
        if "company_tickers.json" in url:
            return httpx.Response(200, json=_tickers_payload())
        if "submissions/CIK0000320193.json" in url:
            return httpx.Response(200, json=_submissions_payload())
        if "Archives/edgar/data/320193/" in url:
            return httpx.Response(
                200,
                text="<html><body><p>Item 1. Business. Apple designs...</p></body></html>",
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=transport)
    )

    result = provider.lookup("aapl", max_filings=3)

    assert result.status == "ok"
    assert result.ticker == "AAPL"
    assert result.cik == "0000320193"
    assert result.company_name == "Apple Inc."
    assert len(result.filings) == 3
    # Preferred forms first (8-K, 10-Q, 10-K) — Form 4 / S-8 deferred.
    forms = [f.form for f in result.filings]
    assert forms == ["8-K", "10-Q", "10-K"]
    assert result.filings[0].url.startswith(
        "https://www.sec.gov/Archives/edgar/data/320193/"
    )
    assert "Apple designs" in (result.excerpt or "")
    assert "<" not in (result.excerpt or "")


def test_lookup_name_contains_prefers_shortest_title():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "company_tickers.json" in url:
            return httpx.Response(
                200,
                json={
                    "0": {
                        "cik_str": 1,
                        "ticker": "LONG",
                        "title": "Apple Computer Worldwide Holdings Inc.",
                    },
                    "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                },
            )
        if "submissions/CIK0000320193.json" in url:
            return httpx.Response(200, json=_submissions_payload())
        return httpx.Response(200, text="plain filing text")

    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    result = provider.lookup("Apple")

    assert result.status == "ok"
    assert result.ticker == "AAPL"
    assert result.company_name == "Apple Inc."


def test_lookup_not_found_for_unknown_company():
    def handler(request: httpx.Request) -> httpx.Response:
        if "company_tickers.json" in str(request.url):
            return httpx.Response(200, json=_tickers_payload())
        return httpx.Response(404)

    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    result = provider.lookup("PrivateStartupXYZ")

    assert result.status == "not_found"
    assert result.filings == []
    assert result.error is None


def test_lookup_empty_query_returns_error():
    provider = HttpSecEdgarProvider(_settings(), client=httpx.Client())

    result = provider.lookup("   ")

    assert result.status == "error"
    assert result.error is not None
    assert "query" in result.error.lower()


def test_lookup_403_hints_contact_email_in_user_agent():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Forbidden")

    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    result = provider.lookup("AAPL")

    assert result.status == "error"
    assert result.error is not None
    assert "403" in result.error
    assert "contact email" in result.error.lower()
    assert "SEC_EDGAR_USER_AGENT" in result.error


def test_tickers_cache_reused_across_lookups():
    calls = {"tickers": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "company_tickers.json" in url:
            calls["tickers"] += 1
            return httpx.Response(200, json=_tickers_payload())
        if "submissions/" in url:
            return httpx.Response(200, json=_submissions_payload())
        return httpx.Response(200, text="body")

    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    provider.lookup("AAPL")
    provider.lookup("MSFT")

    assert calls["tickers"] == 1


def test_lookup_forms_filter_returns_only_matching_prefixes():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "company_tickers.json" in url:
            return httpx.Response(200, json=_tickers_payload())
        if "submissions/CIK0000320193.json" in url:
            return httpx.Response(200, json=_submissions_payload())
        if "Archives/edgar/data/320193/" in url:
            return httpx.Response(200, text="Item 1. Business. Apple designs...")
        return httpx.Response(404)

    provider = HttpSecEdgarProvider(
        _settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    result = provider.lookup("aapl", max_filings=3, forms=["10-K", "10-Q"])

    assert result.status == "ok"
    forms = [f.form for f in result.filings]
    assert forms == ["10-Q", "10-K", "10-K/A"]
    assert all(f.startswith("10-K") or f.startswith("10-Q") for f in forms)
    assert "8-K" not in forms
    # Excerpt prefers 10-K over the earlier 10-Q in the list.
    assert "Apple designs" in (result.excerpt or "")


def test_sec_query_candidates_from_domain():
    assert sec_query_candidates_from_domain("disney.com") == ["disney", "disney.com"]
    assert sec_query_candidates_from_domain("acme.io") == ["acme", "acme.io"]
    assert sec_query_candidates_from_domain("") == []
    assert sec_query_candidates_from_domain("  localhost  ") == ["localhost"]


def test_load_domain_tickers_normalizes_hosts_and_values(tmp_path):
    path = tmp_path / "domain_tickers.yaml"
    path.write_text(
        "www.disney.com: dis\n"
        "thewaltdisneycompany.com: DIS\n",
        encoding="utf-8",
    )

    mapping = load_domain_tickers(path)

    assert mapping == {
        "disney.com": "DIS",
        "thewaltdisneycompany.com": "DIS",
    }


def test_resolve_sec_ticker_order_explicit_map_clay():
    domain_tickers = {"disney.com": "DIS", "thewaltdisneycompany.com": "DIS"}

    assert resolve_sec_ticker("disney.com", ticker="AAPL", domain_tickers=domain_tickers) == "AAPL"
    assert resolve_sec_ticker("disney.com", domain_tickers=domain_tickers) == "DIS"
    assert (
        resolve_sec_ticker(
            "contoso.example",
            domain_tickers=domain_tickers,
            clay_ticker="MSFT",
        )
        == "MSFT"
    )
    assert resolve_sec_ticker("aapl.com", domain_tickers=domain_tickers) is None
    assert resolve_sec_ticker("thewaltdisneycompany.com", domain_tickers={}) is None
    assert resolve_sec_ticker("privatestartup.io", domain_tickers=domain_tickers) is None


def test_ticker_from_clay_data_reads_common_fields_and_shapes():
    assert ticker_from_clay_data({"ticker": "dis"}) == "DIS"
    assert ticker_from_clay_data({"Stock Ticker": "AAPL"}) == "AAPL"
    assert ticker_from_clay_data({"stock_ticker": "msft"}) == "MSFT"
    assert ticker_from_clay_data({"symbol": "goog"}) == "GOOG"
    assert ticker_from_clay_data({"ticker": "NASDAQ:AAPL"}) == "AAPL"
    assert ticker_from_clay_data({"ticker": "DIS (NYSE)"}) == "DIS"
    assert ticker_from_clay_data({"stock": {"symbol": "CRM"}}) == "CRM"
    assert ticker_from_clay_data({"publicly_traded": {"ticker": "NOW"}}) == "NOW"
    assert ticker_from_clay_data({"industry": "Media"}) is None
    assert ticker_from_clay_data({"ticker": ""}) is None


def test_known_ticker_index_builds_from_sec_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        if "company_tickers.json" in str(request.url):
            return httpx.Response(200, json=_tickers_payload())
        return httpx.Response(404)

    provider = HttpSecEdgarProvider(
        _settings(), client=httpx.Client(transport=httpx.MockTransport(handler))
    )

    index = provider.known_ticker_index()

    assert index["aapl"] == "AAPL"
    assert index["msft"] == "MSFT"
    assert resolve_sec_ticker("aapl.com", domain_tickers={}) is None


def test_project_domain_tickers_map_includes_disney():
    mapping = load_domain_tickers("config/domain_tickers.yaml")

    assert mapping["disney.com"] == "DIS"
    assert mapping["thewaltdisneycompany.com"] == "DIS"


class _FakeSecEdgarProvider:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.calls = []

    def lookup(self, query, *, max_filings=3, forms=None):
        self.calls.append((query, max_filings, forms))
        if self._error is not None:
            raise self._error
        return self._result


def test_toolbox_offers_lookup_sec_filings_only_when_provider_set():
    from datetime import UTC, datetime

    from gtm_research_agent.db.repository import CrawledPageRecord

    pages = [
        CrawledPageRecord(
            id=1,
            job_id="job-1",
            url="https://example.com",
            final_url="https://example.com",
            title="Home",
            text="Hello",
            text_preview="Hello",
            text_length=5,
            priority_score=90,
            depth=0,
            status_code=200,
            fetched_at=datetime(2026, 7, 16, tzinfo=UTC),
        )
    ]
    bare = ResearchToolbox(pages=pages)
    names = {s["function"]["name"] for s in bare.tool_schemas()}
    assert LOOKUP_SEC_FILINGS_TOOL not in names

    provider = _FakeSecEdgarProvider(
        result=SecEdgarResult(
            status="ok",
            query="AAPL",
            cik="0000320193",
            ticker="AAPL",
            company_name="Apple Inc.",
            filings=[
                SecFiling(
                    form="10-K",
                    filed_at="2024-11-01",
                    accession="0000320193-24-000004",
                    url="https://www.sec.gov/Archives/edgar/data/320193/000032019324000004/aapl.htm",
                )
            ],
            excerpt="Business overview...",
        )
    )
    toolbox = ResearchToolbox(
        pages=pages, sec_edgar_provider=provider, sec_edgar_max_filings=3
    )
    assert LOOKUP_SEC_FILINGS_TOOL in {s["function"]["name"] for s in toolbox.tool_schemas()}

    result = json.loads(
        toolbox.execute(LOOKUP_SEC_FILINGS_TOOL, {"query": "AAPL", "max_filings": 2})
    )
    assert provider.calls == [("AAPL", 2, None)]
    assert result["status"] == "ok"
    assert result["ticker"] == "AAPL"
    assert result["filings"][0]["form"] == "10-K"
    assert result["excerpt"] == "Business overview..."


def test_sec_result_to_dict_shape():
    payload = sec_result_to_dict(
        SecEdgarResult(
            status="not_found",
            query="PrivateCo",
        )
    )
    assert payload == {
        "status": "not_found",
        "query": "PrivateCo",
        "cik": None,
        "ticker": None,
        "company_name": None,
        "filings": [],
        "excerpt": None,
        "error": None,
    }


class _FakeSecNameProvider:
    def lookup(self, query: str, *, max_filings: int = 3, forms=None) -> SecEdgarResult:
        return SecEdgarResult(
            status="ok",
            query=query,
            ticker="DIS",
            company_name="Walt Disney Co",
        )


def test_company_name_for_seed_domain_uses_domain_ticker_map():
    settings = _settings(domain_tickers_file="config/domain_tickers.yaml")
    name = company_name_for_seed_domain(
        "https://thewaltdisneycompany.com/",
        settings=settings,
        sec_edgar_provider=_FakeSecNameProvider(),
    )
    assert name == "Walt Disney Co"


def test_company_name_for_seed_domain_returns_none_without_mapped_ticker():
    settings = _settings(domain_tickers_file="config/domain_tickers.yaml")
    assert (
        company_name_for_seed_domain(
            "https://unknown-startup.example/",
            settings=settings,
            sec_edgar_provider=_FakeSecNameProvider(),
        )
        is None
    )
