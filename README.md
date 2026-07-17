# GTM Research Agent

A FastAPI service that crawls company websites, builds a **prioritized site index**, and runs **LLM analysis** for GTM research. Sprint 1 added single-page crawl; Sprint 2 added multi-page discovery; Sprint 3 added priority scoring, SQLite persistence, and async crawl jobs; Sprint 4 adds structured company analysis from stored crawl data — no re-crawl required.

## What it does

### Single-page crawl — `POST /research/crawl` (sync)

Send a company URL and receive homepage metadata immediately:

- HTTP status and final URL (after redirects)
- Page title
- Extracted text preview and total text length
- Fetch timestamp

### Prioritized site crawl — `POST /research/crawl/site` (async job)

Submit a company URL and get a **job ID** back instantly. Poll for status until the crawl completes.

Sprint 3 crawls high-signal GTM pages first (pricing, about, product) under a page budget — not random link order. Results are stored in SQLite with full page text.

**Discovery sources:**

1. Seed URL
2. `sitemap.xml` (when available)
3. Same-origin HTML links

**Operator-tunable strategy** lives in `config/crawl_priorities.yaml` (weights, excludes, English/US locale rules). Not per-request API input.

### LLM company analysis — `POST /research/analyze/{crawl_job_id}` (async job)

After a site crawl completes, submit the **crawl job ID** to generate a structured GTM research report. The analyzer reads the highest-priority stored pages (full text from SQLite) and returns:

- **Company summary** — what the company does
- **Positioning** — how they position in the market
- **ICP** — ideal customer profile
- **Pain points** — problems they solve for buyers

Requires `MODEL_API_KEY` in `.env` (Meta Muse Spark via Meta Model API). Prompt strategy is tunable in `config/analysis_prompt.yaml`.

## Requirements

