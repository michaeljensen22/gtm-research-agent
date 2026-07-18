"""Clay-first prospecting: light ICP skim + find people (+ optional enrich)."""

from __future__ import annotations

import json
import re
from typing import Any

from openai import OpenAI

from gtm_research_agent.core.analysis_prompt_config import (
    AnalysisPromptConfig,
    load_analysis_prompt_config,
)
from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import LLMError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.models.analysis import EvidenceCitation
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentProvider
from gtm_research_agent.services.analysis.icp_context import format_icp_block
from gtm_research_agent.services.analysis.pre_enrichment import domain_from_seed_url
from gtm_research_agent.services.analysis.url_fetcher import PageFetcher
from gtm_research_agent.services.analysis.web_search import SearchProvider
from gtm_research_agent.services.llm.client import complete_chat

logger = get_logger(__name__)

_FIT_RATINGS = frozenset({"strong", "moderate", "weak", "unknown"})

_PERSON_LIST_KEYS = ("people", "contacts", "results", "data", "items", "profiles")

_NAME_KEYS = ("name", "full_name", "fullName", "Full Name", "Name")
_TITLE_KEYS = ("title", "job_title", "jobTitle", "Job Title", "Title", "role", "Role")
_LINKEDIN_KEYS = (
    "linkedin_url",
    "linkedinUrl",
    "LinkedIn URL",
    "Professional Profile URL",
    "linkedin",
    "LinkedIn",
)
_EMAIL_KEYS = ("email", "Email", "work_email", "workEmail", "Work Email")


def run_prospecting(
    *,
    domain: str,
    seed_url: str,
    icp_profile: ICPProfile,
    settings: Settings,
    clay_provider: ClayEnrichmentProvider,
    search_provider: SearchProvider | None = None,
    page_fetcher: PageFetcher | None = None,
    client: OpenAI | None = None,
    prompt_config: AnalysisPromptConfig | None = None,
) -> ProspectingReport:
    """Run light ICP fit + Clay find_people (+ optional person enrich)."""
    domain = (domain or domain_from_seed_url(seed_url)).strip().lower()
    context_parts = _gather_light_context(
        domain=domain,
        seed_url=seed_url,
        settings=settings,
        clay_provider=clay_provider,
        search_provider=search_provider,
        page_fetcher=page_fetcher,
    )

    fit = _run_light_fit(
        domain=domain,
        seed_url=seed_url,
        icp_profile=icp_profile,
        context_block="\n\n".join(context_parts) if context_parts else "(no context gathered)",
        settings=settings,
        client=client,
        prompt_config=prompt_config,
    )

    people_result = clay_provider.find_people(domain)
    people = map_clay_people(people_result.data if people_result.status == "ok" else {})
    if people_result.status != "ok" or not people:
        note = people_result.error or "Clay find_people returned no people"
        rationale = fit["fit_rationale"]
        if note and note not in rationale:
            rationale = f"{rationale} ({note})".strip() if rationale else note
        fit["fit_rationale"] = rationale
        people = people if people_result.status == "ok" else []

    people = rank_people_for_icp(people, icp_profile.target_personas)
    people = enrich_top_people(
        people,
        clay_provider=clay_provider,
        max_enrich=settings.prospecting_max_people_enrich,
        enrich_enabled=bool(settings.clay_enrich_person_routine_id.strip()),
    )

    return ProspectingReport(
        fit_rating=fit["fit_rating"],
        fit_rationale=fit["fit_rationale"],
        company_summary=fit["company_summary"],
        people=people,
        evidence=fit["evidence"],
    )


def map_clay_people(data: dict[str, Any] | Any) -> list[ProspectPerson]:
    """Flexibly extract people dicts from Clay find_people result payloads."""
    raw_list = _extract_people_list(data)
    people: list[ProspectPerson] = []
    seen: set[str] = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        person = _dict_to_prospect_person(item)
        if person is None:
            continue
        key = (person.linkedin_url or person.email or person.name).lower()
        if key in seen:
            continue
        seen.add(key)
        people.append(person)
    return people


