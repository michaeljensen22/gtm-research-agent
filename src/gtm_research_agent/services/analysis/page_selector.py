from gtm_research_agent.db.repository import CrawledPageRecord


def select_pages_for_analysis(
    pages: list[CrawledPageRecord],
    *,
    max_pages: int,
) -> list[CrawledPageRecord]:
    """Return the highest-priority pages with usable text for LLM analysis."""
    if max_pages < 1:
        return []

    usable_pages = [page for page in pages if page.text.strip()]
    usable_pages.sort(key=lambda page: (-page.priority_score, page.id or 0))
    return usable_pages[:max_pages]