- Python 3.14+
- [uv](https://github.com/astral-sh/uv) (recommended)
- Meta Model API key from [dev.meta.ai](https://dev.meta.ai) (for analysis endpoints only; OpenAI also supported)

## Setup

```bash
git clone https://github.com/michaeljensen22/gtm-research-agent.git
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env
```

Add your Meta Model API key to `.env`:

```
LLM_PROVIDER=meta
MODEL_API_KEY=your-key-from-dev.meta.ai
```

Get a key at [dev.meta.ai](https://dev.meta.ai) — new accounts receive $20 in free credits.

To use OpenAI instead, set `LLM_PROVIDER=openai` and `OPENAI_API_KEY=sk-...`.

On first startup the app creates `data/gtm_research.db` automatically.

**Learning guide:** After you run crawl → analyze once, read [docs/GTM_RESEARCH_WORKFLOW_GUIDE.md](docs/GTM_RESEARCH_WORKFLOW_GUIDE.md) for a step-by-step walkthrough, architecture diagrams, and interview framing.

## Run the server

Use **two terminals**: one for the server, one for `curl`.

**Terminal 1 — start the server:**

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

Wait for:

```
INFO:     Application startup complete.
```

**Terminal 2 — submit and poll crawls/analysis** (examples below).

Interactive API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/research/crawl` | Crawl a single page (sync, returns 200) |
| `POST` | `/research/crawl/site` | Start a prioritized site crawl job (async, returns 202) |
| `GET` | `/research/crawl/site/{job_id}` | Poll crawl job status and results |
| `POST` | `/research/analyze/{crawl_job_id}` | Start LLM analysis on a completed crawl (async, returns 202) |
| `GET` | `/research/analyze/{job_id}` | Poll analysis job status and report |

## Example: single-page crawl

```bash
curl -sS -X POST http://localhost:8000/research/crawl \
  -H "Content-Type: application/json" \
  -d '{"url": "https://stripe.com"}' \
  | python3 -m json.tool
```

## Example: site crawl job (submit + poll)

### Step 1 — Submit job (returns immediately)

```bash
curl -sS -X POST http://localhost:8000/research/crawl/site \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_pages": 10}' \
  | python3 -m json.tool
```

Example response (`202 Accepted`):

```json
{
  "job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "status": "queued",
  "seed_url": "https://example.com/"
}
```

`max_pages` and `max_depth` are optional. Defaults: `10` pages, depth `2`. `max_pages` is capped by `MAX_PAGES_LIMIT`.

### Step 2 — Poll until complete

```bash
curl -sS "http://localhost:8000/research/crawl/site/{job_id}" \
  | python3 -m json.tool
```

While running:

```json
{
  "job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "status": "running",
  "seed_url": "https://example.com/",
  "max_pages": 10,
  "pages_crawled": 0
}
```

When complete:

```json
{
  "job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "status": "complete",
  "seed_url": "https://example.com/",
  "max_pages": 10,
  "pages_crawled": 10,
  "stopped_reason": "page_budget_reached",
  "stats": {
    "pages_crawled": 10,
    "pages_discovered": 42,
    "pages_skipped_robots": 2,
    "pages_skipped_excluded": 5,
    "pages_skipped_duplicate": 8,
    "fetch_errors": 1
  },
  "pages": [
    {
      "url": "https://example.com/pricing",
      "final_url": "https://example.com/pricing",
      "status_code": 200,
      "title": "Pricing",
      "text_preview": "Simple pricing for...",
      "text_length": 3200,
      "priority_score": 95,
      "depth": 1,
      "fetched_at": "2026-07-10T22:00:00Z"
    }
  ],
  "completed_at": "2026-07-10T22:00:15Z"
}
```

`stopped_reason` values:

| Value | Meaning |
|---|---|
| `page_budget_reached` | Hit `max_pages` but more URLs were queued |
| `queue_exhausted` | No more crawlable URLs to fetch |

### Full text (optional)

Poll responses return `text_preview` by default. Full extracted text is stored in SQLite and available on request:

```bash
curl -sS "http://localhost:8000/research/crawl/site/{job_id}?include_full_text=true" \
  | python3 -m json.tool
```

Each page then includes a `text` field with the full body (can be large).

## Example: LLM analysis (submit + poll)

Analysis requires a **completed** crawl job. Use the `job_id` from the crawl step above.

### Step 1 — Submit analysis job

```bash
curl -sS -X POST "http://localhost:8000/research/analyze/{crawl_job_id}" \
  | python3 -m json.tool
```

Example response (`202 Accepted`):

```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "status": "queued",
  "crawl_job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190"
}
```

### Step 2 — Poll until complete

```bash
curl -sS "http://localhost:8000/research/analyze/{job_id}" \
  | python3 -m json.tool
```

When complete:

```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "status": "complete",
  "crawl_job_id": "69014e78-09f5-4c2b-87c3-e3a27403e190",
  "report": {
    "company_summary": "Acme Corp builds workflow automation for revenue teams.",
    "positioning": "The fastest way for RevOps to automate GTM workflows.",
    "icp": "Mid-market B2B SaaS companies with dedicated RevOps or sales ops teams.",
    "pain_points": [
      "Manual account research slows outbound",
      "Disconnected tools between marketing and sales"
    ]
  },
  "model": "muse-spark-1.1",
  "page_count": 8,
  "completed_at": "2026-07-16T22:00:30Z"
}
```

The analyzer selects up to `LLM_MAX_PAGES_FOR_ANALYSIS` pages by priority score (pricing, about, product first).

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

Edit `config/analysis_prompt.yaml` to change system instructions and the user prompt template. The template must include `{seed_url}` and `{pages_content}` placeholders.

Point to a different file via `ANALYSIS_PROMPT_FILE` in `.env`.

## Error responses

| Status | When | Response fields |
|---|---|---|
| `422` | Invalid URL or bad request body | `detail` |
| `403` | Seed URL blocked by `robots.txt` | `detail`, `url` |
| `404` | Crawl or analysis job ID not found | `detail`, `job_id` |
| `409` | Analysis requested before crawl completes | `detail`, `job_id`, `status` |
| `413` | Page exceeds size limit | `detail`, `url`, `size_bytes` (single-page crawl) |
| `502` | Could not reach the site or LLM provider error | `detail`, `url` (single-page crawl) |
| `503` | LLM API key not configured (`MODEL_API_KEY` or `OPENAI_API_KEY`) | `detail` |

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
| `analysis_job_queued` | Analysis POST accepted |
| `analysis_job_started` | Analysis background runner begins |
| `analysis_job_completed` | Analysis finished successfully |
| `analysis_job_failed` | Analysis crashed (LLM error, no pages, etc.) |
| `llm_completion_succeeded` | LLM provider returned a response |

Set `LOG_LEVEL=DEBUG` in `.env` for more detail.

## Run tests

```bash
uv run pytest
```

## Project structure

```
config/
├── crawl_priorities.yaml       # Operator-tunable URL weights and excludes
└── analysis_prompt.yaml        # LLM prompt template for GTM analysis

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
│   └── repository.py           # crawl_jobs, crawled_pages, analysis_jobs
├── models/
│   ├── analysis.py             # AnalysisReport domain schema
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
    │   ├── page_selector.py      # Top-N pages by priority score
    │   └── analyzer.py           # Prompt build + LLM call + JSON parse
    ├── llm/
    │   └── client.py             # LLM provider wrapper (Meta / OpenAI)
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
| `MAX_PAGES_DEFAULT` | `10` | Default page limit for site crawls |
| `MAX_PAGES_LIMIT` | `50` | Hard cap on pages per site crawl |
| `MAX_DEPTH_DEFAULT` | `2` | Default link depth from seed URL |
| `RESPECT_ROBOTS_TXT` | `true` | Whether to check robots.txt before fetching |
| `CRAWL_PRIORITIES_FILE` | `config/crawl_priorities.yaml` | Path to crawl strategy config |
| `DATABASE_PATH` | `data/gtm_research.db` | SQLite database file path |
| `LLM_PROVIDER` | `meta` | LLM backend: `meta` (Muse Spark) or `openai` |
| `MODEL_API_KEY` | *(empty)* | Meta Model API key — required when `LLM_PROVIDER=meta` |
| `META_MODEL_API_BASE_URL` | `https://api.meta.ai/v1` | Meta Model API base URL |
| `OPENAI_API_KEY` | *(empty)* | Required when `LLM_PROVIDER=openai` |
| `LLM_MODEL` | `muse-spark-1.1` | Model ID for the configured provider |
| `LLM_TIMEOUT_SECONDS` | `60.0` | Timeout for LLM requests |
| `LLM_MAX_PAGES_FOR_ANALYSIS` | `10` | Max crawl pages sent to the LLM |
| `ANALYSIS_PROMPT_FILE` | `config/analysis_prompt.yaml` | Path to analysis prompt template |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Architecture

Dependencies flow inward: `api/` → `services/` + `db/` → external HTTP / LLM APIs.

```
Crawl:   POST /crawl/site  →  crawl_job_runner  →  site_crawler  →  SQLite
Analyze: POST /analyze/{crawl_job_id}  →  analysis_job_runner  →  page_selector + analyzer  →  SQLite
```

- **Routes** validate input, create jobs, schedule background work, map results to responses
- **Job runners** orchestrate lifecycle in SQLite (`queued` → `running` → `complete`/`failed`)
- **Page selector** picks highest-priority stored pages — no re-crawl for analysis
- **Analyzer** builds prompts from YAML template, calls the configured LLM, parses structured JSON
- **Repository** isolates SQL from HTTP and business logic
- **Domain exceptions** are translated to HTTP at the app boundary

**Tradeoff:** `BackgroundTasks` runs in-process — jobs are lost on server restart. Fine for portfolio/dev; upgrade to Celery/Redis for production multi-worker deploys.

## What's next

Intentionally deferred: transcript analysis, outbound messaging generation, Postgres, distributed task queues, agentic tool-calling loops.
