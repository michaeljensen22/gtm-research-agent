# GTM Research Agent

[![Tests](https://github.com/michaeljensen22/gtm-research-agent/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/michaeljensen22/gtm-research-agent/actions/workflows/test.yml)

A local-first FastAPI service that turns a company URL into an evidence-backed GTM account brief. It prioritizes high-signal pages, lets a bounded tool-using LLM investigate the crawl plus public sources, and can qualify the account against a reusable ICP.

Technically, the project combines asynchronous job orchestration, a configurable priority crawler, SQLite persistence, provider-agnostic LLM tool use, deterministic SEC enrichment, and optional Clay and Notion integrations. See the checked-in [Disney → Cursor sample deliverable](docs/examples/disney-cursor-report.md).

> **Local use only:** the API is unauthenticated. Do not expose it to the public internet or deploy it as-is.

## Quickstart

```bash
git clone https://github.com/michaeljensen22/gtm-research-agent.git
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env
uv run uvicorn gtm_research_agent.main:app --reload
```

In another terminal, run the end-to-end Disney demo after adding an LLM key to `.env`:

```bash
uv run python scripts/demo.py
# Crawl without an LLM key:
uv run python scripts/demo.py --crawl-only
```

The script polls state changes and writes the completed report to `disney-report.md`. Use `--help` for URL, ticker, ICP, polling, timeout, and output options.

### Privacy, data flow, and cost

- SQLite stores full crawled page text, generated reports, ICP profiles, and prospect/person data locally under `data/`.
- The configured LLM provider receives research context needed to produce the report.
- Clay and Notion receive relevant company, person, or report data only when those optional integrations are enabled and invoked.
- Agentic analysis can make multiple model calls and cost more than single-shot analysis; hard iteration and enrichment limits bound each run.

## What it does

### Single-page crawl — `POST /research/crawl` (sync)

Send a company URL and receive homepage metadata immediately:

- HTTP status and final URL (after redirects)
- Page title
- Extracted text preview and total text length
- Fetch timestamp

### Prioritized site crawl — `POST /research/crawl/site` (async job)

Submit a company URL and get a **job ID** back instantly. Poll for status until the crawl completes.

The crawler visits high-signal GTM pages first (pricing, about, product) under a page budget — not random link order. Results are stored in SQLite with full page text.

**Discovery sources:**

1. Seed URL
2. `sitemap.xml` (when available)
3. Same-origin HTML links

**Operator-tunable strategy** lives in `config/crawl_priorities.yaml` (weights, excludes, English/US locale rules). Not per-request API input.

**Signal quality:** extraction keeps only main content (drops `nav`/`header`/`footer`/`aside`/`form` boilerplate), URL normalization strips tracking params (`utm_*`, `gclid`, `icid`, …) so tracking variants collapse to one page, a per-path-prefix cap (`MAX_URLS_PER_PATH_PREFIX`) stops a single large directory from eating the budget, and near-empty pages are dropped before analysis (`MIN_PAGE_TEXT_LENGTH`).

### Agentic LLM analysis — `POST /research/analyze/{crawl_job_id}` (async job)

After a site crawl completes, submit the **crawl job ID** to generate a structured GTM research report:

- **Company summary** — what the company does
- **Positioning** — how they position in the market
- **ICP** — ideal customer profile
- **Pain points** — problems they solve for buyers

**How it works (agentic mode, default):** instead of pre-selecting pages and summarizing in one call, the model is given tools and drives its own investigation. **Crawling is now one research tool among several** — the crawl index tools sit alongside free, keyless external-research tools so the agent can gather evidence that isn't on the target's crawlable page tree (a common gap for large / well-known accounts):

| Tool | What it does |
|---|---|
| `list_pages` | See every crawled page (URL, title, priority score, length) |
| `read_page` | Read the full text of one crawled page on demand |
| `search_pages` | Find crawled pages mentioning a term (e.g. "pricing", "SOC 2") |
| `web_search` | Search the open web via DuckDuckGo (keyless) to discover external URLs — news, careers, third-party write-ups. Returns `{title, url, snippet}` results |
| `fetch_url` | Fetch one specific web URL on demand and return its extracted title + main text (reuses the crawler's HTTP fetch, extractor, and robots.txt checker) |
| `list_job_openings` | Free public job-board lookup (Ashby / Greenhouse / Lever). Returns hiring signal for a domain-derived slug |
| `lookup_sec_filings` | Free SEC EDGAR lookup for **public companies** (ticker or name → recent 10-K / 10-Q / 8-K + optional excerpt). Returns `not_found` for private/unknown |
| `clay_enrich` | OPTIONAL, **paid**, off by default. Enrich a company via the [Clay](https://clay.com) CLI (firmographics, headcount, tech stack, funding, contacts) for signal not on the website. Returns `{domain, status, data, credits_used, error}`. Only offered when enabled **and** a routine id is configured (`clay login` session required) |
| `clay_find_people` / `clay_enrich_person` | OPTIONAL paid Clay people tools (gated by `CLAY_FIND_PEOPLE_ROUTINE_ID` / `CLAY_ENRICH_PERSON_ROUTINE_ID`) for outreach personas |
| `submit_report` | Finish by submitting the structured report (optional `evidence` citations; required evidence + optional `target_personas` when qualifying against an ICP) |

The model plans which pages to read (or search/fetch) for each research question, then calls `submit_report` once. When the crawl is thin or empty, the agent is instructed to lean on `web_search` + `fetch_url` to fill evidence gaps before finishing — so agentic analysis can run even when a crawl surfaced few usable pages. A hard iteration cap (`AGENTIC_MAX_ITERATIONS`) bounds cost. This leverages Meta Muse Spark's agentic tool-use strengths.

`web_search` and `fetch_url` are feature-flagged via `ENABLE_WEB_SEARCH` / `ENABLE_FETCH_URL` (both default ON). `list_job_openings` is gated by `ENABLE_JOB_BOARDS` (default ON). `lookup_sec_filings` is gated by `ENABLE_SEC_EDGAR` (default ON). When disabled, the tool is simply not offered to the agent. They use **free/open, keyless** sources only — no paid data vendors. All are available in agentic mode only.

When `ENABLE_PRE_ENRICHMENT=true` (default), the runner gathers Clay company enrichment (if configured) and a job-board lookup **before** the agentic loop and injects a "Pre-gathered context" block into the kickoff user message so the agent starts with firmographics/hiring signal. When `ENABLE_SEC_EDGAR=true` (default), analysis also **pre-fetches** the latest 10-K/10-Q for public companies into that kickoff block. SEC tickers are resolved deterministically — no domain-label guessing — in this order: optional `"ticker"` on the analyze request, `config/domain_tickers.yaml`, then Clay company enrichment (when `ENABLE_CLAY_ENRICH` + `CLAY_ENRICH_ROUTINE_ID` are set; Clay runs for SEC even if `ENABLE_PRE_ENRICHMENT=false`). If no ticker resolves, SEC pre-fetch is skipped with `status: skipped` / `reason: no_ticker_resolved` (typical for private companies). `lookup_sec_filings` remains available for follow-ups (prefer tickers).

#### Optional paid enrichment — `clay_enrich` (off by default)

For firmographics/headcount/tech-stack/funding that aren't published on a company's website, the agent can optionally enrich a company via **[Clay](https://clay.com)**, a paid GTM data platform. Unlike `web_search`/`fetch_url`, this is a **paid capability and is disabled by default**.

- **CLI-backed** via `ClayCliEnrichmentProvider` behind the `ClayEnrichmentProvider` protocol (`services/analysis/clay_enrich.py`). Shells out to the `clay` CLI as a subprocess (list argv, never `shell=True`). Auth is an existing browser-OAuth session from `clay login` — **no API key**. Pre-flight credit check against `CLAY_ENRICH_MAX_CREDITS_PER_RUN`. Categorical CLI exit codes map to clean errors.
- **Gating.** Offered only when `ENABLE_CLAY_ENRICH=true` **and** `CLAY_ENRICH_ROUTINE_ID` is set.
- **Guardrails.** Wall-clock (`CLAY_ENRICH_TIMEOUT_SECONDS`) and poll (`CLAY_ENRICH_MAX_POLLS`) caps bound the async cycle; on timeout the tool returns `status: "timeout"`. Expected failures never raise into the agent loop.

**Enable:**

1. Install the `clay` CLI and sign in: `clay login`.
2. Find a company-enrichment routine and inspect its input schema + cost:

```bash
clay routines list
clay routines get <routine-id>     # shows input schema + estimatedCreditCost
```

3. In `.env`, set `ENABLE_CLAY_ENRICH=true`, `CLAY_ENRICH_ROUTINE_ID=<routine-id>`, and (if needed) `CLAY_ENRICH_INPUT_KEY` to match the routine's input schema (managed **Enrich Company** uses `Company Identifier`). Restart the server.

When enable/routine requirements aren't met, `clay_enrich` is simply not offered.

The exact enrichment output schema is **workspace-dependent** (whatever the chosen routine returns).

### Notion export — `POST /research/analyze/{job_id}/notion`

Publish a completed analysis markdown brief into a Notion database (explicit call; not auto-exported).

1. Create an [internal integration](https://www.notion.so/my-integrations) and copy the secret → `NOTION_API_TOKEN` (alias: `NOTION_TOKEN`).
2. Create or open a database. It must have a **Title** property (Notion often names this `Name` — override with `NOTION_TITLE_PROPERTY` if yours differs).
3. Share the database with the integration (**⋯ → Connect to…** / invite the integration).
4. Copy the database ID from the URL (`notion.so/{workspace}/{database_id}?v=…`) → `NOTION_DATABASE_ID`.
5. Set `ENABLE_NOTION_EXPORT=true` and restart the server.

Optional: if the database has a URL property, set `NOTION_URL_PROPERTY` to that property's name to store the account seed URL.

```bash
curl -sS -X POST "http://localhost:8000/research/analyze/{job_id}/notion" \
  | python3 -m json.tool
```

Set `ANALYSIS_MODE=single_shot` for top-N-page analysis in one call. Single-shot uses crawled pages only.

Requires `MODEL_API_KEY` in `.env` (Meta Muse Spark via Meta Model API). Prompt strategy is tunable in `config/agentic_analysis_prompt.yaml` (agentic) and `config/analysis_prompt.yaml` (single-shot).

### ICP profiles + account qualification — `POST /research/icp-profiles`

By default the report is generalized ("describe this company"). Define a reusable **ICP profile** (who you sell, who you sell to) and pass its `icp_profile_id` when you analyze, and the agent instead **qualifies the account for that seller**. The report gains a `qualification` block:

- **fit_rating** — `strong` / `moderate` / `weak`
- **fit_rationale** — why, grounded in the crawled evidence
- **matched_pain_points** — the account's pains that map to what you solve
- **outreach_angles** — tailored, evidence-backed hooks to open a conversation
- **evidence** — required citations (`url` + `snippet` + optional `claim`) grounding the fit judgment
- **target_personas** — optional named people at the account (from Clay people tools or other sources)

Reports also carry a top-level **evidence** array (optional in generalized analysis; required under ICP qualification).

Profiles are stored in SQLite and managed via CRUD endpoints. Qualification works in both agentic (default) and single-shot modes; prompts are tunable in `config/agentic_qualification_prompt.yaml` and `config/qualification_prompt.yaml`. Omit `icp_profile_id` and you get the generalized report exactly as before.

### Clay-first prospecting — `POST /research/prospect` (async job)

Separate from deep research: company URL/domain + **required** `icp_profile_id` → light ICP fit skim + Clay `find_people` (optional top-N `enrich_person`) → JSON / markdown / Notion. Needs `CLAY_FIND_PEOPLE_ROUTINE_ID` and `clay login`. See **Usage** below for the full command sequence.

## Usage

Copy-paste path for local runs. Use **two terminals**: server in one, `curl` in the other. All examples assume `http://localhost:8000`.

### 1. Setup

```bash
git clone https://github.com/michaeljensen22/gtm-research-agent.git
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env
```

In `.env`, set at least:

```bash
LLM_PROVIDER=meta
MODEL_API_KEY=your-key-from-dev.meta.ai
```

(Or `LLM_PROVIDER=openai` + `OPENAI_API_KEY`.) Get a Meta key at [dev.meta.ai](https://dev.meta.ai).

| Optional capability | Env |
|---|---|
| Clay prospecting (`/research/prospect`) | `CLAY_FIND_PEOPLE_ROUTINE_ID` + `clay login` |
| Clay company enrich (agent tool) | `ENABLE_CLAY_ENRICH=true` + `CLAY_ENRICH_ROUTINE_ID` |
| SEC EDGAR filings (public cos) | `ENABLE_SEC_EDGAR=true` (default ON; customize `SEC_EDGAR_USER_AGENT`) |
| Notion export | `ENABLE_NOTION_EXPORT=true` + `NOTION_API_TOKEN` + `NOTION_DATABASE_ID` |

Full list: `.env.example`. On first start the app creates `data/gtm_research.db`.

### 2. Start the server

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

```bash
curl -sS http://localhost:8000/health
# → {"status":"ok"}
```

Interactive docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### 3. Create or list an ICP profile

`icp_profile_id` is the profile’s **UUID** (not a domain). Near-duplicate names are rejected (`409`).

```bash
# Create (save the "id" from the response)
curl -sS -X POST http://localhost:8000/research/icp-profiles \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "Cognition (Devin)",
    "offering": "Devin and agentic coding tools",
    "target_industries": ["Software / SaaS", "Technology"],
    "target_company_size": "Mid-market to enterprise with in-house eng",
    "target_personas": ["CTO", "VP of Engineering"],
    "pain_points_solved": ["Engineering backlog", "Large migrations"],
    "disqualifiers": ["No in-house software engineering organization"]
  }' | python3 -m json.tool

# List (reuse an existing id)
curl -sS http://localhost:8000/research/icp-profiles | python3 -m json.tool
```

Export the id for the next steps:

```bash
ICP_ID=b4fd1cc6-b257-4919-86ea-ffb8a6f2150e   # replace with yours
```

### 4a. Deep research (crawl → analyze)

```bash
# Start crawl
CRAWL=$(curl -sS -X POST http://localhost:8000/research/crawl/site \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://thewaltdisneycompany.com","max_pages":8}')
echo "$CRAWL" | python3 -m json.tool
CRAWL_ID=$(echo "$CRAWL" | python3 -c "import sys,json; print(json.load(sys.stdin)['job_id'])")

# Poll until status is complete or failed
curl -sS "http://localhost:8000/research/crawl/site/$CRAWL_ID" | python3 -m json.tool

# Analyze against your ICP (omit icp_profile_id for a generalized report).
# Optional: pass a SEC ticker for deterministic EDGAR pre-enrichment, e.g. {"ticker":"DIS"}.
AN=$(curl -sS -X POST "http://localhost:8000/research/analyze/$CRAWL_ID" \
  -H 'Content-Type: application/json' \
  -d "{\"icp_profile_id\":\"$ICP_ID\",\"ticker\":\"DIS\"}")
echo "$AN" | python3 -m json.tool
AN_ID=$(echo "$AN" | python3 -c "import sys,json; print(json.load(sys.stdin)['job_id'])")

# Poll until complete
curl -sS "http://localhost:8000/research/analyze/$AN_ID" | python3 -m json.tool

# Readable brief / optional Notion (Notion needs ENABLE_NOTION_EXPORT + token + DB id)
curl -sS "http://localhost:8000/research/analyze/$AN_ID/markdown"
# curl -sS -X POST "http://localhost:8000/research/analyze/$AN_ID/notion" | python3 -m json.tool
```

### 4b. Clay-first prospecting (people)

Requires `CLAY_FIND_PEOPLE_ROUTINE_ID`. No prior crawl needed.

```bash
JOB=$(curl -sS -X POST http://localhost:8000/research/prospect \
  -H 'Content-Type: application/json' \
  -d "{\"url\":\"https://thewaltdisneycompany.com\",\"icp_profile_id\":\"$ICP_ID\"}")
echo "$JOB" | python3 -m json.tool
JOB_ID=$(echo "$JOB" | python3 -c "import sys,json; print(json.load(sys.stdin)['job_id'])")

curl -sS "http://localhost:8000/research/prospect/$JOB_ID" | python3 -m json.tool
curl -sS "http://localhost:8000/research/prospect/$JOB_ID/markdown"
# curl -sS -X POST "http://localhost:8000/research/prospect/$JOB_ID/notion" | python3 -m json.tool
```

### 5. Optional: Docker

```bash
docker compose up --build
curl -sS http://localhost:8000/health
```

`Dockerfile` / `fly.toml` are for experimentation only. Archived hosting notes: [docs/archive/DEPLOY.md](docs/archive/DEPLOY.md).

**More detail:** [docs/GTM_RESEARCH_WORKFLOW_GUIDE.md](docs/GTM_RESEARCH_WORKFLOW_GUIDE.md)

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/research/crawl` | Crawl a single page (sync, returns 200) |
| `POST` | `/research/crawl/site` | Start a prioritized site crawl job (async, returns 202) |
| `GET` | `/research/crawl/site/{job_id}` | Poll crawl job status and results |
| `POST` | `/research/icp-profiles` | Create a reusable ICP profile (returns 201; `409` on near-duplicate name) |
| `GET` | `/research/icp-profiles` | List ICP profiles |
| `GET` | `/research/icp-profiles/{profile_id}` | Get one ICP profile |
| `DELETE` | `/research/icp-profiles/{profile_id}` | Delete an ICP profile (returns 204) |
| `POST` | `/research/analyze/{crawl_job_id}` | Start LLM analysis; optional body `{"icp_profile_id":"...","ticker":"DIS"}` (202) |
| `GET` | `/research/analyze/{job_id}` | Poll analysis status / report (`report_markdown` when complete) |
| `GET` | `/research/analyze/{job_id}/markdown` | Markdown brief |
| `POST` | `/research/analyze/{job_id}/notion` | Export brief to Notion |
| `POST` | `/research/prospect` | Clay-first prospecting: `{"url","icp_profile_id"}` (202) |
| `GET` | `/research/prospect/{job_id}` | Poll prospecting status / report |
| `GET` | `/research/prospect/{job_id}/markdown` | Prospecting markdown brief |
| `POST` | `/research/prospect/{job_id}/notion` | Export prospecting brief to Notion |

## Requirements

- Python 3.14+ and [uv](https://github.com/astral-sh/uv)
- `MODEL_API_KEY` (Meta) or `OPENAI_API_KEY` for analyze / prospect
- If an old `data/gtm_research.db` is missing new tables/columns, delete it once and restart

## Response shapes

Commands live in **Usage**. Below are typical payloads so you know what success looks like.

**Site crawl** (`202` then poll until `complete`):

```json
{
  "job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "status": "complete",
  "seed_url": "https://example.com/",
  "max_pages": 10,
  "pages_crawled": 10,
  "stopped_reason": "page_budget_reached",
  "pages": [
    {
      "url": "https://example.com/pricing",
      "title": "Pricing",
      "text_preview": "Simple pricing for...",
      "text_length": 3200,
      "priority_score": 95
    }
  ]
}
```

`stopped_reason` is usually `page_budget_reached` or `queue_exhausted`. Add `?include_full_text=true` on the poll URL for full page `text` (can be large). `max_pages` / `max_depth` are optional (defaults 10 / 2; `max_pages` capped by `MAX_PAGES_LIMIT`).

**Analysis** (complete):

```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "status": "complete",
  "crawl_job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "icp_profile_id": "b4fd1cc6-…",
  "report": {
    "company_summary": "…",
    "positioning": "…",
    "icp": "…",
    "pain_points": ["…"],
    "qualification": {
      "fit_rating": "strong",
      "fit_rationale": "…",
      "matched_pain_points": ["…"],
      "outreach_angles": ["…"]
    }
  },
  "report_markdown": "# GTM research brief\n…",
  "model": "muse-spark-1.1",
  "page_count": 8
}
```

`qualification` appears when you passed `icp_profile_id`. In agentic mode, `page_count` is pages the model actually read.

**Single-page crawl** (sync):

```bash
curl -sS -X POST http://localhost:8000/research/crawl \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://stripe.com"}' | python3 -m json.tool
```

## Tuning crawl strategy

Edit `config/crawl_priorities.yaml` — no code changes required.

```yaml
patterns:
  - pattern: "/pricing"
    weight: 95
    label: pricing

exclude_patterns:
  - "/tag/"
  - "^/(fr|de|es|...)(/|-|$)"   # skip non-English locale paths
```

- **Higher weight** = fetched earlier when page budget is limited
- **exclude_patterns** = never enqueued (tags, PDFs, locale paths, etc.)
- **English/US boost**: `/en-us`, `/en`, `/us` patterns are weighted highly

Point to a different file via `CRAWL_PRIORITIES_FILE` in `.env`.

## Tuning analysis prompts

**Agentic mode** (default): edit `config/agentic_analysis_prompt.yaml`. The system prompt describes the tools and research strategy; the user template must include `{seed_url}` and `{page_count}` placeholders. Point elsewhere via `AGENTIC_ANALYSIS_PROMPT_FILE`.

**Single-shot mode**: edit `config/analysis_prompt.yaml`. The user template must include `{seed_url}` and `{pages_content}` placeholders. Point elsewhere via `ANALYSIS_PROMPT_FILE`.

Switch modes with `ANALYSIS_MODE` (`agentic` or `single_shot`).

## Reliability

Analysis is hardened so structured reports/qualifications don't fail to parse in normal operation:

- **Structured output** — in single-shot mode the analyzer asks the provider to enforce the report JSON shape via `response_format` (JSON-schema mode), including the `qualification` object when an ICP profile is in play. If a provider ignores or rejects the param, the request is transparently retried once without it and the robust text parser (with markdown-fence stripping) takes over — so a provider that doesn't support structured output still works. Toggle with `LLM_STRUCTURED_OUTPUT`.
- **Transient retries** — timeouts, dropped connections, rate limits (429), and 5xx server errors are retried up to `LLM_MAX_RETRIES` times with linear backoff (`LLM_RETRY_BACKOFF_SECONDS × attempt`). Auth/config and bad-request errors are **not** retried. Exhausting the budget raises a clear `LLMError`.
- **Parse-repair (single-shot)** — if the model returns invalid or incomplete JSON, the specific parse error is fed back and the model is asked to re-emit valid JSON, up to `LLM_MAX_PARSE_RETRIES` times, before giving up.
- **Agentic `submit_report` validation** — empty required fields (and, in qualification mode, an invalid `fit_rating` or empty `fit_rationale`) are rejected with an actionable error so the agent self-corrects within its iteration budget; the report is only committed once valid.
- **Agentic submit-nudge** — if the model ends its turn in plain text without ever calling `submit_report`, it's sent a corrective message ("you MUST call `submit_report` now") and the loop continues, up to `AGENTIC_SUBMIT_NUDGE_RETRIES` times (default 2), logging `agentic_submit_nudge`. This budget is separate from `AGENTIC_MAX_ITERATIONS`, so a stubborn model can't loop forever. Only after the nudges are exhausted does the analysis fail with a clear "did not submit a report" error.

These behaviors are provider-agnostic (Meta Muse Spark / OpenAI) and default-on. Note: whether Meta Muse Spark honors `response_format` is provider-dependent — the graceful-degradation path guarantees correctness either way.

## Error responses

| Status | When | Response fields |
|---|---|---|
| `422` | Invalid URL or bad request body | `detail` |
| `403` | Seed URL blocked by `robots.txt` | `detail`, `url` |
| `404` | Crawl or analysis job ID not found | `detail`, `job_id` |
| `409` | Analysis requested before crawl completes | `detail`, `job_id`, `status` |
| `413` | Page exceeds size limit | `detail`, `url`, `size_bytes` (single-page crawl) |
| `502` | Could not reach the site, LLM provider error, or Notion API error | `detail`, `url` (single-page crawl) |
| `503` | LLM API key not configured, Clay find-people not configured, or Notion export not configured | `detail` |

**Job failures** return `200` on poll with `"status": "failed"` and a `detail` message — the job existed but the work crashed.

**Page fetch errors** during a site crawl do not fail the job. Check `stats.fetch_errors` in the completed result.

## Structured logging

The server emits JSON log lines to stdout. Key job lifecycle events:

| Event | When |
|---|---|
| `site_crawl_job_queued` | Crawl POST accepted |
| `crawl_job_started` | Crawl background runner begins |
| `crawl_job_completed` | Crawl finished successfully |
| `crawl_job_failed` | Crawl crashed |
| `icp_profile_created` | ICP profile created |
| `analysis_job_queued` | Analysis POST accepted (includes `icp_profile_id` when set) |
| `analysis_job_started` | Analysis background runner begins |
| `analysis_job_completed` | Analysis finished successfully |
| `analysis_job_failed` | Analysis crashed (LLM error, no pages, etc.) |
| `notion_export_completed` | Analysis brief published to Notion (includes `page_id`, `block_count`, `truncated`) |
| `agent_tool_call` | Agent invoked a tool (`list_pages`, `read_page`, etc.) |
| `web_search` | Agent ran a web search (includes `query`, `result_count`, `status`) |
| `fetch_url` | Agent fetched a specific URL (includes `url`, `status`: `ok` / `robots_disallowed` / `error`) |
| `clay_enrich` | Agent ran (or refused) a Clay enrichment (includes `domain`, `status`: `ok` / `error` / `timeout`, `credits_used`, `run_id`) |
| `agentic_submit_nudge` | Agent stopped in plain text without submitting; nudged to call `submit_report` (includes `attempt`) |
| `agentic_analysis_finished` | Agent loop ended (includes `iterations`, `tool_calls`, `stop_reason`) |
| `analysis_pages_filtered` | Near-empty pages dropped before analysis (`page_count` vs `pages_discovered`) |
| `llm_completion_succeeded` | LLM provider returned a response |
| `llm_retry` | A transient provider error is being retried (includes `attempt`) |
| `llm_parse_retry` | Single-shot JSON failed to parse; re-asking the model to repair it (includes `attempt`) |
| `llm_structured_output_unsupported` | Provider rejected `response_format`; retrying without it (text parsing) |

Per-link skip decisions (`page_skipped_robots`, `page_skipped_excluded`, `page_skipped_prefix_cap`) log at `DEBUG` to keep `INFO` quiet — the aggregate counts are rolled into the `site_crawl_completed` summary. Set `LOG_LEVEL=DEBUG` in `.env` to see each skipped URL.

## Run tests

```bash
uv run pytest
```

## Project structure

```
config/
├── crawl_priorities.yaml       # Operator-tunable URL weights and excludes
├── analysis_prompt.yaml        # Single-shot analysis prompt
├── agentic_analysis_prompt.yaml # Agentic analysis prompt (tools + strategy)
├── qualification_prompt.yaml   # Single-shot ICP qualification prompt
└── agentic_qualification_prompt.yaml # Agentic ICP qualification prompt

db/
└── schema.sql                  # SQLite table definitions

src/gtm_research_agent/
├── main.py                     # FastAPI app + DB init on startup
├── api/
│   ├── routes/
│   │   ├── health.py
│   │   └── research.py         # Crawl + analysis endpoints
│   ├── dependencies.py
│   └── mappers.py
├── core/
│   ├── config.py
│   ├── priority_config.py      # Crawl YAML strategy loader
│   ├── analysis_prompt_config.py
│   ├── exceptions.py
│   ├── error_handlers.py
│   └── logging.py
├── db/
│   └── repository.py           # crawl_jobs, crawled_pages, analysis_jobs, icp_profiles
├── models/
│   ├── analysis.py             # AnalysisReport + QualificationAssessment schema
│   ├── icp.py                  # ICPProfile domain schema
│   ├── requests.py
│   └── responses.py
└── services/
    ├── crawler/
    │   ├── fetcher.py
    │   ├── extractor.py
    │   ├── link_extractor.py
    │   ├── robots.py
    │   ├── sitemap.py
    │   ├── url_scorer.py
    │   └── site_crawler.py       # Priority-queue orchestrator
    ├── analysis/
    │   ├── page_selector.py      # Top-N pages by priority score (single-shot)
    │   ├── analyzer.py           # Single-shot prompt + LLM call + JSON parse
    │   ├── research_tools.py     # Agent toolbox: crawl + web_search/fetch_url/job boards/SEC/Clay + submit_report
    │   ├── web_search.py         # SearchProvider abstraction + keyless DuckDuckGo impl
    │   ├── url_fetcher.py        # PageFetcher abstraction; reuses crawler fetch/extract/robots
    │   ├── job_boards.py         # Public Ashby/Greenhouse/Lever job-board lookups
    │   ├── sec_edgar.py          # SEC EDGAR filings for public companies
    │   ├── clay_enrich.py        # ClayEnrichmentProvider + Clay CLI impl (optional, paid)
    │   ├── report_markdown.py    # Analysis report → human-readable markdown brief
    │   ├── icp_context.py        # Renders an ICP profile into a prompt block
    │   └── agentic_analyzer.py   # Agentic research loop → report
    ├── notion/
    │   ├── markdown_blocks.py    # Markdown → Notion block payloads
    │   └── client.py             # Notion database page export (httpx)
    ├── llm/
    │   └── client.py             # LLM provider wrapper + agentic tool loop
    └── jobs/
        ├── crawl_job_runner.py   # Async crawl lifecycle
        └── analysis_job_runner.py

tests/
├── unit/
├── integration/
└── fixtures/
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `HTTP_TIMEOUT_SECONDS` | `10.0` | Timeout for outbound HTTP requests |
| `USER_AGENT` | `GTM-Research-Agent/0.1.0` | User-Agent header (also used for robots.txt) |
| `MAX_RESPONSE_BYTES` | `5000000` | Maximum allowed response size (5 MB) |
| `MAX_REDIRECTS` | `5` | Maximum redirect hops; every destination is revalidated against the public-network URL policy |
| `MAX_PAGES_DEFAULT` | `10` | Default page limit for site crawls |
| `MAX_PAGES_LIMIT` | `50` | Hard cap on pages per site crawl |
| `MAX_DEPTH_DEFAULT` | `2` | Default link depth from seed URL |
| `RESPECT_ROBOTS_TXT` | `true` | Whether to check robots.txt before fetching |
| `CRAWL_PRIORITIES_FILE` | `config/crawl_priorities.yaml` | Path to crawl strategy config |
| `MAX_URLS_PER_PATH_PREFIX` | `20` | Cap on queued URLs per top-level path prefix (`0` = unlimited) |
| `MIN_PAGE_TEXT_LENGTH` | `200` | Drop pages with less extracted text than this before analysis |
| `DATABASE_PATH` | `data/gtm_research.db` | SQLite database file path |
| `LLM_PROVIDER` | `meta` | LLM backend: `meta` (Muse Spark) or `openai` |
| `MODEL_API_KEY` | *(empty)* | Meta Model API key — required when `LLM_PROVIDER=meta` |
| `META_MODEL_API_BASE_URL` | `https://api.meta.ai/v1` | Meta Model API base URL |
| `OPENAI_API_KEY` | *(empty)* | Required when `LLM_PROVIDER=openai` |
| `LLM_MODEL` | `muse-spark-1.1` | Model ID for the configured provider |
| `LLM_TIMEOUT_SECONDS` | `60.0` | Timeout for LLM requests |
| `LLM_MAX_PAGES_FOR_ANALYSIS` | `10` | Max crawl pages sent to the LLM (single-shot mode) |
| `ANALYSIS_PROMPT_FILE` | `config/analysis_prompt.yaml` | Single-shot analysis prompt template |
| `LLM_MAX_RETRIES` | `2` | Retries for transient LLM failures (timeouts / 5xx / rate limits) |
| `LLM_RETRY_BACKOFF_SECONDS` | `0.5` | Base backoff between retries (grows linearly: `backoff × attempt`) |
| `LLM_MAX_PARSE_RETRIES` | `1` | Single-shot re-asks to fix invalid/incomplete JSON before failing |
| `LLM_STRUCTURED_OUTPUT` | `true` | Request provider JSON-schema mode (`response_format`); degrades to text parsing if unsupported |
| `ANALYSIS_MODE` | `agentic` | `agentic` (tool-driven) or `single_shot` (top-N summary) |
| `AGENTIC_MAX_ITERATIONS` | `8` | Max tool-calling turns before the agent must stop |
| `AGENTIC_SUBMIT_NUDGE_RETRIES` | `2` | Extra turns to nudge the agent to call `submit_report` if it stops in plain text (separate budget) |
| `AGENTIC_ANALYSIS_PROMPT_FILE` | `config/agentic_analysis_prompt.yaml` | Agentic analysis prompt template |
| `AGENTIC_QUALIFICATION_PROMPT_FILE` | `config/agentic_qualification_prompt.yaml` | Agentic ICP qualification prompt template |
| `QUALIFICATION_PROMPT_FILE` | `config/qualification_prompt.yaml` | Single-shot ICP qualification prompt template |
| `ENABLE_WEB_SEARCH` | `true` | Offer the agent the `web_search` tool (DuckDuckGo, keyless); agentic mode only |
| `ENABLE_FETCH_URL` | `true` | Offer the agent the `fetch_url` tool (on-demand single-URL fetch); agentic mode only |
| `WEB_SEARCH_MAX_RESULTS` | `5` | Default number of `web_search` results (agent may request fewer; hard cap 10) |
| `ENABLE_JOB_BOARDS` | `true` | Offer `list_job_openings` (Ashby/Greenhouse/Lever); also feeds pre-enrichment; agentic mode only |
| `JOB_BOARD_MAX_JOBS` | `25` | Max openings returned by job-board lookups |
| `ENABLE_SEC_EDGAR` | `true` | Pre-fetch latest 10-K/10-Q into kickoff for public companies; also offer `lookup_sec_filings` for follow-ups; agentic mode only |
| `SEC_EDGAR_MAX_FILINGS` | `3` | Max filings returned by EDGAR lookups |
| `SEC_EDGAR_EXCERPT_CHARS` | `5000` | Max characters of primary-document excerpt |
| `SEC_EDGAR_USER_AGENT` | `GTM-Research-Agent/0.1.0 michael@callmejensen.com` | Required by SEC (`AppName email`); parenthetical UAs often get 403 |
| `ENABLE_PRE_ENRICHMENT` | `true` | Gather Clay company + job boards before the agentic loop and inject into kickoff (Clay also runs for SEC ticker resolution when configured, even if this is off) |
| `ENABLE_CLAY_ENRICH` | `false` | Offer the agent the paid `clay_enrich` tool; requires `CLAY_ENRICH_ROUTINE_ID` too; agentic mode only |
| `CLAY_CLI_PATH` | `clay` | Path to (or name of) the `clay` binary |
| `CLAY_ENRICH_ROUTINE_ID` | *(empty)* | Workspace routine used for company enrichment — REQUIRED to enable the tool; find via `clay routines list` |
| `CLAY_FIND_PEOPLE_ROUTINE_ID` | *(empty)* | Find People routine — enables `clay_find_people` / **required for `/research/prospect`** |
| `CLAY_ENRICH_PERSON_ROUTINE_ID` | *(empty)* | Optional Enrich Person routine — enables `clay_enrich_person` when set |
| `CLAY_ENRICH_ENTITY_TYPE` | `company` | Default entity type for enrichment runs (`company` / `contact`) |
| `CLAY_ENRICH_INPUT_KEY` | `Company Identifier` | Input-field name the routine expects for the company domain |
| `CLAY_ENRICH_TIMEOUT_SECONDS` | `60.0` | Wall-clock cap on the whole start+poll enrichment cycle |
| `CLAY_ENRICH_POLL_INTERVAL_SECONDS` | `2.0` | Delay between poll attempts while the async run completes |
| `CLAY_ENRICH_MAX_POLLS` | `20` | Max poll attempts before giving up (`status: "timeout"`) |
| `CLAY_ENRICH_MAX_CREDITS_PER_RUN` | `25` | Pre-flight cap: refuse a run whose `estimatedCreditCost` exceeds this |
| `PROSPECTING_PROMPT_FILE` | `config/prospecting_prompt.yaml` | Light-fit prompt for Clay-first prospecting |
| `PROSPECTING_MAX_PEOPLE_ENRICH` | `5` | Max people enriched via `clay_enrich_person` after find_people |
| `ENABLE_NOTION_EXPORT` | `false` | Enable Notion export for analyze and prospect jobs |
| `NOTION_API_TOKEN` | *(empty)* | Notion internal integration secret (alias: `NOTION_TOKEN`) |
| `NOTION_DATABASE_ID` | *(empty)* | Target database ID (share the DB with the integration) |
| `NOTION_TITLE_PROPERTY` | `Name` | Title property name on the database |
| `NOTION_URL_PROPERTY` | *(empty)* | Optional URL property name for the account seed URL |
| `NOTION_TIMEOUT_SECONDS` | `30.0` | Timeout for Notion API HTTP calls |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Architecture

Dependencies flow inward: `api/` → `services/` + `db/` → external HTTP / LLM APIs.

```
Profiles: POST /icp-profiles  →  ICPProfileRepository  →  SQLite
Crawl:    POST /crawl/site  →  crawl_job_runner  →  site_crawler  →  SQLite
Analyze:  POST /analyze/{crawl_job_id} (icp_profile_id?)  →  analysis_job_runner  →  agentic_analyzer (tool loop)  →  SQLite
                                                                                 └→  page_selector + analyzer (single_shot)
```

- **Routes** validate input, create jobs, schedule background work, map results to responses
- **Job runners** orchestrate lifecycle in SQLite (`queued` → `running` → `complete`/`failed`)
- **Research toolbox** exposes `list_pages` / `read_page` / `search_pages` over stored crawl pages, plus optional `web_search` / `fetch_url` / `list_job_openings` / `lookup_sec_filings` / Clay tools and `submit_report`; owns run state. With an ICP profile, `submit_report` additionally requires qualification fields and non-empty `evidence` citations.
- **Search provider** (`web_search.py`) is a swappable `SearchProvider` abstraction with a keyless `DuckDuckGoSearchProvider` implementation; **page fetcher** (`url_fetcher.py`) is a `PageFetcher` abstraction whose `CrawlerPageFetcher` reuses the crawler's HTTP fetch + extractor + robots checker; **job boards** (`job_boards.py`) and **SEC EDGAR** (`sec_edgar.py`) are free/keyless providers for hiring and public-company filings; **Clay enrichment** (`clay_enrich.py`) is a `ClayEnrichmentProvider` abstraction with `ClayCliEnrichmentProvider` (CLI subprocess + `clay login`). Providers are injected into the toolbox so tests use fakes and feature flags gate availability.
- **Agentic analyzer** hands the toolbox to the model and drives a bounded tool-call loop
- **LLM client** is provider-agnostic (Meta / OpenAI) and contains the generic tool loop
- **Repository** isolates SQL from HTTP and business logic
- **Domain exceptions** are translated to HTTP at the app boundary

**Tradeoffs:**
- `BackgroundTasks` runs in-process — jobs are lost on server restart. Fine for portfolio/dev; upgrade to Celery/Redis for production multi-worker deploys.
- Agentic analysis makes multiple LLM calls (one per turn), so it costs more than single-shot. The iteration cap bounds worst-case spend.

## What's next

**Shipped free/open research tools:** the toolbox already includes keyless `web_search` / `fetch_url`, public job-board lookups (`list_job_openings`), and SEC EDGAR filings (`lookup_sec_filings`) for public companies. Pre-enrichment (Clay company + job boards before the agentic loop) is also available via `ENABLE_PRE_ENRICHMENT`.

**Clay enrichment follow-ups:** the CLI-backed provider sits behind `ClayEnrichmentProvider`. People tools (`clay_find_people` / `clay_enrich_person`) and Clay-first prospecting are available when routine ids are configured.

Intentionally deferred: ICP profile updates (`PUT`), biasing the crawl itself by ICP, transcript analysis, outbound messaging generation, Postgres, distributed/durable task queues, persisting the agent's tool-call trace, and a parse-repair loop for the agentic path (agentic already self-corrects via `submit_report` validation).