def rank_people_for_icp(
    people: list[ProspectPerson],
    target_personas: list[str],
) -> list[ProspectPerson]:
    """Prefer titles that match ICP target_personas (case-insensitive substring)."""
    roles = [role.strip().lower() for role in target_personas if role.strip()]
    if not roles:
        return list(people)

    matched: list[ProspectPerson] = []
    unmatched: list[ProspectPerson] = []
    for person in people:
        title = person.title.lower()
        if any(role in title for role in roles):
            matched.append(person)
        else:
            unmatched.append(person)
    return matched + unmatched


def enrich_top_people(
    people: list[ProspectPerson],
    *,
    clay_provider: ClayEnrichmentProvider,
    max_enrich: int,
    enrich_enabled: bool,
) -> list[ProspectPerson]:
    """Enrich up to ``max_enrich`` people that have LinkedIn or email."""
    if not enrich_enabled or max_enrich <= 0:
        return list(people)

    enriched: list[ProspectPerson] = []
    enrich_count = 0
    for person in people:
        if enrich_count >= max_enrich:
            enriched.append(person)
            continue
        if not person.linkedin_url.strip() and not person.email.strip():
            enriched.append(person)
            continue

        result = clay_provider.enrich_person(
            linkedin_url=person.linkedin_url,
            email=person.email,
        )
        enrich_count += 1
        if result.status != "ok":
            enriched.append(person)
            continue
        enriched.append(_merge_person_enrichment(person, result.data))
    return enriched


def _gather_light_context(
    *,
    domain: str,
    seed_url: str,
    settings: Settings,
    clay_provider: ClayEnrichmentProvider,
    search_provider: SearchProvider | None,
    page_fetcher: PageFetcher | None,
) -> list[str]:
    parts: list[str] = []

    if settings.enable_clay_enrich and settings.clay_enrich_routine_id.strip():
        result = clay_provider.enrich(domain, "company", [])
        parts.append(
            "Clay company enrichment:\n"
            + json.dumps(
                {
                    "status": result.status,
                    "data": result.data,
                    "credits_used": result.credits_used,
                    "error": result.error,
                },
                default=str,
            )[:4000]
        )

    company_label = domain.split(".")[0] if domain else "company"
    if search_provider is not None and settings.enable_web_search:
        try:
            hits = search_provider.search(
                f"{company_label} company overview",
                max_results=min(2, settings.web_search_max_results),
            )
            if hits:
                lines = [
                    f"- {hit.title}: {hit.snippet} ({hit.url})"
                    for hit in hits
                ]
                parts.append("Web search:\n" + "\n".join(lines))
        except Exception as exc:
            logger.warning(
                "prospecting web search failed",
                extra={"event": "prospecting_web_search_failed", "error": str(exc)},
            )

    if page_fetcher is not None and settings.enable_fetch_url:
        homepage = seed_url if seed_url.startswith(("http://", "https://")) else f"https://{domain}"
        try:
            page = page_fetcher.fetch(homepage)
            preview = (page.text or "")[:3000]
            if preview.strip():
                parts.append(f"Homepage ({page.url}) title={page.title}:\n{preview}")
        except Exception as exc:
            logger.warning(
                "prospecting homepage fetch failed",
                extra={"event": "prospecting_homepage_fetch_failed", "error": str(exc)},
            )

    return parts


