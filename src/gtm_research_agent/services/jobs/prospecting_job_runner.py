from datetime import UTC, datetime

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.exceptions import ClayConfigurationError, LLMConfigurationError, LLMError
from gtm_research_agent.core.logging import get_logger
from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_FAILED,
    JOB_STATUS_RUNNING,
    ICPProfileRepository,
    ProspectingJobRepository,
)
from gtm_research_agent.services.analysis.clay_enrich import build_prospecting_clay_provider
from gtm_research_agent.services.analysis.prospecting import run_prospecting
from gtm_research_agent.services.analysis.url_fetcher import build_page_fetcher
from gtm_research_agent.services.analysis.web_search import build_search_provider

logger = get_logger(__name__)


def run_prospecting_job(
    job_id: str,
    *,
    settings: Settings | None = None,
    prospecting_repository: ProspectingJobRepository | None = None,
    icp_repository: ICPProfileRepository | None = None,
) -> None:
    """Execute a queued Clay-first prospecting job."""
    settings = settings or Settings()
    owns_prospecting_repository = prospecting_repository is None
    owns_icp_repository = icp_repository is None
    prospecting_repository = prospecting_repository or ProspectingJobRepository.from_path(
        settings.database_path
    )
    icp_repository = icp_repository or ICPProfileRepository.from_path(settings.database_path)

    try:
        _execute_prospecting_job(
            job_id,
            settings=settings,
            prospecting_repository=prospecting_repository,
            icp_repository=icp_repository,
        )
    finally:
        if owns_prospecting_repository:
            prospecting_repository.close()
        if owns_icp_repository:
            icp_repository.close()


def _execute_prospecting_job(
    job_id: str,
    *,
    settings: Settings,
    prospecting_repository: ProspectingJobRepository,
    icp_repository: ICPProfileRepository,
) -> None:
    job = prospecting_repository.get_job(job_id)
    if job is None:
        logger.warning(
            "prospecting job not found",
            extra={"event": "prospecting_job_not_found", "job_id": job_id},
        )
        return

    if not settings.is_clay_find_people_configured():
        _mark_job_failed(
            prospecting_repository,
            job_id,
            error_message="CLAY_FIND_PEOPLE_ROUTINE_ID is not configured",
        )
        return

    clay_provider = build_prospecting_clay_provider(settings)
    if clay_provider is None:
        _mark_job_failed(
            prospecting_repository,
            job_id,
            error_message="Clay find-people provider could not be built",
        )
        return

    icp_profile = icp_repository.get(job.icp_profile_id)
    if icp_profile is None:
        _mark_job_failed(
            prospecting_repository,
            job_id,
            error_message=f"ICP profile not found: {job.icp_profile_id}",
        )
        return

    prospecting_repository.update_job(job_id, status=JOB_STATUS_RUNNING)
    logger.info(
        "prospecting job started",
        extra={
            "event": "prospecting_job_started",
            "job_id": job_id,
            "domain": job.domain,
            "icp_profile_id": job.icp_profile_id,
        },
    )

    try:
        if not settings.is_llm_configured():
            raise LLMConfigurationError(f"{settings.llm_api_key_env_var()} is not configured")

        report = run_prospecting(
            domain=job.domain,
            seed_url=job.seed_url,
            icp_profile=icp_profile,
            settings=settings,
            clay_provider=clay_provider,
            search_provider=build_search_provider(settings),
            page_fetcher=build_page_fetcher(settings),
        )
    except (LLMConfigurationError, ClayConfigurationError, LLMError) as exc:
        _mark_job_failed(prospecting_repository, job_id, error_message=str(exc))
        return
    except Exception as exc:
        _mark_job_failed(prospecting_repository, job_id, error_message=str(exc))
        return

    completed_at = datetime.now(UTC)
    prospecting_repository.update_job(
        job_id,
        status=JOB_STATUS_COMPLETE,
        report=report,
        model=settings.llm_model,
        people_count=len(report.people),
        completed_at=completed_at,
    )
    logger.info(
        "prospecting job completed",
        extra={
            "event": "prospecting_job_completed",
            "job_id": job_id,
            "domain": job.domain,
            "people_count": len(report.people),
            "model": settings.llm_model,
            "icp_profile_id": job.icp_profile_id,
        },
    )


def _mark_job_failed(
    repository: ProspectingJobRepository,
    job_id: str,
    *,
    error_message: str,
) -> None:
    completed_at = datetime.now(UTC)
    repository.update_job(
        job_id,
        status=JOB_STATUS_FAILED,
        error_message=error_message,
        completed_at=completed_at,
    )
    logger.error(
        "prospecting job failed",
        extra={
            "event": "prospecting_job_failed",
            "job_id": job_id,
            "error": error_message,
        },
    )
