import json
from datetime import UTC, datetime

from gtm_research_agent.core.exceptions import FetchError, RobotsDisallowedError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentResult
from gtm_research_agent.services.analysis.research_tools import (
    CLAY_ENRICH_PERSON_TOOL,
    CLAY_ENRICH_TOOL,
    CLAY_FIND_PEOPLE_TOOL,
    FETCH_URL_TOOL,
    LIST_JOB_OPENINGS_TOOL,
    SUBMIT_REPORT_TOOL,
    WEB_SEARCH_TOOL,
    ResearchToolbox,
)
from gtm_research_agent.services.analysis.url_fetcher import FetchedPage
from gtm_research_agent.services.analysis.web_search import SearchResult


class _FakeSearchProvider:
    """Records queries and returns canned results without touching the network."""

    def __init__(self, results=None, error=None):
        self._results = results or []
        self._error = error
        self.calls = []

    def search(self, query, max_results):
        self.calls.append((query, max_results))
        if self._error is not None:
            raise self._error
        return list(self._results)


class _FakePageFetcher:
    """Returns a canned page or raises to simulate robots/transport failures."""

    def __init__(self, page=None, error=None):
        self._page = page
        self._error = error
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)
        if self._error is not None:
            raise self._error
        return self._page


class _FakeClayProvider:
    """Returns a canned enrichment result or raises to simulate a provider crash."""

    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.calls = []
        self.find_people_calls = []
        self.enrich_person_calls = []

    def enrich(self, domain, entity_type, fields):
        self.calls.append((domain, entity_type, tuple(fields)))
        if self._error is not None:
            raise self._error
        return self._result

    def find_people(self, domain):
        self.find_people_calls.append(domain)
        if self._error is not None:
            raise self._error
        return self._result or ClayEnrichmentResult(status="error", error="not configured")

    def enrich_person(self, *, linkedin_url="", email=""):
        self.enrich_person_calls.append((linkedin_url, email))
        if self._error is not None:
            raise self._error
        return self._result or ClayEnrichmentResult(status="error", error="not configured")


def _icp_evidence():
    return [
        {
            "url": "https://example.com/pricing",
            "snippet": "Plans for RevOps teams.",
            "claim": "Sells to RevOps",
        }
    ]


def _icp_submit_args(**overrides):
    args = _submit_args(
        fit_rating="strong",
        fit_rationale="Runs RevOps and mentions manual handoffs.",
        matched_pain_points=["Manual research"],
        outreach_angles=["Lead with automation ROI"],
        evidence=_icp_evidence(),
    )
    args.update(overrides)
    return args


def _icp_profile() -> ICPProfile:
    return ICPProfile(
        id="icp-1",
        name="Transcend privacy",
        offering="Privacy automation platform",
        target_industries=["SaaS"],
        target_company_size="mid-market",
        target_personas=["CISO"],
        pain_points_solved=["Manual DSAR handling"],
        disqualifiers=[],
    )


def _submit_args(**overrides):
    args = {
        "company_summary": "Acme automates GTM workflows.",
        "positioning": "Fastest automation for RevOps.",
        "icp": "Mid-market B2B SaaS.",
        "pain_points": ["Manual research"],
    }
    args.update(overrides)
    return args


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


def _toolbox() -> ResearchToolbox:
    return ResearchToolbox(
        pages=[
            _page(
                url="https://example.com/pricing",
                title="Pricing",
                text="Plans start at $99/month for RevOps teams.",
                priority_score=95,
            ),
            _page(
                url="https://example.com/about",
                title="About",
                text="Acme helps revenue teams automate account research.",
                priority_score=80,
            ),
        ]
    )


def test_tool_schemas_include_all_tools():
    names = {schema["function"]["name"] for schema in _toolbox().tool_schemas()}

    assert names == {"list_pages", "read_page", "search_pages", SUBMIT_REPORT_TOOL}


