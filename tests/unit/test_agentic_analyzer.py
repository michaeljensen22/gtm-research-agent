import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from gtm_research_agent.core.analysis_prompt_config import AnalysisPromptConfig
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.agentic_analyzer import analyze_company_pages_agentic
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentResult
from gtm_research_agent.services.analysis.url_fetcher import FetchedPage
from gtm_research_agent.services.analysis.web_search import SearchResult


class _FakeSearchProvider:
    def __init__(self, results):
        self._results = results
        self.calls = []

    def search(self, query, max_results):
        self.calls.append((query, max_results))
        return list(self._results)


class _FakePageFetcher:
    def __init__(self, page):
        self._page = page
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        return self._page


class _FakeClayProvider:
    def __init__(self, result):
        self._result = result
        self.calls = []

    def enrich(self, domain, entity_type, fields):
        self.calls.append((domain, entity_type, tuple(fields)))
        return self._result

    def find_people(self, domain):
        return ClayEnrichmentResult(status="error", error="not configured")

    def enrich_person(self, *, linkedin_url="", email=""):
        return ClayEnrichmentResult(status="error", error="not configured")


def _page(*, url: str, title: str, text: str, priority_score: int = 90) -> CrawledPageRecord:
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    return CrawledPageRecord(
        id=1,
        job_id="job-1",
        url=url,
        final_url=url,
        title=title,
        text=text,
        text_preview=text[:200],
        text_length=len(text),
        priority_score=priority_score,
        depth=1,
        status_code=200,
        fetched_at=fetched_at,
    )


