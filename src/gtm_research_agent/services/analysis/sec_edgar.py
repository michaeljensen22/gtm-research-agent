"""Free/keyless SEC EDGAR lookups for public-company filings.

Resolves a ticker or company name via the SEC company tickers index, then fetches
recent submissions (preferring 10-K / 10-Q / 8-K) and optionally a truncated
primary-document excerpt. No API key. Injected behind ``SecEdgarProvider`` so
tests pass a fake and the toolbox can drop the tool when disabled.

SEC requires a descriptive User-Agent that includes a contact email on every
request (see ``Settings.sec_edgar_user_agent`` / ``SEC_EDGAR_USER_AGENT``).
Prefer ``AppName/version email@domain`` (SEC sample style). Avoid embedding
``github.com`` — SEC's edge often returns 403 for those User-Agents.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx
import yaml

from gtm_research_agent.core.config import Settings
from gtm_research_agent.core.logging import get_logger

logger = get_logger(__name__)

_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_ARCHIVE_URL = (
    "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession}/{document}"
)

_PREFERRED_FORMS = ("10-K", "10-Q", "8-K")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_TICKER_KEY_RE = re.compile(
    r"^(stock[_\s-]?ticker|ticker|symbol|trading[_\s-]?symbol)$",
    re.IGNORECASE,
)
_NESTED_TICKER_KEYS = ("stock", "publicly_traded", "public_company", "market_data")


@dataclass(frozen=True)
class SecFiling:
    form: str
    filed_at: str
    accession: str
    url: str


@dataclass(frozen=True)
class SecEdgarResult:
    status: str  # ok | not_found | error
    query: str
    cik: str | None = None
    ticker: str | None = None
    company_name: str | None = None
    filings: list[SecFiling] = field(default_factory=list)
    excerpt: str | None = None
    error: str | None = None


@runtime_checkable
class SecEdgarProvider(Protocol):
    def lookup(
        self,
        query: str,
        *,
        max_filings: int = 3,
        forms: list[str] | None = None,
    ) -> SecEdgarResult: ...


class HttpSecEdgarProvider:
    """Resolve a public company via SEC tickers + submissions APIs."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self._timeout = settings.http_timeout_seconds
        self._user_agent = settings.sec_edgar_user_agent
        self._max_filings_default = settings.sec_edgar_max_filings
        self._excerpt_chars = settings.sec_edgar_excerpt_chars
        self._client = client
        self._tickers_cache: list[dict[str, Any]] | None = None
        self._ticker_index_cache: dict[str, str] | None = None

    def known_ticker_index(self) -> dict[str, str]:
        """Lowercase ticker → uppercase ticker from the SEC company tickers index."""
        if self._ticker_index_cache is not None:
            return self._ticker_index_cache

        if self._client is not None:
            entries = self._load_tickers(self._client)
        else:
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=True,
                headers=self._headers(),
            ) as client:
                entries = self._load_tickers(client)

        index: dict[str, str] = {}
        for entry in entries:
            symbol = str(entry.get("ticker") or "").strip()
            if symbol:
                index[symbol.lower()] = symbol.upper()
        self._ticker_index_cache = index
        return index

    def lookup(
        self,
        query: str,
        *,
        max_filings: int = 3,
        forms: list[str] | None = None,
    ) -> SecEdgarResult:
        query = query.strip()
        if not query:
            return SecEdgarResult(
                status="error",
                query=query,
                error="query is required",
            )

        limit = max(1, max_filings if max_filings > 0 else self._max_filings_default)

        try:
            if self._client is not None:
                return self._lookup_with(self._client, query, limit, forms)
            with httpx.Client(
                timeout=self._timeout,
                follow_redirects=True,
                headers=self._headers(),
            ) as client:
                return self._lookup_with(client, query, limit, forms)
        except Exception as exc:  # noqa: BLE001 - never raise into the agent loop
            logger.info(
                "sec edgar lookup failed",
                extra={
                    "event": "sec_edgar_lookup",
                    "query": query,
                    "status": "error",
                    "error": str(exc),
                },
            )
            return SecEdgarResult(
                status="error",
                query=query,
                error=f"sec edgar lookup failed: {exc}",
            )

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": self._user_agent,
            "Accept-Encoding": "gzip, deflate",
        }

    def _get(self, client: httpx.Client, url: str) -> httpx.Response:
        # Always attach SEC-required UA, including when an injected client has none.
        response = client.get(url, headers=self._headers())
        if response.status_code == 403:
            hint = (
                "SEC EDGAR returned 403 Forbidden. SEC requires a descriptive "
                "User-Agent that includes a contact email "
                "(set SEC_EDGAR_USER_AGENT, e.g. 'AppName/1.0 you@example.com')."
            )
            logger.warning(
                hint,
                extra={"event": "sec_edgar_forbidden", "url": url},
            )
            raise httpx.HTTPStatusError(
                hint,
                request=response.request,
                response=response,
            )
        return response

    def _lookup_with(
        self,
        client: httpx.Client,
        query: str,
        max_filings: int,
        forms: list[str] | None,
    ) -> SecEdgarResult:
        company = self._resolve_company(client, query)
        if company is None:
            logger.info(
                "sec edgar not found",
                extra={
                    "event": "sec_edgar_lookup",
                    "query": query,
                    "status": "not_found",
                },
            )
            return SecEdgarResult(status="not_found", query=query)

        cik_int = int(company["cik_str"])
        cik = f"{cik_int:010d}"
        ticker = str(company.get("ticker") or "")
        title = str(company.get("title") or "")

        filings = self._fetch_filings(
            client, cik_int, cik, max_filings, form_prefixes=forms
        )
        excerpt = self._fetch_excerpt(client, filings)

        logger.info(
            "sec edgar lookup",
            extra={
                "event": "sec_edgar_lookup",
                "query": query,
                "status": "ok",
                "result_count": len(filings),
            },
        )
        return SecEdgarResult(
            status="ok",
            query=query,
            cik=cik,
            ticker=ticker,
            company_name=title,
            filings=filings,
            excerpt=excerpt,
        )

    def _resolve_company(
        self, client: httpx.Client, query: str
    ) -> dict[str, Any] | None:
        entries = self._load_tickers(client)
        needle = query.strip().lower()

        for entry in entries:
            if str(entry.get("ticker") or "").lower() == needle:
                return entry

        # Name/title contains match — prefer shortest title (best/tightest match).
        matches: list[dict[str, Any]] = []
        for entry in entries:
            title = str(entry.get("title") or "").lower()
            if needle in title:
                matches.append(entry)
        if not matches:
            return None
        matches.sort(key=lambda e: (len(str(e.get("title") or "")), str(e.get("title") or "")))
        return matches[0]

    def _load_tickers(self, client: httpx.Client) -> list[dict[str, Any]]:
        if self._tickers_cache is not None:
            return self._tickers_cache

        response = self._get(client, _TICKERS_URL)
        response.raise_for_status()
        data = response.json()
        entries: list[dict[str, Any]] = []
        if isinstance(data, dict):
            for value in data.values():
                if isinstance(value, dict) and "cik_str" in value:
                    entries.append(value)
        self._tickers_cache = entries
        return entries

    def _fetch_filings(
        self,
        client: httpx.Client,
        cik_int: int,
        cik: str,
        max_filings: int,
        *,
        form_prefixes: list[str] | None = None,
    ) -> list[SecFiling]:
        response = self._get(client, _SUBMISSIONS_URL.format(cik=cik))
        response.raise_for_status()
        data = response.json()
        recent = data.get("filings", {}).get("recent", {}) if isinstance(data, dict) else {}
        if not isinstance(recent, dict):
            return []

        forms = recent.get("form") or []
        dates = recent.get("filingDate") or []
        accessions = recent.get("accessionNumber") or []
        documents = recent.get("primaryDocument") or []
        if not isinstance(forms, list):
            return []

        prefixes = (
            [p.upper().strip() for p in form_prefixes if p and p.strip()]
            if form_prefixes is not None
            else None
        )

        preferred: list[SecFiling] = []
        others: list[SecFiling] = []
        filtered: list[SecFiling] = []
        for i, form_raw in enumerate(forms):
            form = str(form_raw or "").strip()
            if not form:
                continue
            accession = str(accessions[i] if i < len(accessions) else "").strip()
            document = str(documents[i] if i < len(documents) else "").strip()
            filed_at = str(dates[i] if i < len(dates) else "").strip()
            if not accession or not document:
                continue
            accession_nodashes = accession.replace("-", "")
            url = _ARCHIVE_URL.format(
                cik_int=cik_int,
                accession=accession_nodashes,
                document=document,
            )
            filing = SecFiling(
                form=form,
                filed_at=filed_at,
                accession=accession,
                url=url,
            )
            if prefixes is not None:
                if _form_matches_prefixes(form, prefixes):
                    filtered.append(filing)
                continue
            if _is_preferred_form(form):
                preferred.append(filing)
            else:
                others.append(filing)

        if prefixes is not None:
            return filtered[:max_filings]
        return (preferred + others)[:max_filings]

    def _fetch_excerpt(
        self, client: httpx.Client, filings: list[SecFiling]
    ) -> str | None:
        if not filings or self._excerpt_chars <= 0:
            return None

        # Prefer latest 10-K (or amended), else latest 10-Q, else first filing.
        target = next(
            (f for f in filings if f.form.upper().startswith("10-K")),
            None,
        )
        if target is None:
            target = next(
                (f for f in filings if f.form.upper().startswith("10-Q")),
                filings[0],
            )
        try:
            response = self._get(client, target.url)
            if response.status_code != 200:
                return None
            text = _strip_html(response.text)
            if not text:
                return None
            if len(text) > self._excerpt_chars:
                return text[: self._excerpt_chars]
            return text
        except Exception:  # noqa: BLE001 - excerpt is optional
            return None


