from pathlib import Path

import pytest

from gtm_research_agent.core.priority_config import CrawlPriorityConfig, load_crawl_priority_config


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
TEST_CONFIG_PATH = FIXTURES_DIR / "crawl_priorities_test.yaml"


def test_load_crawl_priority_config_parses_fixture():
    config = load_crawl_priority_config(TEST_CONFIG_PATH)

    assert isinstance(config, CrawlPriorityConfig)
    assert len(config.patterns) == 3
    assert config.patterns[0].label == "homepage"
    assert config.patterns[0].weight == 100
    assert config.default_weight == 50
    assert config.exclude_patterns == ("/tag/", "\\?", "\\.pdf$")


def test_load_crawl_priority_config_raises_for_invalid_file(tmp_path):
    invalid_path = tmp_path / "invalid.yaml"
    invalid_path.write_text("not a mapping\n", encoding="utf-8")

    with pytest.raises(ValueError, match="expected mapping"):
        load_crawl_priority_config(invalid_path)
