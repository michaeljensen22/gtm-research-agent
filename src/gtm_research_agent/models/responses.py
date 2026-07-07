from datetime import datetime

from pydantic import BaseModel, Field


class CrawlResponse(BaseModel):
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    fetched_at: datetime


class CrawledPageResponse(BaseModel):
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    depth: int = Field(ge=0)
    fetched_at: datetime


class SiteCrawlStatsResponse(BaseModel):
    pages_crawled: int = Field(ge=0)
    pages_skipped_robots: int = Field(ge=0)
    pages_skipped_duplicate: int = Field(ge=0)
    fetch_errors: int = Field(ge=0)


class SiteCrawlResponse(BaseModel):
    seed_url: str
    pages: list[CrawledPageResponse]
    stats: SiteCrawlStatsResponse
    completed_at: datetime

