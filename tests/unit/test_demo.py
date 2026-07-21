from collections.abc import Iterator
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

import pytest

DEMO_PATH = Path(__file__).parents[2] / "scripts" / "demo.py"
SPEC = spec_from_file_location("demo_script", DEMO_PATH)
assert SPEC is not None and SPEC.loader is not None
demo = module_from_spec(SPEC)
SPEC.loader.exec_module(demo)


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _fetcher(payloads: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    return iter(payloads)


def test_poll_job_follows_active_states_until_complete():
    fake_time = FakeTime()
    payloads = _fetcher(
        [
            {"status": "queued"},
            {"status": "running"},
            {"status": "running"},
            {"status": "complete", "pages_crawled": 4},
        ]
    )
    messages: list[str] = []

    result = demo.poll_job(
        lambda: next(payloads),
        label="Crawl",
        poll_interval=0.5,
        deadline=10.0,
        clock=fake_time.clock,
        sleep=fake_time.sleep,
        emit=messages.append,
    )

    assert result["pages_crawled"] == 4
    assert messages == [
        "Crawl status: queued",
        "Crawl status: running",
        "Crawl status: complete",
    ]


def test_poll_job_surfaces_failed_job_detail():
    with pytest.raises(demo.DemoError, match="Analysis failed: provider rejected request"):
        demo.poll_job(
            lambda: {"status": "failed", "detail": "provider rejected request"},
            label="Analysis",
            poll_interval=1.0,
            deadline=10.0,
            clock=lambda: 0.0,
            sleep=lambda _: None,
            emit=lambda _: None,
        )


def test_poll_job_obeys_total_deadline():
    fake_time = FakeTime()

    with pytest.raises(demo.DemoError, match="timed out"):
        demo.poll_job(
            lambda: {"status": "running"},
            label="Crawl",
            poll_interval=1.0,
            deadline=1.5,
            clock=fake_time.clock,
            sleep=fake_time.sleep,
            emit=lambda _: None,
        )


def test_demo_defaults_use_disney_without_a_global_ticker_default():
    args = demo.build_parser().parse_args([])

    assert args.company_url == demo.DEFAULT_COMPANY_URL
    assert args.ticker is None
    assert demo.DEFAULT_TICKER == "DIS"


def test_custom_company_does_not_inherit_disney_ticker():
    args = demo.build_parser().parse_args(["--company-url", "https://example.com"])

    assert args.company_url == "https://example.com"
    assert args.ticker is None
