from pathlib import Path

from gtm_research_agent.services.crawler.extractor import extract_page_content


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
SAMPLE_HTML = (FIXTURES_DIR / "sample.html").read_text()


def test_extract_page_content_returns_title_and_clean_text():
    result = extract_page_content(SAMPLE_HTML)

    assert result.title == "Acme Corp | Enterprise Solutions"
    assert "Welcome to Acme Corp" in result.text
    assert "console.log" not in result.text
    assert "Please enable JavaScript" not in result.text
    assert result.text_preview.startswith("Welcome to Acme Corp")
    assert len(result.text_preview) <= 203


def test_extract_page_content_handles_missing_title():
    html = "<html><body><p>Hello world</p></body></html>"

    result = extract_page_content(html)

    assert result.title == ""
    assert result.text == "Hello world"
    assert result.text_preview == "Hello world"


def test_extract_page_content_keeps_full_text_beyond_preview_limit():
    long_paragraph = "signal " * 80
    html = f"<html><head><title>Long Page</title></head><body><p>{long_paragraph}</p></body></html>"

    result = extract_page_content(html)

    assert len(result.text) > 200
    assert len(result.text_preview) <= 203
    assert result.text_preview.endswith("...")
    assert result.text.startswith("signal")


def test_extract_page_content_strips_navigation_and_footer_boilerplate():
    html = """
    <html><body>
        <header><a href="/">Home</a><a href="/pricing">Pricing</a></header>
        <nav>Products Solutions Company Login Sign up</nav>
        <p>We help GTM teams automate account research.</p>
        <footer>Copyright 2026 Acme. Terms Privacy Cookies</footer>
    </body></html>
    """

    result = extract_page_content(html)

    assert "We help GTM teams automate account research." in result.text
    assert "Sign up" not in result.text
    assert "Copyright" not in result.text
    assert "Login" not in result.text


def test_extract_page_content_prefers_main_content_over_sidebar():
    html = """
    <html><body>
        <div class="sidebar">Related links widget promo</div>
        <main><p>The core product story lives here.</p></main>
    </body></html>
    """

    result = extract_page_content(html)

    assert result.text == "The core product story lives here."
    assert "promo" not in result.text