def _run_light_fit(
    *,
    domain: str,
    seed_url: str,
    icp_profile: ICPProfile,
    context_block: str,
    settings: Settings,
    client: OpenAI | None,
    prompt_config: AnalysisPromptConfig | None,
) -> dict[str, Any]:
    if prompt_config is None:
        prompt_config = load_analysis_prompt_config(settings.prospecting_prompt_file)

    user_prompt = prompt_config.user_prompt_template.format(
        domain=domain,
        seed_url=seed_url,
        icp_block=format_icp_block(icp_profile),
        context_block=context_block,
    )
    messages = [
        {"role": "system", "content": prompt_config.system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    response_format = (
        _prospecting_response_format() if settings.llm_structured_output else None
    )
    completion = complete_chat(
        messages,
        settings=settings,
        client=client,
        response_format=response_format,
    )
    return _parse_light_fit(completion.content)


def _prospecting_response_format() -> dict[str, object]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "prospecting_light_fit",
            "schema": {
                "type": "object",
                "properties": {
                    "fit_rating": {
                        "type": "string",
                        "enum": ["strong", "moderate", "weak", "unknown"],
                    },
                    "fit_rationale": {"type": "string"},
                    "company_summary": {"type": "string"},
                    "evidence": {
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
                    },
                },
                "required": ["fit_rating", "fit_rationale", "company_summary"],
                "additionalProperties": False,
            },
        },
    }


def _parse_light_fit(content: str) -> dict[str, Any]:
    data = _extract_json_object(content)
    if not isinstance(data, dict):
        raise LLMError("Prospecting LLM response was not a JSON object")

    fit_rating = str(data.get("fit_rating", "")).strip().lower()
    if fit_rating not in _FIT_RATINGS:
        fit_rating = "unknown"

    evidence: list[EvidenceCitation] = []
    raw_evidence = data.get("evidence")
    if isinstance(raw_evidence, list):
        for item in raw_evidence:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url", "")).strip()
            snippet = str(item.get("snippet", "")).strip()
            if not url and not snippet:
                continue
            evidence.append(
                EvidenceCitation(
                    url=url,
                    snippet=snippet,
                    claim=str(item.get("claim", "")).strip(),
                )
            )

    return {
        "fit_rating": fit_rating,
        "fit_rationale": str(data.get("fit_rationale", "")).strip(),
        "company_summary": str(data.get("company_summary", "")).strip(),
        "evidence": evidence,
    }


def _extract_json_object(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise LLMError("Prospecting LLM response did not contain JSON") from None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as exc:
            raise LLMError(f"Prospecting LLM response JSON was invalid: {exc}") from exc


def _extract_people_list(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []

    for key in _PERSON_LIST_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            nested = _extract_people_list(value)
            if nested:
                return nested

    # Scan values for lists of person-like dicts
    for value in data.values():
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            if any(_looks_like_person(v) for v in value):
                return value
        if isinstance(value, dict):
            nested = _extract_people_list(value)
            if nested:
                return nested

    if _looks_like_person(data):
        return [data]
    return []


def _looks_like_person(item: dict[str, Any]) -> bool:
    return any(_first_str(item, keys) for keys in (_NAME_KEYS, _TITLE_KEYS, _LINKEDIN_KEYS))


def _dict_to_prospect_person(item: dict[str, Any]) -> ProspectPerson | None:
    name = _first_str(item, _NAME_KEYS)
    if not name:
        return None
    return ProspectPerson(
        name=name,
        title=_first_str(item, _TITLE_KEYS),
        linkedin_url=_first_str(item, _LINKEDIN_KEYS),
        email=_first_str(item, _EMAIL_KEYS),
        rationale="",
    )


def _merge_person_enrichment(
    person: ProspectPerson,
    data: dict[str, Any],
) -> ProspectPerson:
    if not isinstance(data, dict):
        return person
    # Enrich payloads sometimes nest under result/data
    payload = data
    for key in ("result", "data", "person", "profile"):
        nested = data.get(key)
        if isinstance(nested, dict):
            payload = nested
            break

    name = _first_str(payload, _NAME_KEYS) or person.name
    title = _first_str(payload, _TITLE_KEYS) or person.title
    linkedin = _first_str(payload, _LINKEDIN_KEYS) or person.linkedin_url
    email = _first_str(payload, _EMAIL_KEYS) or person.email
    return ProspectPerson(
        name=name,
        title=title,
        linkedin_url=linkedin,
        email=email,
        rationale=person.rationale,
    )


def _first_str(item: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""
