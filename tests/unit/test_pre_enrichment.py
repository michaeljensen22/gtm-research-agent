"""Offline tests for pre-enrichment gathering + prompt block formatting."""

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentResult
from gtm_research_agent.services.analysis.job_boards import JobBoardResult, JobOpening
from gtm_research_agent.services.analysis.pre_enrichment import (
    PreEnrichmentBundle,
    gather_pre_enrichment,
)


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
