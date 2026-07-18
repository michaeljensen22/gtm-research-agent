import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from gtm_research_agent.core.analysis_prompt_config import AnalysisPromptConfig
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.analyzer import (
    analyze_company_pages,
    build_analysis_messages,
    build_analysis_response_format,
    parse_analysis_report,
)


class _SequenceCompletions:
    def __init__(self, contents):
        self._contents = list(contents)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        content = self._contents.pop(0)
        message = SimpleNamespace(content=content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class _SequenceClient:
    def __init__(self, contents):
        self.chat = SimpleNamespace(completions=_SequenceCompletions(contents))

    def close(self):
        pass


_VALID_PAYLOAD = json.dumps(
    {
        "company_summary": "Summary",
        "positioning": "Positioning",
        "icp": "ICP",
        "pain_points": ["Pain A"],
    }
)


def _prompt_config() -> AnalysisPromptConfig:
    return AnalysisPromptConfig(
        system_prompt="System",
        user_prompt_template="Seed URL: {seed_url}\nPages:\n{pages_content}",
    )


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


def test_build_analysis_messages_includes_page_content():
    pages = [
        _page(
            url="https://example.com/pricing",
            title="Pricing",
            text="Plans start at $99/month for teams.",
        )
    ]
    prompt_config = AnalysisPromptConfig(
        system_prompt="System instructions",
        user_prompt_template="Seed URL: {seed_url}\nPages:\n{pages_content}",
    )

    messages = build_analysis_messages(
        pages,
        seed_url="https://example.com/",
        prompt_config=prompt_config,
    )

    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "user"
    assert "https://example.com/" in messages[1]["content"]
    assert "Plans start at $99/month" in messages[1]["content"]


def test_parse_analysis_report_parses_json():
    payload = {
        "company_summary": "Acme automates GTM workflows.",
        "positioning": "Fastest workflow automation for RevOps.",
        "icp": "Mid-market B2B SaaS teams.",
        "pain_points": ["Manual research", "Slow handoffs"],
    }

    report = parse_analysis_report(json.dumps(payload))

    assert report == AnalysisReport(
        company_summary="Acme automates GTM workflows.",
        positioning="Fastest workflow automation for RevOps.",
        icp="Mid-market B2B SaaS teams.",
        pain_points=["Manual research", "Slow handoffs"],
    )


def test_parse_analysis_report_strips_markdown_fence():
    payload = json.dumps(
        {
            "company_summary": "Summary",
            "positioning": "Positioning",
            "icp": "ICP",
            "pain_points": ["Pain"],
        }
    )

    report = parse_analysis_report(f"```json\n{payload}\n```")

    assert report.company_summary == "Summary"


def test_parse_analysis_report_parses_qualification_when_present():
    payload = {
        "company_summary": "Summary",
        "positioning": "Positioning",
        "icp": "ICP",
        "pain_points": ["Pain"],
        "qualification": {
            "fit_rating": "moderate",
            "fit_rationale": "Partial overlap with the ICP.",
            "matched_pain_points": ["Pain"],
            "outreach_angles": ["Angle 1"],
            "evidence": [
                {
                    "url": "https://example.com/",
                    "snippet": "Privacy automation",
                    "claim": "Privacy focus",
                }
            ],
            "target_personas": [
                {
                    "name": "Alex Kim",
                    "title": "CISO",
                    "linkedin_url": "https://linkedin.com/in/alex",
                    "rationale": "Owns compliance",
                }
            ],
        },
    }

    report = parse_analysis_report(json.dumps(payload))

    assert report.qualification is not None
    assert report.qualification.fit_rating == "moderate"
    assert report.qualification.outreach_angles == ["Angle 1"]
    assert report.qualification.evidence[0].claim == "Privacy focus"
    assert report.qualification.target_personas[0].name == "Alex Kim"
    assert report.evidence[0].url == "https://example.com/"


def test_parse_analysis_report_parses_top_level_evidence():
    payload = {
        "company_summary": "Summary",
        "positioning": "Positioning",
        "icp": "ICP",
        "pain_points": ["Pain"],
        "evidence": [
            {"url": "https://example.com/pricing", "snippet": "Plans from $99"}
        ],
    }

    report = parse_analysis_report(json.dumps(payload))

    assert len(report.evidence) == 1
    assert report.evidence[0].snippet == "Plans from $99"
    assert report.evidence[0].claim == ""


def test_parse_analysis_report_qualification_none_when_absent():
    payload = {
        "company_summary": "Summary",
        "positioning": "Positioning",
        "icp": "ICP",
        "pain_points": ["Pain"],
    }

    report = parse_analysis_report(json.dumps(payload))

    assert report.qualification is None


def test_build_analysis_messages_injects_icp_block():
    prompt_config = AnalysisPromptConfig(
        system_prompt="System",
        user_prompt_template="Seller:\n{icp_block}\nPages:\n{pages_content}\nSeed: {seed_url}",
    )
    profile = ICPProfile(
        id="icp-1",
        name="Transcend privacy",
        offering="Privacy automation",
        target_industries=["SaaS"],
    )

    messages = build_analysis_messages(
        [_page(url="https://example.com/", title="Home", text="content")],
        seed_url="https://example.com/",
        prompt_config=prompt_config,
        icp_profile=profile,
    )

    assert "Transcend privacy" in messages[1]["content"]
    assert "Privacy automation" in messages[1]["content"]


def test_parse_analysis_report_raises_on_invalid_json():
    with pytest.raises(LLMError, match="valid JSON"):
        parse_analysis_report("not-json")


def test_analyze_company_pages_calls_llm_and_returns_report():
    pages = [
        _page(
            url="https://example.com/about",
            title="About",
            text="We help revenue teams automate research.",
        )
    ]
    prompt_config = AnalysisPromptConfig(
        system_prompt="System",
        user_prompt_template="Seed URL: {seed_url}\nPages:\n{pages_content}",
    )
    settings = Settings(llm_provider="meta", meta_model_api_key="test-key", llm_model="muse-spark-1.1")
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value = MagicMock(
        choices=[
            MagicMock(
                message=MagicMock(
                    content=json.dumps(
                        {
                            "company_summary": "Summary",
                            "positioning": "Positioning",
                            "icp": "ICP",
                            "pain_points": ["Pain A"],
                        }
                    )
                )
            )
        ]
    )

    report = analyze_company_pages(
        pages,
        seed_url="https://example.com/",
        settings=settings,
        prompt_config=prompt_config,
        client=mock_client,
    )

    assert report.company_summary == "Summary"
    mock_client.chat.completions.create.assert_called_once()


def test_analyze_company_pages_passes_response_format_when_structured_enabled():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_structured_output=True,
    )
    client = _SequenceClient([_VALID_PAYLOAD])

    analyze_company_pages(
        [_page(url="https://example.com/", title="Home", text="content")],
        seed_url="https://example.com/",
        settings=settings,
        prompt_config=_prompt_config(),
        client=client,
    )

    response_format = client.chat.completions.calls[0]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["name"] == "gtm_analysis_report"


