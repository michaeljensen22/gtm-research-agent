import json
import re

from openai import OpenAI

from gtm_research_agent.core.analysis_prompt_config import (
    AnalysisPromptConfig,
    load_analysis_prompt_config,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.services.llm.client import complete_chat


def analyze_company_pages(
    pages: list[CrawledPageRecord],
    *,
    seed_url: str,
    settings: Settings | None = None,
    prompt_config: AnalysisPromptConfig | None = None,
    client: OpenAI | None = None,
) -> AnalysisReport:
    """Run LLM analysis on selected crawl pages and return a structured report."""
    settings = settings or Settings()
    prompt_config = prompt_config or load_analysis_prompt_config(settings.analysis_prompt_file)

    messages = build_analysis_messages(
        pages,
        seed_url=seed_url,
        prompt_config=prompt_config,
    )
    completion = complete_chat(messages, settings=settings, client=client)
    return parse_analysis_report(completion.content)


def build_analysis_messages(
    pages: list[CrawledPageRecord],
    *,
    seed_url: str,
    prompt_config: AnalysisPromptConfig,
) -> list[dict[str, str]]:
    pages_content = _format_pages_for_prompt(pages)
    user_prompt = prompt_config.user_prompt_template.format(
        seed_url=seed_url,
        pages_content=pages_content,
    )
    return [
        {"role": "system", "content": prompt_config.system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def parse_analysis_report(content: str) -> AnalysisReport:
    cleaned = _strip_markdown_fence(content.strip())

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMError("LLM response was not valid JSON") from exc

    try:
        return AnalysisReport(
            company_summary=str(data["company_summary"]).strip(),
            positioning=str(data["positioning"]).strip(),
            icp=str(data["icp"]).strip(),
            pain_points=[str(item).strip() for item in data["pain_points"] if str(item).strip()],
        )
    except (KeyError, TypeError) as exc:
        raise LLMError("LLM response JSON missing required analysis fields") from exc


def _format_pages_for_prompt(pages: list[CrawledPageRecord]) -> str:
    if not pages:
        return "(no pages provided)"

    sections: list[str] = []
    for index, page in enumerate(pages, start=1):
        sections.append(
            "\n".join(
                [
                    f"### Page {index}",
                    f"URL: {page.url}",
                    f"Title: {page.title}",
                    f"Priority score: {page.priority_score}",
                    "Content:",
                    page.text.strip(),
                ]
            )
        )
    return "\n\n".join(sections)


def _strip_markdown_fence(content: str) -> str:
    fenced_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", content, flags=re.DOTALL | re.IGNORECASE)
    if fenced_match:
        return fenced_match.group(1).strip()
    return content
