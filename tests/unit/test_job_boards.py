"""Offline tests for public job-board lookups (MockTransport, no network)."""

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis.job_boards import (
    PublicJobBoardProvider,
    build_job_board_provider,
)


def _settings(**overrides) -> Settings:
    base = {"enable_job_boards": True, "http_timeout_seconds": 5.0}
    base.update(overrides)
    return Settings(**base)


def _ashby_payload():
    return {
        "jobs": [
            {
                "title": "Senior Software Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/acme/eng-1",
                "department": "Engineering",
                "location": "Remote",
            },
            {
                "title": "Account Executive",
                "jobUrl": "https://jobs.ashbyhq.com/acme/ae-1",
                "department": "Sales",
                "location": "SF",
            },
        ]
    }


def _greenhouse_payload():
    return {
        "jobs": [
            {
                "title": "Platform Engineer",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
                "location": {"name": "NYC"},
                "departments": [{"name": "Engineering"}],
            }
        ]
    }


def _lever_payload():
    return [
        {
            "text": "Backend Engineer",
            "hostedUrl": "https://jobs.lever.co/acme/be-1",
            "categories": {"team": "Engineering", "location": "Remote"},
        }
    ]


def test_build_job_board_provider_respects_flag():
    assert build_job_board_provider(_settings(enable_job_boards=False)) is None
    assert build_job_board_provider(_settings(enable_job_boards=True)) is not None


def test_list_openings_happy_path_ashby_greenhouse_lever():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "ashbyhq.com" in url:
            return httpx.Response(200, json=_ashby_payload())
        if "greenhouse.io" in url:
            return httpx.Response(200, json=_greenhouse_payload())
        if "lever.co" in url:
            return httpx.Response(200, json=_lever_payload())
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport)
    provider = PublicJobBoardProvider(_settings(), client=client)

    result = provider.list_openings("acme.com", max_jobs=10, engineering_only=True)

    assert result.status == "ok"
    assert result.domain == "acme.com"
    assert result.slug == "acme"
    assert set(result.sources_tried) == {"ashby", "greenhouse", "lever"}
    titles = {job.title for job in result.jobs}
    # Engineering filter prefers eng roles; AE may be dropped.
    assert "Senior Software Engineer" in titles
    assert "Platform Engineer" in titles
    assert "Backend Engineer" in titles
    assert "Account Executive" not in titles


def test_list_openings_empty_when_boards_return_nothing():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = PublicJobBoardProvider(
        _settings(), client=httpx.Client(transport=transport)
    )

    result = provider.list_openings("unknownco.io")

    assert result.status == "empty"
    assert result.jobs == []
    assert result.domain == "unknownco.io"


def test_list_openings_bad_domain_returns_error():
    provider = PublicJobBoardProvider(_settings(), client=httpx.Client())

    result = provider.list_openings("   ")

    assert result.status == "error"
    assert result.error is not None
    assert "domain" in result.error.lower()
