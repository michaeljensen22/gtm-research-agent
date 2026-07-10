from pathlib import Path

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.crawler.sitemap import discover_sitemap_urls, sitemap_url


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
SITEMAP_XML = (FIXTURES_DIR / "sitemap.xml").read_text()


def _build_client(
    *,
    sitemap_body: str | None = SITEMAP_XML,
    sitemap_status: int = 200,
) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sitemap.xml":
            if sitemap_status == 404:
                return httpx.Response(status_code=404, request=request)
            return httpx.Response(status_code=sitemap_status, text=sitemap_body or "", request=request)
        return httpx.Response(status_code=404, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_sitemap_url_builds_origin_path():
    assert sitemap_url("https://example.com") == "https://example.com/sitemap.xml"


def test_discover_sitemap_urls_returns_same_origin_urls_normalized():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client()

    urls = discover_sitemap_urls("https://example.com", settings=settings, client=client)

    assert urls == [
        "https://example.com/",
        "https://example.com/pricing",
        "https://example.com/about",
    ]


def test_discover_sitemap_urls_accepts_seed_url_with_path():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client()

    urls = discover_sitemap_urls("https://example.com/blog/post", settings=settings, client=client)

    assert urls == [
        "https://example.com/",
        "https://example.com/pricing",
        "https://example.com/about",
    ]


def test_discover_sitemap_urls_returns_empty_list_when_missing():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(sitemap_status=404)

    assert discover_sitemap_urls("https://example.com", settings=settings, client=client) == []


def test_discover_sitemap_urls_returns_empty_list_on_fetch_error():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(sitemap_status=500)

    assert discover_sitemap_urls("https://example.com", settings=settings, client=client) == []


def test_discover_sitemap_urls_returns_empty_list_on_malformed_xml():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(sitemap_body="<urlset><url><loc>broken")

    assert discover_sitemap_urls("https://example.com", settings=settings, client=client) == []


def test_discover_sitemap_urls_returns_empty_list_when_sitemap_too_large():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", max_response_bytes=10)
    client = _build_client()

    assert discover_sitemap_urls("https://example.com", settings=settings, client=client) == []
