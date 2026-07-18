import json
import re

from openai import OpenAI

from gtm_research_agent.core.analysis_prompt_config import (
    AnalysisPromptConfig,
    load_analysis_prompt_config,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.icp_context import format_icp_block
from gtm_research_agent.services.llm.client import complete_chat

logger = get_logger(__name__)


def analyze_company_pages(
    pages: list[CrawledPageRecord],
    *,
    seed_url: str,
    settings: Settings | None = None,
    prompt_config: AnalysisPromptConfig | None = None,
    icp_profile: ICPProfile | None = None,
    client: OpenAI | None = None,
) -> AnalysisReport:
    """Run LLM analysis on selected crawl pages and return a structured report.

    When an ``icp_profile`` is supplied, the model also returns a seller qualification.
    """
    settings = settings or Settings()
    if prompt_config is None:
        prompt_file = (
            settings.qualification_prompt_file
            if icp_profile is not None
            else settings.analysis_prompt_file
        )
        prompt_config = load_analysis_prompt_config(prompt_file)

    messages = build_analysis_messages(
        pages,
        seed_url=seed_url,
        prompt_config=prompt_config,
        icp_profile=icp_profile,
    )
    response_format = (
        build_analysis_response_format(icp_profile) if settings.llm_structured_output else None
    )
    completion = complete_chat(
        messages,
        settings=settings,
        client=client,
        response_format=response_format,
    )
    return _parse_report_with_repair(
        completion.content,
        messages=messages,
        settings=settings,
        client=client,
        response_format=response_format,
    )


def _parse_report_with_repair(
    content: str,
    *,
    messages: list[dict[str, str]],
    settings: Settings,
    client: OpenAI | None,
    response_format: dict[str, object] | None,
) -> AnalysisReport:
    """Parse the report, re-asking the model to fix invalid JSON up to the budget.

    A single-shot model can emit malformed or incomplete JSON. Rather than fail
    the whole analysis, we feed the specific parse error back and let the model
    correct itself for a bounded number of attempts.
    """
    max_parse_retries = max(0, settings.llm_max_parse_retries)
    conversation = list(messages)
    current = content

    for attempt in range(max_parse_retries + 1):
        try:
            return parse_analysis_report(current)
        except LLMError as exc:
            if attempt >= max_parse_retries:
                raise
            logger.warning(
                "llm report parse failed; asking model to repair",
                extra={
                    "event": "llm_parse_retry",
                    "attempt": attempt + 1,
                    "model": settings.llm_model,
                    "provider": settings.llm_provider,
                    "error": str(exc),
                },
            )
            conversation = [
                *conversation,
                {"role": "assistant", "content": current},
                {"role": "user", "content": _repair_instruction(str(exc))},
            ]
            current = complete_chat(
                conversation,
                settings=settings,
                client=client,
                response_format=response_format,
            ).content

    raise LLMError("LLM response could not be parsed after repair attempts")


def _repair_instruction(error: str) -> str:
    return (
        "Your previous response could not be parsed: "
        f"{error}. Reply again with ONLY a single valid JSON object matching the "
        "required schema (company_summary, positioning, icp, pain_points, and the "
        "qualification object when applicable). Do not include any prose, markdown, "
        "or code fences."
    )


def build_analysis_response_format(icp_profile: ICPProfile | None) -> dict[str, object]:
    """Build an OpenAI-compatible response_format enforcing the report JSON shape.

    Providers that support structured output return schema-valid JSON directly;
    providers that ignore or reject it fall back to text parsing (see
    ``complete_chat``), so this is a best-effort tightening, not a hard dependency.
    """
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "gtm_analysis_report",
            "schema": _analysis_json_schema(icp_profile),
        },
    }


_EVIDENCE_SCHEMA: dict[str, object] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "snippet": {"type": "string"},
            "claim": {"type": "string"},
        },
        "required": ["url", "snippet"],
    },
}

