import json
import logging

from gtm_research_agent.core.logging import JsonFormatter


def test_json_formatter_includes_job_lifecycle_fields():
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="gtm_research_agent.services.jobs.analysis_job_runner",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="analysis job completed",
        args=(),
        exc_info=None,
    )
    record.event = "analysis_job_completed"
    record.job_id = "analysis-123"
    record.crawl_job_id = "crawl-456"
    record.page_count = 5
    record.model = "gpt-4o-mini"

    payload = json.loads(formatter.format(record))

    assert payload["event"] == "analysis_job_completed"
    assert payload["job_id"] == "analysis-123"
    assert payload["crawl_job_id"] == "crawl-456"
    assert payload["page_count"] == 5
    assert payload["model"] == "gpt-4o-mini"

