from pathlib import Path

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import RobotsDisallowedError
from gtm_research_agent.core.priority_config import load_crawl_priority_config
from gtm_research_agent.services.crawler.site_crawler import (
    STOPPED_PAGE_BUDGET_REACHED,
    STOPPED_QUEUE_EXHAUSTED,
    crawl_site,
)


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
ROBOTS_TXT = (FIXTURES_DIR / "robots.txt").read_text()
SITEMAP_XML = (FIXTURES_DIR / "sitemap.xml").read_text()
PRIORITY_CONFIG = load_crawl_priority_config(FIXTURES_DIR / "crawl_priorities_test.yaml")

HOME_HTML = """
<html><head><title>Home</title></head><body>
<a href="/about">About</a>
<a href="/product">Product</a>
<a href="/blog">Blog</a>
<a href="/blog/tag/growth">Tag</a>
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

BLOG_HTML = """
<html><head><title>Blog</title></head><body>
<p>Blog page content</p>
</body></html>
"""

PRICING_HTML = """
<html><head><title>Pricing</title></head><body>
<p>Pricing page content</p>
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
    "/blog": BLOG_HTML,
    "/pricing": PRICING_HTML,
    "/private/secret": PRIVATE_HTML,
}


def _build_site_client(
    robots_body: str | None = ROBOTS_TXT,
    failing_paths: set[str] | None = None,
    *,
    include_sitemap: bool = True,
    sitemap_body: str | None = SITEMAP_XML,
) -> httpx.Client:
    failing_paths = failing_paths or set()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path

        if path == "/robots.txt":
            return httpx.Response(status_code=200, text=robots_body or "", request=request)

        if path == "/sitemap.xml":
            if not include_sitemap:
                return httpx.Response(status_code=404, request=request)
            return httpx.Response(status_code=200, text=sitemap_body or "", request=request)

        if path in failing_paths:
            return httpx.Response(status_code=500, request=request)

        if path in PAGE_CONTENT:
            return httpx.Response(status_code=200, text=PAGE_CONTENT[path], request=request)

        return httpx.Response(status_code=404, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_crawl_site_crawls_multiple_pages_in_priority_order():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    crawled_urls = [page.final_url for page in result.pages]
    assert crawled_urls == [
        "https://example.com/",
        "https://example.com/pricing",
        "https://example.com/about",
        "https://example.com/product",
        "https://example.com/blog",
    ]
    assert result.stats.pages_crawled == 5
    assert result.stats.pages_skipped_robots == 1
    assert result.stats.pages_skipped_excluded == 1
    assert result.stats.fetch_errors == 0
    assert result.stopped_reason == STOPPED_QUEUE_EXHAUSTED


def test_crawl_site_fetches_high_priority_pages_before_blog_when_budget_limited():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client()

    result = crawl_site(
        "https://example.com",
        max_pages=2,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    crawled_urls = [page.final_url for page in result.pages]
    assert crawled_urls == [
        "https://example.com/",
        "https://example.com/pricing",
    ]
    assert result.stopped_reason == STOPPED_PAGE_BUDGET_REACHED


def test_crawl_site_seeds_queue_from_sitemap():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=False)
    client = _build_site_client(include_sitemap=True)

    result = crawl_site(
        "https://example.com",
        max_pages=1,
        max_depth=0,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    assert len(result.pages) == 1
    assert result.pages[0].final_url == "https://example.com/"
    assert result.stats.pages_discovered >= 3


def test_crawl_site_stores_full_text_on_crawled_pages():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com/about",
        max_pages=1,
        max_depth=0,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    page = result.pages[0]
    assert "About page content" in page.text
    assert page.text_preview.startswith("Product About page content")
    assert page.text_length == len(page.text)
    assert page.priority_score == 50


def test_crawl_site_respects_max_pages():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=1,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    assert len(result.pages) == 1
    assert result.pages[0].title == "Home"
    assert result.stats.pages_crawled == 1
    assert result.stopped_reason == STOPPED_PAGE_BUDGET_REACHED


def test_crawl_site_respects_max_depth():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=0,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    assert len(result.pages) == 1
    assert result.pages[0].depth == 0
    assert result.stopped_reason == STOPPED_QUEUE_EXHAUSTED


def test_crawl_site_skips_robots_disallowed_urls():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=1,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    crawled_paths = {page.final_url for page in result.pages}
    assert "https://example.com/private/secret" not in crawled_paths
    assert result.stats.pages_skipped_robots == 1


def test_crawl_site_skips_excluded_urls():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=False)
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=1,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    crawled_paths = {page.final_url for page in result.pages}
    assert "https://example.com/blog/tag/growth" not in crawled_paths
    assert result.stats.pages_skipped_excluded == 1


def test_crawl_site_raises_when_seed_url_is_disallowed():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(include_sitemap=False)

    with pytest.raises(RobotsDisallowedError, match="robots.txt"):
        crawl_site(
            "https://example.com/private/secret",
            max_pages=10,
            max_depth=1,
            settings=settings,
            client=client,
            priority_config=PRIORITY_CONFIG,
        )


def test_crawl_site_continues_after_fetch_error():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(failing_paths={"/about"}, include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=1,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    titles = [page.title for page in result.pages]
    assert titles == ["Home", "Product", "Blog"]
    assert result.stats.fetch_errors == 1


def test_crawl_site_deduplicates_discovered_links():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", respect_robots_txt=True)
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    assert result.stats.pages_skipped_duplicate >= 1
    assert len(result.pages) == 4


def test_crawl_site_caps_urls_per_path_prefix():
    docs_links = "".join(f'<a href="/docs/{i}">Doc {i}</a>' for i in range(30))
    home_html = f"<html><head><title>Home</title></head><body>{docs_links}</body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(status_code=200, text="", request=request)
        if path == "/sitemap.xml":
            return httpx.Response(status_code=404, request=request)
        if path == "/":
            return httpx.Response(status_code=200, text=home_html, request=request)
        body = f"<html><head><title>{path}</title></head><body><p>Doc body</p></body></html>"
        return httpx.Response(status_code=200, text=body, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    settings = Settings(respect_robots_txt=False, max_urls_per_path_prefix=5)

    result = crawl_site(
        "https://example.com",
        max_pages=50,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    docs_pages = [p for p in result.pages if "/docs/" in p.final_url]
    assert len(docs_pages) == 5
    assert result.stats.pages_skipped_prefix_cap >= 1


def test_crawl_site_clamps_max_pages_to_settings_limit():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0", max_pages_limit=2, respect_robots_txt=False)
    client = _build_site_client(include_sitemap=False)

    result = crawl_site(
        "https://example.com",
        max_pages=10,
        max_depth=2,
        settings=settings,
        client=client,
        priority_config=PRIORITY_CONFIG,
    )

    assert len(result.pages) == 2
