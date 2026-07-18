"""Convert simple markdown research briefs into Notion block payloads.

Supports headings (h1–h3), paragraphs, bullets, numbered lists, and quotes.
Rich-text content is split to stay under Notion's 2000-character limit.
"""

from __future__ import annotations

import re
from typing import Any

# Notion rich_text.text.content limit (per request-limits docs).
RICH_TEXT_CONTENT_LIMIT = 2000
# Max children per create/append request.
MAX_BLOCKS_PER_REQUEST = 100
# Hard cap across create + append (Notion payload limit).
MAX_TOTAL_BLOCKS = 1000

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")
_BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
_NUMBERED_RE = re.compile(r"^\d+\.\s+(.*)$")
_QUOTE_RE = re.compile(r"^>\s?(.*)$")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_TRUNCATION_NOTE = (
    "_…truncated: remaining markdown exceeded Notion's block limit "
    f"({MAX_TOTAL_BLOCKS} blocks)._"
)


def markdown_to_notion_blocks(
    markdown: str,
    *,
    max_blocks: int = MAX_TOTAL_BLOCKS,
) -> tuple[list[dict[str, Any]], bool]:
    """Convert markdown into Notion API block objects.

    Returns ``(blocks, truncated)``. When truncated, a final paragraph notes
    that content was cut to fit Notion limits.
    """
    if max_blocks < 1:
        return [], True

    blocks: list[dict[str, Any]] = []
    truncated = False
    reserve = 1  # room for a truncation note if needed

    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        remaining = max_blocks - len(blocks) - reserve
        if remaining <= 0:
            truncated = True
            break

        new_blocks = _line_to_blocks(stripped)
        if len(new_blocks) > remaining:
            blocks.extend(new_blocks[:remaining])
            truncated = True
            break
        blocks.extend(new_blocks)

    if truncated:
        # Replace reserve slot with an explicit note (drop last if at cap).
        if len(blocks) >= max_blocks:
            blocks = blocks[: max_blocks - 1]
        blocks.append(_paragraph_block(_TRUNCATION_NOTE))

    return blocks, truncated


def chunk_blocks(
    blocks: list[dict[str, Any]],
    *,
    chunk_size: int = MAX_BLOCKS_PER_REQUEST,
) -> list[list[dict[str, Any]]]:
    """Split blocks into chunks of at most ``chunk_size`` (Notion per-request cap)."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")
    return [blocks[i : i + chunk_size] for i in range(0, len(blocks), chunk_size)]


def _line_to_blocks(line: str) -> list[dict[str, Any]]:
    heading = _HEADING_RE.match(line)
    if heading:
        level = len(heading.group(1))
        text = heading.group(2).strip()
        block_type = {1: "heading_1", 2: "heading_2", 3: "heading_3"}[level]
        return [_text_block(block_type, text)]

    bullet = _BULLET_RE.match(line)
    if bullet:
        return [_text_block("bulleted_list_item", bullet.group(1).strip())]

    numbered = _NUMBERED_RE.match(line)
    if numbered:
        return [_text_block("numbered_list_item", numbered.group(1).strip())]

    quote = _QUOTE_RE.match(line)
    if quote:
        return [_text_block("quote", quote.group(1).strip())]

    return [_paragraph_block(line)]


def _paragraph_block(text: str) -> dict[str, Any]:
    return _text_block("paragraph", text)


def _text_block(block_type: str, text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": _rich_text(text)},
    }


def _rich_text(text: str) -> list[dict[str, Any]]:
    """Build rich_text array with bold spans and 2000-char chunking."""
    if not text:
        return []

    segments = _parse_inline(text)
    rich: list[dict[str, Any]] = []
    for content, bold in segments:
        for chunk in _chunk_text(content, RICH_TEXT_CONTENT_LIMIT):
            item: dict[str, Any] = {
                "type": "text",
                "text": {"content": chunk},
            }
            if bold:
                item["annotations"] = {"bold": True}
            rich.append(item)
    # Notion also caps rich_text arrays at 100 elements per block.
    return rich[:100]


def _parse_inline(text: str) -> list[tuple[str, bool]]:
    """Split ``**bold**`` markers into (content, is_bold) segments."""
    segments: list[tuple[str, bool]] = []
    pos = 0
    for match in _BOLD_RE.finditer(text):
        if match.start() > pos:
            segments.append((text[pos : match.start()], False))
        segments.append((match.group(1), True))
        pos = match.end()
    if pos < len(text):
        segments.append((text[pos:], False))
    return segments or [(text, False)]


def _chunk_text(text: str, limit: int) -> list[str]:
    if not text:
        return []
    return [text[i : i + limit] for i in range(0, len(text), limit)]
