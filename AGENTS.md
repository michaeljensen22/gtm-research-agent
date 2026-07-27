# GTM Research Agent — Codex guidance

## Project and source of truth

- Work in `/Users/michaeljensen/Code/gtm-research-agent`; this Git checkout is the source of truth.
- The service is a local-first, unauthenticated FastAPI application. Never expose it directly to the public internet.
- Use Python 3.14 and `uv`; dependency state is locked in `uv.lock`.

## Safe setup and validation

- Install or refresh dependencies with `uv sync --extra dev --frozen`.
- Run the full offline suite with `uv run pytest` before handing off code changes.
- For a local smoke test, start `uv run uvicorn gtm_research_agent.main:app --reload` and verify `GET /health` returns `{"status":"ok"}`.
- Keep tests deterministic and keyless. Mock network, LLM, Clay, SEC, job-board, and Notion calls unless the user explicitly asks for a live integration test.

## Architecture

- `src/gtm_research_agent/api/`: FastAPI routes, dependencies, and response mapping.
- `src/gtm_research_agent/services/crawler/`: URL safety, robots, sitemap, fetching, extraction, and prioritized crawling.
- `src/gtm_research_agent/services/analysis/`: agentic and single-shot analysis, research tools, pre-enrichment, Clay, SEC, job boards, prospecting, and markdown output.
- `src/gtm_research_agent/services/jobs/`: asynchronous crawl, analysis, and prospecting job runners.
- `src/gtm_research_agent/db/`: SQLite repository layer; schema lives in `db/schema.sql`.
- `config/`: operator-owned prompts, crawl priorities, and deterministic domain-to-ticker mappings.

## Data, secrets, and paid actions

- Never print, commit, or overwrite `.env` values. Preserve `.env`, `data/`, local databases, logs, and generated reports as local-only state.
- The configured LLM receives research context and can incur model costs.
- Clay is optional and paid. Keep its credit, poll, and timeout guards intact; do not add unbounded enrichment or retry loops.
- Notion export is an explicit write action. Do not publish a report unless the user asks for the export.
- Preserve evidence and auditability: deterministic data collection and policy gates should remain beneath bounded model reasoning.

## Change discipline

- Update `.env.example` and README documentation when adding or changing configuration fields; never copy secrets into examples.
- Add or update tests for behavior changes, especially job state transitions, persistence, tool gating, cost bounds, URL safety, and error envelopes.
- Treat a passing test suite separately from live integration verification. Clearly state when LLM, Clay, SEC, job-board, Notion, or authenticated workflows were not exercised.
