import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from gtm_research_agent.models.analysis import AnalysisReport

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "db" / "schema.sql"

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
    created_at: datetime
    completed_at: datetime | None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _format_timestamp(value: datetime) -> str:
    return value.isoformat()


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _serialize_report(report: AnalysisReport) -> str:
    return json.dumps(
        {
            "company_summary": report.company_summary,
            "positioning": report.positioning,
            "icp": report.icp,
            "pain_points": report.pain_points,
        }
    )


def _deserialize_report(raw: str) -> AnalysisReport:
    data = json.loads(raw)
    return AnalysisReport(
        company_summary=data["company_summary"],
        positioning=data["positioning"],
        icp=data["icp"],
        pain_points=list(data["pain_points"]),
    )


def init_connection(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    connection.commit()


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

    def create_job(self, crawl_job_id: str) -> str:
        job_id = str(uuid.uuid4())
        created_at = _utc_now()

        self._connection.execute(
            """
            INSERT INTO analysis_jobs (id, crawl_job_id, status, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (job_id, crawl_job_id, JOB_STATUS_QUEUED, _format_timestamp(created_at)),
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
            created_at=_parse_timestamp(row["created_at"]),
            completed_at=_parse_timestamp(row["completed_at"]) if row["completed_at"] else None,
        )
