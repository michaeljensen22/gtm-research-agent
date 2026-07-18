import sys

from gtm_research_agent.core.config import Settings
from gtm_research_agent.services.crawler.site_crawler import crawl_site


def main() -> None:
    seed = sys.argv[1] if len(sys.argv) > 1 else "https://www.vanta.com"
    max_pages = int(sys.argv[2]) if len(sys.argv) > 2 else 12

    settings = Settings()
    result = crawl_site(seed, max_pages=max_pages, max_depth=2, settings=settings)

    s = result.stats
    print(f"\n=== crawl summary for {result.seed_url} ===")
    print(f"stopped_reason        : {result.stopped_reason}")
    print(f"pages_crawled         : {s.pages_crawled}")
    print(f"pages_discovered      : {s.pages_discovered}")
    print(f"pages_skipped_robots  : {s.pages_skipped_robots}")
    print(f"pages_skipped_excluded: {s.pages_skipped_excluded}")
    print(f"pages_skipped_duplicate: {s.pages_skipped_duplicate}")
    print(f"pages_skipped_prefix_cap: {s.pages_skipped_prefix_cap}")
    print(f"fetch_errors          : {s.fetch_errors}")

    print("\n=== crawled pages (priority, chars) ===")
    for page in result.pages:
        print(f"[{page.priority_score:>3}] {page.text_length:>6}c  {page.final_url}")
        print(f"        title: {page.title!r}")
        print(f"        text : {page.text_preview[:160]!r}")


if __name__ == "__main__":
    main()
