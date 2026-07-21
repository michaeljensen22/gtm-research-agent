import xml.etree.ElementTree as ET
from urllib.parse import urlparse

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.services.crawler.link_extractor import normalize_url
from gtm_research_agent.services.crawler.robots import origin_from_url
from gtm_research_agent.services.crawler.url_safety import (
    Resolver,
    resolver_for_client,
    validate_public_http_url,
)

logger = get_logger(__name__)


def sitemap_url(origin: str) -> str:
    return f"{origin}/sitemap.xml"


def discover_sitemap_urls(
    origin: str,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    resolver: Resolver | None = None,
) -> list[str]:
    """Discover same-origin page URLs from /sitemap.xml.

    Returns an empty list when the sitemap is missing, unreachable, or malformed.
    """
    settings = settings or Settings()
    normalized_origin = origin_from_url(origin)
    active_resolver = resolver_for_client(client, resolver)
    validated_sitemap_url = validate_public_http_url(
        sitemap_url(normalized_origin),
        resolver=active_resolver,
    )
    sitemap_body = _fetch_sitemap(
        validated_sitemap_url,
        settings=settings,
        client=client,
    )

    if sitemap_body is None:
        return []

    return _parse_sitemap_urls(sitemap_body, normalized_origin)


def _fetch_sitemap(
    url: str,
    *,
    settings: Settings,
    client: httpx.Client | None,
) -> str | None:
    headers = {"User-Agent": settings.user_agent}

    try:
        response = _get(url, headers=headers, settings=settings, client=client)
    except httpx.RequestError as exc:
        logger.warning(
            "sitemap fetch error",
            extra={"event": "sitemap_fetch_error", "url": url, "error": str(exc)},
        )
        return None

    if response.status_code == 404:
        logger.info(
            "sitemap not found",
            extra={"event": "sitemap_missing", "url": url},
        )
        return None

    if response.status_code >= 400:
        logger.warning(
            "sitemap fetch failed",
            extra={"event": "sitemap_fetch_error", "url": url, "status_code": response.status_code},
        )
        return None

    if len(response.content) > settings.max_response_bytes:
        logger.warning(
            "sitemap too large",
            extra={"event": "sitemap_too_large", "url": url, "size_bytes": len(response.content)},
        )
        return None

    return response.text


def _parse_sitemap_urls(xml_body: str, origin: str) -> list[str]:
    try:
        root = ET.fromstring(xml_body)
    except ET.ParseError:
        logger.warning(
            "sitemap parse error",
            extra={"event": "sitemap_parse_error", "origin": origin},
        )
        return []

    origin_netloc = urlparse(origin).netloc
    seen: set[str] = set()
    urls: list[str] = []

    for element in root.iter():
        if not element.tag.endswith("loc") or not element.text:
            continue

        loc = element.text.strip()
        parsed = urlparse(loc)

        if parsed.netloc != origin_netloc:
            continue

        if parsed.scheme not in {"http", "https"}:
            continue

        normalized = normalize_url(loc)
        if normalized in seen:
            continue

        seen.add(normalized)
        urls.append(normalized)

    return urls


def _get(
    url: str,
    *,
    headers: dict[str, str],
    settings: Settings,
    client: httpx.Client | None,
) -> httpx.Response:
    if client is not None:
        return client.get(
            url,
            headers=headers,
            timeout=settings.http_timeout_seconds,
            follow_redirects=False,
        )

    with httpx.Client() as owned_client:
        return owned_client.get(
            url,
            headers=headers,
            timeout=settings.http_timeout_seconds,
            follow_redirects=False,
        )
