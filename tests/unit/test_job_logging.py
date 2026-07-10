import json
import logging

from gtm_research_agent.core.logging import JsonFormatter


def test_json_formatter_includes_job_lifecycle_fields():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="gtm_research_agent.services.jobs.crawl_job_runner",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="crawl job completed",
        args=(),
        exc_info=None,
    )
    record.event = "crawl_job_completed"
    record.job_id = "job-123"
    record.page_count = 5
    record.pages_discovered = 18
    record.stopped_reason = "page_budget_reached"

    payload = json.loads(formatter.format(record))

    assert payload["event"] == "crawl_job_completed"
    assert payload["job_id"] == "job-123"
    assert payload["page_count"] == 5
    assert payload["pages_discovered"] == 18
    assert payload["stopped_reason"] == "page_budget_reached"
