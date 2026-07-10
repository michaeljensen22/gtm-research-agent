class FetchError(Exception):
    """Raised when an HTTP fetch fails."""

    def __init__(self, message: str, url: str | None = None):
        self.url = url
        super().__init__(message)


class PageTooLargeError(Exception):
    """Raised when a fetched page exceeds the configured size limit."""

    def __init__(self, message: str, url: str | None = None, size_bytes: int | None = None):
        self.url = url
        self.size_bytes = size_bytes
        super().__init__(message)


class RobotsDisallowedError(Exception):
    """Raised when robots.txt disallows crawling the requested URL."""

    def __init__(self, message: str, url: str | None = None):
        self.url = url
        super().__init__(message)


class JobNotFoundError(Exception):
    """Raised when a crawl job ID does not exist in persistence."""

    def __init__(self, message: str, job_id: str | None = None):
        self.job_id = job_id
        super().__init__(message)
