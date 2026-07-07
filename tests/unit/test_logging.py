import json
import logging

from gtm_research_agent.core.logging import JsonFormatter, setup_logging


def test_json_formatter_includes_structured_fields():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="gtm_research_agent.crawler",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="page fetched",
        args=(),
        exc_info=None,
    )
    record.event = "page_fetched"
    record.url = "https://example.com"
    record.status_code = 200

    payload = json.loads(formatter.format(record))

    assert payload["level"] == "INFO"
    assert payload["message"] == "page fetched"
    assert payload["event"] == "page_fetched"
    assert payload["url"] == "https://example.com"
    assert payload["status_code"] == 200
    assert "timestamp" in payload


def test_setup_logging_uses_configured_level():
    setup_logging("WARNING")

    root_logger = logging.getLogger()
    assert root_logger.level == logging.WARNING

    setup_logging("INFO")
