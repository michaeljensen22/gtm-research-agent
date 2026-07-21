from gtm_research_agent.core.config import Settings


def test_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("HTTP_TIMEOUT_SECONDS", "30.0")
    monkeypatch.setenv("USER_AGENT", "TestAgent/1.0")
    monkeypatch.setenv("MAX_RESPONSE_BYTES", "1000000")
    monkeypatch.setenv("MAX_REDIRECTS", "3")

    settings = Settings()

    assert settings.http_timeout_seconds == 30.0
    assert settings.user_agent == "TestAgent/1.0"
    assert settings.max_response_bytes == 1_000_000
    assert settings.max_redirects == 3


def test_settings_use_defaults_when_env_not_set(monkeypatch):
    for key in (
        "HTTP_TIMEOUT_SECONDS",
        "USER_AGENT",
        "MAX_RESPONSE_BYTES",
        "MAX_REDIRECTS",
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
        "LLM_MAX_RETRIES",
        "LLM_RETRY_BACKOFF_SECONDS",
        "LLM_MAX_PARSE_RETRIES",
        "LLM_STRUCTURED_OUTPUT",
        "PROSPECTING_PROMPT_FILE",
        "PROSPECTING_MAX_PEOPLE_ENRICH",
        "CLAY_FIND_PEOPLE_ROUTINE_ID",
        "ENABLE_NOTION_EXPORT",
        "NOTION_API_TOKEN",
        "NOTION_TOKEN",
        "NOTION_DATABASE_ID",
        "NOTION_TITLE_PROPERTY",
        "NOTION_URL_PROPERTY",
        "NOTION_TIMEOUT_SECONDS",
        "PROSPECTING_PROMPT_FILE",
        "PROSPECTING_MAX_PEOPLE_ENRICH",
        "CLAY_FIND_PEOPLE_ROUTINE_ID",
        "CLAY_ENRICH_PERSON_ROUTINE_ID",
        "ENABLE_SEC_EDGAR",
        "SEC_EDGAR_MAX_FILINGS",
        "SEC_EDGAR_EXCERPT_CHARS",
        "SEC_EDGAR_USER_AGENT",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings()

    assert settings.http_timeout_seconds == 10.0
    assert settings.user_agent == "GTM-Research-Agent/0.1.0"
    assert settings.max_response_bytes == 5_000_000
    assert settings.max_redirects == 5
    assert settings.max_pages_default == 10
    assert settings.max_pages_limit == 50
    assert settings.max_depth_default == 2
    assert settings.respect_robots_txt is True
    assert settings.crawl_priorities_file == "config/crawl_priorities.yaml"
    assert settings.domain_tickers_file == "config/domain_tickers.yaml"
    assert settings.database_path == "data/gtm_research.db"
    assert settings.llm_provider == "meta"
    assert settings.meta_model_api_key == ""
    assert settings.meta_model_api_base_url == "https://api.meta.ai/v1"
    assert settings.openai_api_key == ""
    assert settings.llm_model == "muse-spark-1.1"
    assert settings.llm_timeout_seconds == 60.0
    assert settings.llm_max_pages_for_analysis == 10
    assert settings.analysis_prompt_file == "config/analysis_prompt.yaml"
    assert settings.analysis_mode == "agentic"
    assert settings.agentic_max_iterations == 8
    assert settings.agentic_analysis_prompt_file == "config/agentic_analysis_prompt.yaml"
    assert settings.agentic_qualification_prompt_file == "config/agentic_qualification_prompt.yaml"
    assert settings.qualification_prompt_file == "config/qualification_prompt.yaml"
    assert settings.prospecting_prompt_file == "config/prospecting_prompt.yaml"
    assert settings.prospecting_max_people_enrich == 5
    assert settings.is_clay_find_people_configured() is False
    assert settings.max_urls_per_path_prefix == 20
    assert settings.min_page_text_length == 200
    assert settings.llm_max_retries == 2
    assert settings.llm_retry_backoff_seconds == 0.5
    assert settings.llm_max_parse_retries == 1
    assert settings.llm_structured_output is True
    assert settings.log_level == "INFO"
    assert settings.llm_api_key_env_var() == "MODEL_API_KEY"
    assert settings.enable_notion_export is False
    assert settings.notion_api_token == ""
    assert settings.notion_database_id == ""
    assert settings.notion_title_property == "Name"
    assert settings.notion_url_property == ""
    assert settings.notion_timeout_seconds == 30.0
    assert settings.is_notion_configured() is False
    assert settings.prospecting_prompt_file == "config/prospecting_prompt.yaml"
    assert settings.prospecting_max_people_enrich == 5
    assert settings.is_clay_find_people_configured() is False
    assert settings.enable_sec_edgar is True
    assert settings.sec_edgar_max_filings == 3
    assert settings.sec_edgar_excerpt_chars == 5000
    assert "GTM-Research-Agent" in settings.sec_edgar_user_agent
    assert "@" in settings.sec_edgar_user_agent  # SEC rejects UAs without a contact email
    # SEC's edge 403s User-Agents that embed github.com / users.noreply.github.com.
    assert "github.com" not in settings.sec_edgar_user_agent.lower()


def test_sec_edgar_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("ENABLE_SEC_EDGAR", "false")
    monkeypatch.setenv("SEC_EDGAR_MAX_FILINGS", "5")
    monkeypatch.setenv("SEC_EDGAR_EXCERPT_CHARS", "3000")
    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "CustomAgent/1.0 (test@example.com)")

    settings = Settings()

    assert settings.enable_sec_edgar is False
    assert settings.sec_edgar_max_filings == 5
    assert settings.sec_edgar_excerpt_chars == 3000
    assert settings.sec_edgar_user_agent == "CustomAgent/1.0 (test@example.com)"


