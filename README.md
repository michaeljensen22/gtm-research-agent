# GTM Research Agent

A FastAPI service that crawls company websites and returns structured homepage metadata. Sprint 1 delivers the data-ingestion foundation for future GTM research, LLM analysis, and messaging generation.

## What it does

Send a company URL to `POST /research/crawl` and receive:

- HTTP status and final URL (after redirects)
- Page title
- Extracted text preview and total text length
- Fetch timestamp

## Requirements

- Python 3.14+
- [uv](https://github.com/astral-sh/uv) (recommended)

## Setup

```bash
git clone <repo-url>
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env   # optional — defaults work out of the box
```

## Run the server

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

Open interactive API docs at [http://localhost:8000/docs](http://localhost:8000/docs).

## Example requestfv

```bash
curl -X POST http://localhost:8000/research/crawl \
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

## Run tests

```bash
uv run pytest
```

## Project structure

```
src/gtm_research_agent/
├── main.py                 # FastAPI app factory and exception handlers
├── api/                    # HTTP layer (routes, dependencies)
│   └── routes/
│       ├── health.py       # GET /health
│       └── research.py     # POST /research/crawl
├── core/                   # Cross-cutting infrastructure
│   ├── config.py           # Environment-based settings
│   └── exceptions.py       # Domain exceptions
├── models/                 # Pydantic request/response schemas
│   ├── requests.py
│   └── responses.py
└── services/               # Business logic (no HTTP knowledge)
    └── crawler/
        ├── fetcher.py      # HTTP client wrapper
        └── extractor.py    # HTML → structured text

tests/
├── unit/                   # Service and config tests
├── integration/            # API endpoint tests
└── fixtures/               # Sample HTML for unit tests
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `HTTP_TIMEOUT_SECONDS` | `10.0` | Timeout for outbound HTTP requests |
| `USER_AGENT` | `GTM-Research-Agent/0.1.0` | User-Agent header sent when fetching pages |
| `MAX_RESPONSE_BYTES` | `5000000` | Maximum allowed response size (5 MB) |

## Architecture

Dependencies flow inward: `api/` → `services/` → external HTTP. The service layer has no knowledge of FastAPI or HTTP status codes. Domain exceptions (`FetchError`, `PageTooLargeError`) are translated to HTTP responses at the application boundary.

## What's next

Sprint 2 will extend crawling (multi-page, link discovery). Sprint 3 will add LLM-based company analysis. Sprint 1 intentionally defers persistence, async jobs, and agent orchestration.
