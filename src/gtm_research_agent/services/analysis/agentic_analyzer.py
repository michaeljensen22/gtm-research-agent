from dataclasses import dataclass
from typing import Any

from openai import OpenAI

from gtm_research_agent.core.analysis_prompt_config import (
    AnalysisPromptConfig,
    load_analysis_prompt_config,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import AnalysisReport
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentProvider
from gtm_research_agent.services.analysis.icp_context import format_icp_block
from gtm_research_agent.services.analysis.job_boards import JobBoardProvider
from gtm_research_agent.services.analysis.pre_enrichment import gather_pre_enrichment
from gtm_research_agent.services.analysis.research_tools import ResearchToolbox
from gtm_research_agent.services.analysis.sec_edgar import SecEdgarProvider
from gtm_research_agent.services.analysis.url_fetcher import PageFetcher
from gtm_research_agent.services.analysis.web_search import SearchProvider
from gtm_research_agent.services.llm.client import AgenticResult, complete_agentic


@dataclass(frozen=True)
class AgenticAnalysisResult:
    report: AnalysisReport
    pages_read: int
    iterations: int
    tool_calls: int
    stop_reason: str


def analyze_company_pages_agentic(
    pages: list[CrawledPageRecord],
    *,
    seed_url: str,
    settings: Settings | None = None,
    prompt_config: AnalysisPromptConfig | None = None,
    icp_profile: ICPProfile | None = None,
    client: OpenAI | None = None,
    search_provider: SearchProvider | None = None,
    page_fetcher: PageFetcher | None = None,
    clay_provider: ClayEnrichmentProvider | None = None,
    job_board_provider: JobBoardProvider | None = None,
    sec_edgar_provider: SecEdgarProvider | None = None,
    clay_company_enrich_enabled: bool = False,
    clay_find_people_enabled: bool = False,
    clay_enrich_person_enabled: bool = False,
    ticker: str | None = None,
) -> AgenticAnalysisResult:
    """Let the LLM drive its own research over crawled pages via tool calls.

    When an ``icp_profile`` is supplied, the agent is conditioned on the seller's ICP
    and produces a qualification (fit rating, matched pains, outreach angles).

    External providers are injected (not built here) so callers control availability
    and tests pass fakes. When any is ``None`` its tool is simply not offered — which
    is how the config feature flags disable them. Because these external tools exist,
    ``pages`` may be empty (thin or skipped crawl) and the agent can still gather
    evidence via web_search/fetch_url/list_job_openings/lookup_sec_filings (and, when
    enabled, paid Clay enrichment).
    """
    settings = settings or Settings()
    if prompt_config is None:
        prompt_file = (
            settings.agentic_qualification_prompt_file
            if icp_profile is not None
            else settings.agentic_analysis_prompt_file
        )
        prompt_config = load_analysis_prompt_config(prompt_file)

    pre_enrich = gather_pre_enrichment(
        seed_url,
        settings=settings,
        clay_provider=clay_provider,
        clay_company_enrich_enabled=clay_company_enrich_enabled,
        job_board_provider=job_board_provider,
        sec_edgar_provider=sec_edgar_provider,
        ticker=ticker,
    )
    pre_enrich_block = pre_enrich.as_prompt_block() if pre_enrich is not None else ""

    toolbox = ResearchToolbox(
        pages=pages,
        icp_profile=icp_profile,
        search_provider=search_provider,
        page_fetcher=page_fetcher,
        clay_provider=clay_provider,
        job_board_provider=job_board_provider,
        job_board_max_jobs=settings.job_board_max_jobs,
        sec_edgar_provider=sec_edgar_provider,
        sec_edgar_max_filings=settings.sec_edgar_max_filings,
        clay_company_enrich_enabled=clay_company_enrich_enabled,
        clay_find_people_enabled=clay_find_people_enabled,
        clay_enrich_person_enabled=clay_enrich_person_enabled,
        clay_entity_type=settings.clay_enrich_entity_type,
        web_search_max_results=settings.web_search_max_results,
    )
    messages = _build_kickoff_messages(
        seed_url=seed_url,
        page_count=len(pages),
        prompt_config=prompt_config,
        icp_profile=icp_profile,
        pre_enrich_block=pre_enrich_block,
    )

    result: AgenticResult = complete_agentic(
        messages,
        tools=toolbox.tool_schemas(),
        execute_tool=toolbox.execute,
        is_complete=toolbox.is_complete,
        settings=settings,
        client=client,
        max_iterations=settings.agentic_max_iterations,
        submit_nudge_retries=settings.agentic_submit_nudge_retries,
    )

    report = toolbox.report()
    if report is None:
        raise LLMError(
            f"Agent did not submit a report (stop_reason={result.stop_reason}, "
            f"iterations={result.iterations})"
        )

    return AgenticAnalysisResult(
        report=report,
        pages_read=len(toolbox.pages_read),
        iterations=result.iterations,
        tool_calls=result.tool_calls,
        stop_reason=result.stop_reason,
    )


def _build_kickoff_messages(
    *,
    seed_url: str,
    page_count: int,
    prompt_config: AnalysisPromptConfig,
    icp_profile: ICPProfile | None = None,
    pre_enrich_block: str = "",
) -> list[dict[str, Any]]:
    format_kwargs: dict[str, Any] = {
        "seed_url": seed_url,
        "page_count": page_count,
        "icp_block": format_icp_block(icp_profile),
    }
    # Prefer substituting `{pre_enrich_block}` when the template declares it; otherwise
    # append a non-empty block so older templates keep working without a KeyError.
    template = prompt_config.user_prompt_template
    if "{pre_enrich_block}" in template:
        format_kwargs["pre_enrich_block"] = pre_enrich_block
        user_prompt = template.format(**format_kwargs)
    else:
        user_prompt = template.format(**format_kwargs)
        if pre_enrich_block:
            user_prompt = f"{user_prompt.rstrip()}\n\n{pre_enrich_block}"

    return [
        {"role": "system", "content": prompt_config.system_prompt},
        {"role": "user", "content": user_prompt},
    ]