_PERSONA_SCHEMA: dict[str, object] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "title": {"type": "string"},
            "linkedin_url": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "required": ["name"],
    },
}


def _analysis_json_schema(icp_profile: ICPProfile | None) -> dict[str, object]:
    properties: dict[str, object] = {
        "company_summary": {"type": "string"},
        "positioning": {"type": "string"},
        "icp": {"type": "string"},
        "pain_points": {"type": "array", "items": {"type": "string"}},
        "evidence": _EVIDENCE_SCHEMA,
    }
    required = ["company_summary", "positioning", "icp", "pain_points"]

    if icp_profile is not None:
        properties["qualification"] = {
            "type": "object",
            "properties": {
                "fit_rating": {"type": "string", "enum": ["strong", "moderate", "weak"]},
                "fit_rationale": {"type": "string"},
                "matched_pain_points": {"type": "array", "items": {"type": "string"}},
                "outreach_angles": {"type": "array", "items": {"type": "string"}},
                "evidence": _EVIDENCE_SCHEMA,
                "target_personas": _PERSONA_SCHEMA,
            },
            "required": ["fit_rating", "fit_rationale", "matched_pain_points", "outreach_angles"],
        }
        required.append("qualification")

    return {"type": "object", "properties": properties, "required": required}


def build_analysis_messages(
    pages: list[CrawledPageRecord],
    *,
    seed_url: str,
    prompt_config: AnalysisPromptConfig,
    icp_profile: ICPProfile | None = None,
) -> list[dict[str, str]]:
    pages_content = _format_pages_for_prompt(pages)
    user_prompt = prompt_config.user_prompt_template.format(
        seed_url=seed_url,
        pages_content=pages_content,
        icp_block=format_icp_block(icp_profile),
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
        top_evidence = _parse_evidence(data.get("evidence"))
        qualification = _parse_qualification(data.get("qualification"))
        # Prefer top-level evidence; fall back to qualification.evidence when present.
        if not top_evidence and qualification is not None and qualification.evidence:
            top_evidence = list(qualification.evidence)
        return AnalysisReport(
            company_summary=str(data["company_summary"]).strip(),
            positioning=str(data["positioning"]).strip(),
            icp=str(data["icp"]).strip(),
            pain_points=[str(item).strip() for item in data["pain_points"] if str(item).strip()],
            qualification=qualification,
            evidence=top_evidence,
        )
    except (KeyError, TypeError) as exc:
        raise LLMError("LLM response JSON missing required analysis fields") from exc


def _parse_evidence(raw: object) -> list[EvidenceCitation]:
    if not isinstance(raw, list):
        return []
    citations: list[EvidenceCitation] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        snippet = str(item.get("snippet", "")).strip()
        if not url or not snippet:
            continue
        citations.append(
            EvidenceCitation(
                url=url,
                snippet=snippet,
                claim=str(item.get("claim", "")).strip(),
            )
        )
    return citations


def _parse_personas(raw: object) -> list[TargetPersona]:
    if not isinstance(raw, list):
        return []
    personas: list[TargetPersona] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        personas.append(
            TargetPersona(
                name=name,
                title=str(item.get("title", "")).strip(),
                linkedin_url=str(item.get("linkedin_url", "")).strip(),
                rationale=str(item.get("rationale", "")).strip(),
            )
        )
    return personas


def _parse_qualification(raw: object) -> QualificationAssessment | None:
    if not isinstance(raw, dict):
        return None
    return QualificationAssessment(
        fit_rating=str(raw["fit_rating"]).strip(),
        fit_rationale=str(raw["fit_rationale"]).strip(),
        matched_pain_points=[
            str(item).strip() for item in raw.get("matched_pain_points", []) if str(item).strip()
        ],
        outreach_angles=[
            str(item).strip() for item in raw.get("outreach_angles", []) if str(item).strip()
        ],
        evidence=_parse_evidence(raw.get("evidence")),
        target_personas=_parse_personas(raw.get("target_personas")),
    )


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