def test_list_pages_returns_pages_ordered_by_priority():
    result = json.loads(_toolbox().execute("list_pages", {}))

    urls = [page["url"] for page in result["pages"]]
    assert urls == ["https://example.com/pricing", "https://example.com/about"]


def test_read_page_returns_full_text_and_tracks_reads():
    toolbox = _toolbox()

    result = json.loads(toolbox.execute("read_page", {"url": "https://example.com/pricing"}))

    assert "Plans start at $99/month" in result["text"]
    assert toolbox.pages_read == {"https://example.com/pricing"}


def test_read_page_returns_error_for_unknown_url():
    result = json.loads(_toolbox().execute("read_page", {"url": "https://example.com/missing"}))

    assert "error" in result


def test_search_pages_finds_matching_pages():
    result = json.loads(_toolbox().execute("search_pages", {"query": "account research"}))

    assert result["matches"]
    assert result["matches"][0]["url"] == "https://example.com/about"


def test_submit_report_sets_report_and_marks_complete():
    toolbox = _toolbox()
    assert toolbox.is_complete() is False

    toolbox.execute(
        SUBMIT_REPORT_TOOL,
        {
            "company_summary": "Acme automates GTM workflows.",
            "positioning": "Fastest automation for RevOps.",
            "icp": "Mid-market B2B SaaS.",
            "pain_points": ["Manual research", "Slow handoffs"],
        },
    )

    assert toolbox.is_complete() is True
    report = toolbox.report()
    assert report is not None
    assert report.company_summary == "Acme automates GTM workflows."
    assert report.pain_points == ["Manual research", "Slow handoffs"]


def test_submit_report_coerces_string_pain_points():
    toolbox = _toolbox()

    toolbox.execute(
        SUBMIT_REPORT_TOOL,
        {
            "company_summary": "Summary",
            "positioning": "Positioning",
            "icp": "ICP",
            "pain_points": "Single pain point",
        },
    )

    report = toolbox.report()
    assert report is not None
    assert report.pain_points == ["Single pain point"]


def test_unknown_tool_returns_error():
    result = json.loads(_toolbox().execute("nonexistent", {}))

    assert "error" in result


def _submit_report_schema(toolbox: ResearchToolbox) -> dict:
    for schema in toolbox.tool_schemas():
        if schema["function"]["name"] == SUBMIT_REPORT_TOOL:
            return schema["function"]["parameters"]
    raise AssertionError("submit_report schema not found")


def test_submit_report_schema_omits_qualification_without_icp():
    schema = _submit_report_schema(_toolbox())

    assert "fit_rating" not in schema["properties"]
    assert "fit_rating" not in schema["required"]


def test_submit_report_schema_requires_qualification_with_icp():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    schema = _submit_report_schema(toolbox)

    assert "fit_rating" in schema["properties"]
    assert "outreach_angles" in schema["properties"]
    assert "evidence" in schema["properties"]
    assert "target_personas" in schema["properties"]
    for field in (
        "fit_rating",
        "fit_rationale",
        "matched_pain_points",
        "outreach_angles",
        "evidence",
    ):
        assert field in schema["required"]


def test_submit_report_builds_qualification_when_icp_present():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args())

    report = toolbox.report()
    assert report is not None
    assert report.qualification is not None
    assert report.qualification.fit_rating == "strong"
    assert report.qualification.matched_pain_points == ["Manual research"]
    assert report.qualification.outreach_angles == ["Lead with automation ROI"]
    assert len(report.evidence) == 1
    assert report.qualification.evidence[0].url == "https://example.com/pricing"


def test_submit_report_leaves_qualification_none_without_icp():
    toolbox = _toolbox()

    toolbox.execute(SUBMIT_REPORT_TOOL, _submit_args())

    report = toolbox.report()
    assert report is not None
    assert report.qualification is None


