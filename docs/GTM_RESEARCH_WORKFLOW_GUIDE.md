# GTM Research Workflow — End-to-End Learning Guide

Read this **after** you've run the workflow once. The goal is to connect what you saw in the terminal to what's happening in the code — so you can explain it in an interview or extend it yourself.

---

## What you're building (one sentence)

**Input:** company URL → **Output:** structured GTM research (positioning, ICP, pain points) backed by real website content, not guesses.

The workflow has two async jobs:

```
POST /research/crawl/site          →  crawl job  →  pages in SQLite
POST /research/analyze/{crawl_id}  →  analysis job  →  report in SQLite
```

Nothing in Sprint 4 re-fetches the website. Analysis reads what Sprint 3 already stored.

---

## Before you start

### Requirements

- Python 3.14+, `uv` installed
- Meta Model API key from [dev.meta.ai](https://dev.meta.ai) (analysis only — crawl works without it)
- Two terminal windows

### One-time setup

```bash
cd gtm-research-agent
uv sync --extra dev
cp .env.example .env
```

Edit `.env` and set:

```
LLM_PROVIDER=meta
MODEL_API_KEY=your-key-from-dev.meta.ai
```

Optional tuning (defaults are fine to start):

```
LLM_MODEL=muse-spark-1.1
LLM_MAX_PAGES_FOR_ANALYSIS=10
MAX_PAGES_DEFAULT=10
```

To use OpenAI instead: `LLM_PROVIDER=openai` and `OPENAI_API_KEY=sk-...`.

---

## Hands-on: run the full workflow

### Terminal 1 — start the server

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

Wait for `Application startup complete.` Leave this running. **Watch the JSON logs here** — they tell the story of each job.

### Terminal 2 — crawl, then analyze

Pick a company with clear marketing pages (pricing, about, product). Examples that work well:

- `https://www.notion.so` (lots of GTM signal)
- `https://www.linear.app`
- A smaller B2B SaaS you know

**Step 1 — Submit a crawl**

```bash
curl -sS -X POST http://localhost:8000/research/crawl/site \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_pages": 10}' \
  | python3 -m json.tool
```

Save the `job_id` from the response. Status will be `"queued"`.

**Step 2 — Poll the crawl until complete**

```bash
export CRAWL_JOB_ID="<paste job_id here>"

curl -sS "http://localhost:8000/research/crawl/site/${CRAWL_JOB_ID}" \
  | python3 -m json.tool
```

Repeat until `"status": "complete"`. While running you'll see `"running"`.

When complete, check:

- `pages_crawled` — how many pages were fetched
- `stopped_reason` — `page_budget_reached` (hit limit) or `queue_exhausted` (nothing left to crawl)
- `pages[]` — each page has `priority_score`, `text_preview`, `url`

**Optional — inspect full stored text**

```bash
curl -sS "http://localhost:8000/research/crawl/site/${CRAWL_JOB_ID}?include_full_text=true" \
  | python3 -m json.tool
```

This is exactly what the LLM will read (up to `LLM_MAX_PAGES_FOR_ANALYSIS` pages, highest priority first).

**Step 3 — Submit analysis (uses crawl job ID, not analysis job ID)**

```bash
curl -sS -X POST "http://localhost:8000/research/analyze/${CRAWL_JOB_ID}" \
  | python3 -m json.tool
```

Save the new `job_id` — this is the **analysis** job ID (different from crawl).

**Step 4 — Poll analysis until complete**

```bash
export ANALYSIS_JOB_ID="<paste analysis job_id here>"

curl -sS "http://localhost:8000/research/analyze/${ANALYSIS_JOB_ID}" \
  | python3 -m json.tool
```

When `"status": "complete"`, read the `report`:

```json
{
  "report": {
    "company_summary": "...",
    "positioning": "...",
    "icp": "...",
    "pain_points": ["...", "..."]
  },
  "model": "muse-spark-1.1",
  "page_count": 8
}
```

**Step 5 — Sanity-check the output**

Good signs:

- Summary matches what you saw on `/about` or `/pricing`
- ICP sounds like their actual buyers, not generic "enterprises"
- Pain points echo language from their homepage

Red flags:

- Confident claims about things not on any crawled page → crawl missed key pages or budget too low
- Generic filler ("leading provider of innovative solutions") → try more pages or a stronger model

---

## What happened under the hood

### System diagram

```mermaid
flowchart TB
    subgraph client [Your terminal]
        POST_CRAWL[POST /crawl/site]
        POLL_CRAWL[GET /crawl/site/id]
        POST_ANALYZE[POST /analyze/crawl_id]
        POLL_ANALYZE[GET /analyze/id]
    end

    subgraph api [FastAPI routes]
        R[research.py]
    end

    subgraph jobs [Background jobs]
        CJR[crawl_job_runner]
        AJR[analysis_job_runner]
    end

    subgraph crawl_pipeline [Crawl pipeline]
        SC[site_crawler]
        YAML1[crawl_priorities.yaml]
    end

    subgraph analysis_pipeline [Analysis pipeline]
        PS[page_selector]
        AN[analyzer]
        YAML2[analysis_prompt.yaml]
        LLM[LLM client]
    end

    subgraph storage [SQLite]
        CJ[crawl_jobs]
        CP[crawled_pages]
        AJ[analysis_jobs]
    end

    POST_CRAWL --> R
    POLL_CRAWL --> R
    POST_ANALYZE --> R
    POLL_ANALYZE --> R

    R -->|202 + job_id| POST_CRAWL
    R --> CJR
    R --> AJR

    CJR --> SC
    SC --> YAML1
    CJR --> CJ
    CJR --> CP

    AJR --> CP
    AJR --> PS
    PS --> AN
    AN --> YAML2
    AN --> LLM
    AJR --> AJ
```

### Phase 1: Crawl job lifecycle

| Step | HTTP | DB status | What runs |
|------|------|-----------|-----------|
| Submit | `202 Accepted` | `queued` | Route creates row in `crawl_jobs`, schedules `run_crawl_job` |
| Background start | — | `running` | `crawl_job_runner` calls `site_crawler.crawl_site()` |
| Background finish | — | `complete` | Pages inserted into `crawled_pages`, stats saved |
| Poll | `200 OK` | (unchanged) | Route reads job + pages from SQLite, maps to JSON |

**Entry point:** `src/gtm_research_agent/api/routes/research.py` → `crawl_company_site()`

**Why async?** A 10–30 page crawl can take 30–90 seconds. Holding an HTTP connection that long is fragile (timeouts, dropped connections). `202 + poll` is the standard pattern for long-running work.

**Why SQLite?** The crawl result outlives the HTTP response. Sprint 4 analysis would be impossible without stored full text.

### Phase 2: What the crawler actually does

`site_crawler.py` uses a **priority queue**, not breadth-first order:

1. Seed URL goes in the queue
2. `sitemap.xml` URLs are discovered and scored
3. Each fetch: extract links, score with `url_scorer.py` + `crawl_priorities.yaml`
4. Highest-score URLs fetch first until `max_pages` is hit

So with `max_pages: 10`, you get `/pricing` and `/about` before `/blog/2019/...`.

Full page text lands in `crawled_pages.text`. API responses default to `text_preview` (~200 chars) to keep JSON small.

### Phase 3: Analysis job lifecycle

| Step | HTTP | DB status | What runs |
|------|------|-----------|-----------|
| Submit | `202 Accepted` | `queued` | Validates crawl is `complete`, creates `analysis_jobs` row |
| Background start | — | `running` | `analysis_job_runner` loads crawl pages from SQLite |
| Page selection | — | — | `page_selector` picks top N by `priority_score` with non-empty text |
| LLM call | — | — | `analyzer` builds prompt from YAML, calls LLM, parses JSON |
| Background finish | — | `complete` | Report JSON stored in `analysis_jobs.report` |
| Poll | `200 OK` | (unchanged) | Route maps report to API response |

**Entry point:** `research.py` → `analyze_crawl_job()`

**Key constraint:** Analysis refuses to start unless crawl status is `complete` → HTTP `409 Conflict`. This prevents analyzing half-finished crawls.

### Phase 4: Prompt construction

File: `config/analysis_prompt.yaml`

The analyzer:

1. Loads system + user template from YAML
2. Formats each selected page as `URL`, `Title`, `Content`
3. Sends to the configured LLM via `services/llm/client.py` (default: Meta Muse Spark)
4. Parses JSON response into `AnalysisReport` dataclass
5. Persists via `AnalysisJobRepository`

Operator insight: you can change GTM instructions ("focus on enterprise security buyers") by editing YAML — no redeploy of Python logic.

---

## Data model (SQLite)

Three tables matter for this workflow:

### `crawl_jobs`

One row per site crawl request.

| Column | Meaning |
|--------|---------|
| `id` | UUID — use this for analysis POST |
| `seed_url` | Normalized starting URL |
| `status` | `queued` → `running` → `complete` / `failed` |
| `max_pages` | Budget for this crawl |
| `stopped_reason` | Why crawling stopped |
| `stats` | JSON blob (pages crawled, errors, etc.) |

### `crawled_pages`

One row per fetched page. Foreign key → `crawl_jobs.id`.

| Column | Meaning |
|--------|---------|
| `priority_score` | Higher = more GTM signal (from YAML weights) |
| `text` | Full extracted body — **this feeds the LLM** |
| `text_preview` | Short snippet for API responses |

Pages are ordered by `priority_score DESC` when listed.

### `analysis_jobs`

One row per analysis request. Foreign key → `crawl_jobs.id`.

| Column | Meaning |
|--------|---------|
| `id` | UUID — use this for analysis GET poll |
| `crawl_job_id` | Which crawl was analyzed |
| `report` | JSON: summary, positioning, icp, pain_points |
| `model` | Which LLM was used |
| `page_count` | How many pages were sent to the LLM |

Schema source: `db/schema.sql`  
Repository: `src/gtm_research_agent/db/repository.py`

---

## Logs to watch (Terminal 1)

Each log line is JSON. Filter on `"event"`:

| Event | Meaning |
|-------|---------|
| `site_crawl_job_queued` | Crawl accepted |
| `crawl_job_started` | Crawler running |
| `crawl_job_completed` | Pages in SQLite |
| `analysis_job_queued` | Analysis accepted |
| `analysis_job_started` | Reading pages + calling LLM |
| `llm_completion_succeeded` | LLM returned content |
| `analysis_job_completed` | Report in SQLite |
| `analysis_job_failed` | Check `"error"` field |

Example debug flow: analysis failed with `"No crawled pages with usable text"` → crawl returned 0 pages or all empty text (fetch errors, robots blocks).

---

## Error cheat sheet

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `curl: (7) Failed to connect` | Server not running | Start uvicorn in Terminal 1 |
| `503` + missing API key | `MODEL_API_KEY` or `OPENAI_API_KEY` not in `.env` | Set key for your `LLM_PROVIDER`, restart server |
| `409` on analyze | Crawl still `queued` or `running` | Poll crawl until `complete` |
| `404` on poll | Wrong job ID or typo | Crawl vs analysis IDs are different |
| Crawl `complete` but 0 pages | Site blocked fetches (403), robots, or empty HTML | Try another URL; check logs for `page_fetch_error` |
| Analysis `failed` + timeout | LLM slow or network | Increase `LLM_TIMEOUT_SECONDS` |
| Generic/vague report | Too few pages or low-signal pages | Increase `max_pages` on crawl; check priority scores |

---

## Architecture patterns (why it's built this way)

### 1. Layer separation

```
api/routes     →  HTTP, validation, status codes
services/jobs  →  orchestration, lifecycle
services/*     →  business logic (crawl, analyze, LLM)
db/repository  →  SQL only
core/          →  config, exceptions, logging
```

Routes never call the LLM directly. Crawler never imports FastAPI. This keeps each layer testable — notice the unit tests mock at service boundaries.

### 2. Strategy in YAML, operations in `.env`

| Config type | Example | Who changes it |
|-------------|---------|----------------|
| Strategy | `crawl_priorities.yaml`, `analysis_prompt.yaml` | GTM operator / PM |
| Operations | `MODEL_API_KEY` / `OPENAI_API_KEY`, `DATABASE_PATH`, timeouts | DevOps / developer |

Same split you'd use in production: product tunes prompts; infra tunes secrets and limits.

### 3. Storage vs presentation

| Stored | API default | Why |
|--------|-------------|-----|
| Full `text` | `text_preview` | LLM needs body; clients don't want 5MB JSON |
| Full `report` | Same fields in `report` | Analysis output is the product — return it whole |

### 4. Domain exceptions → HTTP at the boundary

`JobNotFoundError` → 404. `CrawlJobNotReadyError` → 409. `LLMConfigurationError` → 503.

Services raise Python exceptions; `error_handlers.py` translates once at the FastAPI layer. Job runners catch failures and persist `status: failed` so polls always get a definitive answer.

### 5. BackgroundTasks tradeoff

Jobs run in-process via FastAPI `BackgroundTasks`. Simple for portfolio/dev; **lost on server restart**. Production upgrade path: Celery, RQ, or Temporal + Redis/Postgres.

---

## Interview talking points

**"Walk me through your GTM research agent."**

> It's a two-stage pipeline. Stage one crawls a company site with a priority queue tuned for GTM pages — pricing, about, product — and stores full text in SQLite. Stage two reads the top-N pages by score and runs LLM analysis to produce structured output: positioning, ICP, pain points. Both stages are async jobs with polling. We deliberately separated ingestion from analysis so we can re-run prompts without re-crawling.

**"Why prioritized crawl instead of full site?"**

> GTM research needs signal, not coverage. A 30-page budget should get pricing and about, not 30 blog archives. We encode that in YAML weights and report `stopped_reason` so operators know if the crawl was sufficient.

**"How do you handle LLM reliability?"**

> Prompt asks for JSON only; we parse and validate required fields. Failures mark the job `failed` with a stored error message. Timeouts and missing API keys become explicit HTTP errors at submit time or failed jobs on poll — never silent partial results.

**"What would you add for production?"**

> Durable job queue, retry with backoff, structured output via JSON schema, token budgeting per page, caching analysis by crawl_job_id + prompt hash, and observability (trace IDs across crawl → analyze).

---

## Exercises (learn by doing)

1. **Trace one request** — Set `LOG_LEVEL=DEBUG`, run a crawl, grep Terminal 1 for your `job_id`. Map each event to a function in the codebase.

2. **Tune crawl strategy** — Add a high weight for `/customers` in `crawl_priorities.yaml`, re-crawl the same company, compare page list.

3. **Tune the prompt** — Edit `analysis_prompt.yaml` to ask for "top 3 competitors mentioned" (add a JSON field), run analysis again on the **same** crawl job ID. Notice: no re-crawl needed (parser will fail until you update `AnalysisReport` — that's the next learning step).

4. **Break it on purpose** — POST analyze before crawl finishes → expect `409`. Poll with a fake UUID → expect `404`.

5. **Inspect SQLite** — `sqlite3 data/gtm_research.db "SELECT url, priority_score FROM crawled_pages ORDER BY priority_score DESC LIMIT 5;"`

---

## File map (quick reference)

| Concern | File |
|---------|------|
| HTTP routes | `src/gtm_research_agent/api/routes/research.py` |
| Crawl job runner | `src/gtm_research_agent/services/jobs/crawl_job_runner.py` |
| Analysis job runner | `src/gtm_research_agent/services/jobs/analysis_job_runner.py` |
| Priority crawler | `src/gtm_research_agent/services/crawler/site_crawler.py` |
| Page selection | `src/gtm_research_agent/services/analysis/page_selector.py` |
| LLM + JSON parse | `src/gtm_research_agent/services/analysis/analyzer.py` |
| LLM wrapper | `src/gtm_research_agent/services/llm/client.py` |
| Crawl strategy | `config/crawl_priorities.yaml` |
| Analysis prompt | `config/analysis_prompt.yaml` |
| DB schema | `db/schema.sql` |
| Persistence | `src/gtm_research_agent/db/repository.py` |
| Report shape | `src/gtm_research_agent/models/analysis.py` |

---

## Suggested reading order

If you want to read code after running the workflow:

1. `api/routes/research.py` — see both POST handlers side by side
2. `services/jobs/crawl_job_runner.py` — async job pattern (crawl)
3. `services/jobs/analysis_job_runner.py` — same pattern (analysis)
4. `services/analysis/page_selector.py` — small, clear logic
5. `services/analysis/analyzer.py` — prompt + LLM + parse
6. `db/repository.py` — how data survives between jobs

That path follows one vertical slice from HTTP → storage → external API and back.

---

## What's intentionally not built yet

- Outbound email / message generation
- Call transcript ingestion
- Re-analysis without new job row (idempotency keys)
- Postgres / multi-worker job queue
- UI or chat interface

Those are natural Sprint 5+ extensions. The workflow you ran today is the foundation they all assume.
