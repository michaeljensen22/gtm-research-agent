import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gtm_research_agent.models.analysis import (
    AnalysisReport,
    EvidenceCitation,
    QualificationAssessment,
    TargetPersona,
)
from gtm_research_agent.models.icp import ICPProfile, icp_name_dedupe_key
from gtm_research_agent.models.prospecting import ProspectPerson, ProspectingReport
from gtm_research_agent.core.exceptions import ICPProfileConflictError

def _resolve_schema_path() -> Path:
    """Locate db/schema.sql for editable/src layouts and container WORKDIR=/app."""
    here = Path(__file__).resolve()
    candidates = (
        here.parents[3] / "db" / "schema.sql",  # <root>/src/gtm_research_agent/db/...
        Path.cwd() / "db" / "schema.sql",
    )
    for path in candidates:
        if path.is_file():
            return path
    tried = ", ".join(str(path) for path in candidates)
    raise FileNotFoundError(f"Could not find db/schema.sql (tried {tried})")


SCHEMA_PATH = _resolve_schema_path()

JOB_STATUS_QUEUED = "queued"
JOB_STATUS_RUNNING = "running"
JOB_STATUS_COMPLETE = "complete"
JOB_STATUS_FAILED = "failed"


@dataclass(frozen=True)
class CrawlJobRecord:
    id: str
    seed_url: str
    status: str
    max_pages: int
    stopped_reason: str | None
    stats: dict | None
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class CrawledPageRecord:
    id: int | None
    job_id: str
    url: str
    final_url: str
    title: str
    text: str
    text_preview: str
    text_length: int
    priority_score: int
    depth: int
    status_code: int
    fetched_at: datetime


@dataclass(frozen=True)
class AnalysisJobRecord:
    id: str
    crawl_job_id: str
    status: str
    report: AnalysisReport | None
    error_message: str | None
    model: str | None
    page_count: int | None
    icp_profile_id: str | None
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class ProspectingJobRecord:
    id: str
    seed_url: str
    domain: str
    status: str
    report: ProspectingReport | None
    error_message: str | None
    model: str | None
    icp_profile_id: str
    people_count: int | None
    created_at: datetime
    completed_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _format_timestamp(value: datetime) -> str:
    return value.isoformat()


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _serialize_evidence(items: list[EvidenceCitation]) -> list[dict[str, str]]:
    return [
        {"url": item.url, "snippet": item.snippet, "claim": item.claim} for item in items
    ]


def _deserialize_evidence(raw: object) -> list[EvidenceCitation]:
    if not isinstance(raw, list):
        return []
    citations: list[EvidenceCitation] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        snippet = str(item.get("snippet", "")).strip()
        if not url and not snippet:
            continue
        citations.append(
            EvidenceCitation(
                url=url,
                snippet=snippet,
                claim=str(item.get("claim", "")).strip(),
            )
        )
    return citations


def _serialize_personas(items: list[TargetPersona]) -> list[dict[str, str]]:
    return [
        {
            "name": item.name,
            "title": item.title,
            "linkedin_url": item.linkedin_url,
            "rationale": item.rationale,
        }
        for item in items
    ]


def _deserialize_personas(raw: object) -> list[TargetPersona]:
    if not isinstance(raw, list):
        return []
    personas: list[TargetPersona] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        personas.append(
            TargetPersona(
                name=name,
                title=str(item.get("title", "")).strip(),
                linkedin_url=str(item.get("linkedin_url", "")).strip(),
                rationale=str(item.get("rationale", "")).strip(),
            )
        )
    return personas


def _serialize_report(report: AnalysisReport) -> str:
    payload: dict[str, object] = {
        "company_summary": report.company_summary,
        "positioning": report.positioning,
        "icp": report.icp,
        "pain_points": report.pain_points,
        "evidence": _serialize_evidence(report.evidence),
    }
    if report.qualification is not None:
        payload["qualification"] = {
            "fit_rating": report.qualification.fit_rating,
            "fit_rationale": report.qualification.fit_rationale,
            "matched_pain_points": report.qualification.matched_pain_points,
            "outreach_angles": report.qualification.outreach_angles,
            "evidence": _serialize_evidence(report.qualification.evidence),
            "target_personas": _serialize_personas(report.qualification.target_personas),
        }
    return json.dumps(payload)


