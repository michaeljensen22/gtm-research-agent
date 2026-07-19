# GTM Research Workflow — End-to-End Learning Guide

Read this **after** you've run the workflow once. The goal is to connect what you saw in the terminal to what's happening in the code — so you can explain it in an interview or extend it yourself.

---

## What you're building (one sentence)

**Input:** company URL → **Output:** structured GTM research (positioning, ICP, pain points) backed by real website content, not guesses.

The deep-research workflow has two async jobs:

```
POST /research/crawl/site          →  crawl job  →  pages in SQLite
POST /research/analyze/{crawl_id}  →  analysis job  →  report in SQLite
```

Nothing in Sprint 4 re-fetches the website. Analysis reads what Sprint 3 already stored.

**Clay-first prospecting** is a separate path (no site crawl): company URL/domain + required ICP → light fit skim + Clay find people:

```
POST /research/prospect            →  prospecting job  →  fit + people in SQLite
GET  /research/prospect/{job_id}   →  poll status / report
```

Requires `CLAY_FIND_PEOPLE_ROUTINE_ID` and an existing ICP profile.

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
ANALYSIS_MODE=agentic          # agentic (default) or single_shot
AGENTIC_MAX_ITERATIONS=8       # cap on tool-calling turns
MAX_PAGES_DEFAULT=10
MAX_URLS_PER_PATH_PREFIX=20    # stop one big directory from dominating the crawl
MIN_PAGE_TEXT_LENGTH=200       # drop nav-only/near-empty pages before analysis
ENABLE_WEB_SEARCH=true         # offer the agent keyless DuckDuckGo web_search (agentic only)
ENABLE_FETCH_URL=true          # offer the agent on-demand fetch_url (agentic only)
WEB_SEARCH_MAX_RESULTS=5       # default web_search result count (hard cap 10)
ENABLE_JOB_BOARDS=true         # offer list_job_openings (Ashby/Greenhouse/Lever)
ENABLE_SEC_EDGAR=true          # offer lookup_sec_filings (SEC EDGAR, public cos)
ENABLE_PRE_ENRICHMENT=true     # Clay company + job boards before the agentic loop

# Optional paid enrichment (Sprint 10) — OFF by default. Clay CLI + `clay login`.
ENABLE_CLAY_ENRICH=false       # offer the agent the paid clay_enrich tool (agentic only)
CLAY_ENRICH_ROUTINE_ID=        # REQUIRED to enable; workspace-dependent, do not guess
CLAY_FIND_PEOPLE_ROUTINE_ID=   # required for POST /research/prospect; also enables clay_find_people
CLAY_ENRICH_PERSON_ROUTINE_ID= # optional; enables clay_enrich_person / top-N prospect enrich
CLAY_ENRICH_INPUT_KEY=Company Identifier
CLAY_ENRICH_MAX_CREDITS_PER_RUN=25
PROSPECTING_PROMPT_FILE=config/prospecting_prompt.yaml
PROSPECTING_MAX_PEOPLE_ENRICH=5
```
To use OpenAI instead: `LLM_PROVIDER=openai` and `OPENAI_API_KEY=sk-...`.

> **Agentic vs single-shot:** by default the model drives its own research by calling
> tools (`list_pages`, `read_page`, `search_pages`, plus the external `web_search` /
> `fetch_url` / `list_job_openings` / `lookup_sec_filings` tools) and then `submit_report`. Set `ANALYSIS_MODE=single_shot` for the
> older behavior (pre-select top-N pages, one call — crawled pages only).
>
> **Crawl is now one tool among several (Sprint 9):** for large or well-known targets the
> useful qualification signal often isn't on the crawlable page tree. In agentic mode the
> agent can therefore reach beyond the crawl — `web_search` finds external URLs (news,
> careers, third-party write-ups) and `fetch_url` pulls a specific page on demand — and
> analysis can proceed even when the crawl surfaced few or no usable pages. Both tools use
> **free/open, keyless** sources only and are feature-flagged (default ON).
>
> **Job boards + pre-enrichment (Sprint 11):** `list_job_openings` probes Ashby /
> Greenhouse / Lever for hiring signal. When `ENABLE_PRE_ENRICHMENT=true`, Clay company
> enrich (if configured) and a job-board lookup run *before* the loop and are injected
> into the kickoff message. ICP qualification requires `evidence` citations and may
> include `target_personas` when people tools are available.
>
> **SEC EDGAR:** `lookup_sec_filings` resolves a ticker or company name against SEC's
> public company index and returns recent 10-K / 10-Q / 8-K filings (plus an optional
> primary-document excerpt). Public companies only — `not_found` for private/unknown.
> Gated by `ENABLE_SEC_EDGAR` (default ON). SEC requires a descriptive User-Agent
> that includes a contact email (`SEC_EDGAR_USER_AGENT`).
>
> **Optional paid enrichment (Sprint 10):** when firmographics/headcount/tech-stack/funding
> aren't on the website at all, the agent can optionally enrich the company via **Clay**, a
> paid GTM data platform, using the **Clay CLI** (`clay login`). This `clay_enrich` tool is
> **off by default**. It's only offered when `ENABLE_CLAY_ENRICH=true` AND a
> `CLAY_ENRICH_ROUTINE_ID` are set, with timeout/poll/credit caps as guardrails. See the
> README for the full enable steps.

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

**Step 6 (optional) — Qualify against your ICP**

The steps above give a *generalized* report. To make it seller-specific, define an ICP profile once and reference it when analyzing.

```bash
# Create a reusable profile (returns an id)
curl -sS -X POST http://localhost:8000/research/icp-profiles \
  -H "Content-Type: application/json" \
  -d '{
    "name": "My product",
    "offering": "What you sell and the value you provide",
    "target_industries": ["SaaS"],
    "target_company_size": "mid-market",
    "target_personas": ["VP Sales"],
    "pain_points_solved": ["Manual account research"]
  }' | python3 -m json.tool