def test_submit_report_rejects_empty_required_field():
    toolbox = _toolbox()

    result = json.loads(toolbox.execute(SUBMIT_REPORT_TOOL, _submit_args(company_summary="   ")))

    assert "error" in result
    assert "company_summary" in result["error"]
    assert toolbox.report() is None
    assert toolbox.is_complete() is False


def test_submit_report_rejects_empty_pain_points():
    toolbox = _toolbox()

    result = json.loads(toolbox.execute(SUBMIT_REPORT_TOOL, _submit_args(pain_points=[])))

    assert "error" in result
    assert "pain_points" in result["error"]
    assert toolbox.report() is None


def test_submit_report_rejects_invalid_fit_rating_in_icp_mode():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    result = json.loads(
        toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args(fit_rating="excellent"))
    )

    assert "error" in result
    assert "fit_rating" in result["error"]
    assert toolbox.report() is None


def test_submit_report_rejects_missing_fit_rationale_in_icp_mode():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    result = json.loads(
        toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args(fit_rationale=""))
    )

    assert "error" in result
    assert "fit_rationale" in result["error"]
    assert toolbox.report() is None


def test_submit_report_rejects_missing_evidence_in_icp_mode():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    result = json.loads(toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args(evidence=[])))

    assert "error" in result
    assert "evidence" in result["error"]
    assert toolbox.report() is None


def test_submit_report_evidence_and_personas_round_trip():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    toolbox.execute(
        SUBMIT_REPORT_TOOL,
        _icp_submit_args(
            evidence=[
                {
                    "url": "https://example.com/about",
                    "snippet": "Privacy automation for mid-market SaaS.",
                    "claim": "Privacy focus",
                }
            ],
            target_personas=[
                {
                    "name": "Jordan Lee",
                    "title": "CISO",
                    "linkedin_url": "https://linkedin.com/in/jordan",
                    "rationale": "Owns privacy program",
                }
            ],
        ),
    )

    report = toolbox.report()
    assert report is not None
    assert report.evidence[0].claim == "Privacy focus"
    assert report.qualification is not None
    assert report.qualification.target_personas[0].name == "Jordan Lee"
    assert report.qualification.target_personas[0].title == "CISO"


def test_submit_report_accepts_valid_args_after_rejection():
    toolbox = ResearchToolbox(pages=_toolbox().pages, icp_profile=_icp_profile())

    rejected = json.loads(toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args(fit_rating="bogus")))
    assert "error" in rejected
    assert toolbox.report() is None

    toolbox.execute(SUBMIT_REPORT_TOOL, _icp_submit_args(fit_rating="moderate"))

    report = toolbox.report()
    assert report is not None
    assert report.qualification is not None
    assert report.qualification.fit_rating == "moderate"


# --- External research tools: web_search + fetch_url -------------------------


def _tool_names(toolbox: ResearchToolbox) -> set[str]:
    return {schema["function"]["name"] for schema in toolbox.tool_schemas()}


def test_external_tools_absent_when_no_providers_injected():
    names = _tool_names(_toolbox())

    assert WEB_SEARCH_TOOL not in names
    assert FETCH_URL_TOOL not in names


def test_web_search_schema_present_when_provider_injected():
    toolbox = ResearchToolbox(pages=_toolbox().pages, search_provider=_FakeSearchProvider())

    assert WEB_SEARCH_TOOL in _tool_names(toolbox)
    assert FETCH_URL_TOOL not in _tool_names(toolbox)


def test_fetch_url_schema_present_when_fetcher_injected():
    toolbox = ResearchToolbox(pages=_toolbox().pages, page_fetcher=_FakePageFetcher())

    assert FETCH_URL_TOOL in _tool_names(toolbox)
    assert WEB_SEARCH_TOOL not in _tool_names(toolbox)


