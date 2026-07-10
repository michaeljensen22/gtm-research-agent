from gtm_research_agent.core.exceptions import (
    FetchError,
    JobNotFoundError,
    PageTooLargeError,
    RobotsDisallowedError,
)


def test_fetch_error_stores_url():
    exc = FetchError("Failed to fetch URL: timeout", url="https://example.com")

    assert str(exc) == "Failed to fetch URL: timeout"
    assert exc.url == "https://example.com"


def test_page_too_large_error_stores_url_and_size():
    exc = PageTooLargeError(
        "Response exceeds maximum size",
        url="https://example.com",
        size_bytes=6_000_000,
    )

    assert exc.url == "https://example.com"
    assert exc.size_bytes == 6_000_000


def test_robots_disallowed_error_stores_url():
    exc = RobotsDisallowedError(
        "Crawl disallowed by robots.txt",
        url="https://example.com/private/secret",
    )

    assert exc.url == "https://example.com/private/secret"


def test_job_not_found_error_stores_job_id():
    exc = JobNotFoundError("Crawl job not found: job-123", job_id="job-123")

    assert str(exc) == "Crawl job not found: job-123"
    assert exc.job_id == "job-123"
