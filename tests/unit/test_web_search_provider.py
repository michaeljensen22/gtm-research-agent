"""Offline tests for the web-search provider layer.

The DuckDuckGo provider is exercised with a mocked ``ddgs.DDGS`` so the default
suite never makes a live network call.
"""

import ddgs

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.analysis.web_search import (
    DuckDuckGoSearchProvider,
    SearchResult,
    build_search_provider,
)


class _FakeDDGS:
    """Stand-in for ``ddgs.DDGS`` — a context manager returning canned hits."""

    canned: list[dict] = []
    last_kwargs: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        _FakeDDGS.last_kwargs = {"query": query, **kwargs}
        return list(_FakeDDGS.canned)


def test_duckduckgo_provider_normalizes_hits(monkeypatch):
    _FakeDDGS.canned = [
        {"title": "Acme raises Series B", "href": "https://news.example/acme", "body": "..."},
        {"title": "Acme careers", "href": "https://acme.example/careers", "body": "Hiring"},
    ]
    monkeypatch.setattr(ddgs, "DDGS", _FakeDDGS)

    results = DuckDuckGoSearchProvider().search("Acme funding", max_results=5)

    assert results == [
        SearchResult(title="Acme raises Series B", url="https://news.example/acme", snippet="..."),
        SearchResult(title="Acme careers", url="https://acme.example/careers", snippet="Hiring"),
    ]
    assert _FakeDDGS.last_kwargs["query"] == "Acme funding"
    assert _FakeDDGS.last_kwargs["max_results"] == 5


def test_duckduckgo_provider_skips_hits_without_url(monkeypatch):
    _FakeDDGS.canned = [
        {"title": "No link", "href": "", "body": "x"},
        {"title": "Good", "url": "https://acme.example", "snippet": "y"},
    ]
    monkeypatch.setattr(ddgs, "DDGS", _FakeDDGS)

    results = DuckDuckGoSearchProvider().search("acme", max_results=5)

    assert len(results) == 1
    assert results[0].url == "https://acme.example"


def test_duckduckgo_provider_truncates_to_max_results(monkeypatch):
    _FakeDDGS.canned = [
        {"title": f"r{i}", "href": f"https://acme.example/{i}", "body": ""} for i in range(10)
    ]
    monkeypatch.setattr(ddgs, "DDGS", _FakeDDGS)

    results = DuckDuckGoSearchProvider().search("acme", max_results=3)

    assert len(results) == 3


def test_build_search_provider_respects_feature_flag():
    assert build_search_provider(Settings(enable_web_search=False)) is None
    provider = build_search_provider(Settings(enable_web_search=True))
    assert isinstance(provider, DuckDuckGoSearchProvider)
