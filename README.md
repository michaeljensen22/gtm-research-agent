# GTM Research Agent

A FastAPI service that crawls company websites and builds a **prioritized site index** for GTM research. Sprint 1 added single-page crawl; Sprint 2 added multi-page discovery; Sprint 3 adds priority scoring, SQLite persistence, and async crawl jobs.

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

## Requirements

- Python 3.14+
- [uv](https://github.com/astral-sh/uv) (recommended)

## Setup

```bash
git clone https://github.com/michaeljensen22/gtm-research-agent.git
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env   # optional — defaults work out of the box
```

On first startup the app creates `data/gtm_research.db` automatically.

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

**Terminal 2 — submit and poll crawls** (examples below).

Interactive API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/research/crawl` | Crawl a single page (sync, returns 200) |
| `POST` | `/research/crawl/site` | Start a prioritized site crawl job (async, returns 202) |
| `GET` | `/research/crawl/site/{job_id}` | Poll job status and results |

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

## Error responses

| Status | When | Response fields |
|---|---|---|
| `422` | Invalid URL or bad request body | `detail` |
| `403` | Seed URL blocked by `robots.txt` | `detail`, `url` |
| `404` | Job ID not found on poll | `detail`, `job_id` |
| `413` | Page exceeds size limit | `detail`, `url`, `size_bytes` (single-page crawl) |
| `502` | Could not reach the site | `detail`, `url` (single-page crawl) |

**Job failures** return `200` on poll with `"status": "failed"` and a `detail` message — the job existed but the crawl crashed.

**Page fetch errors** during a site crawl do not fail the job. Check `stats.fetch_errors` in the completed result.

## Structured logging

The server emits JSON log lines to stdout. Key job lifecycle events:

| Event | When |
|---|---|
| `site_crawl_job_queued` | POST accepted |
| `crawl_job_started` | Background runner begins |
| `crawl_job_completed` | Job finished successfully |
| `crawl_job_failed` | Job crashed |
| `crawl_job_lookup_missing` | Poll for unknown job ID |

Set `LOG_LEVEL=DEBUG` in `.env` for more detail.

## Run tests

```bash
uv run pytest
```

## Project structure

```
config/
└── crawl_priorities.yaml       # Operator-tunable URL weights and excludes

db/
└── schema.sql                  # SQLite table definitions

src/gtm_research_agent/
├── main.py                     # FastAPI app + DB init on startup
├── api/
│   ├── routes/
│   │   ├── health.py
│   │   └── research.py         # Crawl + job endpoints
│   ├── dependencies.py
│   └── mappers.py
├── core/
│   ├── config.py
│   ├── priority_config.py      # YAML strategy loader
│   ├── exceptions.py
│   ├── error_handlers.py
│   └── logging.py
├── db/
│   └── repository.py           # crawl_jobs + crawled_pages persistence
├── models/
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
    └── jobs/
        └── crawl_job_runner.py   # Async job lifecycle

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
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Architecture

Dependencies flow inward: `api/` → `services/` + `db/` → external HTTP.

- **Routes** validate input, create jobs, schedule background work, map results to responses
- **Job runner** orchestrates crawl lifecycle in SQLite (`queued` → `running` → `complete`/`failed`)
- **Site crawler** uses a priority queue (not BFS) driven by `crawl_priorities.yaml`
- **Repository** isolates SQL from HTTP and business logic
- **Domain exceptions** are translated to HTTP at the app boundary

**Tradeoff:** `BackgroundTasks` runs in-process — jobs are lost on server restart. Fine for portfolio/dev; upgrade to Celery/Redis for production multi-worker deploys.

## What's next

**Sprint 4: LLM analysis** — read stored pages from SQLite (by priority score), summarize company positioning, ICP, and pain points. No re-crawl required.

Intentionally deferred: transcript analysis, messaging generation, Postgres, distributed task queues.
