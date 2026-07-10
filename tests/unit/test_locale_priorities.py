from pathlib import Path

from gtm_research_agent.core.priority_config import load_crawl_priority_config
from gtm_research_agent.services.crawler.url_scorer import score_url, should_exclude


PRODUCTION_CONFIG = load_crawl_priority_config(
    Path(__file__).parent.parent.parent / "config" / "crawl_priorities.yaml"
)


def test_should_exclude_non_english_locale_paths():
    assert should_exclude("https://stripe.com/fr/pricing", PRODUCTION_CONFIG) is True
    assert should_exclude("https://stripe.com/de/about", PRODUCTION_CONFIG) is True
    assert should_exclude("https://stripe.com/fr-fr/product", PRODUCTION_CONFIG) is True


def test_should_allow_english_and_default_paths():
    assert should_exclude("https://stripe.com/en/pricing", PRODUCTION_CONFIG) is False
    assert should_exclude("https://stripe.com/en-us/about", PRODUCTION_CONFIG) is False
    assert should_exclude("https://stripe.com/pricing", PRODUCTION_CONFIG) is False


def test_score_url_boosts_english_locale_paths():
    assert score_url("https://stripe.com/en-us/pricing", PRODUCTION_CONFIG) == 98
    assert score_url("https://stripe.com/en/about", PRODUCTION_CONFIG) == 96
    assert score_url("https://stripe.com/us/contact", PRODUCTION_CONFIG) == 94