def test_domain_tickers_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("DOMAIN_TICKERS_FILE", "config/custom_domain_tickers.yaml")

    settings = Settings()

    assert settings.domain_tickers_file == "config/custom_domain_tickers.yaml"


def test_prospecting_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("PROSPECTING_PROMPT_FILE", "config/custom_prospect.yaml")
    monkeypatch.setenv("PROSPECTING_MAX_PEOPLE_ENRICH", "3")
    monkeypatch.setenv("CLAY_FIND_PEOPLE_ROUTINE_ID", "function:find")

    settings = Settings()

    assert settings.prospecting_prompt_file == "config/custom_prospect.yaml"
    assert settings.prospecting_max_people_enrich == 3
    assert settings.is_clay_find_people_configured() is True


def test_agentic_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("ANALYSIS_MODE", "single_shot")
    monkeypatch.setenv("AGENTIC_MAX_ITERATIONS", "12")

    settings = Settings()

    assert settings.analysis_mode == "single_shot"
    assert settings.agentic_max_iterations == 12


def test_crawl_quality_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("MAX_URLS_PER_PATH_PREFIX", "3")
    monkeypatch.setenv("MIN_PAGE_TEXT_LENGTH", "500")

    settings = Settings()

    assert settings.max_urls_per_path_prefix == 3
    assert settings.min_page_text_length == 500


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


def test_prospecting_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("PROSPECTING_PROMPT_FILE", "config/custom_prospecting.yaml")
    monkeypatch.setenv("PROSPECTING_MAX_PEOPLE_ENRICH", "3")
    monkeypatch.setenv("CLAY_FIND_PEOPLE_ROUTINE_ID", "function:find-people")

    settings = Settings()

    assert settings.prospecting_prompt_file == "config/custom_prospecting.yaml"
    assert settings.prospecting_max_people_enrich == 3
    assert settings.is_clay_find_people_configured() is True


def test_reliability_settings_load_from_env_vars(monkeypatch):
    monkeypatch.setenv("LLM_MAX_RETRIES", "5")
    monkeypatch.setenv("LLM_RETRY_BACKOFF_SECONDS", "1.5")
    monkeypatch.setenv("LLM_MAX_PARSE_RETRIES", "3")
    monkeypatch.setenv("LLM_STRUCTURED_OUTPUT", "false")

    settings = Settings()

    assert settings.llm_max_retries == 5
    assert settings.llm_retry_backoff_seconds == 1.5
    assert settings.llm_max_parse_retries == 3
    assert settings.llm_structured_output is False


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
