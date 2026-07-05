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


def get_settings() -> Settings:
    return Settings()
