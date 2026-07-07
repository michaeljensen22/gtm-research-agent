# GTM Research Agent

A FastAPI service that crawls company websites and returns structured page metadata. Sprint 1 built single-page ingestion; Sprint 2 adds multi-page site crawling with link discovery and robots.txt support.

## What it does

### Single-page crawl — `POST /research/crawl`

Send a company URL and receive homepage metadata:

- HTTP status and final URL (after redirects)
- Page title
- Extracted text preview and total text length
- Fetch timestamp

### Multi-page site crawl — `POST /research/crawl/site`

Crawl multiple pages on the same domain using breadth-first search:

- Discovers same-origin links from each page
- Respects `robots.txt` and configurable page/depth limits
- Returns all crawled pages plus crawl statistics (skipped URLs, fetch errors)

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

## Run the server

Use one terminal for the server and a second terminal for `curl` commands.

**Terminal 1 — start the server:**

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

**Terminal 2 — send requests** (examples below).

Open interactive API docs at [http://localhost:8000/docs](http://localhost:8000/docs).

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/research/crawl` | Crawl a single page |
| `POST` | `/research/crawl/site` | Crawl multiple pages on a domain |

## Example: single-page crawl

```bash
curl -sS -X POST http://localhost:8000/research/crawl \
  -H "Content-Type: application/json" \
  -d '{"url": "https://stripe.com"}'
```

Example response:

```json
{
  "url": "https://stripe.com",
  "final_url": "https://stripe.com/",
  "status_code": 200,
  "title": "Stripe | Financial Infrastructure to Grow Your Revenue",
  "text_preview": "Stripe is a suite of APIs...",
  "text_length": 4821,
  "fetched_at": "2026-06-29T12:00:00Z"
}
```

## Example: multi-page site crawl

```bash
curl -sS -X POST http://localhost:8000/research/crawl/site \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_pages": 5, "max_depth": 1}'
```

`max_pages` and `max_depth` are optional. Defaults come from config (`10` pages, depth `2`).

Example response:

```json
{
  "seed_url": "https://example.com/",
  "pages": [
    {
      "url": "https://example.com/",
      "final_url": "https://example.com/",
      "status_code": 200,
      "title": "Example Domain",
      "text_preview": "Example Domain This domain is for use...",
      "text_length": 142,
      "depth": 0,
      "fetched_at": "2026-07-07T12:00:00Z"
    }
  ],
  "stats": {
    "pages_crawled": 1,
    "pages_skipped_robots": 0,
    "pages_skipped_duplicate": 0,
    "fetch_errors": 0
  },
  "completed_at": "2026-07-07T12:00:01Z"
}
```

## Error responses

| Status | When | Example |
|---|---|---|
| `422` | Invalid URL or bad request body | `"not-a-url"`, `max_pages: 0` |
| `403` | Seed URL blocked by `robots.txt` | Site crawl only |
| `413` | Page exceeds size limit | Single-page crawl |
| `502` | Could not reach the site | Single-page crawl |

Error bodies include a `detail` message. Domain errors also include a `url` field; `PageTooLargeError` includes `size_bytes`.

Site crawls continue when individual pages fail — check `stats.fetch_errors` in the response rather than expecting an HTTP error.

## Run tests

```bash
uv run pytest
```

## Project structure

```
src/gtm_research_agent/
├── main.py                     # FastAPI app factory
├── api/
│   ├── routes/
│   │   ├── health.py           # GET /health
│   │   └── research.py         # POST /research/crawl, /research/crawl/site
│   ├── dependencies.py         # Shared FastAPI dependencies
│   └── mappers.py              # Service results → API responses
├── core/
│   ├── config.py               # Environment-based settings
│   ├── exceptions.py           # Domain exceptions
│   ├── error_handlers.py       # Domain exceptions → HTTP responses
│   └── logging.py              # Structured JSON logging
├── models/
│   ├── requests.py             # CrawlRequest, SiteCrawlRequest
│   └── responses.py            # CrawlResponse, SiteCrawlResponse
└── services/
    └── crawler/
        ├── fetcher.py          # HTTP client wrapper
        ├── extractor.py          # HTML → structured text
        ├── link_extractor.py   # Same-origin link discovery
        ├── robots.py           # robots.txt policy checks
        └── site_crawler.py     # Multi-page BFS orchestrator

tests/
├── unit/                       # Isolated service and model tests
├── integration/                # API endpoint tests (TestClient)
└── fixtures/                   # Sample HTML and robots.txt
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `HTTP_TIMEOUT_SECONDS` | `10.0` | Timeout for outbound HTTP requests |
| `USER_AGENT` | `GTM-Research-Agent/0.1.0` | User-Agent header (also used for robots.txt checks) |
| `MAX_RESPONSE_BYTES` | `5000000` | Maximum allowed response size (5 MB) |
| `MAX_PAGES_DEFAULT` | `10` | Default page limit for site crawls |
| `MAX_PAGES_LIMIT` | `50` | Hard cap on pages per site crawl |
| `MAX_DEPTH_DEFAULT` | `2` | Default link depth from seed URL |
| `RESPECT_ROBOTS_TXT` | `true` | Whether to check robots.txt before fetching |
| `LOG_LEVEL` | `INFO` | Logging level (`DEBUG`, `INFO`, `WARNING`, etc.) |

## Architecture

Dependencies flow inward: `api/` → `services/` → external HTTP.

- **Routes** validate input, call services, map results to responses
- **Services** contain business logic with no FastAPI imports
- **Domain exceptions** (`FetchError`, `PageTooLargeError`, `RobotsDisallowedError`) are raised in services and translated to HTTP at the app boundary
- **Structured logging** emits JSON log lines for crawl lifecycle events

## What's next

Sprint 3 will add LLM-based company analysis on crawled content. Intentionally deferred: persistence, async job queues, transcript analysis, and messaging generation.
