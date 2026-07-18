# GTM Research Agent

Proof-of-concept FastAPI service for **GTM account research**: crawl a company site, run **agentic LLM analysis** (and optional ICP qualification), or run a lighter **Clay-first prospecting** flow for people outreach. Designed to be run locally and explored via the API — not a hosted product.

It crawls company websites into a **prioritized site index**, then analyzes with tool-using agents (default provider: Meta Muse Spark). Free tools include `web_search` (DuckDuckGo) and `fetch_url`; optional paid Clay enrichment/people routines and Notion export are off by default.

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

**Signal quality (Sprint 6):** extraction keeps only main content (drops `nav`/`header`/`footer`/`aside`/`form` boilerplate), URL normalization strips tracking params (`utm_*`, `gclid`, `icid`, …) so tracking variants collapse to one page, a per-path-prefix cap (`MAX_URLS_PER_PATH_PREFIX`) stops a single large directory from eating the budget, and near-empty pages are dropped before analysis (`MIN_PAGE_TEXT_LENGTH`).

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
| `web_search` | **(Sprint 9)** Search the open web via DuckDuckGo (keyless) to discover external URLs — news, careers, third-party write-ups. Returns `{title, url, snippet}` results |
| `fetch_url` | **(Sprint 9)** Fetch one specific web URL on demand and return its extracted title + main text (reuses the crawler's HTTP fetch, extractor, and robots.txt checker) |
| `list_job_openings` | **(Sprint 11)** Free public job-board lookup (Ashby / Greenhouse / Lever). Returns hiring signal for a domain-derived slug |
| `clay_enrich` | **(Sprint 10)** OPTIONAL, **paid**, off by default. Enrich a company via the [Clay](https://clay.com) CLI (firmographics, headcount, tech stack, funding, contacts) for signal not on the website. Returns `{domain, status, data, credits_used, error}`. Only offered when enabled **and** a routine id is configured (`clay login` session required) |
| `clay_find_people` / `clay_enrich_person` | **(Sprint 11)** OPTIONAL paid Clay people tools (gated by `CLAY_FIND_PEOPLE_ROUTINE_ID` / `CLAY_ENRICH_PERSON_ROUTINE_ID`) for outreach personas |
| `submit_report` | Finish by submitting the structured report (optional `evidence` citations; required evidence + optional `target_personas` when qualifying against an ICP) |

The model plans which pages to read (or search/fetch) for each research question, then calls `submit_report` once. When the crawl is thin or empty, the agent is instructed to lean on `web_search` + `fetch_url` to fill evidence gaps before finishing — so agentic analysis can run even when a crawl surfaced few usable pages. A hard iteration cap (`AGENTIC_MAX_ITERATIONS`) bounds cost. This leverages Meta Muse Spark's agentic tool-use strengths.

`web_search` and `fetch_url` are feature-flagged via `ENABLE_WEB_SEARCH` / `ENABLE_FETCH_URL` (both default ON). `list_job_openings` is gated by `ENABLE_JOB_BOARDS` (default ON). When disabled, the tool is simply not offered to the agent. They use **free/open, keyless** sources only — no paid data vendors. All are available in agentic mode only.

When `ENABLE_PRE_ENRICHMENT=true` (default), the runner gathers Clay company enrichment (if configured) and a job-board lookup **before** the agentic loop and injects a "Pre-gathered context" block into the kickoff user message so the agent starts with firmographics/hiring signal.

#### Optional paid enrichment — `clay_enrich` (Sprint 10, off by default)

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

Set `ANALYSIS_MODE=single_shot` to fall back to Sprint 4 behavior (top-N pages, one call). Single-shot uses crawled pages only.

Requires `MODEL_API_KEY` in `.env` (Meta Muse Spark via Meta Model API). Prompt strategy is tunable in `config/agentic_analysis_prompt.yaml` (agentic) and `config/analysis_prompt.yaml` (single-shot).

### ICP profiles + account qualification — `POST /research/icp-profiles` (Sprint 7)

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

**Deep research** (`/research/crawl/site` → `/research/analyze/...`) crawls the site and runs an agentic investigation. **Prospecting** is a separate, lighter flow: company URL/domain + required `icp_profile_id` → light ICP fit skim + Clay `find_people` (optional top-N `enrich_person`) → JSON/markdown/Notion.

Pipeline:

1. Normalize domain from the URL
2. Optional light context (Clay company enrich if enabled, 1–2 web search hits, homepage fetch)
3. Single LLM call for fit (`strong` / `moderate` / `weak` / `unknown`)
4. **Required** Clay `find_people` for the domain (ranked toward ICP `target_personas`)
5. Optional enrich of top `PROSPECTING_MAX_PEOPLE_ENRICH` people with LinkedIn/email

**Required env:** `CLAY_FIND_PEOPLE_ROUTINE_ID` (and `clay login`). LLM key required. Company enrich / enrich-person routines are optional.

```bash
# Create an ICP first, then:
curl -sS -X POST http://localhost:8000/research/prospect \
  -H 'Content-Type: application/json' \
  -d '{"url":"acme.com","icp_profile_id":"YOUR_ICP_ID"}' \
  | python3 -m json.tool

# Poll
curl -sS "http://localhost:8000/research/prospect/${JOB_ID}" | python3 -m json.tool

# Markdown / Notion
curl -sS "http://localhost:8000/research/prospect/${JOB_ID}/markdown"
curl -sS -X POST "http://localhost:8000/research/prospect/${JOB_ID}/notion"
```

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

On first startup the app creates `data/gtm_research.db` automatically. The schema uses `CREATE TABLE IF NOT EXISTS`, so if you have an older database from a previous sprint, delete `data/gtm_research.db` once so the Sprint 7 `icp_profiles` table and `analysis_jobs.icp_profile_id` column are created.

**Learning guide:** After you run crawl → analyze once, read [docs/GTM_RESEARCH_WORKFLOW_GUIDE.md](docs/GTM_RESEARCH_WORKFLOW_GUIDE.md) for a step-by-step walkthrough, architecture diagrams, and interview framing.

## Usage

### 1. Configure `.env`

Minimum for analysis / prospecting:

```bash
cp .env.example .env
# Set MODEL_API_KEY (Meta) or OPENAI_API_KEY
```

Optional capabilities (all off or unused until configured):

| Capability | What to set |
|---|---|
| Web search / fetch | `ENABLE_WEB_SEARCH` / `ENABLE_FETCH_URL` (default on) |
| Clay company enrich | `ENABLE_CLAY_ENRICH=true`, `CLAY_ENRICH_ROUTINE_ID`, `clay login` |
| Clay prospecting | `CLAY_FIND_PEOPLE_ROUTINE_ID` (required for `/research/prospect`) |
| Notion export | `ENABLE_NOTION_EXPORT=true`, `NOTION_API_TOKEN`, `NOTION_DATABASE_ID` |

See `.env.example` for the full list.

### 2. Start the server

Use **two terminals**: one for the server, one for `curl`.

```bash
uv run uvicorn gtm_research_agent.main:app --reload
```

Wait for `Application startup complete.` Health check: `curl -sS http://localhost:8000/health`

Interactive API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

### 3. Typical flows

**Deep research** (crawl → analyze → optional Notion):

```bash
# Site crawl
curl -sS -X POST http://localhost:8000/research/crawl/site \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com","max_pages":8}' | python3 -m json.tool
# Poll GET /research/crawl/site/{job_id} until status=complete

# Analyze (optional body: {"icp_profile_id":"..."})
curl -sS -X POST "http://localhost:8000/research/analyze/{crawl_job_id}" \
  -H 'Content-Type: application/json' -d '{}' | python3 -m json.tool
# Poll GET /research/analyze/{job_id}
# Markdown: GET /research/analyze/{job_id}/markdown
# Notion:   POST /research/analyze/{job_id}/notion
```

**Clay-first prospecting** (people-focused; needs `CLAY_FIND_PEOPLE_ROUTINE_ID` + ICP profile):

```bash
curl -sS -X POST http://localhost:8000/research/prospect \
  -H 'Content-Type: application/json' \
  -d '{"url":"acme.com","icp_profile_id":"YOUR_ICP_ID"}' | python3 -m json.tool
# Poll GET /research/prospect/{job_id}
```

### 4. Optional: Docker locally

```bash
docker compose up --build
curl -sS http://localhost:8000/health
```

`Dockerfile` / `fly.toml` are included for experimentation only; this POC is meant to be run locally. Archived hosting notes: [docs/archive/DEPLOY.md](docs/archive/DEPLOY.md).

## API endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/research/crawl` | Crawl a single page (sync, returns 200) |
| `POST` | `/research/crawl/site` | Start a prioritized site crawl job (async, returns 202) |
| `GET` | `/research/crawl/site/{job_id}` | Poll crawl job status and results |
| `POST` | `/research/icp-profiles` | Create a reusable ICP profile (returns 201) |
| `GET` | `/research/icp-profiles` | List ICP profiles |
| `GET` | `/research/icp-profiles/{profile_id}` | Get one ICP profile |
| `DELETE` | `/research/icp-profiles/{profile_id}` | Delete an ICP profile (returns 204) |
| `POST` | `/research/analyze/{crawl_job_id}` | Start LLM analysis on a completed crawl; optional body `{"icp_profile_id": "..."}` (async, returns 202) |
| `GET` | `/research/analyze/{job_id}` | Poll analysis job status and report (includes `report_markdown` when complete) |
| `GET` | `/research/analyze/{job_id}/markdown` | Human-readable markdown brief (`text/markdown`) |
| `POST` | `/research/analyze/{job_id}/notion` | Publish completed brief to a Notion database (requires Notion config) |
| `POST` | `/research/prospect` | Clay-first prospecting: URL + required `icp_profile_id` (async, returns 202). Needs `CLAY_FIND_PEOPLE_ROUTINE_ID` |
| `GET` | `/research/prospect/{job_id}` | Poll prospecting job status and report |
| `GET` | `/research/prospect/{job_id}/markdown` | Prospecting markdown brief (`text/markdown`) |
| `POST` | `/research/prospect/{job_id}/notion` | Publish prospecting brief to Notion |
| `POST` | `/research/prospect` | Clay-first prospecting; body `{"url": "...", "icp_profile_id": "..."}` (async, returns 202) |
| `GET` | `/research/prospect/{job_id}` | Poll prospecting job status and report |
| `GET` | `/research/prospect/{job_id}/markdown` | Prospecting markdown brief (`text/markdown`) |
| `POST` | `/research/prospect/{job_id}/notion` | Publish prospecting brief to Notion |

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
    "pages_skipped_prefix_cap": 3,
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

For a skimmable brief (AE/SDR-friendly), use the markdown endpoint:

```bash
curl -sS "http://localhost:8000/research/analyze/{job_id}/markdown"
```

To drop that brief into Notion (after configuring Notion env vars — see below):

```bash
curl -sS -X POST "http://localhost:8000/research/analyze/{job_id}/notion" \
  | python3 -m json.tool
```

Example response:

```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "page_id": "01234567-89ab-cdef-0123-456789abcdef",
  "page_url": "https://www.notion.so/0123456789abcdef0123456789abcdef",
  "block_count": 24,
  "truncated": false
}
```

When complete, the JSON status also includes `report_markdown` alongside the structured `report`:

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
  "report_markdown": "# GTM research brief\n\n**Model:** muse-spark-1.1\n...",
  "model": "muse-spark-1.1",
  "page_count": 8,
  "completed_at": "2026-07-16T22:00:30Z"
}
```

In **agentic mode** (default) `page_count` reflects how many pages the model actually read during its investigation. In **single_shot mode** it reflects the top-N pages selected by priority score (up to `LLM_MAX_PAGES_FOR_ANALYSIS`).

## Example: qualify against an ICP profile

Create a reusable profile once, then reference it when analyzing any crawl.

### Step 1 — Create an ICP profile

```bash
curl -sS -X POST "http://localhost:8000/research/icp-profiles" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Transcend privacy",
    "offering": "Privacy and data governance automation platform",
    "target_industries": ["SaaS", "Fintech"],
    "target_company_size": "mid-market to enterprise",
    "target_personas": ["CISO", "Head of Privacy"],
    "pain_points_solved": ["Manual DSAR handling", "Fragmented consent management"],
    "disqualifiers": ["No EU or California customers"]
  }' | python3 -m json.tool
