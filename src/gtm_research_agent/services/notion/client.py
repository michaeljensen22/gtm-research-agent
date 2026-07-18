"""HTTP client for publishing analysis briefs to a Notion database."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import NotionConfigurationError, NotionError
from gtm_research_agent.services.notion.markdown_blocks import (
    MAX_BLOCKS_PER_REQUEST,
    chunk_blocks,
    markdown_to_notion_blocks,
)

NOTION_API_BASE = "https://api.notion.com/v1/"
NOTION_VERSION = "2022-06-28"


@dataclass(frozen=True)
class NotionExportResult:
    page_id: str
    page_url: str
    block_count: int
    truncated: bool


class NotionExporter:
    """Create a Notion database page whose body is the research brief markdown."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings
        self._client = client
        self._owns_client = client is None

    def export_markdown(
        self,
        *,
        title: str,
        markdown: str,
        account_url: str | None = None,
    ) -> NotionExportResult:
        self._require_configured()
        blocks, truncated = markdown_to_notion_blocks(markdown)
        properties = self._build_properties(title=title, account_url=account_url)
        chunks = chunk_blocks(blocks, chunk_size=MAX_BLOCKS_PER_REQUEST)

        first_chunk = chunks[0] if chunks else []
        page = self._create_page(properties=properties, children=first_chunk)
        page_id = str(page.get("id") or "")
        if not page_id:
            raise NotionError("Notion create-page response missing page id")

        for chunk in chunks[1:]:
            self._append_blocks(page_id, chunk)

        page_url = str(page.get("url") or _page_url_from_id(page_id))
        return NotionExportResult(
            page_id=page_id,
            page_url=page_url,
            block_count=len(blocks),
            truncated=truncated,
        )

    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> NotionExporter:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _require_configured(self) -> None:
        if not self._settings.enable_notion_export:
            raise NotionConfigurationError(
                "Notion export is disabled (set ENABLE_NOTION_EXPORT=true)"
            )
        if not self._settings.notion_api_token:
            raise NotionConfigurationError(
                "NOTION_API_TOKEN (or NOTION_TOKEN) is not configured"
            )
        if not self._settings.notion_database_id:
            raise NotionConfigurationError("NOTION_DATABASE_ID is not configured")

    def _build_properties(
        self,
        *,
        title: str,
        account_url: str | None,
    ) -> dict[str, Any]:
        title_prop = self._settings.notion_title_property
        properties: dict[str, Any] = {
            title_prop: {
                "title": [{"type": "text", "text": {"content": _clip(title, 2000)}}],
            }
        }
        url_prop = self._settings.notion_url_property.strip()
        if url_prop and account_url and _looks_like_url(account_url):
            properties[url_prop] = {"url": account_url}
        return properties

    def _create_page(
        self,
        *,
        properties: dict[str, Any],
        children: list[dict[str, Any]],
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "parent": {"database_id": self._settings.notion_database_id},
            "properties": properties,
        }
        if children:
            payload["children"] = children
        return self._request("POST", "pages", json=payload)

    def _append_blocks(self, page_id: str, children: list[dict[str, Any]]) -> None:
        if not children:
            return
        self._request(
            "PATCH",
            f"blocks/{page_id}/children",
            json={"children": children},
        )

    def _request(self, method: str, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        try:
            response = client.request(method, path, json=json)
        except httpx.TimeoutException as exc:
            raise NotionError(f"Notion API request timed out: {exc}") from exc
        except httpx.RequestError as exc:
            raise NotionError(f"Notion API request failed: {exc}") from exc

        if response.status_code >= 400:
            detail = _notion_error_detail(response)
            raise NotionError(
                f"Notion API error ({response.status_code}): {detail}",
                status_code=response.status_code,
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise NotionError("Notion API returned non-JSON response") from exc
        if not isinstance(data, dict):
            raise NotionError("Notion API returned unexpected JSON shape")
        return data

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                base_url=NOTION_API_BASE,
                timeout=self._settings.notion_timeout_seconds,
                headers={
                    "Authorization": f"Bearer {self._settings.notion_api_token}",
                    "Notion-Version": NOTION_VERSION,
                    "Content-Type": "application/json",
                },
            )
        return self._client


def build_notion_exporter(
    settings: Settings,
    *,
    client: httpx.Client | None = None,
) -> NotionExporter | None:
    """Return a NotionExporter when export is enabled and credentials are present."""
    if not settings.is_notion_configured():
        return None
    return NotionExporter(settings, client=client)


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def _looks_like_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _page_url_from_id(page_id: str) -> str:
    return f"https://www.notion.so/{page_id.replace('-', '')}"


def _notion_error_detail(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:500] or response.reason_phrase
    if isinstance(payload, dict):
        message = payload.get("message") or payload.get("code")
        if message:
            return str(message)
    return response.text[:500] or response.reason_phrase
