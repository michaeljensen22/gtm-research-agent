import sqlite3

import pytest

from gtm_research_agent.db.repository import ICPProfileRepository, init_connection


@pytest.fixture
def repository() -> ICPProfileRepository:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    init_connection(connection)
    repo = ICPProfileRepository(connection)
    yield repo
    repo.close()


def _create(repo: ICPProfileRepository, name: str = "Transcend privacy"):
    return repo.create(
        name=name,
        offering="Privacy and data governance automation platform",
        target_industries=["SaaS", "Fintech"],
        target_company_size="mid-market to enterprise",
        target_personas=["CISO", "Head of Privacy"],
        pain_points_solved=["Manual DSAR handling", "Fragmented consent"],
        disqualifiers=["No EU/CA customers"],
    )


def test_create_and_get_round_trips_all_fields(repository: ICPProfileRepository):
    created = _create(repository)

    fetched = repository.get(created.id)

    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.name == "Transcend privacy"
    assert fetched.offering == "Privacy and data governance automation platform"
    assert fetched.target_industries == ["SaaS", "Fintech"]
    assert fetched.target_company_size == "mid-market to enterprise"
    assert fetched.target_personas == ["CISO", "Head of Privacy"]
    assert fetched.pain_points_solved == ["Manual DSAR handling", "Fragmented consent"]
    assert fetched.disqualifiers == ["No EU/CA customers"]
    assert fetched.created_at is not None


def test_get_returns_none_for_missing_id(repository: ICPProfileRepository):
    assert repository.get("missing-id") is None


def test_list_returns_all_profiles(repository: ICPProfileRepository):
    _create(repository, name="Profile A")
    _create(repository, name="Profile B")

    profiles = repository.list()

    assert {profile.name for profile in profiles} == {"Profile A", "Profile B"}


def test_delete_removes_profile(repository: ICPProfileRepository):
    created = _create(repository)

    assert repository.delete(created.id) is True
    assert repository.get(created.id) is None


def test_delete_returns_false_for_missing_id(repository: ICPProfileRepository):
    assert repository.delete("missing-id") is False


def test_empty_list_fields_default_to_empty_lists(repository: ICPProfileRepository):
    created = repository.create(
        name="Minimal",
        offering="Just an offering",
        target_industries=[],
        target_company_size="",
        target_personas=[],
        pain_points_solved=[],
        disqualifiers=[],
    )

    fetched = repository.get(created.id)

    assert fetched is not None
    assert fetched.target_industries == []
    assert fetched.disqualifiers == []
    assert fetched.target_company_size == ""