```

The response includes an `id` — use it as `icp_profile_id`.

### Step 2 — Analyze conditioned on the profile

```bash
curl -sS -X POST "http://localhost:8000/research/analyze/{crawl_job_id}" \
  -H "Content-Type: application/json" \
  -d '{"icp_profile_id": "{icp_profile_id}"}' \
  | python3 -m json.tool
```

The polled report now includes a `qualification` block alongside the generalized fields:

```json
{
  "report": {
    "company_summary": "...",
    "positioning": "...",
    "icp": "...",
    "pain_points": ["..."],
    "qualification": {
      "fit_rating": "strong",
      "fit_rationale": "Mid-market SaaS handling EU customer data; publishes a trust page but no DSAR automation.",
      "matched_pain_points": ["Manual DSAR handling"],
      "outreach_angles": [
        "Lead with DSAR automation ROI given their EU footprint",
        "Reference their public trust page as an existing compliance investment"
      ]
    }
  },
  "icp_profile_id": "..."
}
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

## Reliability (Sprint 8)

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
    │   ├── research_tools.py     # Agent toolbox: crawl tools + web_search/fetch_url/clay_enrich + submit_report
    │   ├── web_search.py         # SearchProvider abstraction + keyless DuckDuckGo impl
    │   ├── url_fetcher.py        # PageFetcher abstraction; reuses crawler fetch/extract/robots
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
| `ENABLE_PRE_ENRICHMENT` | `true` | Gather Clay company + job boards before the agentic loop and inject into kickoff |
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
- **Research toolbox** exposes `list_pages` / `read_page` / `search_pages` over stored crawl pages, plus optional `web_search` / `fetch_url` / `list_job_openings` / Clay tools and `submit_report`; owns run state. With an ICP profile, `submit_report` additionally requires qualification fields and non-empty `evidence` citations.
- **Search provider** (`web_search.py`) is a swappable `SearchProvider` abstraction with a keyless `DuckDuckGoSearchProvider` implementation; **page fetcher** (`url_fetcher.py`) is a `PageFetcher` abstraction whose `CrawlerPageFetcher` reuses the crawler's HTTP fetch + extractor + robots checker; **Clay enrichment** (`clay_enrich.py`) is a `ClayEnrichmentProvider` abstraction with `ClayCliEnrichmentProvider` (CLI subprocess + `clay login`). It is injected into the toolbox so tests use fakes and the feature flag gates availability.
- **Agentic analyzer** hands the toolbox to the model and drives a bounded tool-call loop
- **LLM client** is provider-agnostic (Meta / OpenAI) and contains the generic tool loop
- **Repository** isolates SQL from HTTP and business logic
- **Domain exceptions** are translated to HTTP at the app boundary

