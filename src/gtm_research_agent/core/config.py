from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLM_PROVIDER_META = "meta"
LLM_PROVIDER_OPENAI = "openai"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    http_timeout_seconds: float = 10.0
    user_agent: str = "GTM-Research-Agent/0.1.0"
    max_response_bytes: int = 5_000_000

    # Crawl limits (Sprint 2)
    max_pages_default: int = 10
    max_pages_limit: int = 50
    max_depth_default: int = 2
    respect_robots_txt: bool = True

    # Crawl strategy (Sprint 3)
    crawl_priorities_file: str = "config/crawl_priorities.yaml"
    database_path: str = "data/gtm_research.db"

    # LLM analysis (Sprint 4)
    llm_provider: str = LLM_PROVIDER_META
    meta_model_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("MODEL_API_KEY", "meta_model_api_key"),
    )
    meta_model_api_base_url: str = "https://api.meta.ai/v1"
    openai_api_key: str = ""
    llm_model: str = "muse-spark-1.1"
    llm_timeout_seconds: float = 60.0
    llm_max_pages_for_analysis: int = 10
    analysis_prompt_file: str = "config/analysis_prompt.yaml"

    # Logging
    log_level: str = "INFO"

    def llm_api_key(self) -> str:
        provider = self.llm_provider.lower()
        if provider == LLM_PROVIDER_OPENAI:
            return self.openai_api_key
        if provider == LLM_PROVIDER_META:
            return self.meta_model_api_key
        return ""

    def llm_api_key_env_var(self) -> str:
        if self.llm_provider.lower() == LLM_PROVIDER_OPENAI:
            return "OPENAI_API_KEY"
        return "MODEL_API_KEY"

    def is_llm_configured(self) -> bool:
        return bool(self.llm_api_key())


def get_settings() -> Settings:
    return Settings()