def test_web_search_dispatches_to_provider_and_normalizes_results():
    provider = _FakeSearchProvider(
        results=[
            SearchResult(title="Acme raises Series B", url="https://news.example/acme", snippet="..."),
            SearchResult(title="Acme careers", url="https://acme.example/careers", snippet="Hiring"),
        ]
    )
    toolbox = ResearchToolbox(
        pages=_toolbox().pages, search_provider=provider, web_search_max_results=5
    )

    result = json.loads(toolbox.execute(WEB_SEARCH_TOOL, {"query": "Acme funding"}))

    assert provider.calls == [("Acme funding", 5)]
    assert result["query"] == "Acme funding"
    assert result["results"][0] == {
        "title": "Acme raises Series B",
        "url": "https://news.example/acme",
        "snippet": "...",
    }
    assert len(result["results"]) == 2


def test_web_search_caps_requested_max_results():
    provider = _FakeSearchProvider(results=[])
    toolbox = ResearchToolbox(pages=_toolbox().pages, search_provider=provider)

    toolbox.execute(WEB_SEARCH_TOOL, {"query": "acme", "max_results": 999})

    # Requested value is clamped to the hard ceiling (10), never passed through raw.
    assert provider.calls[0][1] == 10


def test_web_search_provider_error_returns_clean_error_result():
    provider = _FakeSearchProvider(error=RuntimeError("rate limited"))
    toolbox = ResearchToolbox(pages=_toolbox().pages, search_provider=provider)

    result = json.loads(toolbox.execute(WEB_SEARCH_TOOL, {"query": "acme"}))

    assert "error" in result
    assert result["results"] == []


def test_fetch_url_returns_extracted_text_for_allowed_url():
    fetcher = _FakePageFetcher(
        page=FetchedPage(
            url="https://acme.example/careers",
            title="Careers at Acme",
            text="We are hiring platform engineers to scale our data pipeline.",
        )
    )
    toolbox = ResearchToolbox(pages=_toolbox().pages, page_fetcher=fetcher)

    result = json.loads(
        toolbox.execute(FETCH_URL_TOOL, {"url": "https://acme.example/careers"})
    )

    assert fetcher.calls == ["https://acme.example/careers"]
    assert result["title"] == "Careers at Acme"
    assert "hiring platform engineers" in result["text"]
    assert result["truncated"] is False


def test_fetch_url_robots_disallowed_returns_error_without_raising():
    fetcher = _FakePageFetcher(
        error=RobotsDisallowedError("disallowed", url="https://acme.example/private")
    )
    toolbox = ResearchToolbox(pages=_toolbox().pages, page_fetcher=fetcher)

    # Must NOT raise — the loop has to keep going and let the agent recover.
    result = json.loads(
        toolbox.execute(FETCH_URL_TOOL, {"url": "https://acme.example/private"})
    )

    assert "error" in result
    assert "robots.txt" in result["error"]


def test_fetch_url_fetch_failure_returns_clean_error():
    fetcher = _FakePageFetcher(error=FetchError("HTTP 500", url="https://acme.example/x"))
    toolbox = ResearchToolbox(pages=_toolbox().pages, page_fetcher=fetcher)

    result = json.loads(toolbox.execute(FETCH_URL_TOOL, {"url": "https://acme.example/x"}))

    assert "error" in result


def test_web_search_and_fetch_url_report_unavailable_when_disabled():
    toolbox = _toolbox()  # no providers injected

    search_result = json.loads(toolbox.execute(WEB_SEARCH_TOOL, {"query": "acme"}))
    fetch_result = json.loads(toolbox.execute(FETCH_URL_TOOL, {"url": "https://acme.example"}))

    assert "error" in search_result
    assert "error" in fetch_result


# --- Optional paid enrichment tool: clay_enrich -----------------------------


def test_clay_enrich_schema_absent_when_no_provider_injected():
    assert CLAY_ENRICH_TOOL not in _tool_names(_toolbox())


