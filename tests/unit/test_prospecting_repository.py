import sqlite3
from datetime import UTC, datetime

import pytest

from gtm_research_agent.db.repository import (
    JOB_STATUS_COMPLETE,
    JOB_STATUS_QUEUED,
    ICPProfileRepository,
    ProspectingJobRepository,
    init_connection,
)
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport


@pytest.fixture
def repositories() -> tuple[ICPProfileRepository, ProspectingJobRepository]:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    icp_repo = ICPProfileRepository(connection)
    prospecting_repo = ProspectingJobRepository(connection)
    yield icp_repo, prospecting_repo
    prospecting_repo.close()


def test_create_get_complete_prospecting_job_roundtrip(
    repositories: tuple[ICPProfileRepository, ProspectingJobRepository],
):
    icp_repo, prospecting_repo = repositories
    profile = icp_repo.create(
        name="Seller",
        offering="Widgets",
        target_industries=["SaaS"],
        target_company_size="mid",
        target_personas=["VP Eng"],
        pain_points_solved=["Backlog"],
        disqualifiers=[],
    )

    job_id = prospecting_repo.create_job(
        seed_url="https://acme.example/",
        domain="acme.example",
        icp_profile_id=profile.id,
    )
    job = prospecting_repo.get_job(job_id)
    assert job is not None
    assert job.status == JOB_STATUS_QUEUED
    assert job.domain == "acme.example"
    assert job.icp_profile_id == profile.id
    assert job.report is None

    report = ProspectingReport(
        fit_rating="strong",
        fit_rationale="Good fit",
        company_summary="Acme builds widgets.",
        people=[
            ProspectPerson(
                name="Ada",
                title="VP Eng",
                linkedin_url="https://linkedin.com/in/ada",
                email="ada@acme.example",
            )
        ],
    )
    completed_at = datetime(2026, 7, 17, 12, 0, tzinfo=UTC)
    prospecting_repo.update_job(
        job_id,
        status=JOB_STATUS_COMPLETE,
        report=report,
        model="muse-spark-1.1",
        people_count=1,
        completed_at=completed_at,
    )

    loaded = prospecting_repo.get_job(job_id)
    assert loaded is not None
    assert loaded.status == JOB_STATUS_COMPLETE
    assert loaded.model == "muse-spark-1.1"
    assert loaded.people_count == 1
    assert loaded.completed_at == completed_at
    assert loaded.report == report
    assert loaded.report.people[0].email == "ada@acme.example"


def test_get_prospecting_job_returns_none_for_missing(
    repositories: tuple[ICPProfileRepository, ProspectingJobRepository],
):
    _, prospecting_repo = repositories
    assert prospecting_repo.get_job("missing") is None
