#!/usr/bin/env python3
"""Run the local crawl-to-report demo using only the Python standard library."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

DEFAULT_BASE_URL = "http://localhost:8000"
DEFAULT_COMPANY_URL = "https://thewaltdisneycompany.com"
DEFAULT_TICKER = "DIS"
DEFAULT_OUTPUT = Path("disney-report.md")
ACTIVE_STATUSES = {"queued", "running"}


class DemoError(RuntimeError):
    """A user-facing demo failure."""


def _positive_float(value: str) -> float:
    parsed = float(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


class ApiClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def json(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        timeout: float,
    ) -> dict[str, Any]:
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        payload = self._request(path, method=method, data=data, headers=headers, timeout=timeout)
        try:
            decoded = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise DemoError(f"{method} {path} returned invalid JSON") from exc
        if not isinstance(decoded, dict):
            raise DemoError(f"{method} {path} returned an unexpected JSON value")
        return decoded

    def text(self, path: str, *, timeout: float) -> str:
        payload = self._request(
            path,
            method="GET",
            data=None,
            headers={"Accept": "text/markdown"},
            timeout=timeout,
        )
        return payload.decode("utf-8")

    def _request(
        self,
        path: str,
        *,
        method: str,
        data: bytes | None,
        headers: dict[str, str],
        timeout: float,
    ) -> bytes:
        request = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            try:
                message = json.loads(detail).get("detail", detail)
            except (json.JSONDecodeError, AttributeError):
                message = detail
            raise DemoError(f"{method} {path} failed with HTTP {exc.code}: {message}") from exc
        except URLError as exc:
            raise DemoError(f"Cannot reach {self.base_url}: {exc.reason}") from exc


def remaining_seconds(deadline: float, clock: Callable[[], float] = time.monotonic) -> float:
    remaining = deadline - clock()
    if remaining <= 0:
        raise DemoError("Demo timed out")
    return remaining


def poll_job(
    fetch_status: Callable[[], dict[str, Any]],
    *,
    label: str,
    poll_interval: float,
    deadline: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    emit: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Poll active job states until complete, failed, or timed out."""
    previous_status: str | None = None
    while True:
        remaining_seconds(deadline, clock)
        payload = fetch_status()
        status = str(payload.get("status", "")).lower()
        if status != previous_status:
            emit(f"{label} status: {status or 'missing'}")
            previous_status = status
        if status == "complete":
            return payload
        if status == "failed":
            detail = payload.get("detail") or "no error detail returned"
            raise DemoError(f"{label} failed: {detail}")
        if status not in ACTIVE_STATUSES:
            raise DemoError(f"{label} returned unexpected status: {status or 'missing'}")
        sleep(min(poll_interval, remaining_seconds(deadline, clock)))


def _job_id(payload: dict[str, Any], label: str) -> str:
    job_id = payload.get("job_id")
    if not isinstance(job_id, str) or not job_id:
        raise DemoError(f"{label} response did not include a job_id")
    return job_id


def run(args: argparse.Namespace) -> None:
    deadline = time.monotonic() + args.timeout
    client = ApiClient(args.base_url)

    health = client.json("/health", timeout=min(30.0, remaining_seconds(deadline)))
    if health.get("status") != "ok":
        raise DemoError(f"Health check returned unexpected response: {health}")
    print(f"API healthy: {client.base_url}")

    crawl = client.json(
        "/research/crawl/site",
        method="POST",
        body={"url": args.company_url},
        timeout=min(30.0, remaining_seconds(deadline)),
    )
    crawl_id = _job_id(crawl, "Crawl")
    print(f"Crawl job ID: {crawl_id}")
    crawl_path = f"/research/crawl/site/{quote(crawl_id, safe='')}"
    crawl_result = poll_job(
        lambda: client.json(
            crawl_path,
            timeout=min(30.0, remaining_seconds(deadline)),
        ),
        label="Crawl",
        poll_interval=args.poll_interval,
        deadline=deadline,
    )
    print(f"Pages crawled: {crawl_result.get('pages_crawled', 0)}")

    if args.crawl_only:
        print("Crawl-only run complete; analysis was not started.")
        return

    ticker = args.ticker
    if ticker is None and args.company_url.rstrip("/") == DEFAULT_COMPANY_URL:
        ticker = DEFAULT_TICKER

    analysis_body: dict[str, Any] = {}
    if ticker:
        analysis_body["ticker"] = ticker
    if args.icp_profile_id:
        analysis_body["icp_profile_id"] = args.icp_profile_id
    analysis = client.json(
        f"/research/analyze/{quote(crawl_id, safe='')}",
        method="POST",
        body=analysis_body,
        timeout=min(30.0, remaining_seconds(deadline)),
    )
    analysis_id = _job_id(analysis, "Analysis")
    print(f"Analysis job ID: {analysis_id}")
    analysis_path = f"/research/analyze/{quote(analysis_id, safe='')}"
    poll_job(
        lambda: client.json(
            analysis_path,
            timeout=min(30.0, remaining_seconds(deadline)),
        ),
        label="Analysis",
        poll_interval=args.poll_interval,
        deadline=deadline,
    )

    markdown = client.text(
        f"{analysis_path}/markdown",
        timeout=min(30.0, remaining_seconds(deadline)),
    )
    output = args.output.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(markdown, encoding="utf-8")
    print(f"Report written: {output.resolve()}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the local GTM research demo.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Local API base URL")
    parser.add_argument("--company-url", default=DEFAULT_COMPANY_URL, help="Company site to crawl")
    parser.add_argument(
        "--ticker",
        help=f"Optional SEC ticker (defaults to {DEFAULT_TICKER} only for the default Disney URL)",
    )
    parser.add_argument("--icp-profile-id", help="Optional stored ICP profile UUID")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Markdown output path (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--poll-interval",
        type=_positive_float,
        default=1.0,
        help="Seconds between active-state polls (default: 1)",
    )
    parser.add_argument(
        "--timeout",
        type=_positive_float,
        default=300.0,
        help="Total workflow timeout in seconds (default: 300)",
    )
    parser.add_argument(
        "--crawl-only",
        action="store_true",
        help="Stop after crawling; no LLM key is required",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        run(build_parser().parse_args(argv))
    except (DemoError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