def test_clay_enrich_schema_present_only_when_provider_injected():
    toolbox = ResearchToolbox(pages=_toolbox().pages, clay_provider=_FakeClayProvider())

    assert CLAY_ENRICH_TOOL in _tool_names(toolbox)
    # The other external tools stay absent unless their own providers are injected.
    assert WEB_SEARCH_TOOL not in _tool_names(toolbox)
    assert FETCH_URL_TOOL not in _tool_names(toolbox)


def test_clay_enrich_dispatches_to_provider_and_normalizes_json():
    provider = _FakeClayProvider(
        result=ClayEnrichmentResult(
            status="ok",
            data={"headcount": 250, "industry": "SaaS"},
            credits_used=5,
        )
    )
    toolbox = ResearchToolbox(pages=_toolbox().pages, clay_provider=provider)

    result = json.loads(
        toolbox.execute(
            CLAY_ENRICH_TOOL,
            {"domain": "acme.com", "entity_type": "company", "fields": ["headcount"]},
        )
    )

    assert provider.calls == [("acme.com", "company", ("headcount",))]
    assert result == {
        "domain": "acme.com",
        "status": "ok",
        "data": {"headcount": 250, "industry": "SaaS"},
        "credits_used": 5,
        "error": None,
    }


def test_clay_enrich_defaults_entity_type_and_coerces_string_fields():
    provider = _FakeClayProvider(result=ClayEnrichmentResult(status="ok"))
    toolbox = ResearchToolbox(
        pages=_toolbox().pages, clay_provider=provider, clay_entity_type="company"
    )

    # entity_type omitted → default; fields given as a bare string → coerced to a list.
    toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "acme.com", "fields": "funding"})

    assert provider.calls == [("acme.com", "company", ("funding",))]


def test_clay_enrich_invalid_entity_type_falls_back_to_default():
    provider = _FakeClayProvider(result=ClayEnrichmentResult(status="ok"))
    toolbox = ResearchToolbox(
        pages=_toolbox().pages, clay_provider=provider, clay_entity_type="company"
    )

    toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "acme.com", "entity_type": "bogus"})

    assert provider.calls[0][1] == "company"


def test_clay_enrich_provider_failure_returns_clean_error_no_exception():
    provider = _FakeClayProvider(error=RuntimeError("subprocess boom"))
    toolbox = ResearchToolbox(pages=_toolbox().pages, clay_provider=provider)

    # Must NOT raise — the loop keeps going with a clean error result.
    result = json.loads(toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "acme.com"}))

    assert result["status"] == "error"
    assert "error" in result
    assert result["data"] == {}


def test_clay_enrich_error_result_is_passed_through():
    provider = _FakeClayProvider(
        result=ClayEnrichmentResult(status="timeout", error="timed out after 20 polls")
    )
    toolbox = ResearchToolbox(pages=_toolbox().pages, clay_provider=provider)

    result = json.loads(toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "acme.com"}))

    assert result["status"] == "timeout"
    assert "timed out" in result["error"]


def test_clay_enrich_reports_unavailable_when_no_provider():
    toolbox = _toolbox()  # no clay provider injected

    result = json.loads(toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "acme.com"}))

    assert "error" in result


def test_clay_enrich_requires_non_empty_domain():
    provider = _FakeClayProvider(result=ClayEnrichmentResult(status="ok"))
    toolbox = ResearchToolbox(pages=_toolbox().pages, clay_provider=provider)

    result = json.loads(toolbox.execute(CLAY_ENRICH_TOOL, {"domain": "   "}))

    assert result["status"] == "error"
    assert provider.calls == []


# --- Job boards + Clay people tools -----------------------------------------


class _FakeJobBoardProvider:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.calls = []

    def list_openings(self, domain, *, max_jobs=25, engineering_only=True):
        self.calls.append((domain, max_jobs, engineering_only))
        if self._error is not None:
            raise self._error
        return self._result


