from pathlib import Path

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import RobotsDisallowedError
from gtm_research_agent.services.crawler.site_crawler import crawl_site


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
ROBOTS_TXT = (FIXTURES_DIR / "robots.txt").read_text()

HOME_HTML = """
<html><head><title>Home</title></head><body>
<a href="/about">About</a>
<a href="/product">Product</a>
<a href="/private/secret">Private</a>
</body></html>
"""

ABOUT_HTML = """
<html><head><title>About</title></head><body>
<a href="/product">Product</a>
<p>About page content</p>
</body></html>
"""

PRODUCT_HTML = """
<html><head><title>Product</title></head><body>
<p>Product page content</p>
</body></html>
"""

PRIVATE_HTML = """
<html><head><title>Private</title></head><body>
<p>Private page content</p>
</body></html>
"""

PAGE_CONTENT = {
    "/": HOME_HTML,
    "/about": ABOUT_HTML,
    "/product": PRODUCT_HTML,
    "/private/secret": PRIVATE_HTML,
}


def _build_site_client(
    robots_body: str | None = ROBOTS_TXT,
    failing_paths: set[str] | None = None,
) -> httpx.Client:
    failing_paths = failing_paths or set()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if path == "/robots.txt":
            return httpx.Response(status_code=200, text=robots_body or "", request=request)

        if path in failing_paths:
            return httpx.Response(status_code=500, request=request)

        if path in PAGE_CONTENT:
            return httpx.Response(status_code=200, text=PAGE_CONTENT[path], request=request)

        return httpx.Response(status_code=404, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_crawl_site_crawls_multiple_pages_in_breadth_first_order():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
    )

    crawled_urls = [page.final_url for page in result.pages]
    assert crawled_urls == [
        "https://example.com/",
        "https://example.com/about",
        "https://example.com/product",
    ]
    assert result.stats.pages_crawled == 3
    assert result.stats.pages_skipped_robots == 1
    assert result.stats.fetch_errors == 0


def test_crawl_site_respects_max_pages():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=1,
        max_depth=2,
        settings=settings,
        client=client,
    )

    assert len(result.pages) == 1
    assert result.pages[0].title == "Home"
    assert result.stats.pages_crawled == 1


def test_crawl_site_respects_max_depth():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=0,
        settings=settings,
        client=client,
    )

    assert len(result.pages) == 1
    assert result.pages[0].depth == 0


def test_crawl_site_skips_robots_disallowed_urls():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=1,
        settings=settings,
        client=client,
    )

    crawled_paths = {page.final_url for page in result.pages}
    assert "https://example.com/private/secret" not in crawled_paths
    assert result.stats.pages_skipped_robots == 1


def test_crawl_site_raises_when_seed_url_is_disallowed():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    with pytest.raises(RobotsDisallowedError, match="robots.txt"):
        crawl_site(
            "https://example.com/private/secret",
            max_pages=10,
            max_depth=1,
            settings=settings,
            client=client,
        )


def test_crawl_site_continues_after_fetch_error():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(failing_paths={"/about"})

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=1,
        settings=settings,
        client=client,
    )

    titles = [page.title for page in result.pages]
    assert titles == ["Home", "Product"]
    assert result.stats.fetch_errors == 1


def test_crawl_site_deduplicates_discovered_links():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
    )

    assert result.stats.pages_skipped_duplicate >= 1
    assert len(result.pages) == 3


def test_crawl_site_clamps_max_pages_to_settings_limit():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", max_pages_limit=2, respect_robots_txt=False)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
    )

    assert len(result.pages) == 2
