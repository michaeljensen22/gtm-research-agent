import json
from dataclasses import dataclass, field
from typing import Any

from gtm_research_agent.core.exceptions import (
    FetchError,
    PageTooLargeError,
    RobotsDisallowedError,
)
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.models.icp import ICPProfile
from gtm_research_agent.services.analysis.clay_enrich import ClayEnrichmentProvider
from gtm_research_agent.services.analysis.job_boards import (
    JobBoardProvider,
    job_result_to_dict,
)
from gtm_research_agent.services.analysis.sec_edgar import (
    SecEdgarProvider,
    sec_result_to_dict,
)
from gtm_research_agent.services.analysis.url_fetcher import PageFetcher
from gtm_research_agent.services.analysis.web_search import SearchProvider

logger = get_logger(__name__)

SUBMIT_REPORT_TOOL = "submit_report"
WEB_SEARCH_TOOL = "web_search"
FETCH_URL_TOOL = "fetch_url"
CLAY_ENRICH_TOOL = "clay_enrich"
LIST_JOB_OPENINGS_TOOL = "list_job_openings"
LOOKUP_SEC_FILINGS_TOOL = "lookup_sec_filings"
CLAY_FIND_PEOPLE_TOOL = "clay_find_people"
CLAY_ENRICH_PERSON_TOOL = "clay_enrich_person"

_CLAY_ENTITY_TYPES = ("company", "contact")

_MAX_PAGE_CHARS = 12_000
_MAX_SEARCH_RESULTS = 10
_MAX_WEB_SEARCH_RESULTS = 10
_SNIPPET_CHARS = 240
_VALID_FIT_RATINGS = ("strong", "moderate", "weak")

_EVIDENCE_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "url": {"type": "string", "description": "Source URL for the claim."},
        "snippet": {
            "type": "string",
            "description": "Short supporting quote or paraphrase from that source.",
        },
        "claim": {
            "type": "string",
            "description": "Optional: the claim this citation supports.",
        },
    },
    "required": ["url", "snippet"],
}

_PERSONA_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Person's name."},
        "title": {"type": "string", "description": "Job title / role."},
        "linkedin_url": {"type": "string", "description": "LinkedIn profile URL if known."},
        "rationale": {
            "type": "string",
            "description": "Why this person is a good outreach target.",
        },
    },
    "required": ["name"],
}


def _string_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _parse_evidence(raw: Any) -> list[EvidenceCitation]:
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


def _parse_personas(raw: Any) -> list[TargetPersona]:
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


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]