def test_list_job_openings_schema_and_dispatch():
    from gtm_research_agent.services.analysis.job_boards import JobBoardResult, JobOpening

    provider = _FakeJobBoardProvider(
        result=JobBoardResult(
            status="ok",
            domain="acme.com",
            slug="acme",
            jobs=[
                JobOpening(
                    title="Software Engineer",
                    url="https://jobs.example/1",
                    source="ashby",
                )
            ],
            sources_tried=["ashby", "greenhouse", "lever"],
        )
    )
    toolbox = ResearchToolbox(
        pages=_toolbox().pages, job_board_provider=provider, job_board_max_jobs=10
    )

    assert LIST_JOB_OPENINGS_TOOL in _tool_names(toolbox)
    result = json.loads(
        toolbox.execute(LIST_JOB_OPENINGS_TOOL, {"domain": "acme.com", "max_jobs": 5})
    )

    assert provider.calls == [("acme.com", 5, True)]
    assert result["status"] == "ok"
    assert result["jobs"][0]["title"] == "Software Engineer"


def test_list_job_openings_absent_without_provider():
    assert LIST_JOB_OPENINGS_TOOL not in _tool_names(_toolbox())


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


def test_lookup_sec_filings_schema_and_dispatch():
    from gtm_research_agent.services.analysis.research_tools import LOOKUP_SEC_FILINGS_TOOL
    from gtm_research_agent.services.analysis.sec_edgar import SecEdgarResult, SecFiling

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
                    url="https://www.sec.gov/x",
                )
            ],
            excerpt="Business...",
        )
    )
    toolbox = ResearchToolbox(
        pages=_toolbox().pages,
        sec_edgar_provider=provider,
        sec_edgar_max_filings=3,
    )

    assert LOOKUP_SEC_FILINGS_TOOL in _tool_names(toolbox)
    result = json.loads(
        toolbox.execute(LOOKUP_SEC_FILINGS_TOOL, {"query": "AAPL", "max_filings": 2})
    )

    assert provider.calls == [("AAPL", 2, None)]
    assert result["status"] == "ok"
    assert result["ticker"] == "AAPL"
    assert result["filings"][0]["form"] == "10-K"


def test_lookup_sec_filings_absent_without_provider():
    from gtm_research_agent.services.analysis.research_tools import LOOKUP_SEC_FILINGS_TOOL

    assert LOOKUP_SEC_FILINGS_TOOL not in _tool_names(_toolbox())


def test_clay_find_people_gated_by_flag():
    provider = _FakeClayProvider(
        result=ClayEnrichmentResult(status="ok", data={"people": [{"name": "Ada"}]})
    )
    gated_off = ResearchToolbox(pages=_toolbox().pages, clay_provider=provider)
    gated_on = ResearchToolbox(
        pages=_toolbox().pages,
        clay_provider=provider,
        clay_find_people_enabled=True,
    )

    assert CLAY_FIND_PEOPLE_TOOL not in _tool_names(gated_off)
    assert CLAY_FIND_PEOPLE_TOOL in _tool_names(gated_on)

    result = json.loads(gated_on.execute(CLAY_FIND_PEOPLE_TOOL, {"domain": "acme.com"}))
    assert provider.find_people_calls == ["acme.com"]
    assert result["status"] == "ok"
    assert result["data"]["people"][0]["name"] == "Ada"


def test_clay_enrich_person_gated_and_dispatches():
    provider = _FakeClayProvider(
        result=ClayEnrichmentResult(status="ok", data={"title": "CISO"})
    )
    toolbox = ResearchToolbox(
        pages=_toolbox().pages,
        clay_provider=provider,
        clay_enrich_person_enabled=True,
    )

    assert CLAY_ENRICH_PERSON_TOOL in _tool_names(toolbox)
    result = json.loads(
        toolbox.execute(
            CLAY_ENRICH_PERSON_TOOL,
            {"linkedin_url": "https://linkedin.com/in/ada"},
        )
    )

    assert provider.enrich_person_calls == [("https://linkedin.com/in/ada", "")]
    assert result["status"] == "ok"
    assert result["data"]["title"] == "CISO"
