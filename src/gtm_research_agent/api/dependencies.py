from collections.abc import Generator

from fastapi import Depends

from gtm_research_agent.core.config import Settings, get_settings
from gtm_research_agent.db.repository import CrawlJobRepository


def get_app_settings() -> Settings:
    return get_settings()


def get_crawl_job_repository(
    settings: Settings = Depends(get_app_settings),
) -> Generator[CrawlJobRepository, None, None]:
    repository = CrawlJobRepository.from_path(settings.database_path)
    try:
        yield repository
    finally:
        repository.close()