**Tradeoffs:**
- `BackgroundTasks` runs in-process — jobs are lost on server restart. Fine for portfolio/dev; upgrade to Celery/Redis for production multi-worker deploys.
- Agentic analysis makes multiple LLM calls (one per turn), so it costs more than single-shot. The iteration cap bounds worst-case spend.

## What's next

**More free/open research tools (next milestone):** the toolbox is now shaped so more keyless sources plug in alongside `web_search` / `fetch_url`:
- **Wikipedia / Wikidata firmographics** — canonical HQ, size, industry, founding, subsidiaries for well-known targets, via the free MediaWiki/Wikidata APIs.
- **SEC EDGAR filings** — 10-K/10-Q business & risk sections for public companies (free full-text search + filings API), the highest-signal grounded source for enterprise qualification.
- **Job-board signals (Greenhouse / Lever)** — open roles reveal tech stack, team growth, and initiatives; both expose free public JSON board endpoints.

Each is a new `SearchProvider`/fetcher-style tool behind a feature flag; none requires a paid vendor or API key. The HTTP crawl-first endpoint flow is intentionally unchanged this milestone.

**Clay enrichment follow-ups:** Sprint 10 ships the CLI-backed provider behind `ClayEnrichmentProvider`. One extension remains intentionally deferred:
- **Pre-analysis enrichment step** — an optional flag to enrich the target once *before* the agentic loop starts (seeding the report), rather than only as an inline tool the agent may call. This milestone deliberately ships the inline tool only.

Intentionally deferred: ICP profile updates (`PUT`), biasing the crawl itself by ICP, transcript analysis, outbound messaging generation, Postgres, distributed task queues, persisting the agent's tool-call trace, and a parse-repair loop for the agentic path (agentic already self-corrects via `submit_report` validation).
