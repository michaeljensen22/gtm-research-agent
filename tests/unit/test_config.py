from gtm_research_agent.core.config import Settings


def test_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("HTTP_TIMEOUT_SECONDS", "30.0")
    monkeypatch.setenv("USER_AGENT", "TestAgent/1.0")
    monkeypatch.setenv("MAX_RESPONSE_BYTES", "1000000")

    settings = Settings()

    assert settings.http_timeout_seconds == 30.0
    assert settings.user_agent == "TestAgent/1.0"
    assert settings.max_response_bytes == 1_000_000


def test_settings_use_defaults_when_env_not_set(monkeypatch):
    for key in (
        "HTTP_TIMEOUT_SECONDS",
        "USER_AGENT",
        "MAX_RESPONSE_BYTES",
        "MAX_PAGES_DEFAULT",
        "MAX_PAGES_LIMIT",
        "MAX_DEPTH_DEFAULT",
        "RESPECT_ROBOTS_TXT",
        "CRAWL_PRIORITIES_FILE",
        "DATABASE_PATH",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings()

    assert settings.http_timeout_seconds == 10.0
    assert settings.user_agent == "GTM-Research-Agent/0.1.0"
    assert settings.max_response_bytes == 5_000_000
    assert settings.max_pages_default == 10
    assert settings.max_pages_limit == 50
    assert settings.max_depth_default == 2
    assert settings.respect_robots_txt is True
    assert settings.crawl_priorities_file == "config/crawl_priorities.yaml"
    assert settings.database_path == "data/gtm_research.db"
    assert settings.log_level == "INFO"


def test_crawl_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("MAX_PAGES_DEFAULT", "5")
    monkeypatch.setenv("MAX_PAGES_LIMIT", "25")
    monkeypatch.setenv("MAX_DEPTH_DEFAULT", "3")
    monkeypatch.setenv("RESPECT_ROBOTS_TXT", "false")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = Settings()

    assert settings.max_pages_default == 5
    assert settings.max_pages_limit == 25
    assert settings.max_depth_default == 3
    assert settings.respect_robots_txt is False
    assert settings.log_level == "DEBUG"