def _deserialize_report(raw: str) -> AnalysisReport:
    data = json.loads(raw)
    qualification_raw = data.get("qualification")
    qualification = None
    if qualification_raw is not None:
        qualification = QualificationAssessment(
            fit_rating=qualification_raw["fit_rating"],
            fit_rationale=qualification_raw["fit_rationale"],
            matched_pain_points=list(qualification_raw["matched_pain_points"]),
            outreach_angles=list(qualification_raw["outreach_angles"]),
            evidence=_deserialize_evidence(qualification_raw.get("evidence")),
            target_personas=_deserialize_personas(qualification_raw.get("target_personas")),
        )
    return AnalysisReport(
        company_summary=data["company_summary"],
        positioning=data["positioning"],
        icp=data["icp"],
        pain_points=list(data["pain_points"]),
        qualification=qualification,
        evidence=_deserialize_evidence(data.get("evidence")),
    )


def _serialize_prospect_people(items: list[ProspectPerson]) -> list[dict[str, str]]:
    return [
        {
            "name": item.name,
            "title": item.title,
            "linkedin_url": item.linkedin_url,
            "email": item.email,
            "rationale": item.rationale,
        }
        for item in items
    ]


def _deserialize_prospect_people(raw: object) -> list[ProspectPerson]:
    if not isinstance(raw, list):
        return []
    people: list[ProspectPerson] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        people.append(
            ProspectPerson(
                name=name,
                title=str(item.get("title", "")).strip(),
                linkedin_url=str(item.get("linkedin_url", "")).strip(),
                email=str(item.get("email", "")).strip(),
                rationale=str(item.get("rationale", "")).strip(),
            )
        )
    return people


def _serialize_prospecting_report(report: ProspectingReport) -> str:
    return json.dumps(
        {
            "fit_rating": report.fit_rating,
            "fit_rationale": report.fit_rationale,
            "company_summary": report.company_summary,
            "people": _serialize_prospect_people(report.people),
            "evidence": _serialize_evidence(report.evidence),
        }
    )


def _deserialize_prospecting_report(raw: str) -> ProspectingReport:
    data = json.loads(raw)
    return ProspectingReport(
        fit_rating=str(data.get("fit_rating", "")).strip() or "unknown",
        fit_rationale=str(data.get("fit_rationale", "")).strip(),
        company_summary=str(data.get("company_summary", "")).strip(),
        people=_deserialize_prospect_people(data.get("people")),
        evidence=_deserialize_evidence(data.get("evidence")),
    )


def init_connection(connection: sqlite3.Connection) -> None:
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    _migrate_icp_profile_name_keys(connection)
    connection.commit()


