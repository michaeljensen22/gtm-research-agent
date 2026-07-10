from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # Logging
    log_level: str = "INFO"


def get_settings() -> Settings:
    return Settings()
