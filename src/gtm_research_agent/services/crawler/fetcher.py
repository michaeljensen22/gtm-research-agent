from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError
from gtm_research_agent.services.crawler.url_safety import (
    Resolver,
    resolver_for_client,
    validate_public_http_url,
)


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status_code: int
    html: str
    fetched_at: datetime


def fetch_url(
    url: str,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    resolver: Resolver | None = None,
) -> FetchResult:
    settings = settings or Settings()
    fetched_at = datetime.now(UTC)
    headers = {"User-Agent": settings.user_agent}
    active_resolver = resolver_for_client(client, resolver)
    validated_url = validate_public_http_url(url, resolver=active_resolver)

    try:
        if client is not None:
            response = _get_with_safe_redirects(
                validated_url,
                client=client,
                settings=settings,
                headers=headers,
                resolver=active_resolver,
            )
        else:
            with httpx.Client() as owned_client:
                response = _get_with_safe_redirects(
                    validated_url,
                    client=owned_client,
                    settings=settings,
                    headers=headers,
                    resolver=active_resolver,
                )
    except httpx.TimeoutException as exc:
        raise FetchError(f"Failed to fetch URL: connection timeout", url=url) from exc
    except httpx.RequestError as exc:
        raise FetchError(f"Failed to fetch URL: {exc}", url=url) from exc

    content_length = len(response.content)
    if content_length > settings.max_response_bytes:
        raise PageTooLargeError(
            f"Response exceeds maximum size of {settings.max_response_bytes} bytes",
            url=url,
            size_bytes=content_length,
        )

    if response.status_code >= 400:
        raise FetchError(
            f"Failed to fetch URL: HTTP {response.status_code}",
            url=url,
        )

    return FetchResult(
        url=validated_url,
        final_url=str(response.url),
        status_code=response.status_code,
        html=response.text,
        fetched_at=fetched_at,
    )


def _get_with_safe_redirects(
    url: str,
    *,
    client: httpx.Client,
    settings: Settings,
    headers: dict[str, str],
    resolver: Resolver,
) -> httpx.Response:
    current_url = url
    redirect_statuses = {301, 302, 303, 307, 308}

    for redirect_count in range(settings.max_redirects + 1):
        response = client.get(
            current_url,
            headers=headers,
            timeout=settings.http_timeout_seconds,
            follow_redirects=False,
        )
        if response.status_code not in redirect_statuses:
            return response

        location = response.headers.get("location")
        if not location:
            return response
        if redirect_count >= settings.max_redirects:
            raise FetchError(
                f"Failed to fetch URL: exceeded {settings.max_redirects} redirects",
                url=url,
            )

        destination = urljoin(str(response.url), location)
        current_url = validate_public_http_url(destination, resolver=resolver)

    raise FetchError(f"Failed to fetch URL: too many redirects", url=url)
