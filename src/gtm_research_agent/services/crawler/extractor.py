from dataclasses import dataclass

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class ExtractedContent:
    title: str
    text: str
    text_preview: str


TEXT_PREVIEW_LENGTH = 200


def extract_page_content(html: str) -> ExtractedContent:
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    title = soup.title.get_text(strip=True) if soup.title else ""

    text = soup.get_text(separator=" ", strip=True)
    text_preview = text[:TEXT_PREVIEW_LENGTH]
    if len(text) > TEXT_PREVIEW_LENGTH:
        text_preview = f"{text_preview}..."

    return ExtractedContent(
        title=title,
        text=text,
        text_preview=text_preview,
    )
