"""Keyless web search for the agentic researcher.

Crawling only reaches a target's own linkable page tree. For well-known or large
accounts the useful qualification signal often lives elsewhere (news, careers
pages, third-party write-ups). ``web_search`` gives the agent a free, keyless way
to discover those URLs; ``fetch_url`` (see ``url_fetcher``) then pulls them.

The concrete backend is hidden behind the ``SearchProvider`` protocol so it can be
swapped (e.g. a future HTML-endpoint fallback) and so unit tests inject a fake and
never touch the network.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str


@runtime_checkable
class SearchProvider(Protocol):
    """A keyless web-search backend the toolbox can call.

    Implementations must return at most ``max_results`` results and should raise
    on transport failure — the toolbox converts exceptions into an error result so
    the agent's loop keeps running.
    """

    def search(self, query: str, max_results: int) -> list[SearchResult]: ...


class DuckDuckGoSearchProvider:
    """``SearchProvider`` backed by DuckDuckGo via the maintained ``ddgs`` package.

    DuckDuckGo is free and keyless but rate-limits aggressively; ``ddgs`` fans out
    across several backends and normalizes results. We construct a fresh ``DDGS``
    client per call (it is cheap and not thread-safe to share) and defensively read
    result keys since backends vary slightly in their field names.
    """

    def __init__(self, *, region: str = "us-en", safesearch: str = "moderate") -> None:
        self._region = region
        self._safesearch = safesearch

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        # Imported lazily so the dependency is only needed when web search is on.
        from ddgs import DDGS

        with DDGS() as ddgs:
            raw: list[dict[str, Any]] = ddgs.text(
                query,
                region=self._region,
                safesearch=self._safesearch,
                max_results=max_results,
            )

        results: list[SearchResult] = []
        for hit in raw or []:
            url = str(hit.get("href") or hit.get("url") or "").strip()
            if not url:
                continue
            results.append(
                SearchResult(
                    title=str(hit.get("title") or "").strip(),
                    url=url,
                    snippet=str(hit.get("body") or hit.get("snippet") or "").strip(),
                )
            )
        return results[:max_results]


def build_search_provider(settings: Settings) -> SearchProvider | None:
    """Return a search provider when the feature is enabled, else ``None``.

    Returning ``None`` when disabled lets the toolbox drop the tool from its schema
    so the agent is never offered a capability the operator turned off.
    """
    if not settings.enable_web_search:
        return None
    return DuckDuckGoSearchProvider()
