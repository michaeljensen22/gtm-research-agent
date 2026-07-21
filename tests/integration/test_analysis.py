import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from gtm_research_agent.db.repository import JOB_STATUS_COMPLETE
from gtm_research_agent.main import create_app
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_PAGE_BUDGET_REACHED,
    CrawledPage,
    SiteCrawlResult,
    SiteCrawlStats,
)


def _agent_tool_call(call_id: str, name: str, arguments: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


def _agent_response(*, content=None, tool_calls=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _FakeAgentClient:
    def __init__(self, responses):
        completions = SimpleNamespace(create=lambda **kwargs: responses.pop(0))
        self.chat = SimpleNamespace(completions=completions)

    def close(self):
        pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("LLM_PROVIDER", "meta")
    monkeypatch.setenv("MODEL_API_KEY", "test-key")
    monkeypatch.setattr(
        "gtm_research_agent.services.crawler.url_safety.resolve_hostname",
        lambda _host: ["93.184.216.34"],
    )
    monkeypatch.setattr(
        "gtm_research_agent.services.crawler.robots.RobotsChecker._fetch_robots_txt",
        lambda _self, _origin: None,
    )
    with TestClient(create_app()) as test_client:
        yield test_client


def _sample_crawl_result() -> SiteCrawlResult:
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    completed_at = datetime(2026, 7, 16, 20, 1, tzinfo=UTC)
    return SiteCrawlResult(
        seed_url="https://example.com/",
        pages=[
            CrawledPage(
                url="https://example.com/pricing",
                final_url="https://example.com/pricing",
                status_code=200,
                title="Pricing",
                text=(
                    "Plans for mid-market SaaS teams with full extracted text. Acme offers "
                    "account discovery, ICP scoring, and CRM sync across Startup, Growth, and "
                    "Enterprise tiers with transparent monthly and annual billing so RevOps "
                    "teams can automate their GTM research end to end."
                ),
                text_preview="Plans for mid-market SaaS teams...",
                text_length=250,
                priority_score=95,
                depth=1,
                fetched_at=fetched_at,
            )
        ],
        stats=SiteCrawlStats(
            pages_crawled=1,
            pages_discovered=2,
            pages_skipped_robots=0,
            pages_skipped_excluded=0,
            pages_skipped_duplicate=0,
            pages_skipped_prefix_cap=0,
            fetch_errors=0,
        ),
        stopped_reason=STOPPED_PAGE_BUDGET_REACHED,
        completed_at=completed_at,
    )


def _complete_crawl_job(client: TestClient) -> str:
    with patch(
        "gtm_research_agent.services.jobs.crawl_job_runner.crawl_site",
        return_value=_sample_crawl_result(),
    ):
        response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )

    assert response.status_code == 202
    return response.json()["job_id"]


def test_analyze_crawl_job_returns_202_and_job_id(client, monkeypatch):
    # Force single-shot so the patched analyze_company_pages is actually used;
    # otherwise the background job runs the agentic path against a real client.
    monkeypatch.setenv("ANALYSIS_MODE", "single_shot")
    crawl_job_id = _complete_crawl_job(client)
    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research"],
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=report,
    ):
        response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "queued"
    assert data["crawl_job_id"] == crawl_job_id
    assert "job_id" in data


def test_get_analysis_job_status_returns_complete_report(client, monkeypatch):
    monkeypatch.setenv("ANALYSIS_MODE", "single_shot")
    crawl_job_id = _complete_crawl_job(client)
    report = AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research"],
    )

    with patch(
        "gtm_research_agent.services.jobs.analysis_job_runner.analyze_company_pages",
        return_value=report,
    ):
        create_response = client.post(f"/research/analyze/{crawl_job_id}")

    analysis_job_id = create_response.json()["job_id"]
    status_response = client.get(f"/research/analyze/{analysis_job_id}")

    assert status_response.status_code == 200
    data = status_response.json()
    assert data["status"] == JOB_STATUS_COMPLETE
    assert data["report"]["company_summary"] == "Acme automates GTM workflows."
    assert data["page_count"] == 1
    assert data["model"] == "muse-spark-1.1"


def test_agentic_analysis_end_to_end(client):
    crawl_job_id = _complete_crawl_job(client)
    responses = [
        _agent_response(tool_calls=[_agent_tool_call("c1", "list_pages", {})]),
        _agent_response(
            tool_calls=[_agent_tool_call("c2", "read_page", {"url": "https://example.com/pricing"})]
        ),
        _agent_response(
            tool_calls=[
                _agent_tool_call(
                    "c3",
                    "submit_report",
                    {
                        "company_summary": "Acme automates GTM workflows.",
                        "positioning": "Fastest automation for RevOps.",
                        "icp": "Mid-market B2B SaaS teams.",
                        "pain_points": ["Manual research"],
                    },
                )
            ]
        ),
    ]

    with patch(
        "gtm_research_agent.services.llm.client.build_llm_client",
        return_value=_FakeAgentClient(responses),
    ):
        create_response = client.post(f"/research/analyze/{crawl_job_id}")

    analysis_job_id = create_response.json()["job_id"]
    status_response = client.get(f"/research/analyze/{analysis_job_id}")

    data = status_response.json()
    assert data["status"] == JOB_STATUS_COMPLETE
    assert data["report"]["company_summary"] == "Acme automates GTM workflows."
    assert data["report"]["pain_points"] == ["Manual research"]
    assert data["page_count"] == 1
    assert data["model"] == "muse-spark-1.1"


