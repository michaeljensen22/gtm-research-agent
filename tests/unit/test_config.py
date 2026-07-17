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
        "LLM_PROVIDER",
        "MODEL_API_KEY",
        "META_MODEL_API_BASE_URL",
        "OPENAI_API_KEY",
        "LLM_MODEL",
        "LLM_TIMEOUT_SECONDS",
        "LLM_MAX_PAGES_FOR_ANALYSIS",
        "ANALYSIS_PROMPT_FILE",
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
    assert settings.llm_provider == "meta"
    assert settings.meta_model_api_key == ""
    assert settings.meta_model_api_base_url == "https://api.meta.ai/v1"
    assert settings.openai_api_key == ""
    assert settings.llm_model == "muse-spark-1.1"
    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_pages_for_analysis == 10
    assert settings.analysis_prompt_file == "config/analysis_prompt.yaml"
    assert settings.log_level == "INFO"
    assert settings.llm_api_key_env_var() == "MODEL_API_KEY"


def test_meta_llm_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "meta")
    monkeypatch.setenv("MODEL_API_KEY", "meta-test-key")
    monkeypatch.setenv("LLM_MODEL", "muse-spark-1.1")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "90.0")
    monkeypatch.setenv("LLM_MAX_PAGES_FOR_ANALYSIS", "5")

    settings = Settings()

    assert settings.llm_provider == "meta"
    assert settings.meta_model_api_key == "meta-test-key"
    assert settings.llm_model == "muse-spark-1.1"
    assert settings.llm_timeout_seconds == 90.0
    assert settings.llm_max_pages_for_analysis == 5
    assert settings.is_llm_configured() is True


def test_openai_llm_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setenv("LLM_MODEL", "gpt-4.1")

    settings = Settings()

    assert settings.llm_provider == "openai"
    assert settings.openai_api_key == "sk-test-key"
    assert settings.llm_model == "gpt-4.1"
    assert settings.llm_api_key_env_var() == "OPENAI_API_KEY"
    assert settings.is_llm_configured() is True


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