def build_sec_edgar_provider(settings: Settings) -> SecEdgarProvider | None:
    if not settings.enable_sec_edgar:
        return None
    return HttpSecEdgarProvider(settings)


def company_name_for_seed_domain(
    seed_url: str | None,
    *,
    settings: Settings,
    sec_edgar_provider: SecEdgarProvider | None = None,
    ticker: str | None = None,
    clay_ticker: str | None = None,
) -> str | None:
    """Resolve an official SEC company name using the same ticker path as pre-enrichment.

    At Notion export time Clay payload is usually unavailable; pass ``ticker`` /
    ``clay_ticker`` when persisted from analysis, otherwise ``config/domain_tickers.yaml``
    is the primary auto source.
    """
    if not seed_url or not seed_url.strip():
        return None

    from gtm_research_agent.services.analysis.pre_enrichment import domain_from_seed_url

    domain = domain_from_seed_url(seed_url)
    if not domain:
        return None

    ticker = resolve_sec_ticker(
        domain,
        ticker=ticker,
        domain_tickers=load_domain_tickers(settings.domain_tickers_file),
        clay_ticker=clay_ticker,
    )
    if not ticker:
        return None

    provider = sec_edgar_provider or build_sec_edgar_provider(settings)
    if provider is None:
        return None

    result = provider.lookup(ticker, max_filings=1)
    if result.status == "ok" and result.company_name and result.company_name.strip():
        return result.company_name.strip()
    return None


