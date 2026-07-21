from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LLM_PROVIDER_META = "meta"
LLM_PROVIDER_OPENAI = "openai"

ANALYSIS_MODE_AGENTIC = "agentic"
ANALYSIS_MODE_SINGLE_SHOT = "single_shot"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    http_timeout_seconds: float = 10.0
    user_agent: str = "GTM-Research-Agent/0.1.0"
    max_response_bytes: int = 5_000_000
    max_redirects: int = Field(default=5, ge=0, le=20)

    # Crawl limits (Sprint 2)
    max_pages_default: int = 10
    max_pages_limit: int = 50
    max_depth_default: int = 2
    respect_robots_txt: bool = True

    # Crawl strategy (Sprint 3)
    crawl_priorities_file: str = "config/crawl_priorities.yaml"
    # Domain → SEC ticker map for deterministic EDGAR pre-enrichment (see config/domain_tickers.yaml).
    domain_tickers_file: str = "config/domain_tickers.yaml"
    database_path: str = "data/gtm_research.db"

    # Crawl & signal quality (Sprint 6)
    # Cap how many URLs under the same top-level path prefix get queued so a
    # large low-value directory (e.g. /referral-partners/*) can't dominate the
    # page budget. Set to 0 to disable.
    max_urls_per_path_prefix: int = 20
    # Pages with less extracted text than this (after boilerplate stripping) are
    # treated as near-empty and dropped before analysis.
    min_page_text_length: int = 200

    # LLM analysis (Sprint 4)
    llm_provider: str = LLM_PROVIDER_META
    meta_model_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("MODEL_API_KEY", "meta_model_api_key"),
    )
    meta_model_api_base_url: str = "https://api.meta.ai/v1"
    openai_api_key: str = ""
    llm_model: str = "muse-spark-1.1"
    llm_timeout_seconds: float = 60.0
    llm_max_pages_for_analysis: int = 10
    analysis_prompt_file: str = "config/analysis_prompt.yaml"

    # Reliability (Sprint 8)
    # Retry transient provider failures (timeouts / 5xx / rate limits) with bounded
    # backoff. Parse-repair re-asks the model to fix invalid/missing-field JSON in
    # single-shot mode. Structured output requests provider JSON-schema enforcement
    # (response_format), degrading gracefully to text parsing when unsupported.
    llm_max_retries: int = 2
    llm_retry_backoff_seconds: float = 0.5
    llm_max_parse_retries: int = 1
    llm_structured_output: bool = True

    # Agentic analysis (Sprint 5)
    analysis_mode: str = ANALYSIS_MODE_AGENTIC
    agentic_max_iterations: int = 8
    agentic_analysis_prompt_file: str = "config/agentic_analysis_prompt.yaml"
    # If the model ends its turn in plain text without ever calling submit_report,
    # nudge it to submit and continue the loop this many extra times before failing.
    # Separate from agentic_max_iterations so a stubborn model can't loop forever.
    agentic_submit_nudge_retries: int = 2

    # ICP-conditioned qualification (Sprint 7)
    agentic_qualification_prompt_file: str = "config/agentic_qualification_prompt.yaml"
    qualification_prompt_file: str = "config/qualification_prompt.yaml"

    # External research tools (Sprint 9)
    # Reshape crawling from a mandatory stage-1 into one research tool among several.
    # These give the agentic loop free/keyless ways to gather evidence that isn't on
    # the target's crawlable page tree: web_search discovers URLs (DuckDuckGo) and
    # fetch_url pulls a specific page on demand (reusing the crawler fetch/extract/
    # robots stack). Both default ON but are easy to disable; when off, the tool is
    # simply not offered to the agent.
    enable_web_search: bool = True
    enable_fetch_url: bool = True
    # Default number of web_search results to return; the agent may request fewer.
    web_search_max_results: int = 5
    # Free public job-board lookups (Ashby / Greenhouse / Lever JSON endpoints).
    enable_job_boards: bool = True
    job_board_max_jobs: int = 25
    # Free SEC EDGAR filings for public companies (ticker / name → recent 10-K/10-Q/8-K).
    enable_sec_edgar: bool = True
    sec_edgar_max_filings: int = 3
    sec_edgar_excerpt_chars: int = 5000
    # SEC requires a descriptive User-Agent with a contact email on every request.
    # Prefer ``AppName/version email@domain`` (SEC sample style); parenthetical UAs
    # are often rejected with HTTP 403.
    sec_edgar_user_agent: str = (
        "GTM-Research-Agent/0.1.0 michael@callmejensen.com"
    )
    # When true (and Clay company enrich is available), run a company enrich + job-board
    # lookup before the agentic loop and inject the results into the kickoff prompt.
    enable_pre_enrichment: bool = True

    # Clay enrichment tool (Sprint 10) — OPTIONAL, paid, disabled by default.
    # Unlike web_search/fetch_url (free/keyless), Clay is a paid GTM data platform.
    # Backed by the Clay CLI (subprocess + `clay login` session on disk). The tool is
    # only offered to the agent when enable_clay_enrich is true AND a routine id is set.
    enable_clay_enrich: bool = False
    # Path to (or name of) the clay binary invoked as a subprocess.
    clay_cli_path: str = "clay"
    # The workspace routine used for company enrichment. Discovery of what enrichment
    # exists is workspace-dependent (`clay routines list`), so the routine id is NOT
    # hardcoded — it must be set here (or via CLAY_ENRICH_ROUTINE_ID) for the tool to
    # be offered. Empty means the tool stays off even when the flag is on.
    clay_enrich_routine_id: str = ""
    # Optional Clay "Find People at Company" routine for persona discovery.
    # Required for POST /research/prospect (Clay-first prospecting).
    clay_find_people_routine_id: str = ""
    # Optional Clay "Enrich Person" routine (LinkedIn URL or email → profile).
    clay_enrich_person_routine_id: str = ""
    # Default entity type for enrichment runs ("company" or "contact").
    # Used by the agent tool schema / kickoff; the CLI start command does not take an
    # --entity-type flag — entity type is baked into the routine.
    clay_enrich_entity_type: str = "company"
    # Input-field name the chosen routine expects for the company domain/identifier.
    # Workspace-managed "Enrich Company" uses "Company Identifier"; custom routines
    # may use "domain". Configure to match `clay routines get <id>` → inputSchema.
    clay_enrich_input_key: str = "Company Identifier"
    # Hard cap on the whole start+poll cycle for a single enrichment run.
    clay_enrich_timeout_seconds: float = 60.0
    # Delay between poll attempts while waiting for a run to reach a terminal status.
    clay_enrich_poll_interval_seconds: float = 2.0
    # Max number of poll attempts before giving up (in addition to the wall-clock cap).
    clay_enrich_max_polls: int = 20
    # Pre-flight credit cap: refuse to start a run whose estimatedCreditCost exceeds
    # this. Clay does NOT enforce budgets in beta, so this local cap is the only
    # backstop against an unexpectedly expensive routine.
    clay_enrich_max_credits_per_run: int = 25

    # Clay-first prospecting (separate from deep research) — light ICP skim + find people.
    prospecting_prompt_file: str = "config/prospecting_prompt.yaml"
    # Max people (with LinkedIn or email) to enrich via clay_enrich_person after find_people.
    prospecting_max_people_enrich: int = 5

    # Notion export (optional) — publish a completed analysis markdown brief into a
    # Notion database via POST /research/analyze/{job_id}/notion. Disabled by default.
    enable_notion_export: bool = False
    notion_api_token: str = Field(
        default="",
        validation_alias=AliasChoices("NOTION_API_TOKEN", "NOTION_TOKEN", "notion_api_token"),
    )
    notion_database_id: str = ""
    # Name of the Title property on the target database (Notion default is often "Name").
    notion_title_property: str = "Name"
    # Optional URL property name; when set, the crawl seed URL is written there.
    notion_url_property: str = ""
    notion_timeout_seconds: float = 30.0

    # Logging
    log_level: str = "INFO"

    def llm_api_key(self) -> str:
        provider = self.llm_provider.lower()
        if provider == LLM_PROVIDER_OPENAI:
            return self.openai_api_key
        if provider == LLM_PROVIDER_META:
            return self.meta_model_api_key
        return ""

    def llm_api_key_env_var(self) -> str:
        if self.llm_provider.lower() == LLM_PROVIDER_OPENAI:
            return "OPENAI_API_KEY"
        return "MODEL_API_KEY"

    def is_llm_configured(self) -> bool:
        return bool(self.llm_api_key())

    def is_notion_configured(self) -> bool:
        return (
            self.enable_notion_export
            and bool(self.notion_api_token)
            and bool(self.notion_database_id)
        )

    def is_clay_find_people_configured(self) -> bool:
        """Whether Clay find-people is ready (required for prospecting)."""
        return bool(self.clay_find_people_routine_id.strip())


def get_settings() -> Settings:
    return Settings()
