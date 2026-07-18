"""Free/open public job-board lookups for engineering hiring signal.

Tries Ashby, Greenhouse, and Lever public JSON endpoints with a slug derived from
the company domain (e.g. ``vanta.com`` → ``vanta``). No API keys. Injected behind
``JobBoardProvider`` so tests pass a fake and the toolbox can drop the tool when
disabled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlparse

import httpx

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)

_ENG_HINTS = (
    "engineer",
    "engineering",
    "software",
    "backend",
    "frontend",
    "full stack",
    "fullstack",
    "platform",
    "infrastructure",
    "devops",
    "sre",
    "developer",
    "data eng",
    "machine learning",
    "ml eng",
    "security eng",
)


@dataclass(frozen=True)
class JobOpening:
    title: str
    url: str
    location: str = ""
    team: str = ""
    source: str = ""


@dataclass(frozen=True)
class JobBoardResult:
    status: str  # ok | error | empty
    domain: str
    slug: str
    jobs: list[JobOpening] = field(default_factory=list)
    sources_tried: list[str] = field(default_factory=list)
    error: str | None = None


@runtime_checkable
class JobBoardProvider(Protocol):
    def list_openings(
        self, domain: str, *, max_jobs: int = 25, engineering_only: bool = True
    ) -> JobBoardResult: ...


class PublicJobBoardProvider:
    """Probe Ashby / Greenhouse / Lever public boards for a domain-derived slug."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._timeout = settings.http_timeout_seconds
        self._client = client

    def list_openings(
        self, domain: str, *, max_jobs: int = 25, engineering_only: bool = True
    ) -> JobBoardResult:
        domain = _normalize_domain(domain)
        if not domain:
            return JobBoardResult(
                status="error", domain="", slug="", error="domain is required"
            )
        slug = _slug_from_domain(domain)
        jobs: list[JobOpening] = []
        tried: list[str] = []

        try:
            if self._client is not None:
                jobs, tried = self._collect(self._client, slug)
            else:
                with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                    jobs, tried = self._collect(client, slug)
        except Exception as exc:  # noqa: BLE001 - never raise into the agent loop
            logger.info(
                "job board lookup failed",
                extra={
                    "event": "job_board_lookup",
                    "domain": domain,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return JobBoardResult(
                status="error",
                domain=domain,
                slug=slug,
                sources_tried=tried,
                error=f"job board lookup failed: {exc}",
            )

        if engineering_only:
            filtered = [j for j in jobs if _looks_engineering(j)]
            jobs = filtered or jobs  # fall back to all if filter empties

        jobs = jobs[: max(1, max_jobs)]
        status = "ok" if jobs else "empty"
        logger.info(
            "job board lookup",
            extra={
                "event": "job_board_lookup",
                "domain": domain,
                "status": status,
                "result_count": len(jobs),
            },
        )
        return JobBoardResult(
            status=status,
            domain=domain,
            slug=slug,
            jobs=jobs,
            sources_tried=tried,
        )

    def _collect(
        self, client: httpx.Client, slug: str
    ) -> tuple[list[JobOpening], list[str]]:
        jobs: list[JobOpening] = []
        tried: list[str] = []
        for name, fetcher in (
            ("ashby", self._fetch_ashby),
            ("greenhouse", self._fetch_greenhouse),
            ("lever", self._fetch_lever),
        ):
            tried.append(name)
            try:
                found = fetcher(client, slug)
            except Exception:  # noqa: BLE001 - try the next board
                continue
            if found:
                jobs.extend(found)
        # de-dupe by url
        seen: set[str] = set()
        unique: list[JobOpening] = []
        for job in jobs:
            if job.url in seen:
                continue
            seen.add(job.url)
            unique.append(job)
        return unique, tried

    def _fetch_ashby(self, client: httpx.Client, slug: str) -> list[JobOpening]:
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
        response = client.get(url)
        if response.status_code != 200:
            return []
        data = response.json()
        jobs_raw = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs_raw, list):
            return []
        openings: list[JobOpening] = []
        for item in jobs_raw:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            job_url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip()
            if not title or not job_url:
                continue
            dept = item.get("department")
            team = ""
            if isinstance(dept, str):
                team = dept
            elif isinstance(dept, dict):
                team = str(dept.get("name") or "")
            loc = item.get("location")
            location = loc if isinstance(loc, str) else ""
            if not location and isinstance(item.get("address"), dict):
                location = str(item["address"].get("postalAddress") or "")
            openings.append(
                JobOpening(
                    title=title,
                    url=job_url,
                    location=location,
                    team=team,
                    source="ashby",
                )
            )
        return openings

    def _fetch_greenhouse(self, client: httpx.Client, slug: str) -> list[JobOpening]:
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
        response = client.get(url)
        if response.status_code != 200:
            return []
        data = response.json()
        jobs_raw = data.get("jobs") if isinstance(data, dict) else None
        if not isinstance(jobs_raw, list):
            return []
        openings: list[JobOpening] = []
        for item in jobs_raw:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            job_url = str(item.get("absolute_url") or "").strip()
            if not title or not job_url:
                continue
            location = ""
            loc = item.get("location")
            if isinstance(loc, dict):
                location = str(loc.get("name") or "")
            departments = item.get("departments")
            team = ""
            if isinstance(departments, list) and departments:
                first = departments[0]
                if isinstance(first, dict):
                    team = str(first.get("name") or "")
            openings.append(
                JobOpening(
                    title=title,
                    url=job_url,
                    location=location,
                    team=team,
                    source="greenhouse",
                )
            )
        return openings

    def _fetch_lever(self, client: httpx.Client, slug: str) -> list[JobOpening]:
        url = f"https://api.lever.co/v0/postings/{slug}"
        response = client.get(url, params={"mode": "json"})
        if response.status_code != 200:
            return []
        data = response.json()
        if not isinstance(data, list):
            return []
        openings: list[JobOpening] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            title = str(item.get("text") or "").strip()
            job_url = str(item.get("hostedUrl") or item.get("applyUrl") or "").strip()
            if not title or not job_url:
                continue
            categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
            team = str(categories.get("team") or "")
            location = str(categories.get("location") or "")
            openings.append(
                JobOpening(
                    title=title,
                    url=job_url,
                    location=location,
                    team=team,
                    source="lever",
                )
            )
        return openings


def build_job_board_provider(settings: Settings) -> JobBoardProvider | None:
    if not settings.enable_job_boards:
        return None
    return PublicJobBoardProvider(settings)


def _normalize_domain(raw: str) -> str:
    value = raw.strip().lower()
    if not value:
        return ""
    if "://" in value:
        host = urlparse(value).hostname or ""
    else:
        host = value.split("/")[0]
    host = host.removeprefix("www.")
    return host


def _slug_from_domain(domain: str) -> str:
    # vanta.com → vanta; thewalt disneycompany.com → thewaltdisneycompany (best-effort)
    label = domain.split(".")[0]
    return "".join(ch for ch in label if ch.isalnum() or ch == "-")


def _looks_engineering(job: JobOpening) -> bool:
    hay = f"{job.title} {job.team}".lower()
    return any(hint in hay for hint in _ENG_HINTS)


def job_result_to_dict(result: JobBoardResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "domain": result.domain,
        "slug": result.slug,
        "sources_tried": result.sources_tried,
        "error": result.error,
        "jobs": [
            {
                "title": j.title,
                "url": j.url,
                "location": j.location,
                "team": j.team,
                "source": j.source,
            }
            for j in result.jobs
        ],
    }
