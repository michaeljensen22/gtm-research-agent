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
    for key in ("HTTP_TIMEOUT_SECONDS", "USER_AGENT", "MAX_RESPONSE_BYTES"):
        monkeypatch.delenv(key, raising=False)

    settings = Settings()

    assert settings.http_timeout_seconds == 10.0
    assert settings.user_agent == "GTM-Research-Agent/0.1.0"
    assert settings.max_response_bytes == 5_000_000
