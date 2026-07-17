from datetime import UTC, datetime

from gtm_research_agent.db.repository import CrawledPageRecord
from gtm_research_agent.services.analysis.page_selector import select_pages_for_analysis


def _page(
    *,
    url: str,
    priority_score: int,
    text: str = "Body text",
) -> CrawledPageRecord:
    fetched_at = datetime(2026, 7, 16, 20, 0, tzinfo=UTC)
    return CrawledPageRecord(
        id=1,
        job_id="job-1",
        url=url,
        final_url=url,
        title=url,
        text=text,
        text_preview=text[:200],
        text_length=len(text),
        priority_score=priority_score,
        depth=1,
        status_code=200,
        fetched_at=fetched_at,
    )


def test_select_pages_for_analysis_returns_highest_priority_pages():
    pages = [
        _page(url="https://example.com/blog", priority_score=20),
        _page(url="https://example.com/pricing", priority_score=95),
        _page(url="https://example.com/about", priority_score=90),
        _page(url="https://example.com/product", priority_score=85),
    ]

    selected = select_pages_for_analysis(pages, max_pages=2)

    assert [page.url for page in selected] == [
        "https://example.com/pricing",
        "https://example.com/about",
    ]


def test_select_pages_for_analysis_skips_pages_without_text():
    pages = [
        _page(url="https://example.com/pricing", priority_score=95, text="Pricing details"),
        _page(url="https://example.com/empty", priority_score=90, text="   "),
        _page(url="https://example.com/about", priority_score=80, text="About us"),
    ]

    selected = select_pages_for_analysis(pages, max_pages=5)

    assert [page.url for page in selected] == [
        "https://example.com/pricing",
        "https://example.com/about",
    ]


def test_select_pages_for_analysis_returns_empty_list_when_max_pages_is_zero():
    pages = [_page(url="https://example.com/pricing", priority_score=95)]

    assert select_pages_for_analysis(pages, max_pages=0) == []
