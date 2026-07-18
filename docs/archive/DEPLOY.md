# Archived: deploy notes

> **Archived.** This POC is meant to be run locally (see the README **Usage** section). The notes below are historical experimentation only.

Small FastAPI + SQLite service. Prefer a **single always-on container** with a **persistent volume** — not Vercel/serverless (in-process `BackgroundTasks` + SQLite file need a durable process and disk).

## Current domain setup (as of discovery)

| Piece | Provider |
|---|---|
| Registrar | Squarespace Domains |
| DNS (authoritative) | Squarespace DNS (`nsa*.squarespacedns.com`) |
| Apex / www site | Vercel project `portfolio` → `www.callmejensen.com` |
| Existing subdomain pattern | `baby.callmejensen.com` → Vercel (`baby-match`) |
| `gtm.callmejensen.com` | **Not created yet** |

Mail (Google Workspace MX) stays on Squarespace DNS — only add a **CNAME for `gtm`**.

## Recommended host: Fly.io

Why: Docker + volume + custom domain + HTTPS certs; fits Python 3.14 image; keep one machine running so crawl/analyze jobs aren't killed mid-flight.

Alternative: Railway (same Dockerfile + volume) or a small VPS + `docker compose`. Avoid Render free tier (spin-down kills background jobs) and Vercel (no durable SQLite / long workers).

### 1. Deploy the app (Fly)

```bash
# Install CLI once
brew install flyctl   # or: curl -L https://fly.io/install.sh | sh

fly auth login
cd /path/to/gtm-research-agent

# Create the app (keep the checked-in fly.toml)
fly launch --no-deploy --copy-config --name gtm-research-agent --region sjc

# Persistent SQLite volume (1 GB is plenty)
fly volumes create gtm_data --region sjc --size 1

# Secrets (never commit these)
fly secrets set MODEL_API_KEY="your-key-from-dev.meta.ai"
# Optional:
# fly secrets set LLM_PROVIDER=openai OPENAI_API_KEY=sk-...
# fly secrets set ENABLE_NOTION_EXPORT=true NOTION_API_TOKEN=... NOTION_DATABASE_ID=...

fly deploy
```

Smoke-test the Fly hostname:

```bash
curl -sS "https://gtm-research-agent.fly.dev/health"
# → {"status":"ok"}
```

### 2. Custom domain + SSL (Fly)

```bash
fly certs add gtm.callmejensen.com
fly certs show gtm.callmejensen.com
```

Fly will show the DNS target (usually a CNAME to `gtm-research-agent.fly.dev`, or an A/AAAA if they ask for apex-style records). Use that value in step 3.

### 3. DNS in Squarespace (manual)

1. Open [Squarespace Domains](https://domains.squarespace.com) → **callmejensen.com** → **DNS** / **DNS settings**.
2. Add a record (same pattern as `baby` → Vercel, but pointing at Fly):

   | Type | Host | Data | TTL |
   |---|---|---|---|
   | **CNAME** | `gtm` | `gtm-research-agent.fly.dev` *(or the exact target Fly shows)* | default |

3. Do **not** change NS, MX, or the existing `www` / apex Vercel records.
4. Wait for propagation (often minutes; up to ~1 hour).
5. Confirm:

```bash
dig +short gtm.callmejensen.com CNAME
curl -sS "https://gtm.callmejensen.com/health"
```

SSL: Fly provisions the certificate after DNS validates. If `certs show` says pending, wait and re-check; fix the CNAME if Fly still can't see it.

### 4. Production env checklist

Set via `fly secrets` (or compose `.env` on a VPS). See `.env.example` — minimum:

| Variable | Notes |
|---|---|
| `MODEL_API_KEY` | Required for analysis (Meta Muse default) |
| `DATABASE_PATH` | `/data/gtm_research.db` on Fly (already in `fly.toml` / image) |
| `LOG_LEVEL` | `INFO` |
| Clay / Notion | Leave off unless you intentionally enable them in the container |

Config YAMLs under `config/` ship inside the image.

## Local Docker (optional)

Docker Desktop required on macOS:

```bash
cp .env.example .env   # set MODEL_API_KEY
docker compose up --build
curl -sS http://localhost:8000/health
```

## VPS + reverse proxy (optional)

If you skip Fly and use a VPS:

1. `docker compose up -d` (binds `:8000`, volume `gtm_data`).
2. Point `gtm` CNAME/A at the VPS.
3. Terminate TLS with Caddy or nginx, proxy to `127.0.0.1:8000`.

Example Caddyfile:

```caddy
gtm.callmejensen.com {
    reverse_proxy 127.0.0.1:8000
}
```

Example nginx location:

```nginx
server {
    server_name gtm.callmejensen.com;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Why not Vercel for this service?

`callmejensen.com` / `baby.callmejensen.com` correctly use Vercel for Astro/Next. This API uses **SQLite on disk** and **in-process background crawl/analyze jobs**. Serverless/ephemeral runtimes will drop jobs and lose the DB. Keep the marketing site on Vercel; run this API on Fly (or Railway/VPS).
