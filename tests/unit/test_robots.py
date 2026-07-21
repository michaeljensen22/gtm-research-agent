from pathlib import Path

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import UnsafeURLError
from gtm_research_agent.services.crawler.robots import RobotsChecker


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
ROBOTS_TXT = (FIXTURES_DIR / "robots.txt").read_text()


def _build_client(robots_body: str | None = None, robots_status: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if robots_status == 404:
                return httpx.Response(status_code=404, request=request)
            return httpx.Response(status_code=robots_status, text=robots_body or "", request=request)
        return httpx.Response(status_code=404, request=request)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_can_fetch_returns_true_when_robots_respect_disabled():
    settings = Settings(respect_robots_txt=False, user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(robots_body=ROBOTS_TXT)
    checker = RobotsChecker(settings=settings, client=client)

    assert checker.can_fetch("https://example.com/private/secret") is True


def test_can_fetch_returns_true_when_robots_txt_missing():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(robots_status=404)
    checker = RobotsChecker(settings=settings, client=client)

    assert checker.can_fetch("https://example.com/about") is True


def test_can_fetch_returns_false_for_disallowed_path():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(robots_body=ROBOTS_TXT)
    checker = RobotsChecker(settings=settings, client=client)

    assert checker.can_fetch("https://example.com/private/secret") is False


def test_can_fetch_returns_true_for_allowed_path():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    client = _build_client(robots_body=ROBOTS_TXT)
    checker = RobotsChecker(settings=settings, client=client)

    assert checker.can_fetch("https://example.com/about") is True


def test_robots_checker_caches_parser_per_origin():
    settings = Settings(user_agent="GTM-Research-Agent/0.1.0")
    request_count = {"robots": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            request_count["robots"] += 1
            return httpx.Response(status_code=200, text=ROBOTS_TXT, request=request)
        return httpx.Response(status_code=404, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    checker = RobotsChecker(settings=settings, client=client)

    checker.can_fetch("https://example.com/about")
    checker.can_fetch("https://example.com/pricing")

    assert request_count["robots"] == 1


def test_can_fetch_allows_all_when_robots_txt_fetch_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(status_code=500, request=request)
        return httpx.Response(status_code=404, request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    checker = RobotsChecker(settings=Settings(user_agent="GTM-Research-Agent/0.1.0"), client=client)

    assert checker.can_fetch("https://example.com/private/secret") is True


def test_robots_origin_is_validated_before_request():
    request_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(status_code=200, text="", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    checker = RobotsChecker(settings=Settings(), client=client)

    with pytest.raises(UnsafeURLError, match="non-public"):
        checker.can_fetch("http://169.254.169.254/latest/meta-data")

    assert request_count == 0

