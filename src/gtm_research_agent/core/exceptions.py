class FetchError(Exception):
    """Raised when an HTTP fetch fails."""

    def __init__(self, message: str, url: str | None = None):
        self.url = url
        super().__init__(message)


class UnsafeURLError(Exception):
    """Raised when a URL is not safe for a public-network HTTP request."""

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


class AnalysisJobNotFoundError(Exception):
    """Raised when an analysis job ID does not exist in persistence."""

    def __init__(self, message: str, job_id: str | None = None):
        self.job_id = job_id
        super().__init__(message)


class ProspectingJobNotFoundError(Exception):
    """Raised when a prospecting job ID does not exist in persistence."""

    def __init__(self, message: str, job_id: str | None = None):
        self.job_id = job_id
        super().__init__(message)


class ClayConfigurationError(Exception):
    """Raised when Clay find-people (or related) settings are missing."""

    def __init__(self, message: str):
        super().__init__(message)


class ICPProfileNotFoundError(Exception):
    """Raised when an ICP profile ID does not exist in persistence."""

    def __init__(self, message: str, profile_id: str | None = None):
        self.profile_id = profile_id
        super().__init__(message)


class ICPProfileConflictError(Exception):
    """Raised when creating an ICP profile that duplicates an existing name key."""

    def __init__(
        self,
        message: str,
        *,
        profile_id: str | None = None,
        name_key: str | None = None,
    ):
        self.profile_id = profile_id
        self.name_key = name_key
        super().__init__(message)


class CrawlJobNotReadyError(Exception):
    """Raised when a crawl job is not complete enough for analysis."""

    def __init__(self, message: str, job_id: str | None = None, status: str | None = None):
        self.job_id = job_id
        self.status = status
        super().__init__(message)


class LLMConfigurationError(Exception):
    """Raised when LLM settings are missing or invalid."""

    def __init__(self, message: str):
        super().__init__(message)


class LLMError(Exception):
    """Raised when an LLM provider request fails."""

    def __init__(self, message: str):
        super().__init__(message)


class NotionConfigurationError(Exception):
    """Raised when Notion export settings are missing or disabled."""

    def __init__(self, message: str):
        super().__init__(message)


class NotionError(Exception):
    """Raised when a Notion API request fails."""

    def __init__(self, message: str, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)