@dataclass
class ResearchToolbox:
    """GTM research tools the agent calls to investigate a target.

    Crawling is now just one source of evidence. Alongside the crawl-index tools
    (``list_pages``/``read_page``/``search_pages``) the agent can reach beyond the
    crawl via optional external tools: ``web_search`` (when a ``search_provider`` is
    injected) discovers URLs on the open web, ``fetch_url`` (when a ``page_fetcher``
    is injected) pulls a specific page on demand, ``list_job_openings`` (when a
    ``job_board_provider`` is injected) probes public Ashby/Greenhouse/Lever boards,
    ``lookup_sec_filings`` (when a ``sec_edgar_provider`` is injected) looks up SEC
    EDGAR filings for public companies, and Clay tools (when a ``clay_provider`` is
    injected) pull paid firmographic / people enrichment. A tool is only offered when
    its provider (and any extra gate flag) is present — which is how feature flags
    disable them.

    Owns all mutable state for one analysis run: which pages exist, how many were
    read, the call log, and the report the agent eventually submits.
    """

    pages: list[CrawledPageRecord]
    icp_profile: ICPProfile | None = None
    search_provider: SearchProvider | None = None
    page_fetcher: PageFetcher | None = None
    clay_provider: ClayEnrichmentProvider | None = None
    job_board_provider: JobBoardProvider | None = None
    job_board_max_jobs: int = 25
    sec_edgar_provider: SecEdgarProvider | None = None
    sec_edgar_max_filings: int = 3
    clay_company_enrich_enabled: bool = True
    clay_find_people_enabled: bool = False
    clay_enrich_person_enabled: bool = False
    clay_entity_type: str = "company"
    web_search_max_results: int = 5
    _report: AnalysisReport | None = field(default=None, init=False)
    call_log: list[ToolCallRecord] = field(default_factory=list, init=False)
    pages_read: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        self._by_url: dict[str, CrawledPageRecord] = {}
        for page in self.pages:
            self._by_url.setdefault(page.url, page)

    def tool_schemas(self) -> list[dict[str, Any]]:
        schemas: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": "list_pages",
                    "description": "List every crawled page with its URL, title, priority score, and text length.",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "read_page",
                    "description": "Read the full extracted text of a single crawled page by its URL.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "url": {
                                "type": "string",
                                "description": "The exact URL of a page from list_pages.",
                            }
                        },
                        "required": ["url"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_pages",
                    "description": "Find crawled pages whose title or text contains the query term (case-insensitive).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "Term or phrase to search for across page text.",
                            }
                        },
                        "required": ["query"],
                    },
                },
            },
        ]

        if self.search_provider is not None:
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": WEB_SEARCH_TOOL,
                        "description": (
                            "Search the open web (DuckDuckGo, keyless) for evidence that is "
                            "NOT on the crawled site — news, third-party write-ups, careers "
                            "pages, etc. Use this to fill gaps when the crawl is thin or the "
                            "target is large/well-known. Returns "
                            "{query, results: [{title, url, snippet}]}. Follow up with "
                            "fetch_url on a promising result to read its full text."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {
                                    "type": "string",
                                    "description": "The web search query.",
                                },
                                "max_results": {
                                    "type": "integer",
                                    "description": (
                                        "Optional. Maximum results to return "
                                        f"(default {self.web_search_max_results}, "
                                        f"capped at {_MAX_WEB_SEARCH_RESULTS})."
                                    ),
                                },
                            },
                            "required": ["query"],
                        },
                    },
                }
            )

        if self.page_fetcher is not None:
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": FETCH_URL_TOOL,
                        "description": (
                            "Fetch one specific URL on the open web and return its extracted "
                            "title + main text. Use for a promising page the crawl never "
                            "reached (e.g. a careers page or a news article from web_search). "
                            "Respects robots.txt. Returns {url, title, text, truncated} on "
                            "success or {url, error} if the fetch is disallowed or fails."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "url": {
                                    "type": "string",
                                    "description": "The absolute URL to fetch.",
                                }
                            },
                            "required": ["url"],
                        },
                    },
                }
            )

        if self.job_board_provider is not None:
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": LIST_JOB_OPENINGS_TOOL,
                        "description": (
                            "List public job openings for a company by probing Ashby, "
                            "Greenhouse, and Lever JSON boards (free, keyless). Derive "
                            "the board slug from the company domain (e.g. vanta.com → "
                            "vanta). Useful hiring-signal for engineering capacity and "
                            "priorities. Returns "
                            "{status, domain, slug, sources_tried, jobs: "
                            "[{title, url, location, team, source}], error}."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "domain": {
                                    "type": "string",
                                    "description": (
                                        "Company domain, e.g. 'acme.com' "
                                        "(bare domain preferred)."
                                    ),
                                },
                                "max_jobs": {
                                    "type": "integer",
                                    "description": (
                                        "Optional. Max openings to return "
                                        f"(default {self.job_board_max_jobs})."
                                    ),
                                },
                                "engineering_only": {
                                    "type": "boolean",
                                    "description": (
                                        "Optional. Prefer engineering/tech roles "
                                        "(default true; falls back to all if none match)."
                                    ),
                                },
                            },
                            "required": ["domain"],
                        },
                    },
                }
            )

        if self.sec_edgar_provider is not None:
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": LOOKUP_SEC_FILINGS_TOOL,
                        "description": (
                            "Look up recent SEC EDGAR filings for a PUBLIC company. "
                            "Prefer a stock ticker (e.g. AAPL, DIS) for deterministic "
                            "matches; company name also works for interactive follow-ups. "
                            "Free, keyless. Prefer 10-K / 10-Q / 8-K. Useful grounded "
                            "business/risk signal for public accounts. Returns "
                            "{status, query, cik, ticker, company_name, "
                            "filings: [{form, filed_at, accession, url}], excerpt, error}. "
                            "status is 'ok', 'not_found' (private/unknown — not an error), "
                            "or 'error'. Skip when not_found."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "query": {
                                    "type": "string",
                                    "description": (
                                        "Stock ticker (preferred, e.g. 'AAPL', 'DIS') or "
                                        "company name (e.g. 'Apple Inc.')."
                                    ),
                                },
                                "max_filings": {
                                    "type": "integer",
                                    "description": (
                                        "Optional. Max filings to return "
                                        f"(default {self.sec_edgar_max_filings})."
                                    ),
                                },
                            },
                            "required": ["query"],
                        },
                    },
                }
            )

        if self.clay_provider is not None:
            if self.clay_company_enrich_enabled:
                schemas.append(
                    {
                        "type": "function",
                        "function": {
                            "name": CLAY_ENRICH_TOOL,
                            "description": (
                                "Enrich a company via Clay (a PAID GTM data platform) to get "
                                "firmographics, headcount, tech stack, funding, and contacts "
                                "that are NOT published on the company's website. Use this "
                                "sparingly, for gaps the crawl and web_search can't fill, "
                                "before submit_report. Runs asynchronously and may take a few "
                                "seconds. Returns {domain, status, data, credits_used, error}; "
                                "status is 'ok', 'error', or 'timeout'. This tool may be "
                                "absent when enrichment is disabled or unconfigured."
                            ),
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "domain": {
                                        "type": "string",
                                        "description": (
                                            "The company's domain, e.g. 'acme.com' "
                                            "(bare domain preferred over a full URL)."
                                        ),
                                    },
                                    "entity_type": {
                                        "type": "string",
                                        "enum": list(_CLAY_ENTITY_TYPES),
                                        "description": (
                                            "What to enrich (default "
                                            f"'{self.clay_entity_type}')."
                                        ),
                                    },
                                    "fields": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                        "description": (
                                            "Optional hint of attributes wanted, e.g. "
                                            "firmographics, headcount, tech_stack, funding, "
                                            "contacts."
                                        ),
                                    },
                                },
                                "required": ["domain"],
                            },
                        },
                    }
                )

            if self.clay_find_people_enabled:
                schemas.append(
                    {
                        "type": "function",
                        "function": {
                            "name": CLAY_FIND_PEOPLE_TOOL,
                            "description": (
                                "Find people at a company via Clay (PAID). Use to discover "
                                "outreach personas (name/title) at the account. Returns "
                                "{domain, status, data, credits_used, error}. Absent when "
                                "the find-people routine is not configured."
                            ),
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "domain": {
                                        "type": "string",
                                        "description": "Company domain, e.g. 'acme.com'.",
                                    }
                                },
                                "required": ["domain"],
                            },
                        },
                    }
                )

            if self.clay_enrich_person_enabled:
                schemas.append(
                    {
                        "type": "function",
                        "function": {
                            "name": CLAY_ENRICH_PERSON_TOOL,
                            "description": (
                                "Enrich one person via Clay (PAID) from a LinkedIn URL "
                                "and/or email. Use after clay_find_people (or a known "
                                "contact) to get profile detail for outreach. Returns "
                                "{status, data, credits_used, error, linkedin_url, email}."
                            ),
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "linkedin_url": {
                                        "type": "string",
                                        "description": "LinkedIn profile URL.",
                                    },
                                    "email": {
                                        "type": "string",
                                        "description": "Work email if known.",
                                    },
                                },
                            },
                        },
                    }
                )

        schemas.append(
            {
                "type": "function",
                "function": {
                    "name": SUBMIT_REPORT_TOOL,
                    "description": "Submit the final structured GTM report. Call this exactly once when research is complete.",
                    "parameters": self._submit_report_schema(),
                },
            }
        )
        return schemas

    def _submit_report_schema(self) -> dict[str, Any]:
        properties: dict[str, Any] = {
            "company_summary": {
                "type": "string",
                "description": "2-3 sentence overview of what the company does.",
            },
            "positioning": {
                "type": "string",
                "description": "How the company positions itself in the market.",
            },
            "icp": {
                "type": "string",
                "description": "Ideal customer profile — who they sell to.",
            },
            "pain_points": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Buyer pain points the company addresses.",
            },
            "evidence": {
                "type": "array",
                "items": _EVIDENCE_ITEM_SCHEMA,
                "description": (
                    "Citations grounding key claims: each item needs url + snippet "
                    "(optional claim). Required when qualifying against an ICP."
                ),
            },
        }
        required = ["company_summary", "positioning", "icp", "pain_points"]

        if self.icp_profile is not None:
            properties.update(
                {
                    "fit_rating": {
                        "type": "string",
                        "enum": ["strong", "moderate", "weak"],
                        "description": "How well this account fits the seller's ICP.",
                    },
                    "fit_rationale": {
                        "type": "string",
                        "description": "Why this account is or isn't a fit, grounded in the crawled evidence.",
                    },
                    "matched_pain_points": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Account pains that map to what the seller solves.",
                    },
                    "outreach_angles": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Tailored angles/hooks to open a conversation, grounded in evidence.",
                    },
                    "target_personas": {
                        "type": "array",
                        "items": _PERSONA_ITEM_SCHEMA,
                        "description": (
                            "Optional named people at the account suitable for outreach "
                            "(from clay_find_people / clay_enrich_person or other sources)."
                        ),
                    },
                }
            )
            required += [
                "fit_rating",
                "fit_rationale",
                "matched_pain_points",
                "outreach_angles",
                "evidence",
            ]

        return {"type": "object", "properties": properties, "required": required}

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        self.call_log.append(ToolCallRecord(name=name, arguments=arguments))

        if name == "list_pages":
            return self._list_pages()
        if name == "read_page":
            return self._read_page(str(arguments.get("url", "")))
        if name == "search_pages":
            return self._search_pages(str(arguments.get("query", "")))
        if name == WEB_SEARCH_TOOL:
            return self._web_search(str(arguments.get("query", "")), arguments.get("max_results"))
        if name == FETCH_URL_TOOL:
            return self._fetch_url(str(arguments.get("url", "")))
        if name == LIST_JOB_OPENINGS_TOOL:
            return self._list_job_openings(
                str(arguments.get("domain", "")),
                arguments.get("max_jobs"),
                arguments.get("engineering_only"),
            )
        if name == LOOKUP_SEC_FILINGS_TOOL:
            return self._lookup_sec_filings(
                str(arguments.get("query", "")),
                arguments.get("max_filings"),
            )
        if name == CLAY_ENRICH_TOOL:
            return self._clay_enrich(
                str(arguments.get("domain", "")),
                arguments.get("entity_type"),
                arguments.get("fields"),
            )
        if name == CLAY_FIND_PEOPLE_TOOL:
            return self._clay_find_people(str(arguments.get("domain", "")))
        if name == CLAY_ENRICH_PERSON_TOOL:
            return self._clay_enrich_person(
                linkedin_url=str(arguments.get("linkedin_url", "")),
                email=str(arguments.get("email", "")),
            )
        if name == SUBMIT_REPORT_TOOL:
            return self._submit_report(arguments)
        return json.dumps({"error": f"Unknown tool: {name}"})

    def is_complete(self) -> bool:
        return self._report is not None

    def report(self) -> AnalysisReport | None:
        return self._report

    def _list_pages(self) -> str:
        pages = sorted(self.pages, key=lambda p: (-p.priority_score, p.id or 0))
        return json.dumps(
            {
                "pages": [
                    {
                        "url": page.url,
                        "title": page.title,
                        "priority_score": page.priority_score,
                        "text_length": page.text_length,
                    }
                    for page in pages
                ]
            }
        )

    def _read_page(self, url: str) -> str:
        page = self._by_url.get(url)
        if page is None:
            return json.dumps({"error": f"No crawled page found for URL: {url}"})

        self.pages_read.add(url)
        text = page.text.strip()
        truncated = len(text) > _MAX_PAGE_CHARS
        return json.dumps(
            {
                "url": page.url,
                "title": page.title,
                "text": text[:_MAX_PAGE_CHARS],
                "truncated": truncated,
            }
        )

    def _search_pages(self, query: str) -> str:
        needle = query.strip().lower()
        if not needle:
            return json.dumps({"query": query, "matches": []})

        matches: list[dict[str, Any]] = []
        for page in sorted(self.pages, key=lambda p: (-p.priority_score, p.id or 0)):
            haystack = f"{page.title}\n{page.text}".lower()
            index = haystack.find(needle)
            if index == -1:
                continue
            start = max(0, index - _SNIPPET_CHARS // 2)
            snippet = page.text[start : start + _SNIPPET_CHARS].strip()
            matches.append({"url": page.url, "title": page.title, "snippet": snippet})
            if len(matches) >= _MAX_SEARCH_RESULTS:
                break

        return json.dumps({"query": query, "matches": matches})

    def _web_search(self, query: str, max_results: Any) -> str:
        query = query.strip()
        if self.search_provider is None:
            return json.dumps({"error": "web_search is not available"})
        if not query:
            return json.dumps({"query": query, "results": []})

        limit = self._resolve_max_results(max_results)
        try:
            results = self.search_provider.search(query, limit)
        except Exception as exc:  # noqa: BLE001 - surface as recoverable tool error
            # A search backend failure (rate limit, transport) must not kill the
            # agent's loop; return an error result it can react to and move on.
            logger.warning(
                "web search failed",
                extra={"event": "web_search", "query": query, "status": "error", "error": str(exc)},
            )
            return json.dumps({"query": query, "error": f"web_search failed: {exc}", "results": []})

        payload = [
            {"title": item.title, "url": item.url, "snippet": item.snippet}
            for item in results[:limit]
        ]
        logger.info(
            "web search",
            extra={
                "event": "web_search",
                "query": query,
                "result_count": len(payload),
                "status": "ok",
            },
        )
        return json.dumps({"query": query, "results": payload})

    def _resolve_max_results(self, max_results: Any) -> int:
        try:
            requested = int(max_results)
        except (TypeError, ValueError):
            requested = self.web_search_max_results
        if requested <= 0:
            requested = self.web_search_max_results
        return max(1, min(requested, _MAX_WEB_SEARCH_RESULTS))

    def _fetch_url(self, url: str) -> str:
        url = url.strip()
        if self.page_fetcher is None:
            return json.dumps({"error": "fetch_url is not available"})
        if not url:
            return json.dumps({"error": "fetch_url requires a non-empty url"})

        try:
            page = self.page_fetcher.fetch(url)
        except RobotsDisallowedError:
            logger.info(
                "fetch url disallowed",
                extra={"event": "fetch_url", "url": url, "status": "robots_disallowed"},
            )
            return json.dumps({"url": url, "error": f"Fetch disallowed by robots.txt: {url}"})
        except (FetchError, PageTooLargeError) as exc:
            logger.warning(
                "fetch url failed",
                extra={"event": "fetch_url", "url": url, "status": "error", "error": str(exc)},
            )
            return json.dumps({"url": url, "error": f"fetch_url failed: {exc}"})
        except Exception as exc:  # noqa: BLE001 - never let a fetch kill the loop
            logger.warning(
                "fetch url failed",
                extra={"event": "fetch_url", "url": url, "status": "error", "error": str(exc)},
            )
            return json.dumps({"url": url, "error": f"fetch_url failed: {exc}"})

        text = page.text.strip()
        truncated = len(text) > _MAX_PAGE_CHARS
        logger.info(
            "fetch url",
            extra={"event": "fetch_url", "url": page.url, "status": "ok"},
        )
        return json.dumps(
            {
                "url": page.url,
                "title": page.title,
                "text": text[:_MAX_PAGE_CHARS],
                "truncated": truncated,
            }
        )

    def _list_job_openings(self, domain: str, max_jobs: Any, engineering_only: Any) -> str:
        domain = domain.strip()
        if self.job_board_provider is None:
            return json.dumps({"error": "list_job_openings is not available"})
        if not domain:
            return json.dumps(
                {
                    "status": "error",
                    "domain": domain,
                    "slug": "",
                    "jobs": [],
                    "sources_tried": [],
                    "error": "list_job_openings requires a non-empty domain",
                }
            )

        try:
            limit = int(max_jobs) if max_jobs is not None else self.job_board_max_jobs
        except (TypeError, ValueError):
            limit = self.job_board_max_jobs
        if limit <= 0:
            limit = self.job_board_max_jobs

        eng_only = True if engineering_only is None else bool(engineering_only)

        try:
            result = self.job_board_provider.list_openings(
                domain, max_jobs=limit, engineering_only=eng_only
            )
        except Exception as exc:  # noqa: BLE001 - never let a board lookup kill the loop
            logger.warning(
                "job board lookup failed",
                extra={
                    "event": "job_board_lookup",
                    "domain": domain,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return json.dumps(
                {
                    "status": "error",
                    "domain": domain,
                    "slug": "",
                    "jobs": [],
                    "sources_tried": [],
                    "error": f"list_job_openings failed: {exc}",
                }
            )

        return json.dumps(job_result_to_dict(result), default=str)

    def _lookup_sec_filings(self, query: str, max_filings: Any) -> str:
        query = query.strip()
        if self.sec_edgar_provider is None:
            return json.dumps({"error": "lookup_sec_filings is not available"})
        if not query:
            return json.dumps(
                {
                    "status": "error",
                    "query": query,
                    "cik": None,
                    "ticker": None,
                    "company_name": None,
                    "filings": [],
                    "excerpt": None,
                    "error": "lookup_sec_filings requires a non-empty query",
                }
            )

        try:
            limit = (
                int(max_filings) if max_filings is not None else self.sec_edgar_max_filings
            )
        except (TypeError, ValueError):
            limit = self.sec_edgar_max_filings
        if limit <= 0:
            limit = self.sec_edgar_max_filings

        try:
            result = self.sec_edgar_provider.lookup(query, max_filings=limit)
        except Exception as exc:  # noqa: BLE001 - never let a filing lookup kill the loop
            logger.warning(
                "sec edgar lookup failed",
                extra={
                    "event": "sec_edgar_lookup",
                    "query": query,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return json.dumps(
                {
                    "status": "error",
                    "query": query,
                    "cik": None,
                    "ticker": None,
                    "company_name": None,
                    "filings": [],
                    "excerpt": None,
                    "error": f"lookup_sec_filings failed: {exc}",
                }
            )

        return json.dumps(sec_result_to_dict(result), default=str)

    def _clay_enrich(self, domain: str, entity_type: Any, fields: Any) -> str:
        domain = domain.strip()
        if self.clay_provider is None or not self.clay_company_enrich_enabled:
            return json.dumps({"error": "clay_enrich is not available"})
        if not domain:
            return json.dumps(
                {
                    "domain": domain,
                    "status": "error",
                    "error": "clay_enrich requires a non-empty domain",
                    "data": {},
                    "credits_used": 0,
                }
            )

        resolved_entity = str(entity_type).strip().lower() if entity_type else self.clay_entity_type
        if resolved_entity not in _CLAY_ENTITY_TYPES:
            resolved_entity = self.clay_entity_type
        field_list = _string_list(fields)

        try:
            result = self.clay_provider.enrich(domain, resolved_entity, field_list)
        except Exception as exc:  # noqa: BLE001 - never let enrichment kill the loop
            # A provider that unexpectedly raises must not crash the agent's loop; the
            # provider is contracted to return error results, but we defend anyway.
            logger.warning(
                "clay enrich failed",
                extra={"event": "clay_enrich", "domain": domain, "status": "error", "error": str(exc)},
            )
            return json.dumps(
                {
                    "domain": domain,
                    "status": "error",
                    "error": f"clay_enrich failed: {exc}",
                    "data": {},
                    "credits_used": 0,
                }
            )

        return json.dumps(
            {
                "domain": domain,
                "status": result.status,
                "data": result.data,
                "credits_used": result.credits_used,
                "error": result.error,
            },
            default=str,
        )

    def _clay_find_people(self, domain: str) -> str:
        domain = domain.strip()
        if self.clay_provider is None or not self.clay_find_people_enabled:
            return json.dumps({"error": "clay_find_people is not available"})
        if not domain:
            return json.dumps(
                {
                    "domain": domain,
                    "status": "error",
                    "error": "clay_find_people requires a non-empty domain",
                    "data": {},
                    "credits_used": 0,
                }
            )

        try:
            result = self.clay_provider.find_people(domain)
        except Exception as exc:  # noqa: BLE001 - never let enrichment kill the loop
            logger.warning(
                "clay find people failed",
                extra={
                    "event": "clay_enrich",
                    "domain": domain,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return json.dumps(
                {
                    "domain": domain,
                    "status": "error",
                    "error": f"clay_find_people failed: {exc}",
                    "data": {},
                    "credits_used": 0,
                }
            )

        return json.dumps(
            {
                "domain": domain,
                "status": result.status,
                "data": result.data,
                "credits_used": result.credits_used,
                "error": result.error,
            },
            default=str,
        )

    def _clay_enrich_person(self, *, linkedin_url: str, email: str) -> str:
        linkedin_url = linkedin_url.strip()
        email = email.strip()
        if self.clay_provider is None or not self.clay_enrich_person_enabled:
            return json.dumps({"error": "clay_enrich_person is not available"})
        if not linkedin_url and not email:
            return json.dumps(
                {
                    "status": "error",
                    "error": "clay_enrich_person requires linkedin_url or email",
                    "data": {},
                    "credits_used": 0,
                    "linkedin_url": linkedin_url,
                    "email": email,
                }
            )

        try:
            result = self.clay_provider.enrich_person(
                linkedin_url=linkedin_url, email=email
            )
        except Exception as exc:  # noqa: BLE001 - never let enrichment kill the loop
            logger.warning(
                "clay enrich person failed",
                extra={
                    "event": "clay_enrich",
                    "domain": linkedin_url or email,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return json.dumps(
                {
                    "status": "error",
                    "error": f"clay_enrich_person failed: {exc}",
                    "data": {},
                    "credits_used": 0,
                    "linkedin_url": linkedin_url,
                    "email": email,
                }
            )

        return json.dumps(
            {
                "status": result.status,
                "data": result.data,
                "credits_used": result.credits_used,
                "error": result.error,
                "linkedin_url": linkedin_url,
                "email": email,
            },
            default=str,
        )

    def _submit_report(self, arguments: dict[str, Any]) -> str:
        # Validate before committing so a malformed submission returns an
        # actionable error the model can correct within its iteration budget,
        # rather than silently persisting an empty or invalid report.
        errors = self._validate_report_args(arguments)
        if errors:
            return json.dumps({"error": "submit_report rejected: " + "; ".join(errors)})

        evidence = _parse_evidence(arguments.get("evidence"))
        self._report = AnalysisReport(
            company_summary=str(arguments["company_summary"]).strip(),
            positioning=str(arguments["positioning"]).strip(),
            icp=str(arguments["icp"]).strip(),
            pain_points=_string_list(arguments.get("pain_points", [])),
            qualification=self._build_qualification(arguments, evidence),
            evidence=evidence,
        )
        return json.dumps({"status": "report received"})

    def _validate_report_args(self, arguments: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        for field_name in ("company_summary", "positioning", "icp"):
            if not str(arguments.get(field_name, "")).strip():
                errors.append(f"{field_name} is required and must be a non-empty string")
        if not _string_list(arguments.get("pain_points", [])):
            errors.append("pain_points is required and must be a non-empty list of strings")

        if self.icp_profile is not None:
            rating = str(arguments.get("fit_rating", "")).strip().lower()
            if rating not in _VALID_FIT_RATINGS:
                errors.append(
                    "fit_rating is required and must be one of: strong, moderate, weak"
                )
            if not str(arguments.get("fit_rationale", "")).strip():
                errors.append("fit_rationale is required and must be a non-empty string")
            if not _parse_evidence(arguments.get("evidence")):
                errors.append(
                    "evidence is required and must be a non-empty list of "
                    "{url, snippet, claim?} citations"
                )

        return errors

    def _build_qualification(
        self, arguments: dict[str, Any], evidence: list[EvidenceCitation]
    ) -> QualificationAssessment | None:
        if self.icp_profile is None:
            return None
        return QualificationAssessment(
            fit_rating=str(arguments["fit_rating"]).strip(),
            fit_rationale=str(arguments["fit_rationale"]).strip(),
            matched_pain_points=_string_list(arguments.get("matched_pain_points", [])),
            outreach_angles=_string_list(arguments.get("outreach_angles", [])),
            evidence=list(evidence),
            target_personas=_parse_personas(arguments.get("target_personas")),
        )
