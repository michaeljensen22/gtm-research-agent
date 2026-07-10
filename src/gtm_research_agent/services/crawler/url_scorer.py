import re
from functools import lru_cache
from urllib.parse import urlparse

from gtm_research_agent.core.priority_config import CrawlPriorityConfig


def _url_path(url: str) -> str:
    path = urlparse(url).path
    return path or "/"


def _url_with_query(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path or "/"
    if parsed.query:
        return f"{path}?{parsed.query}"
    return path


@lru_cache(maxsize=32)
def _compile_pattern(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


def score_url(url: str, config: CrawlPriorityConfig) -> int:
    """Return the highest matching pattern weight, or default_weight if none match."""
    path = _url_path(url)
    best_weight = config.default_weight

    for priority_pattern in config.patterns:
        if _compile_pattern(priority_pattern.pattern).search(path):
            best_weight = max(best_weight, priority_pattern.weight)

    return best_weight


def should_exclude(url: str, config: CrawlPriorityConfig) -> bool:
    """Return True when the URL matches any exclude pattern."""
    target = _url_with_query(url)

    return any(_compile_pattern(pattern).search(target) for pattern in config.exclude_patterns)
