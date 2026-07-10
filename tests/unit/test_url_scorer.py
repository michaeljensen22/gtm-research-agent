from pathlib import Path

from gtm_research_agent.core.priority_config import load_crawl_priority_config
from gtm_research_agent.services.crawler.url_scorer import score_url, should_exclude


FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"
TEST_CONFIG = load_crawl_priority_config(FIXTURES_DIR / "crawl_priorities_test.yaml")


def test_score_url_returns_highest_matching_weight():
    assert score_url("https://example.com/", TEST_CONFIG) == 100
    assert score_url("https://example.com/pricing", TEST_CONFIG) == 95
    assert score_url("https://example.com/pricing/enterprise", TEST_CONFIG) == 95


def test_score_url_returns_default_weight_for_unmatched_paths():
    assert score_url("https://example.com/docs/api", TEST_CONFIG) == 50


def test_score_url_prefers_highest_weight_when_multiple_patterns_match():
    assert score_url("https://example.com/blog/pricing", TEST_CONFIG) == 95


def test_should_exclude_matches_path_and_query_patterns():
    assert should_exclude("https://example.com/blog/tag/growth", TEST_CONFIG) is True
    assert should_exclude("https://example.com/pricing?utm=foo", TEST_CONFIG) is True
    assert should_exclude("https://example.com/whitepaper.pdf", TEST_CONFIG) is True


def test_should_exclude_returns_false_for_allowed_urls():
    assert should_exclude("https://example.com/pricing", TEST_CONFIG) is False
    assert should_exclude("https://example.com/about", TEST_CONFIG) is False