def normalize_domain_host(domain: str) -> str:
    """Normalize a domain or hostname for map lookups (lowercase, strip www)."""
    return domain.strip().lower().removeprefix("www.")


def load_domain_tickers(path: Path | str) -> dict[str, str]:
    """Load domain → ticker map from YAML (keys normalized, values uppercased)."""
    config_path = Path(path)
    if not config_path.is_file():
        return {}

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Invalid domain tickers config: expected mapping in {config_path}")

    mapping: dict[str, str] = {}
    for key, value in raw.items():
        host = normalize_domain_host(str(key))
        ticker = str(value or "").strip().upper()
        if host and ticker:
            mapping[host] = ticker
    return mapping


def resolve_sec_ticker(
    domain: str,
    *,
    ticker: str | None = None,
    domain_tickers: dict[str, str] | None = None,
    clay_ticker: str | None = None,
) -> str | None:
    """Resolve a SEC ticker deterministically for pre-enrichment.

    Resolution order (no fuzzy company-name or domain-label guessing):
    1. Explicit ``ticker`` from the analyze request (normalized uppercase).
    2. ``domain_tickers`` map lookup (host normalized, www stripped).
    3. Optional ``clay_ticker`` when clearly present in Clay enrichment data.
    4. Otherwise ``None`` (private company, missing Clay ticker, or unmapped domain).
    """
    explicit = (ticker or "").strip().upper()
    if explicit:
        return explicit

    host = normalize_domain_host(domain)
    if host and domain_tickers:
        mapped = domain_tickers.get(host)
        if mapped:
            return mapped.upper()

    clay = (clay_ticker or "").strip().upper()
    if clay:
        return clay

    return None