def _tool_call(call_id: str, name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


def _response(*, content=None, tool_calls=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._responses.pop(0)


class _FakeClient:
    def __init__(self, responses):
        self.chat = SimpleNamespace(completions=_FakeCompletions(responses))

    def close(self):
        pass


_PROMPT = AnalysisPromptConfig(
    system_prompt="You are a GTM analyst with tools.",
    user_prompt_template="Seed: {seed_url}\nPages: {page_count}",
)


def _settings() -> Settings:
    return Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_model="muse-spark-1.1",
        enable_pre_enrichment=False,
    )


def _pages() -> list[CrawledPageRecord]:
    return [
        _page(url="https://example.com/pricing", title="Pricing", text="Plans for RevOps.", priority_score=95),
        _page(url="https://example.com/about", title="About", text="Acme automates research.", priority_score=80),
    ]


def test_agentic_analyzer_explores_then_submits_report():
    client = _FakeClient(
        [
            _response(tool_calls=[_tool_call("c1", "list_pages", {})]),
            _response(tool_calls=[_tool_call("c2", "read_page", {"url": "https://example.com/pricing"})]),
            _response(
                tool_calls=[
                    _tool_call(
                        "c3",
                        "submit_report",
                        {
                            "company_summary": "Acme automates GTM workflows.",
                            "positioning": "Fastest automation for RevOps.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        _pages(),
        seed_url="https://example.com/",
        settings=_settings(),
        prompt_config=_PROMPT,
        client=client,
    )

    assert result.report.company_summary == "Acme automates GTM workflows."
    assert result.pages_read == 1
    assert result.iterations == 3
    assert result.stop_reason == "completed"


def test_agentic_analyzer_produces_qualification_with_icp_profile():
    profile = ICPProfile(
        id="icp-1",
        name="Transcend privacy",
        offering="Privacy automation",
        target_industries=["SaaS"],
    )
    qualification_prompt = AnalysisPromptConfig(
        system_prompt="You qualify accounts for a seller.",
        user_prompt_template="Seed: {seed_url}\nPages: {page_count}\nSeller:\n{icp_block}",
    )
    client = _FakeClient(
        [
            _response(tool_calls=[_tool_call("c1", "list_pages", {})]),
            _response(
                tool_calls=[
                    _tool_call(
                        "c2",
                        "submit_report",
                        {
                            "company_summary": "Acme automates GTM workflows.",
                            "positioning": "Fastest automation for RevOps.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                            "fit_rating": "strong",
                            "fit_rationale": "Mid-market SaaS aligns with the ICP.",
                            "matched_pain_points": ["Manual research"],
                            "outreach_angles": ["Lead with automation ROI"],
                            "evidence": [
                                {
                                    "url": "https://example.com/about",
                                    "snippet": "Acme automates research.",
                                    "claim": "Automation focus",
                                }
                            ],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        _pages(),
        seed_url="https://example.com/",
        settings=_settings(),
        prompt_config=qualification_prompt,
        icp_profile=profile,
        client=client,
    )

    assert result.report.qualification is not None
    assert result.report.qualification.fit_rating == "strong"
    assert result.report.qualification.matched_pain_points == ["Manual research"]


def test_agentic_analyzer_nudges_model_to_submit_report():
    # Model answers in plain text first (no submit_report), gets nudged, then submits.
    client = _FakeClient(
        [
            _response(content="Here's the report as plain text instead of a tool call."),
            _response(
                tool_calls=[
                    _tool_call(
                        "c1",
                        "submit_report",
                        {
                            "company_summary": "Acme automates GTM workflows.",
                            "positioning": "Fastest automation for RevOps.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        _pages(),
        seed_url="https://example.com/",
        settings=_settings(),
        prompt_config=_PROMPT,
        client=client,
    )

    assert result.report.company_summary == "Acme automates GTM workflows."
    # A corrective nudge was injected before the model finally submitted.
    calls = client.chat.completions.calls
    assert len(calls) == 2
    assert any(
        m.get("role") == "user" and "submit_report" in m.get("content", "")
        for m in calls[-1]["messages"]
    )


def test_agentic_analyzer_raises_when_no_report_submitted_after_nudges():
    # Model never calls submit_report despite the nudge budget → clear failure.
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_model="muse-spark-1.1",
        agentic_submit_nudge_retries=2,
        enable_pre_enrichment=False,
    )
    client = _FakeClient([_response(content=f"no tool call {i}") for i in range(3)])

    with pytest.raises(LLMError, match="did not submit a report"):
        analyze_company_pages_agentic(
            _pages(),
            seed_url="https://example.com/",
            settings=settings,
            prompt_config=_PROMPT,
            client=client,
        )

    # Bounded: initial turn + 2 nudges, not an unbounded loop.
    assert len(client.chat.completions.calls) == 3


def test_agentic_analyzer_uses_web_search_and_fetch_url_with_no_crawl():
    # Crawl produced nothing usable; the agent researches entirely via external
    # tools: web_search -> fetch_url -> submit_report.
    search_provider = _FakeSearchProvider(
        results=[SearchResult(title="Acme news", url="https://news.example/acme", snippet="Series B")]
    )
    page_fetcher = _FakePageFetcher(
        page=FetchedPage(
            url="https://news.example/acme",
            title="Acme raises Series B",
            text="Acme, a RevOps automation vendor, raised a Series B to expand.",
        )
    )
    client = _FakeClient(
        [
            _response(tool_calls=[_tool_call("c1", "list_pages", {})]),
            _response(tool_calls=[_tool_call("c2", "web_search", {"query": "Acme funding"})]),
            _response(
                tool_calls=[_tool_call("c3", "fetch_url", {"url": "https://news.example/acme"})]
            ),
            _response(
                tool_calls=[
                    _tool_call(
                        "c4",
                        "submit_report",
                        {
                            "company_summary": "Acme automates RevOps workflows.",
                            "positioning": "Automation for revenue teams.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        [],
        seed_url="https://acme.example/",
        settings=_settings(),
        prompt_config=_PROMPT,
        client=client,
        search_provider=search_provider,
        page_fetcher=page_fetcher,
    )

    assert result.report.company_summary == "Acme automates RevOps workflows."
    assert search_provider.calls == [("Acme funding", 5)]
    assert page_fetcher.calls == ["https://news.example/acme"]
    assert result.stop_reason == "completed"


def test_agentic_analyzer_uses_clay_enrich_then_submits_report():
    # The agent fills a firmographics gap via the paid clay_enrich tool, then submits.
    clay_provider = _FakeClayProvider(
        result=ClayEnrichmentResult(
            status="ok",
            data={"headcount": 250, "funding": "Series B"},
            credits_used=5,
        )
    )
    client = _FakeClient(
        [
            _response(tool_calls=[_tool_call("c1", "list_pages", {})]),
            _response(
                tool_calls=[
                    _tool_call("c2", "clay_enrich", {"domain": "acme.com", "fields": ["headcount"]})
                ]
            ),
            _response(
                tool_calls=[
                    _tool_call(
                        "c3",
                        "submit_report",
                        {
                            "company_summary": "Acme automates RevOps workflows.",
                            "positioning": "Automation for revenue teams.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        _pages(),
        seed_url="https://acme.example/",
        settings=_settings(),
        prompt_config=_PROMPT,
        client=client,
        clay_provider=clay_provider,
        clay_company_enrich_enabled=True,
    )

    assert result.report.company_summary == "Acme automates RevOps workflows."
    assert clay_provider.calls == [("acme.com", "company", ("headcount",))]
    assert result.stop_reason == "completed"


def test_agentic_analyzer_nudge_still_works_with_external_tools():
    # External tools are offered, but the model still answers in plain text first;
    # the submit-nudge must recover it into a submit_report call.
    search_provider = _FakeSearchProvider(results=[])
    page_fetcher = _FakePageFetcher(
        page=FetchedPage(url="https://x.example", title="X", text="text")
    )
    client = _FakeClient(
        [
            _response(content="Plain-text answer instead of a tool call."),
            _response(
                tool_calls=[
                    _tool_call(
                        "c1",
                        "submit_report",
                        {
                            "company_summary": "Acme automates GTM workflows.",
                            "positioning": "Fastest automation for RevOps.",
                            "icp": "Mid-market B2B SaaS.",
                            "pain_points": ["Manual research"],
                        },
                    )
                ]
            ),
        ]
    )

    result = analyze_company_pages_agentic(
        _pages(),
        seed_url="https://example.com/",
        settings=_settings(),
        prompt_config=_PROMPT,
        client=client,
        search_provider=search_provider,
        page_fetcher=page_fetcher,
    )

    assert result.report.company_summary == "Acme automates GTM workflows."
    calls = client.chat.completions.calls
    assert any(
        m.get("role") == "user" and "submit_report" in m.get("content", "")
        for m in calls[-1]["messages"]
    )
