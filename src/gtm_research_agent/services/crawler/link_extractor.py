from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

CRAWLABLE_SCHEMES = frozenset({"http", "https"})


def _is_crawlable_href(href: str) -> bool:
    if not href or href.startswith("#"):
        return False

    scheme = urlparse(href).scheme
    if scheme and scheme not in CRAWLABLE_SCHEMES:
        return False

    return True


def _normalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, parsed.query, ""))


def normalize_url(url: str) -> str:
    return _normalize_url(url)


def extract_links(html: str, base_url: str) -> list[str]:
    """Extract same-origin HTTP links from HTML, deduplicated and normalized."""
    soup = BeautifulSoup(html, "html.parser")
    base_netloc = urlparse(base_url).netloc

    seen: set[str] = set()
    links: list[str] = []

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not _is_crawlable_href(href):
            continue

        absolute_url = urljoin(base_url, href)
        parsed = urlparse(absolute_url)

        if parsed.netloc != base_netloc:
            continue

        normalized = _normalize_url(absolute_url)
        if normalized in seen:
            continue

        seen.add(normalized)
        links.append(normalized)

    return links