def _migrate_icp_profile_name_keys(connection: sqlite3.Connection) -> None:
    """Backfill ``name_key``, collapse near-duplicates, and enforce uniqueness."""
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(icp_profiles)").fetchall()
    }
    if not columns:
        return
    if "name_key" not in columns:
        connection.execute(
            "ALTER TABLE icp_profiles ADD COLUMN name_key TEXT NOT NULL DEFAULT ''"
        )

    rows = connection.execute(
        "SELECT id, name, created_at FROM icp_profiles ORDER BY created_at DESC, id ASC"
    ).fetchall()
    keep_by_key: dict[str, str] = {}
    duplicate_ids: list[str] = []
    for row in rows:
        key = icp_name_dedupe_key(row["name"])
        connection.execute(
            "UPDATE icp_profiles SET name_key = ? WHERE id = ?",
            (key, row["id"]),
        )
        if not key:
            continue
        if key not in keep_by_key:
            keep_by_key[key] = row["id"]
        elif keep_by_key[key] != row["id"]:
            duplicate_ids.append(row["id"])

    for duplicate_id in duplicate_ids:
        keep_id = None
        key_row = connection.execute(
            "SELECT name_key FROM icp_profiles WHERE id = ?",
            (duplicate_id,),
        ).fetchone()
        if key_row is not None:
            keep_id = keep_by_key.get(key_row["name_key"])
        if keep_id and keep_id != duplicate_id:
            connection.execute(
                "UPDATE analysis_jobs SET icp_profile_id = ? WHERE icp_profile_id = ?",
                (keep_id, duplicate_id),
            )
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "prospecting_jobs" in tables:
                connection.execute(
                    "UPDATE prospecting_jobs SET icp_profile_id = ? WHERE icp_profile_id = ?",
                    (keep_id, duplicate_id),
                )
            connection.execute("DELETE FROM icp_profiles WHERE id = ?", (duplicate_id,))

    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_icp_profiles_name_key
            ON icp_profiles(name_key)
            WHERE name_key != ''
        """
    )


def init_database(database_path: str) -> None:
    path = Path(database_path)
    if path != Path(":memory:"):
        path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(database_path) as connection:
        init_connection(connection)


class CrawlJobRepository:
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    @classmethod
    def from_path(cls, database_path: str) -> "CrawlJobRepository":
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return cls(connection)

    def close(self) -> None:
        self._connection.close()

    def create_job(self, seed_url: str, max_pages: int) -> str:
        job_id = str(uuid.uuid4())
        created_at = _utc_now()

        self._connection.execute(
            """
            INSERT INTO crawl_jobs (id, seed_url, status, max_pages, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (job_id, seed_url, JOB_STATUS_QUEUED, max_pages, _format_timestamp(created_at)),
        )
        self._connection.commit()
        return job_id

    def get_job(self, job_id: str) -> CrawlJobRecord | None:
        row = self._connection.execute(
            "SELECT * FROM crawl_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()

        if row is None:
            return None

        return self._row_to_job(row)

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        stopped_reason: str | None = None,
        stats: dict | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        updates: list[str] = []
        values: list[object] = []

        if status is not None:
            updates.append("status = ?")
            values.append(status)
        if stopped_reason is not None:
            updates.append("stopped_reason = ?")
            values.append(stopped_reason)
        if stats is not None:
            updates.append("stats = ?")
            values.append(json.dumps(stats))
        if completed_at is not None:
            updates.append("completed_at = ?")
            values.append(_format_timestamp(completed_at))

        if not updates:
            return

        values.append(job_id)
        self._connection.execute(
            f"UPDATE crawl_jobs SET {', '.join(updates)} WHERE id = ?",
            values,
        )
        self._connection.commit()

    def insert_pages(self, job_id: str, pages: list[CrawledPageRecord]) -> None:
        self._connection.executemany(
            """
            INSERT INTO crawled_pages (
                job_id, url, final_url, title, text, text_preview, text_length,
                priority_score, depth, status_code, fetched_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    job_id,
                    page.url,
                    page.final_url,
                    page.title,
                    page.text,
                    page.text_preview,
                    page.text_length,
                    page.priority_score,
                    page.depth,
                    page.status_code,
                    _format_timestamp(page.fetched_at),
                )
                for page in pages
            ],
        )
        self._connection.commit()

    def list_pages_for_job(self, job_id: str) -> list[CrawledPageRecord]:
        rows = self._connection.execute(
            """
            SELECT * FROM crawled_pages
            WHERE job_id = ?
            ORDER BY priority_score DESC, id ASC
            """,
            (job_id,),
        ).fetchall()

        return [self._row_to_page(row) for row in rows]

    def get_job_with_pages(self, job_id: str) -> tuple[CrawlJobRecord, list[CrawledPageRecord]] | None:
        job = self.get_job(job_id)
        if job is None:
            return None

        return job, self.list_pages_for_job(job_id)

    def _row_to_job(self, row: sqlite3.Row) -> CrawlJobRecord:
        stats_raw = row["stats"]
        return CrawlJobRecord(
            id=row["id"],
            seed_url=row["seed_url"],
            status=row["status"],
            max_pages=row["max_pages"],
            stopped_reason=row["stopped_reason"],
            stats=json.loads(stats_raw) if stats_raw else None,
            created_at=_parse_timestamp(row["created_at"]),
            completed_at=_parse_timestamp(row["completed_at"]) if row["completed_at"] else None,
        )

    def _row_to_page(self, row: sqlite3.Row) -> CrawledPageRecord:
        return CrawledPageRecord(
            id=row["id"],
            job_id=row["job_id"],
            url=row["url"],
            final_url=row["final_url"],
            title=row["title"],
            text=row["text"],
            text_preview=row["text_preview"],
            text_length=row["text_length"],
            priority_score=row["priority_score"],
            depth=row["depth"],
            status_code=row["status_code"],
            fetched_at=_parse_timestamp(row["fetched_at"]),
        )


class AnalysisJobRepository:
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    @classmethod
    def from_path(cls, database_path: str) -> "AnalysisJobRepository":
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return cls(connection)

    def close(self) -> None:
        self._connection.close()

    def create_job(self, crawl_job_id: str, *, icp_profile_id: str | None = None) -> str:
        job_id = str(uuid.uuid4())
        created_at = _utc_now()

        self._connection.execute(
            """
            INSERT INTO analysis_jobs (id, crawl_job_id, status, icp_profile_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                job_id,
                crawl_job_id,
                JOB_STATUS_QUEUED,
                icp_profile_id,
                _format_timestamp(created_at),
            ),
        )
        self._connection.commit()
        return job_id

    def get_job(self, job_id: str) -> AnalysisJobRecord | None:
        row = self._connection.execute(
            "SELECT * FROM analysis_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()

        if row is None:
            return None

        return self._row_to_job(row)

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        report: AnalysisReport | None = None,
        error_message: str | None = None,
        model: str | None = None,
        page_count: int | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        updates: list[str] = []
        values: list[object] = []

        if status is not None:
            updates.append("status = ?")
            values.append(status)
        if report is not None:
            updates.append("report = ?")
            values.append(_serialize_report(report))
        if error_message is not None:
            updates.append("error_message = ?")
            values.append(error_message)
        if model is not None:
            updates.append("model = ?")
            values.append(model)
        if page_count is not None:
            updates.append("page_count = ?")
            values.append(page_count)
        if completed_at is not None:
            updates.append("completed_at = ?")
            values.append(_format_timestamp(completed_at))

        if not updates:
            return

        values.append(job_id)
        self._connection.execute(
            f"UPDATE analysis_jobs SET {', '.join(updates)} WHERE id = ?",
            values,
        )
        self._connection.commit()

    def _row_to_job(self, row: sqlite3.Row) -> AnalysisJobRecord:
        report_raw = row["report"]
        return AnalysisJobRecord(
            id=row["id"],
            crawl_job_id=row["crawl_job_id"],
            status=row["status"],
            report=_deserialize_report(report_raw) if report_raw else None,
            error_message=row["error_message"],
            model=row["model"],
            page_count=row["page_count"],
            icp_profile_id=row["icp_profile_id"],
            created_at=_parse_timestamp(row["created_at"]),
            completed_at=_parse_timestamp(row["completed_at"]) if row["completed_at"] else None,
        )


class ProspectingJobRepository:
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    @classmethod
    def from_path(cls, database_path: str) -> "ProspectingJobRepository":
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return cls(connection)

    def close(self) -> None:
        self._connection.close()

    def create_job(self, *, seed_url: str, domain: str, icp_profile_id: str) -> str:
        job_id = str(uuid.uuid4())
        created_at = _utc_now()

        self._connection.execute(
            """
            INSERT INTO prospecting_jobs (
                id, seed_url, domain, status, icp_profile_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                seed_url,
                domain,
                JOB_STATUS_QUEUED,
                icp_profile_id,
                _format_timestamp(created_at),
            ),
        )
        self._connection.commit()
        return job_id

    def get_job(self, job_id: str) -> ProspectingJobRecord | None:
        row = self._connection.execute(
            "SELECT * FROM prospecting_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()

        if row is None:
            return None

        return self._row_to_job(row)

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        report: ProspectingReport | None = None,
        error_message: str | None = None,
        model: str | None = None,
        people_count: int | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        updates: list[str] = []
        values: list[object] = []

        if status is not None:
            updates.append("status = ?")
            values.append(status)
        if report is not None:
            updates.append("report = ?")
            values.append(_serialize_prospecting_report(report))
        if error_message is not None:
            updates.append("error_message = ?")
            values.append(error_message)
        if model is not None:
            updates.append("model = ?")
            values.append(model)
        if people_count is not None:
            updates.append("people_count = ?")
            values.append(people_count)
        if completed_at is not None:
            updates.append("completed_at = ?")
            values.append(_format_timestamp(completed_at))

        if not updates:
            return

        values.append(job_id)
        self._connection.execute(
            f"UPDATE prospecting_jobs SET {', '.join(updates)} WHERE id = ?",
            values,
        )
        self._connection.commit()

    def _row_to_job(self, row: sqlite3.Row) -> ProspectingJobRecord:
        report_raw = row["report"]
        return ProspectingJobRecord(
            id=row["id"],
            seed_url=row["seed_url"],
            domain=row["domain"],
            status=row["status"],
            report=_deserialize_prospecting_report(report_raw) if report_raw else None,
            error_message=row["error_message"],
            model=row["model"],
            icp_profile_id=row["icp_profile_id"],
            people_count=row["people_count"],
            created_at=_parse_timestamp(row["created_at"]),
            completed_at=_parse_timestamp(row["completed_at"]) if row["completed_at"] else None,
        )


class ICPProfileRepository:
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection

    @classmethod
    def from_path(cls, database_path: str) -> "ICPProfileRepository":
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return cls(connection)

    def close(self) -> None:
        self._connection.close()

    def create(
        self,
        *,
        name: str,
        offering: str,
        target_industries: list[str],
        target_company_size: str,
        target_personas: list[str],
        pain_points_solved: list[str],
        disqualifiers: list[str],
    ) -> ICPProfile:
        name_key = icp_name_dedupe_key(name)
        if name_key:
            existing = self.find_by_name_key(name_key)
            if existing is not None:
                raise ICPProfileConflictError(
                    f"ICP profile already exists for '{existing.name}' "
                    f"(normalized key '{name_key}'). Use id={existing.id} or DELETE the "
                    "existing profile first.",
                    profile_id=existing.id,
                    name_key=name_key,
                )

        profile_id = str(uuid.uuid4())
        created_at = _utc_now()

        try:
            self._connection.execute(
                """
                INSERT INTO icp_profiles (
                    id, name, name_key, offering, target_industries, target_company_size,
                    target_personas, pain_points_solved, disqualifiers, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile_id,
                    name,
                    name_key,
                    offering,
                    json.dumps(target_industries),
                    target_company_size,
                    json.dumps(target_personas),
                    json.dumps(pain_points_solved),
                    json.dumps(disqualifiers),
                    _format_timestamp(created_at),
                ),
            )
            self._connection.commit()
        except sqlite3.IntegrityError as exc:
            existing = self.find_by_name_key(name_key) if name_key else None
            raise ICPProfileConflictError(
                f"ICP profile name conflicts with an existing profile"
                + (f" (id={existing.id})" if existing else ""),
                profile_id=existing.id if existing else None,
                name_key=name_key or None,
            ) from exc

        return ICPProfile(
            id=profile_id,
            name=name,
            offering=offering,
            target_industries=list(target_industries),
            target_company_size=target_company_size,
            target_personas=list(target_personas),
            pain_points_solved=list(pain_points_solved),
            disqualifiers=list(disqualifiers),
            created_at=created_at,
        )

    def find_by_name_key(self, name_key: str) -> ICPProfile | None:
        key = (name_key or "").strip()
        if not key:
            return None
        row = self._connection.execute(
            "SELECT * FROM icp_profiles WHERE name_key = ? LIMIT 1",
            (key,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_profile(row)

    def get(self, profile_id: str) -> ICPProfile | None:
        row = self._connection.execute(
            "SELECT * FROM icp_profiles WHERE id = ?",
            (profile_id,),
        ).fetchone()

        if row is None:
            return None

        return self._row_to_profile(row)

    def list(self) -> list[ICPProfile]:
        rows = self._connection.execute(
            "SELECT * FROM icp_profiles ORDER BY created_at DESC, id ASC",
        ).fetchall()

        return [self._row_to_profile(row) for row in rows]

    def delete(self, profile_id: str) -> bool:
        cursor = self._connection.execute(
            "DELETE FROM icp_profiles WHERE id = ?",
            (profile_id,),
        )
        self._connection.commit()
        return cursor.rowcount > 0

    def _row_to_profile(self, row: sqlite3.Row) -> ICPProfile:
        return ICPProfile(
            id=row["id"],
            name=row["name"],
            offering=row["offering"],
            target_industries=list(json.loads(row["target_industries"])),
            target_company_size=row["target_company_size"],
            target_personas=list(json.loads(row["target_personas"])),
            pain_points_solved=list(json.loads(row["pain_points_solved"])),
            disqualifiers=list(json.loads(row["disqualifiers"])),
            created_at=_parse_timestamp(row["created_at"]),
        )