def test_analyze_company_pages_omits_response_format_when_structured_disabled():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_structured_output=False,
    )
    client = _SequenceClient([_VALID_PAYLOAD])

    analyze_company_pages(
        [_page(url="https://example.com/", title="Home", text="content")],
        seed_url="https://example.com/",
        settings=settings,
        prompt_config=_prompt_config(),
        client=client,
    )

    assert "response_format" not in client.chat.completions.calls[0]


def test_analyze_company_pages_repairs_invalid_json_on_second_attempt():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_structured_output=False,
        llm_max_parse_retries=1,
    )
    client = _SequenceClient(["not-json", _VALID_PAYLOAD])

    report = analyze_company_pages(
        [_page(url="https://example.com/", title="Home", text="content")],
        seed_url="https://example.com/",
        settings=settings,
        prompt_config=_prompt_config(),
        client=client,
    )

    assert report.company_summary == "Summary"
    # Initial call + one repair call, with the parse error fed back to the model.
    assert len(client.chat.completions.calls) == 2
    repair_messages = client.chat.completions.calls[1]["messages"]
    assert any("could not be parsed" in m["content"] for m in repair_messages if m["role"] == "user")


def test_analyze_company_pages_raises_after_parse_repair_exhausted():
    settings = Settings(
        llm_provider="meta",
        meta_model_api_key="test-key",
        llm_structured_output=False,
        llm_max_parse_retries=1,
    )
    client = _SequenceClient(["not-json", "still-not-json"])

    with pytest.raises(LLMError, match="valid JSON"):
        analyze_company_pages(
            [_page(url="https://example.com/", title="Home", text="content")],
            seed_url="https://example.com/",
            settings=settings,
            prompt_config=_prompt_config(),
            client=client,
        )

    assert len(client.chat.completions.calls) == 2


def test_build_analysis_response_format_omits_qualification_without_icp():
    schema = build_analysis_response_format(None)["json_schema"]["schema"]

    assert "qualification" not in schema["properties"]
    assert "qualification" not in schema["required"]


def test_build_analysis_response_format_includes_qualification_with_icp():
    profile = ICPProfile(
        id="icp-1",
        name="Transcend privacy",
        offering="Privacy automation",
        target_industries=["SaaS"],
    )

    schema = build_analysis_response_format(profile)["json_schema"]["schema"]

    assert "qualification" in schema["properties"]
    assert "qualification" in schema["required"]
    qualification = schema["properties"]["qualification"]
    assert qualification["properties"]["fit_rating"]["enum"] == ["strong", "moderate", "weak"]
