import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from gtm_research_agent.core.analysis_prompt_config import AnalysisPromptConfig
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.services.analysis.analyzer import (
    analyze_company_pages,
    build_analysis_messages,
    parse_analysis_report,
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
