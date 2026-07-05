from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import FetchError, PageTooLargeError


@dataclass(frozen=True)
class FetchResult:
    url: str
    final_url: str
    status_code: int
    html: str
    fetched_at: datetime


def fetch_url(url: str, settings: Settings | None = None, client: httpx.Client | None = None) -> FetchResult:
    settings = settings or Settings()
    fetched_at = datetime.now(UTC)

    headers = {"User-Agent": settings.user_agent}

    try:
        if client is not None:
            response = client.get(
                url,
                headers=headers,
                timeout=settings.http_timeout_seconds,
                follow_redirects=True,
            )
        else:
            with httpx.Client() as owned_client:
                response = owned_client.get(
                    url,
                    headers=headers,
                    timeout=settings.http_timeout_seconds,
                    follow_redirects=True,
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
        url=url,
        final_url=str(response.url),
        status_code=response.status_code,
        html=response.text,
        fetched_at=fetched_at,
    )
