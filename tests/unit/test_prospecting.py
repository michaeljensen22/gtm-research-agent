"""Unit tests for Clay-first prospecting (offline: fake Clay + mocked LLM)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from gtm_research_agent.core.analysis_prompt_config import AnalysisPromptConfig
from gtm_research_agent.core.config import Settings
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport
from gtm_research_agent.services.analysis import prospecting as prospecting_mod
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentResult
from gtm_research_agent.services.analysis.prospecting import (
    enrich_top_people,
    map_clay_people,
    rank_people_for_icp,
    run_prospecting,
)
from gtm_research_agent.services.analysis.report_markdown import format_prospecting_markdown
from gtm_research_agent.services.llm.client import LLMCompletionResult


@dataclass
class _FakeClayProvider:
    people_data: dict[str, Any] = field(default_factory=dict)
    people_status: str = "ok"
    people_error: str | None = None
    enrich_person_calls: list[dict[str, str]] = field(default_factory=list)
    enrich_person_data: dict[str, Any] = field(default_factory=dict)

    def enrich(self, domain: str, entity_type: str, fields: list[str]) -> ClayEnrichmentResult:
        return ClayEnrichmentResult(status="ok", data={"domain": domain})

    def find_people(self, domain: str) -> ClayEnrichmentResult:
        return ClayEnrichmentResult(
            status=self.people_status,
            data=self.people_data,
            error=self.people_error,
        )

    def enrich_person(self, *, linkedin_url: str = "", email: str = "") -> ClayEnrichmentResult:
        self.enrich_person_calls.append({"linkedin_url": linkedin_url, "email": email})
        return ClayEnrichmentResult(status="ok", data=self.enrich_person_data)


def _icp() -> ICPProfile:
    return ICPProfile(
        id="icp-1",
        name="Acme Seller",
        offering="Workflow automation",
        target_industries=["SaaS"],
        target_company_size="mid-market",
        target_personas=["VP Engineering", "CTO"],
        pain_points_solved=["Backlog"],
        disqualifiers=[],
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_map_clay_people_from_nested_lists():
    data = {
        "results": [
            {
                "name": "Ada Lovelace",
                "title": "VP Engineering",
                "linkedin_url": "https://linkedin.com/in/ada",
                "email": "ada@acme.com",
            },
            {"Full Name": "Grace Hopper", "Job Title": "CTO"},
        ]
    }
    people = map_clay_people(data)
    assert len(people) == 2
    assert people[0].name == "Ada Lovelace"
    assert people[0].linkedin_url == "https://linkedin.com/in/ada"
    assert people[1].title == "CTO"


def test_rank_people_for_icp_prefers_matching_titles():
    people = [
        ProspectPerson(name="A", title="Account Executive"),
        ProspectPerson(name="B", title="VP Engineering"),
        ProspectPerson(name="C", title="CTO"),
    ]
    ranked = rank_people_for_icp(people, ["VP Engineering", "CTO"])
    assert [p.name for p in ranked] == ["B", "C", "A"]


def test_enrich_top_people_respects_cap():
    provider = _FakeClayProvider(
        enrich_person_data={"email": "enriched@acme.com", "title": "VP Eng"},
    )
    people = [
        ProspectPerson(name="A", linkedin_url="https://linkedin.com/in/a"),
        ProspectPerson(name="B", email="b@acme.com"),
        ProspectPerson(name="C", linkedin_url="https://linkedin.com/in/c"),
        ProspectPerson(name="D"),  # no contact — skipped for enrich
    ]
    enriched = enrich_top_people(
        people,
        clay_provider=provider,
        max_enrich=2,
        enrich_enabled=True,
    )
    assert len(provider.enrich_person_calls) == 2
    assert enriched[0].email == "enriched@acme.com"
    assert enriched[1].email == "enriched@acme.com"
    assert enriched[2].linkedin_url == "https://linkedin.com/in/c"
    assert enriched[3].name == "D"


def test_format_prospecting_markdown_includes_icp_and_people():
    report = ProspectingReport(
        fit_rating="strong",
        fit_rationale="Clear engineering org.",
        company_summary="Acme builds widgets.",
        people=[
            ProspectPerson(
                name="Ada Lovelace",
                title="VP Engineering",
                linkedin_url="https://linkedin.com/in/ada",
                email="ada@acme.com",
                rationale="Owns platform",
            )
        ],
    )
    md = format_prospecting_markdown(
        report,
        seed_url="https://acme.example/",
        model="muse-spark-1.1",
        icp_name="Acme Seller",
    )
    assert "# Prospecting brief" in md
    assert "**ICP:** Acme Seller" in md
    assert "**Fit: STRONG**" in md
    assert "Ada Lovelace" in md
    assert "ada@acme.com" in md
    assert "People to reach" in md


def test_run_prospecting_with_mocked_llm(monkeypatch):
    provider = _FakeClayProvider(
        people_data={
            "people": [
                {
                    "name": "Ada Lovelace",
                    "title": "VP Engineering",
                    "linkedin_url": "https://linkedin.com/in/ada",
                },
                {"name": "Bob Sales", "title": "AE", "email": "bob@acme.com"},
            ]
        },
        enrich_person_data={"email": "ada@acme.com"},
    )

    def fake_complete_chat(*_args, **_kwargs):
        return LLMCompletionResult(
            content=(
                '{"fit_rating":"moderate","fit_rationale":"Decent fit.",'
                '"company_summary":"Acme builds widgets.","evidence":[]}'
            ),
            model="test-model",
        )

    monkeypatch.setattr(prospecting_mod, "complete_chat", fake_complete_chat)

    settings = Settings(
        enable_clay_enrich=False,
        clay_find_people_routine_id="function:find",
        clay_enrich_person_routine_id="function:enrich",
        prospecting_max_people_enrich=1,
        enable_web_search=False,
        enable_fetch_url=False,
        llm_structured_output=False,
    )
    prompt = AnalysisPromptConfig(
        system_prompt="sys",
        user_prompt_template=(
            "domain={domain} seed={seed_url} icp={icp_block} ctx={context_block}"
        ),
    )

    report = run_prospecting(
        domain="acme.com",
        seed_url="https://acme.com/",
        icp_profile=_icp(),
        settings=settings,
        clay_provider=provider,
        prompt_config=prompt,
    )

    assert report.fit_rating == "moderate"
    assert report.company_summary == "Acme builds widgets."
    assert report.people[0].name == "Ada Lovelace"
    assert report.people[0].email == "ada@acme.com"
    assert len(provider.enrich_person_calls) == 1
