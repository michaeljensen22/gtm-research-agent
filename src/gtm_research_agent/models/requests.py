from pydantic import BaseModel, Field, HttpUrl


class CrawlRequest(BaseModel):
    url: HttpUrl


class SiteCrawlRequest(BaseModel):
    url: HttpUrl
    max_pages: int | None = Field(default=None, ge=1, description="Maximum pages to crawl")
    max_depth: int | None = Field(default=None, ge=0, description="Maximum link depth from seed URL")

