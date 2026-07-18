"""Unit tests for markdown → Notion block conversion and NotionExporter."""

from __future__ import annotations

import json

import httpx
import pytest

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import NotionConfigurationError, NotionError
from gtm_research_agent.services.notion.client import NotionExporter, build_notion_exporter
from gtm_research_agent.services.notion.markdown_blocks import (
    MAX_BLOCKS_PER_REQUEST,
    RICH_TEXT_CONTENT_LIMIT,
    chunk_blocks,
    markdown_to_notion_blocks,
)


def test_markdown_to_notion_blocks_headings_lists_quotes_and_paragraphs():
    markdown = """
# Title
## Section
### Subsection
A paragraph with **bold** text.

- bullet one
- bullet two

1. first
2. second

> a quote
""".strip()

    blocks, truncated = markdown_to_notion_blocks(markdown)

    assert truncated is False
    types = [b["type"] for b in blocks]
    assert types == [
        "heading_1",
        "heading_2",
        "heading_3",
        "paragraph",
        "bulleted_list_item",
        "bulleted_list_item",
        "numbered_list_item",
        "numbered_list_item",
        "quote",
    ]

    paragraph = blocks[3]["paragraph"]["rich_text"]
    assert paragraph[0]["text"]["content"] == "A paragraph with "
    assert paragraph[1]["text"]["content"] == "bold"
    assert paragraph[1]["annotations"]["bold"] is True
    assert paragraph[2]["text"]["content"] == " text."


def test_markdown_splits_rich_text_over_2000_chars():
    long = "x" * (RICH_TEXT_CONTENT_LIMIT + 50)
    blocks, truncated = markdown_to_notion_blocks(long)

    assert truncated is False
    assert len(blocks) == 1
    rich = blocks[0]["paragraph"]["rich_text"]
    assert len(rich) == 2
    assert len(rich[0]["text"]["content"]) == RICH_TEXT_CONTENT_LIMIT
    assert len(rich[1]["text"]["content"]) == 50


def test_markdown_truncates_with_note_when_over_max_blocks():
    lines = "\n".join(f"- item {i}" for i in range(10))
    blocks, truncated = markdown_to_notion_blocks(lines, max_blocks=3)

    assert truncated is True
    assert len(blocks) == 3
    assert blocks[-1]["type"] == "paragraph"
    assert "truncated" in blocks[-1]["paragraph"]["rich_text"][0]["text"]["content"].lower()


def test_chunk_blocks_respects_notion_per_request_limit():
    blocks = [{"object": "block", "type": "paragraph"} for _ in range(250)]
    chunks = chunk_blocks(blocks)

    assert len(chunks) == 3
    assert all(len(chunk) <= MAX_BLOCKS_PER_REQUEST for chunk in chunks)
    assert sum(len(chunk) for chunk in chunks) == 250


def _notion_settings(**overrides) -> Settings:
    base = {
        "enable_notion_export": True,
        "notion_api_token": "secret-token",
        "notion_database_id": "db-123",
        "notion_title_property": "Name",
        "notion_url_property": "Account",
        "notion_timeout_seconds": 5.0,
    }
    base.update(overrides)
    return Settings(**base)


def test_build_notion_exporter_requires_flag_and_credentials():
    assert build_notion_exporter(Settings(enable_notion_export=False)) is None
    assert (
        build_notion_exporter(
            Settings(
                enable_notion_export=True,
                notion_api_token="",
                notion_database_id="db",
            )
        )
        is None
    )
    assert build_notion_exporter(_notion_settings()) is not None


def test_exporter_creates_page_and_appends_extra_chunks(monkeypatch):
    create_bodies: list[dict] = []
    append_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode())
        if request.method == "POST" and str(request.url).endswith("/pages"):
            create_bodies.append(payload)
            return httpx.Response(
                200,
                json={
                    "id": "page-aaa-bbb",
                    "url": "https://www.notion.so/pageaaabbb",
                },
            )
        if request.method == "PATCH" and "/blocks/" in str(request.url):
            append_bodies.append(payload)
            return httpx.Response(200, json={"results": []})
        return httpx.Response(404, json={"message": f"unexpected {request.method} {request.url}"})

    # Force small chunks so create + append both fire.
    monkeypatch.setattr(
        "gtm_research_agent.services.notion.client.MAX_BLOCKS_PER_REQUEST",
        2,
    )
    markdown = "# One\n\npara\n\n- a\n- b\n- c\n"

    with httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.notion.com/v1/",
    ) as client:
        exporter = NotionExporter(_notion_settings(), client=client)
        result = exporter.export_markdown(
            title="GTM research — https://acme.example/",
            markdown=markdown,
            account_url="https://acme.example/",
        )

    assert result.page_id == "page-aaa-bbb"
    assert result.page_url == "https://www.notion.so/pageaaabbb"
    assert result.block_count >= 4
    assert result.truncated is False

    assert len(create_bodies) == 1
    assert create_bodies[0]["parent"] == {"database_id": "db-123"}
    assert create_bodies[0]["properties"]["Name"]["title"][0]["text"]["content"].startswith(
        "GTM research"
    )
    assert create_bodies[0]["properties"]["Account"] == {"url": "https://acme.example/"}
    assert len(create_bodies[0]["children"]) == 2
    assert append_bodies  # remaining blocks appended


def test_exporter_raises_configuration_error_when_disabled():
    exporter = NotionExporter(Settings(enable_notion_export=False))
    with pytest.raises(NotionConfigurationError, match="disabled"):
        exporter.export_markdown(title="t", markdown="# hi")


def test_exporter_raises_notion_error_on_api_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"message": "Title is required", "code": "validation_error"})

    with httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.notion.com/v1/",
    ) as client:
        exporter = NotionExporter(_notion_settings(), client=client)
        with pytest.raises(NotionError, match="Title is required") as exc_info:
            exporter.export_markdown(title="t", markdown="# hi")

    assert exc_info.value.status_code == 400


def test_notion_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("ENABLE_NOTION_EXPORT", "true")
    monkeypatch.setenv("NOTION_TOKEN", "ntn_alias")
    monkeypatch.setenv("NOTION_DATABASE_ID", "db-env")
    monkeypatch.setenv("NOTION_TITLE_PROPERTY", "Title")
    monkeypatch.setenv("NOTION_URL_PROPERTY", "Link")
    monkeypatch.setenv("NOTION_TIMEOUT_SECONDS", "15.0")

    settings = Settings()

    assert settings.enable_notion_export is True
    assert settings.notion_api_token == "ntn_alias"
    assert settings.notion_database_id == "db-env"
    assert settings.notion_title_property == "Title"
    assert settings.notion_url_property == "Link"
    assert settings.notion_timeout_seconds == 15.0
    assert settings.is_notion_configured() is True
