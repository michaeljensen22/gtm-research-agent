from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class PriorityPattern:
    pattern: str
    weight: int
    label: str


@dataclass(frozen=True)
class CrawlPriorityConfig:
    patterns: tuple[PriorityPattern, ...]
    default_weight: int
    exclude_patterns: tuple[str, ...]


def load_crawl_priority_config(path: Path | str) -> CrawlPriorityConfig:
    config_path = Path(path)
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))

    if not isinstance(raw, dict):
        raise ValueError(f"Invalid priority config: expected mapping in {config_path}")

    patterns = tuple(
        PriorityPattern(
            pattern=entry["pattern"],
            weight=int(entry["weight"]),
            label=str(entry.get("label", "")),
        )
        for entry in raw.get("patterns", [])
    )
    default_weight = int(raw.get("default_weight", 50))
    exclude_patterns = tuple(str(pattern) for pattern in raw.get("exclude_patterns", []))

    return CrawlPriorityConfig(
        patterns=patterns,
        default_weight=default_weight,
        exclude_patterns=exclude_patterns,
    )
