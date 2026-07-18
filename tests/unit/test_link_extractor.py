from pathlib import Path

from gtm_research_agent.services.crawler.link_extractor import extract_links, normalize_url


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
LINKS_HTML = (FIXTURES_DIR / "links.html").read_text()


def test_extract_links_returns_same_origin_links_only():
    links = extract_links(LINKS_HTML, "https://acme.com/")

    assert links == [
        "https://acme.com/about",
        "https://acme.com/product",
    ]


def test_extract_links_resolves_relative_paths():
    html = '<html><body><a href="pricing/">Pricing</a></body></html>'

    links = extract_links(html, "https://example.com/product/")

    assert links == ["https://example.com/product/pricing/"]


def test_extract_links_deduplicates_normalized_urls():
    html = """
    <html><body>
        <a href="/about">About</a>
        <a href="/about/">About slash</a>
    </body></html>
    """

    links = extract_links(html, "https://example.com")

    assert len(links) == 2


def test_extract_links_returns_empty_list_when_no_links():
    html = "<html><body><p>No links here</p></body></html>"

    links = extract_links(html, "https://example.com")

    assert links == []


def test_normalize_url_strips_fragment_and_sets_path():
    assert normalize_url("https://example.com/about#team") == "https://example.com/about"
    assert normalize_url("https://example.com") == "https://example.com/"


def test_normalize_url_strips_tracking_params():
    assert (
        normalize_url("https://example.com/pricing?utm_source=google&utm_medium=cpc")
        == "https://example.com/pricing"
    )
    assert (
        normalize_url("https://example.com/product?icid=nav_home&gclid=abc")
        == "https://example.com/product"
    )


def test_normalize_url_keeps_meaningful_query_params():
    assert (
        normalize_url("https://example.com/docs?page=2&utm_campaign=launch")
        == "https://example.com/docs?page=2"
    )


def test_normalize_url_collapses_tracking_variants_to_same_url():
    a = normalize_url("https://example.com/about?utm_source=a")
    b = normalize_url("https://example.com/about?utm_source=b")
    assert a == b == "https://example.com/about"

