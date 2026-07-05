from datetime import datetime

from pydantic import BaseModel


class CrawlResponse(BaseModel):
    url: str
    final_url: str
    status_code: int
    title: str
    text_preview: str
    text_length: int
    fetched_at: datetime
