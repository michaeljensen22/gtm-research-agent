from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

CRAWLABLE_SCHEMES = frozenset({"http", "https"})

# Analytics/campaign params that never change page content. Stripping them
# collapses tracking variants of the same page into one canonical URL, which
# improves dedup and stops us from wrongly excluding pages that only differ by
# a marketing tag (e.g. Microsoft's `?icid=...` links).
_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "gclsrc",
        "dclid",
        "gbraid",
        "wbraid",
        "fbclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "mc_id",
        "icid",
        "ocid",
        "wt.mc_id",
        "cmpid",
        "cmp",
        "_hsenc",
        "_hsmi",
        "igshid",
        "vero_id",
        "yclid",
        "ref_",
        "ref",
    }
)


def _is_crawlable_href(href: str) -> bool:
    if not href or href.startswith("#"):
        return False

    scheme = urlparse(href).scheme
    if scheme and scheme not in CRAWLABLE_SCHEMES:
        return False

    return True


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    if lowered in _TRACKING_PARAMS:
        return True
    return any(lowered.startswith(prefix) for prefix in _TRACKING_PARAM_PREFIXES)


def _clean_query(query: str) -> str:
    if not query:
        return ""
    kept = [
        (key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
        if not _is_tracking_param(key)
    ]
    return urlencode(kept)


def _normalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    query = _clean_query(parsed.query)
    return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, query, ""))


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