def _create_icp_profile(client: TestClient) -> str:
    response = client.post(
        "/research/icp-profiles",
        json={
            "name": "Transcend privacy",
            "offering": "Privacy and data governance automation",
            "target_industries": ["SaaS", "Fintech"],
            "target_company_size": "mid-market to enterprise",
            "target_personas": ["CISO", "Head of Privacy"],
            "pain_points_solved": ["Manual DSAR handling"],
            "disqualifiers": ["No EU/CA customers"],
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_icp_profile_crud_lifecycle(client):
    profile_id = _create_icp_profile(client)

    get_response = client.get(f"/research/icp-profiles/{profile_id}")
    assert get_response.status_code == 200
    assert get_response.json()["name"] == "Transcend privacy"
    assert get_response.json()["target_industries"] == ["SaaS", "Fintech"]

    list_response = client.get("/research/icp-profiles")
    assert list_response.status_code == 200
    assert any(p["id"] == profile_id for p in list_response.json())

    delete_response = client.delete(f"/research/icp-profiles/{profile_id}")
    assert delete_response.status_code == 204
    assert client.get(f"/research/icp-profiles/{profile_id}").status_code == 404


def test_get_missing_icp_profile_returns_404(client):
    response = client.get("/research/icp-profiles/missing-profile")

    assert response.status_code == 404
    assert response.json()["profile_id"] == "missing-profile"


def test_analyze_with_missing_icp_profile_returns_404(client):
    crawl_job_id = _complete_crawl_job(client)

    response = client.post(
        f"/research/analyze/{crawl_job_id}",
        json={"icp_profile_id": "missing-profile"},
    )

    assert response.status_code == 404
    assert response.json()["profile_id"] == "missing-profile"


def test_agentic_qualification_end_to_end(client):
    profile_id = _create_icp_profile(client)
    crawl_job_id = _complete_crawl_job(client)
    responses = [
        _agent_response(tool_calls=[_agent_tool_call("c1", "list_pages", {})]),
        _agent_response(
            tool_calls=[
                _agent_tool_call(
                    "c2",
                    "submit_report",
                    {
                        "company_summary": "Acme automates GTM workflows.",
                        "positioning": "Fastest automation for RevOps.",
                        "icp": "Mid-market B2B SaaS teams.",
                        "pain_points": ["Manual research"],
                        "fit_rating": "strong",
                        "fit_rationale": "Mid-market SaaS with clear privacy needs.",
                        "matched_pain_points": ["Manual research"],
                        "outreach_angles": ["Lead with DSAR automation ROI"],
                        "evidence": [
                            {
                                "url": "https://example.com/",
                                "snippet": "Acme helps revenue teams automate research.",
                                "claim": "RevOps automation",
                            }
                        ],
                    },
                )
            ]
        ),
    ]

    with patch(
        "gtm_research_agent.services.llm.client.build_llm_client",
        return_value=_FakeAgentClient(responses),
    ):
        create_response = client.post(
            f"/research/analyze/{crawl_job_id}",
            json={"icp_profile_id": profile_id},
        )

    assert create_response.status_code == 202
    assert create_response.json()["icp_profile_id"] == profile_id

    analysis_job_id = create_response.json()["job_id"]
    status_response = client.get(f"/research/analyze/{analysis_job_id}")

    data = status_response.json()
    assert data["status"] == JOB_STATUS_COMPLETE
    assert data["icp_profile_id"] == profile_id
    qualification = data["report"]["qualification"]
    assert qualification is not None
    assert qualification["fit_rating"] == "strong"
    assert qualification["outreach_angles"] == ["Lead with DSAR automation ROI"]


def test_analyze_missing_crawl_job_returns_404(client):
    response = client.post("/research/analyze/missing-crawl-job")

    assert response.status_code == 404
    assert response.json()["job_id"] == "missing-crawl-job"


def test_analyze_incomplete_crawl_job_returns_409(client):
    with patch("gtm_research_agent.api.routes.research.run_crawl_job"):
        create_response = client.post(
            "/research/crawl/site",
            json={"url": "https://example.com", "max_pages": 3},
        )

    crawl_job_id = create_response.json()["job_id"]
    response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 409
    assert response.json()["status"] == "queued"


def test_analyze_without_llm_api_key_returns_503(client, monkeypatch):
    monkeypatch.delenv("MODEL_API_KEY", raising=False)

    crawl_job_id = _complete_crawl_job(client)

    response = client.post(f"/research/analyze/{crawl_job_id}")

    assert response.status_code == 503
    assert "MODEL_API_KEY" in response.json()["detail"]


def test_get_missing_analysis_job_returns_404(client):
    response = client.get("/research/analyze/missing-analysis-job")

    assert response.status_code == 404
    assert response.json()["job_id"] == "missing-analysis-job"
