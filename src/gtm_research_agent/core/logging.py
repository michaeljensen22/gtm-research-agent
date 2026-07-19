import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    """Emit log records as single-line JSON objects."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for key in (
            "event",
            "url",
            "job_id",
            "crawl_job_id",
            "icp_profile_id",
            "status_code",
            "page_count",
            "pages_discovered",
            "pages_skipped_robots",
            "pages_skipped_excluded",
            "pages_skipped_duplicate",
            "pages_skipped_prefix_cap",
            "prefix",
            "fetch_errors",
            "stopped_reason",
            "duration_ms",
            "error",
            "max_pages",
            "max_depth",
            "size_bytes",
            "model",
            "analysis_mode",
            "tool",
            "iteration",
            "iterations",
            "tool_calls",
            "pages_read",
            "provider",
            "attempt",
            "query",
            "result_count",
            "status",
            "domain",
            "credits_used",
            "run_id",
            "pre_enrichment",
            "job_board_lookup",
            "sec_edgar_lookup",
        ):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str)


def setup_logging(level: str = "INFO") -> None:
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(level.upper())

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root_logger.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