def _normalize_ticker_value(value: Any) -> str | None:
    """Normalize a raw ticker string from Clay (handles exchange prefixes/suffixes)."""
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if ":" in raw:
        _, raw = raw.rsplit(":", 1)
        raw = raw.strip()
    raw = re.sub(r"\s*\([^)]*\)\s*$", "", raw).strip()
    if not raw or len(raw) > 10:
        return None
    return raw.upper()


def ticker_from_clay_data(data: Any) -> str | None:
    """Extract a ticker symbol from Clay company enrichment data.

    Handles common Clay field names/shapes: flat keys (``ticker``, ``stock_ticker``,
    ``symbol``), exchange-prefixed values (``NASDAQ:AAPL``), and nested objects.
    """
    if not isinstance(data, dict):
        return None

    for key, value in data.items():
        if isinstance(key, str) and _TICKER_KEY_RE.match(key.strip()):
            ticker = _normalize_ticker_value(value)
            if ticker:
                return ticker

    for nested_key in _NESTED_TICKER_KEYS:
        nested = data.get(nested_key)
        if isinstance(nested, dict):
            ticker = ticker_from_clay_data(nested)
            if ticker:
                return ticker

    return None


def sec_query_candidates_from_domain(domain: str) -> list[str]:
    """Build SEC lookup queries from a registrable domain (www already stripped).

    Used by the interactive ``lookup_sec_filings`` agent tool for company-name
    style queries — **not** for deterministic pre-enrichment ticker resolution.

    Example: ``disney.com`` → ``["disney", "disney.com"]``.
    """
    domain = domain.strip().lower()
    if not domain:
        return []
    label = domain.split(".", 1)[0].strip()
    candidates: list[str] = []
    for candidate in (label, domain):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return candidates


def _is_preferred_form(form: str) -> bool:
    upper = form.upper().strip()
    for preferred in _PREFERRED_FORMS:
        if upper == preferred or upper.startswith(f"{preferred}/"):
            return True
    return False


def _form_matches_prefixes(form: str, prefixes: list[str]) -> bool:
    upper = form.upper().strip()
    return any(upper == p or upper.startswith(p) for p in prefixes)


def _strip_html(raw: str) -> str:
    # Rough tag strip for HTML filings; plain-text filings pass through mostly intact.
    without_tags = _TAG_RE.sub(" ", raw)
    return _WS_RE.sub(" ", without_tags).strip()


def sec_result_to_dict(result: SecEdgarResult) -> dict[str, Any]:
    return {
        "status": result.status,
        "query": result.query,
        "cik": result.cik,
        "ticker": result.ticker,
        "company_name": result.company_name,
        "filings": [
            {
                "form": f.form,
                "filed_at": f.filed_at,
                "accession": f.accession,
                "url": f.url,
            }
            for f in result.filings
        ],
        "excerpt": result.excerpt,
        "error": result.error,
    }
