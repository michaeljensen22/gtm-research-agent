import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from gtm_research_agent.core.error_handlers import register_exception_handlers
from gtm_research_agent.core.exceptions import (
    AnalysisJobNotFoundError,
    CrawlJobNotReadyError,
    FetchError,
    JobNotFoundError,
    LLMConfigurationError,
    LLMError,
    PageTooLargeError,
    RobotsDisallowedError,
    UnsafeURLError,
)
from gtm_research_agent.core.logging import JsonFormatter


def _build_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/fetch-error")
    def raise_fetch_error() -> None:
        raise FetchError("Failed to fetch URL: connection timeout", url="https://example.com")

    @app.get("/unsafe-url")
    def raise_unsafe_url() -> None:
        raise UnsafeURLError(
            "URL hostname resolves to a non-public IP address: 127.0.0.1",
            url="http://127.0.0.1",
        )

    @app.get("/page-too-large")
    def raise_page_too_large() -> None:
        raise PageTooLargeError(
            "Response exceeds maximum size of 5000000 bytes",
            url="https://example.com",
            size_bytes=6_000_000,
        )

    @app.get("/robots-disallowed")
    def raise_robots_disallowed() -> None:
        raise RobotsDisallowedError(
            "Crawl disallowed by robots.txt: https://example.com/private/secret",
            url="https://example.com/private/secret",
        )

    @app.get("/job-not-found")
    def raise_job_not_found() -> None:
        raise JobNotFoundError("Crawl job not found: job-123", job_id="job-123")

    @app.get("/analysis-job-not-found")
    def raise_analysis_job_not_found() -> None:
        raise AnalysisJobNotFoundError("Analysis job not found: analysis-123", job_id="analysis-123")

    @app.get("/crawl-job-not-ready")
    def raise_crawl_job_not_ready() -> None:
        raise CrawlJobNotReadyError(
            "Crawl job is not ready for analysis: status=running",
            job_id="crawl-123",
            status="running",
        )

    @app.get("/llm-config-error")
    def raise_llm_config_error() -> None:
        raise LLMConfigurationError("OPENAI_API_KEY is not configured")

    @app.get("/llm-error")
    def raise_llm_error() -> None:
        raise LLMError("LLM request timed out")

    return app


client = TestClient(_build_test_app())


def test_unsafe_url_handler_returns_422_with_url():
    response = client.get("/unsafe-url")

    assert response.status_code == 422
    assert response.json() == {
        "detail": "URL hostname resolves to a non-public IP address: 127.0.0.1",
        "url": "http://127.0.0.1",
    }


def test_fetch_error_handler_returns_502_with_url():
    response = client.get("/fetch-error")

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Failed to fetch URL: connection timeout",
        "url": "https://example.com",
    }


def test_page_too_large_handler_returns_413_with_url_and_size():
    response = client.get("/page-too-large")

    assert response.status_code == 413
    data = response.json()
    assert "exceeds maximum size" in data["detail"]
    assert data["url"] == "https://example.com"
    assert data["size_bytes"] == 6_000_000


def test_robots_disallowed_handler_returns_403_with_url():
    response = client.get("/robots-disallowed")

    assert response.status_code == 403
    assert response.json() == {
        "detail": "Crawl disallowed by robots.txt: https://example.com/private/secret",
        "url": "https://example.com/private/secret",
    }


def test_job_not_found_handler_returns_404_with_job_id():
    response = client.get("/job-not-found")

    assert response.status_code == 404
    assert response.json() == {
        "detail": "Crawl job not found: job-123",
        "job_id": "job-123",
    }


def test_analysis_job_not_found_handler_returns_404_with_job_id():
    response = client.get("/analysis-job-not-found")

    assert response.status_code == 404
    assert response.json() == {
        "detail": "Analysis job not found: analysis-123",
        "job_id": "analysis-123",
    }


def test_crawl_job_not_ready_handler_returns_409_with_status():
    response = client.get("/crawl-job-not-ready")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Crawl job is not ready for analysis: status=running",
        "job_id": "crawl-123",
        "status": "running",
    }


def test_llm_configuration_error_handler_returns_503():
    response = client.get("/llm-config-error")

    assert response.status_code == 503
    assert response.json() == {"detail": "OPENAI_API_KEY is not configured"}


def test_llm_error_handler_returns_502():
    response = client.get("/llm-error")

    assert response.status_code == 502
    assert response.json() == {"detail": "LLM request timed out"}


def test_json_formatter_includes_crawl_fields():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="gtm_research_agent.api.routes.research",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="site crawl started",
        args=(),
        exc_info=None,
    )
    record.event = "site_crawl_started"
    record.url = "https://example.com"
    record.max_pages = 5
    record.max_depth = 2

    payload = json.loads(formatter.format(record))

    assert payload["event"] == "site_crawl_started"
    assert payload["max_pages"] == 5
    assert payload["max_depth"] == 2
