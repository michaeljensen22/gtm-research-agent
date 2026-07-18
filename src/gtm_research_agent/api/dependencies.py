from collections.abc import Generator

from fastapi import Depends

from gtm_research_agent.core.config import Settings, get_settings
from gtm_research_agent.db.repository import (
    AnalysisJobRepository,
    CrawlJobRepository,
    ICPProfileRepository,
    ProspectingJobRepository,
)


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


def get_analysis_job_repository(
    settings: Settings = Depends(get_app_settings),
) -> Generator[AnalysisJobRepository, None, None]:
    repository = AnalysisJobRepository.from_path(settings.database_path)
    try:
        yield repository
    finally:
        repository.close()


def get_prospecting_job_repository(
    settings: Settings = Depends(get_app_settings),
) -> Generator[ProspectingJobRepository, None, None]:
    repository = ProspectingJobRepository.from_path(settings.database_path)
    try:
        yield repository
    finally:
        repository.close()


def get_icp_profile_repository(
    settings: Settings = Depends(get_app_settings),
) -> Generator[ICPProfileRepository, None, None]:
    repository = ICPProfileRepository.from_path(settings.database_path)
    try:
        yield repository
    finally:
        repository.close()
