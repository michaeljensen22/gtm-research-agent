from dataclasses import dataclass

from bs4 import BeautifulSoup
from bs4.element import Tag


@dataclass(frozen=True)
class ExtractedContent:
    title: str
    text: str
    text_preview: str


TEXT_PREVIEW_LENGTH = 200

# Structural chrome that carries no company narrative. Removing it keeps the
# extracted text focused on the actual page content the LLM should reason over.
_BOILERPLATE_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "aside", "form")


def extract_page_content(html: str) -> ExtractedContent:
    soup = BeautifulSoup(html, "html.parser")

    # Read the title from <head> before we strip boilerplate from the body.
    title = soup.title.get_text(strip=True) if soup.title else ""

    for tag in soup(list(_BOILERPLATE_TAGS)):
        tag.decompose()

    root = _main_content_root(soup)
    text = root.get_text(separator=" ", strip=True)
    text_preview = text[:TEXT_PREVIEW_LENGTH]
    if len(text) > TEXT_PREVIEW_LENGTH:
        text_preview = f"{text_preview}..."

    return ExtractedContent(
        title=title,
        text=text,
        text_preview=text_preview,
    )


def _main_content_root(soup: BeautifulSoup) -> Tag | BeautifulSoup:
    """Pick the most content-bearing container, preferring semantic landmarks.

    Sites wrap the real content in <main> or <article>; falling back to <body>
    (then the whole document) keeps extraction robust for pages without them.
    """
    main = soup.find("main")
    if isinstance(main, Tag):
        return main

    article = soup.find("article")
    if isinstance(article, Tag):
        return article

    if isinstance(soup.body, Tag):
        return soup.body

    return soup