export ICP_PROFILE_ID="<paste id here>"

# Analyze the same crawl, conditioned on the profile
curl -sS -X POST "http://localhost:8000/research/analyze/${CRAWL_JOB_ID}" \
  -H "Content-Type: application/json" \
  -d "{\"icp_profile_id\": \"${ICP_PROFILE_ID}\"}" \
  | python3 -m json.tool
```

The polled report now includes a `qualification` block: `fit_rating`, `fit_rationale`, `matched_pain_points`, and `outreach_angles` — all grounded in the crawled pages. Omit `icp_profile_id` and you get the generalized report from Step 3.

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
        AA[agentic_analyzer]
        TB[research toolbox]
        WS[web_search - DuckDuckGo]
        FU[fetch_url - crawler fetch/extract/robots]
        CE[clay_enrich - Clay CLI, optional/paid]
        YAML2[agentic_analysis_prompt.yaml]
        YAML3[agentic_qualification_prompt.yaml]
        LLM[LLM client + tool loop]
    end

    subgraph storage [SQLite]
        CJ[crawl_jobs]
        CP[crawled_pages]
        AJ[analysis_jobs]
        ICP[icp_profiles]
    end

    POST_CRAWL --> R
    POLL_CRAWL --> R
    POST_ANALYZE --> R
    POLL_ANALYZE --> R

    R -->|202 + job_id| POST_CRAWL
    R --> CJR
    R --> AJR
    R --> ICP

    CJR --> SC
    SC --> YAML1
    CJR --> CJ
    CJR --> CP

    AJR --> CP
    AJR --> ICP
    AJR --> AA
    AA --> TB
    AA -->|no ICP| YAML2
    AA -->|ICP profile| YAML3
    AA --> LLM
    LLM -->|tool calls| TB
    TB -->|web_search| WS
    TB -->|fetch_url| FU
    TB -->|clay_enrich| CE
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

**Signal-quality steps (Sprint 6)** that decide *what* text and *which* URLs survive:

- **Main-content extraction** (`extractor.py`): drops `nav`/`header`/`footer`/`aside`/`form` and prefers `<main>`/`<article>`, so the stored text is narrative, not menu chrome.
- **URL normalization** (`link_extractor.py`): strips tracking params (`utm_*`, `gclid`, `icid`, …) so `/pricing?utm_source=x` and `/pricing?utm_source=y` collapse to one page instead of being wrongly excluded or re-crawled.
- **Per-prefix discovery cap** (`MAX_URLS_PER_PATH_PREFIX`): at most N URLs per top-level path segment get queued, so a 300-page `/referral-partners/*` directory can't crowd out `/pricing`.
- **Near-empty filtering** (`MIN_PAGE_TEXT_LENGTH`, applied in the analysis runner): nav-only pages never reach the LLM.

### Phase 3: Analysis job lifecycle

| Step | HTTP | DB status | What runs |
|------|------|-----------|-----------|
| Submit | `202 Accepted` | `queued` | Validates crawl is `complete` and (if given) the `icp_profile_id` exists; creates `analysis_jobs` row |
| Background start | — | `running` | `analysis_job_runner` loads crawl pages and drops near-empty ones (`MIN_PAGE_TEXT_LENGTH`) |
| Analysis | — | — | Agentic loop (default) or single-shot summary — see Phase 4 |
| Background finish | — | `complete` | Report JSON stored in `analysis_jobs.report` |
| Poll | `200 OK` | (unchanged) | Route maps report to API response |

**Entry point:** `research.py` → `analyze_crawl_job()`

**Key constraint:** Analysis refuses to start unless crawl status is `complete` → HTTP `409 Conflict`. This prevents analyzing half-finished crawls. If an `icp_profile_id` is supplied but doesn't exist, the request returns `404`.

### Phase 4: How the analysis runs

The job runner picks a strategy from `ANALYSIS_MODE`.

**Agentic mode (default)** — `agentic_analyzer.py` + `research_tools.py`

The model runs its own research loop instead of being handed pre-chosen pages:

1. A `ResearchToolbox` wraps all usable crawl pages and exposes the crawl tools
   (`list_pages`, `read_page`, `search_pages`) plus `submit_report`. When enabled, it
   also offers two **external research tools** (Sprint 9):
   - `web_search(query, max_results)` — keyless DuckDuckGo search returning
     `{title, url, snippet}` results. Backed by a `SearchProvider` abstraction
     (`web_search.py`) with a `DuckDuckGoSearchProvider` implementation, injected so
     tests use a fake and no network is hit offline.
   - `fetch_url(url)` — fetch one specific URL and return `{url, title, text, truncated}`.
     Backed by a `PageFetcher` abstraction (`url_fetcher.py`) whose `CrawlerPageFetcher`
     **reuses the crawler's HTTP fetch, main-content extractor, and robots.txt checker** —
     disallowed or failing fetches return a clean error result (never an exception that
     kills the loop) so the agent can recover.
   - `clay_enrich(domain, entity_type, fields)` — **(Sprint 10, optional, paid, off by
     default)** enrich a company via Clay for firmographics/headcount/tech-stack/funding/
     contacts not on the website. Returns `{domain, status, data, credits_used, error}`
     where `status` is `ok` / `error` / `timeout`. Backed by a `ClayEnrichmentProvider`
     abstraction (`clay_enrich.py`) with a CLI-backed provider:
     `ClayCliEnrichmentProvider` (CLI subprocess + `clay login`, credit preflight).
     Expected failures never raise into the loop. Timeout/poll/credit caps bound runtime.
   - `list_job_openings(domain)` — **(Sprint 11)** free Ashby/Greenhouse/Lever lookup for
     hiring signal. Gated by `ENABLE_JOB_BOARDS`.
   - `lookup_sec_filings(query)` — free SEC EDGAR lookup for public companies (ticker or
     name → recent 10-K / 10-Q / 8-K + optional excerpt). Returns `not_found` for
     private/unknown. Gated by `ENABLE_SEC_EDGAR`.
   - `clay_find_people` / `clay_enrich_person` — **(Sprint 11)** optional paid people tools
     gated by `CLAY_FIND_PEOPLE_ROUTINE_ID` / `CLAY_ENRICH_PERSON_ROUTINE_ID`.
   A tool is only offered when its provider is present; the `ENABLE_WEB_SEARCH` /
   `ENABLE_FETCH_URL` / `ENABLE_JOB_BOARDS` / `ENABLE_SEC_EDGAR` flags gate the free
   tools by building the provider only when on, and `clay_enrich` is gated by
   `ENABLE_CLAY_ENRICH` AND a configured `CLAY_ENRICH_ROUTINE_ID`. When
   `ENABLE_PRE_ENRICHMENT=true`, Clay company enrich + job boards run before the loop
   and are injected into the kickoff message.
2. The LLM client (`complete_agentic`) sends the conversation with those tool schemas.
3. The model calls tools; the loop executes each call and appends the result.
4. The model repeats — reading crawled pages, and (when the crawl is thin) searching the
   open web and fetching promising external pages to fill evidence gaps.
5. When it calls `submit_report`, the toolbox captures the structured report and the loop stops.
   Under ICP qualification, `evidence` citations are required; `target_personas` are optional.
6. A hard cap (`AGENTIC_MAX_ITERATIONS`) prevents runaway loops. If the model never
   submits a report, the job fails with a clear error.

Why this matters: the model — not our code — decides which evidence informs each research
question, and it's no longer boxed into the crawlable page tree. That's the actual "agent"
in *GTM Research Agent*, and it's what Muse Spark's tool-use training is built for.
`page_count` in the result = crawled pages the agent read (external fetches aren't counted).

Because these external tools exist, the runner no longer hard-fails a thin crawl in agentic
mode: if no crawled page survives `MIN_PAGE_TEXT_LENGTH` but `web_search`/`fetch_url`/
`list_job_openings`/`lookup_sec_filings` are enabled, the agent still runs and researches
the target externally.

**Single-shot mode** — `analyzer.py` + `page_selector.py`

1. `page_selector` picks the top-N pages by `priority_score`.
2. `analyzer` formats them into one prompt, calls the LLM once, parses JSON.

Operator insight: edit `config/agentic_analysis_prompt.yaml` (or `analysis_prompt.yaml`)
to change GTM instructions — no redeploy of Python logic.

**ICP qualification (Sprint 7).** When the analysis request includes an `icp_profile_id`,
the runner loads that profile and passes it down. Two things change:

1. The prompt switches to the qualification variant (`agentic_qualification_prompt.yaml` or
   `qualification_prompt.yaml`) with the seller's ICP injected as a context block
   (`services/analysis/icp_context.py`).
2. The `submit_report` tool schema gains four required fields — `fit_rating`,
   `fit_rationale`, `matched_pain_points`, `outreach_angles` — so the model must return a
   qualification. The result is stored inside `analysis_jobs.report` under `qualification`.

With no profile, both mode and schema are unchanged — the generalized report is produced.

### Phase 5: Reliability (Sprint 8)

The point of the previous phases is a *structured* report — so the failure mode that matters
most is "the model returned something we can't parse." Sprint 8 makes that vanishingly rare
without sacrificing backward compatibility:

1. **Structured output (single-shot).** The analyzer asks the provider to enforce the report
   JSON shape via `response_format` (JSON-schema mode), including the `qualification` object
   when an ICP is in play. This is best-effort: if the provider ignores or rejects the param,
   `complete_chat` retries **once** without it and the text parser (with markdown-fence
   stripping) takes over. A provider that doesn't support structured output still succeeds.
   Toggle with `LLM_STRUCTURED_OUTPUT`.
2. **Transient retries (both modes).** `complete_chat`/`complete_agentic` retry timeouts,
   dropped connections, rate limits, and 5xx errors up to `LLM_MAX_RETRIES` with linear
   backoff (`LLM_RETRY_BACKOFF_SECONDS × attempt`). Auth/config and bad-request errors are
   **not** retried. Exhausting the budget raises a clear `LLMError` and fails the job.
3. **Parse-repair (single-shot).** If the returned JSON is invalid or missing required fields,
   the specific parse error is fed back and the model is asked to re-emit valid JSON, up to
   `LLM_MAX_PARSE_RETRIES` times, before giving up.
4. **Agentic `submit_report` validation.** The tool rejects empty required fields (and, in
   qualification mode, an invalid `fit_rating` or empty `fit_rationale`) with an actionable
   `{error: ...}` message. Because the report is only committed when valid, the agent
   self-corrects within its existing iteration budget — no separate repair loop needed.
5. **Agentic submit-nudge.** Sometimes the model just answers in plain text and ends its turn
   without ever calling `submit_report` — with nothing to commit, the run would fail. Instead
   `complete_agentic` injects a corrective user message ("you MUST call `submit_report` now")
   and continues the loop, up to `AGENTIC_SUBMIT_NUDGE_RETRIES` times (default 2), emitting an
   `agentic_submit_nudge` log line each time. This is a *separate* budget from
   `AGENTIC_MAX_ITERATIONS`, so a model that keeps refusing can't loop forever; once the nudges
   are exhausted the job fails with the same clear "did not submit a report" error. The prompts
   are also hardened to spell out that plain-text answers are discarded.

Design note: the sleep used for backoff is injectable, so tests exercise the retry paths with
no real delays and no network. The whole feature is default-on and provider-agnostic
(Meta Muse Spark / OpenAI).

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
| `report` | JSON: summary, positioning, icp, pain_points, and `qualification` when ICP-conditioned |
| `model` | Which LLM was used |
| `page_count` | How many pages were sent to the LLM |
| `icp_profile_id` | The ICP profile the analysis was conditioned on (nullable) |

### `icp_profiles`

One row per reusable seller profile.

| Column | Meaning |
|--------|---------|
| `id` | UUID — pass as `icp_profile_id` when analyzing |
| `name` | Human-friendly label |
| `offering` | What the seller sells / value proposition |
| `target_industries`, `target_personas`, `pain_points_solved`, `disqualifiers` | JSON arrays |
| `target_company_size` | Free-text sizing (e.g. "mid-market") |

Schema source: `db/schema.sql`  
Repository: `src/gtm_research_agent/db/repository.py`

> Schema note: tables use `CREATE TABLE IF NOT EXISTS`, so if you carried over a database
> from an earlier sprint, delete `data/gtm_research.db` once so `icp_profiles` and the new
> `analysis_jobs.icp_profile_id` column are created.

---

## Logs to watch (Terminal 1)

Each log line is JSON. Filter on `"event"`:

| Event | Meaning |
|-------|---------|
| `site_crawl_job_queued` | Crawl accepted |
| `crawl_job_started` | Crawler running |
| `crawl_job_completed` | Pages in SQLite |
| `icp_profile_created` | ICP profile stored |
| `analysis_job_queued` | Analysis accepted (has `icp_profile_id` when conditioned) |
| `analysis_job_started` | Loading pages for the agent |
| `analysis_pages_filtered` | Near-empty pages dropped (`page_count` kept vs `pages_discovered`) |
| `agent_tool_call` | Agent invoked a tool (has `"tool"` + `"iteration"`) |
| `web_search` | Agent ran a web search (has `query`, `result_count`, `status`) |
| `fetch_url` | Agent fetched a URL (has `url`, `status`: `ok` / `robots_disallowed` / `error`) |
| `clay_enrich` | Agent ran/refused a Clay enrichment (has `domain`, `status`: `ok` / `error` / `timeout`, `credits_used`, `run_id`) |
| `agentic_submit_nudge` | Agent stopped in plain text; nudged to call `submit_report` (has `attempt`) |
| `agentic_analysis_finished` | Loop ended (`iterations`, `tool_calls`, `stop_reason`) |
| `llm_completion_succeeded` | LLM returned content (single-shot mode) |
| `llm_retry` | Transient provider error being retried (has `attempt`) |
| `llm_parse_retry` | Single-shot JSON parse failed; re-asking the model to repair (has `attempt`) |
| `llm_structured_output_unsupported` | Provider rejected `response_format`; retrying without it |
| `analysis_job_completed` | Report in SQLite |
| `analysis_job_failed` | Check `"error"` field |

In agentic mode you'll see a sequence of `agent_tool_call` lines — that's the model
reading and searching pages, plus `web_search` / `fetch_url` lines when it reaches beyond
the crawl — followed by `agentic_analysis_finished`. If `stop_reason` is `max_iterations`,
the agent ran out of turns before calling `submit_report`.

Per-link skips (`page_skipped_robots`, `page_skipped_excluded`, `page_skipped_prefix_cap`)
log at `DEBUG` so `INFO` stays readable — the totals are folded into the
`site_crawl_completed` summary. Set `LOG_LEVEL=DEBUG` to see every skipped URL.

Example debug flow: analysis failed with `"No crawled pages with usable text"` → crawl returned 0 pages, all pages were below `MIN_PAGE_TEXT_LENGTH`, or text was empty (fetch errors, robots blocks). In agentic mode this now only fails when **both** `ENABLE_WEB_SEARCH` and `ENABLE_FETCH_URL` are off; with either on, the agent researches the target externally instead of failing.

---

## Error cheat sheet

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `curl: (7) Failed to connect` | Server not running | Start uvicorn in Terminal 1 |
| `503` + missing API key | `MODEL_API_KEY` or `OPENAI_API_KEY` not in `.env` | Set key for your `LLM_PROVIDER`, restart server |
| `409` on analyze | Crawl still `queued` or `running` | Poll crawl until `complete` |
| `404` on poll | Wrong job ID or typo | Crawl vs analysis IDs are different |
| `404` on analyze with `icp_profile_id` | Profile doesn't exist / was deleted | Create the profile first; use its returned `id` |
| Crawl `complete` but 0 pages | Site blocked fetches (403), robots, or empty HTML | Try another URL; check logs for `page_fetch_error` |
| Analysis `failed` + "No crawled pages with usable text" | All pages fell below `MIN_PAGE_TEXT_LENGTH` (thin/nav-only content) | Lower `MIN_PAGE_TEXT_LENGTH`, or crawl a content-richer site |
| Analysis `failed` + "timed out after N attempt(s)" | LLM slow/unreachable even after retries | Increase `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES`, check network |
| Analysis `failed` + "could not be parsed" / "not valid JSON" | Model returned bad JSON past the repair budget (single-shot) | Raise `LLM_MAX_PARSE_RETRIES`, keep `LLM_STRUCTURED_OUTPUT=true`, or tune the prompt |
| Analysis `failed` + "did not submit a report" | Agent hit `max_iterations`, or kept replying in plain text past the nudge budget | Raise `AGENTIC_MAX_ITERATIONS` / `AGENTIC_SUBMIT_NUDGE_RETRIES`, or tune the agentic prompt |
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

> Defense in depth. We request provider structured output (`response_format` JSON-schema) but treat it as best-effort — if a provider ignores or rejects it we retry once without it and fall back to a robust text parser, so we never hard-depend on a provider feature. Transient failures (timeouts, 5xx, rate limits) retry with bounded linear backoff; auth/config errors don't. Single-shot adds a parse-repair loop that feeds the exact parse error back to the model. In agentic mode the `submit_report` tool validates required fields and returns actionable errors so the model self-corrects within its iteration budget, and if the model tries to finish in plain text without submitting we nudge it back onto the tool (a separate, bounded budget) rather than failing outright. Anything still unrecoverable marks the job `failed` with a stored error — never silent partial results. All the knobs (`LLM_MAX_RETRIES`, `LLM_RETRY_BACKOFF_SECONDS`, `LLM_MAX_PARSE_RETRIES`, `LLM_STRUCTURED_OUTPUT`, `AGENTIC_SUBMIT_NUDGE_RETRIES`) live in config, and the backoff sleep is injectable so it's fully testable without real delays.

**"What would you add for production?"**

> Durable job queue, token budgeting per page, caching analysis by crawl_job_id + prompt hash, and observability (trace IDs across crawl → analyze). Retry-with-backoff and structured output are already in (Sprint 8).

---

## Exercises (learn by doing)

1. **Trace one request** — Set `LOG_LEVEL=DEBUG`, run a crawl, grep Terminal 1 for your `job_id`. Map each event to a function in the codebase.

2. **Tune crawl strategy** — Add a high weight for `/customers` in `crawl_priorities.yaml`, re-crawl the same company, compare page list.

3. **Watch the agent think** — Run an analysis in agentic mode and read the `agent_tool_call` log lines in order. Which pages did it choose to read? Did it search? How many turns before `submit_report`?

4. **Compare modes** — Run the same crawl job twice: once with `ANALYSIS_MODE=agentic`, once with `single_shot`. Compare the reports and the `page_count`.

5. **Tune the agentic prompt** — Edit `agentic_analysis_prompt.yaml` to tell the agent to always read the pricing page first. Re-run and confirm via the tool-call logs.

6. **Break it on purpose** — POST analyze before crawl finishes → expect `409`. Poll with a fake UUID → expect `404`. Set `AGENTIC_MAX_ITERATIONS=1` and watch the agent fail to finish.

7. **Inspect SQLite** — `sqlite3 data/gtm_research.db "SELECT url, priority_score FROM crawled_pages ORDER BY priority_score DESC LIMIT 5;"`

---

## File map (quick reference)

| Concern | File |
|---------|------|
| HTTP routes | `src/gtm_research_agent/api/routes/research.py` |
| Crawl job runner | `src/gtm_research_agent/services/jobs/crawl_job_runner.py` |
| Analysis job runner | `src/gtm_research_agent/services/jobs/analysis_job_runner.py` |
| Priority crawler | `src/gtm_research_agent/services/crawler/site_crawler.py` |
| Agent tools (toolbox) | `src/gtm_research_agent/services/analysis/research_tools.py` |
| Clay enrichment (optional, paid) | `src/gtm_research_agent/services/analysis/clay_enrich.py` |
| Agentic analyzer | `src/gtm_research_agent/services/analysis/agentic_analyzer.py` |
| Single-shot analyzer | `src/gtm_research_agent/services/analysis/analyzer.py` |
| Page selection (single-shot) | `src/gtm_research_agent/services/analysis/page_selector.py` |
| ICP prompt block | `src/gtm_research_agent/services/analysis/icp_context.py` |
| LLM wrapper + tool loop | `src/gtm_research_agent/services/llm/client.py` |
| Crawl strategy | `config/crawl_priorities.yaml` |
| Agentic prompt | `config/agentic_analysis_prompt.yaml` |
| Single-shot prompt | `config/analysis_prompt.yaml` |
| ICP qualification prompts | `config/agentic_qualification_prompt.yaml`, `config/qualification_prompt.yaml` |
| DB schema | `db/schema.sql` |
| Persistence | `src/gtm_research_agent/db/repository.py` |
| Report shape | `src/gtm_research_agent/models/analysis.py` |
| ICP profile shape | `src/gtm_research_agent/models/icp.py` |

---

## Suggested reading order

If you want to read code after running the workflow:

1. `api/routes/research.py` — see both POST handlers side by side
2. `services/jobs/crawl_job_runner.py` — async job pattern (crawl)
3. `services/jobs/analysis_job_runner.py` — dispatches agentic vs single-shot
4. `services/analysis/research_tools.py` — the tools the agent calls (start here for agentic)
5. `services/analysis/agentic_analyzer.py` — wires toolbox → loop → report
6. `services/llm/client.py` — the generic `complete_agentic` tool loop
7. `db/repository.py` — how data survives between jobs

That path follows one vertical slice from HTTP → storage → external API and back.

---

## What's intentionally not built yet

- ICP profile updates (`PUT`) — create/delete only for now
- Biasing the crawl itself by ICP (the crawl stays generalized; ICP only conditions analysis)
- Outbound email / message generation
- Call transcript ingestion
- Persisting the agent's tool-call trace (currently logged, not stored)
- Re-analysis without new job row (idempotency keys)
- Postgres / multi-worker job queue
- UI or chat interface

Those are natural next extensions. The workflow you ran today is the foundation they all assume.
