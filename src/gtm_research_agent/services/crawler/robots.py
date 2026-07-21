from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.services.crawler.url_safety import (
    Resolver,
    resolver_for_client,
    validate_public_http_url,
)

logger = get_logger(__name__)


def origin_from_url(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def robots_txt_url(origin: str) -> str:
    return f"{origin}/robots.txt"


class RobotsChecker:
    """Checks crawl permission against robots.txt, caching one parser per origin."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        resolver: Resolver | None = None,
    ) -> None:
        self._settings = settings or Settings()
        self._client = client
        self._resolver = resolver_for_client(client, resolver)
        self._parsers: dict[str, RobotFileParser] = {}
        self._allow_all_origins: set[str] = set()

    def can_fetch(self, url: str) -> bool:
        validated_url = validate_public_http_url(url, resolver=self._resolver)
        if not self._settings.respect_robots_txt:
            return True

        origin = origin_from_url(validated_url)
        self._ensure_loaded(origin)

        if origin in self._allow_all_origins:
            return True

        return self._parsers[origin].can_fetch(self._settings.user_agent, validated_url)

    def _ensure_loaded(self, origin: str) -> None:
        if origin in self._parsers or origin in self._allow_all_origins:
            return

        robots_content = self._fetch_robots_txt(origin)
        if robots_content is None:
            self._allow_all_origins.add(origin)
            return

        parser = RobotFileParser()
        parser.parse(robots_content.splitlines())
        self._parsers[origin] = parser

    def _fetch_robots_txt(self, origin: str) -> str | None:
        url = validate_public_http_url(
            robots_txt_url(origin),
            resolver=self._resolver,
        )
        headers = {"User-Agent": self._settings.user_agent}

        try:
            response = self._get(url, headers=headers)
        except httpx.RequestError as exc:
            logger.warning(
                "robots.txt fetch error",
                extra={"event": "robots_txt_error", "url": url, "error": str(exc)},
            )
            return None

        if response.status_code == 404:
            logger.info(
                "robots.txt not found",
                extra={"event": "robots_txt_missing", "url": url},
            )
            return None

        if response.status_code >= 400:
            logger.warning(
                "robots.txt fetch failed",
                extra={"event": "robots_txt_error", "url": url, "status_code": response.status_code},
            )
            return None

        return response.text

    def _get(self, url: str, headers: dict[str, str]) -> httpx.Response:
        if self._client is not None:
            return self._client.get(
                url,
                headers=headers,
                timeout=self._settings.http_timeout_seconds,
                follow_redirects=False,
            )

        with httpx.Client() as client:
            return client.get(
                url,
                headers=headers,
                timeout=self._settings.http_timeout_seconds,
                follow_redirects=False,
            )
