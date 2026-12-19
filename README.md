# Mizaj

Personal health-trends chatbot over Fitbit / Google Health data. Local-first: typed tools over DuckDB gold tables, streamed answers, charts, and an eval harness.

## Architecture

```text
Browser (Next.js) --SSE/REST--> FastAPI agent + tools
                                      |
                               DuckDB gold (local)
                                      ^
                         ingest CLI <- Google Health API
```

Design docs: [PLAN.md](PLAN.md) · [docs/hld.md](docs/hld.md) · [docs/lld.md](docs/lld.md) · [docs/implementation-plan.md](docs/implementation-plan.md)  
UI mockups: [docs/mockups/mizaj-ui/](docs/mockups/mizaj-ui/)  
Privacy: [docs/privacy.md](docs/privacy.md)  
Data access ADR: [docs/adr/0001-data-access.md](docs/adr/0001-data-access.md)

The API and web app bind to localhost only. There is no end-user login.

## Quick start (synthetic, no Google OAuth)

```bash
# Tooling: uv (Python 3.12) + pnpm
make install
make synth          # silver fixtures + data/health.duckdb
cp .env.example .env
# set ANTHROPIC_API_KEY in .env for chat

make api            # http://127.0.0.1:8000/health
make web            # http://localhost:3000
```

`make test` and `make lint` should pass on a fresh clone without credentials.

## Google Health (real data)

Do this only on your machine. Never paste the client JSON, refresh token, or Anthropic key into chat or git.

1. Link Google Health to your personal Google Account in the Google Health mobile app **before** OAuth.
2. Cloud project: Google Health API enabled; OAuth consent screen External + Testing; your Gmail as a test user; Data Access scopes:
   - `https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly`
   - `https://www.googleapis.com/auth/googlehealth.sleep.readonly`
   - `https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly`
3. OAuth client type **Web application**. Authorized redirect URI:
   - default: `https://www.google.com`
   - optional loopback: `http://127.0.0.1:8765/callback` then `uv run ingest auth --redirect-uri http://127.0.0.1:8765/callback`
4. Save the downloaded client JSON **outside the repo**:

```bash
mkdir -p ~/.config/mizaj
# copy the downloaded file to ~/.config/mizaj/client_secret.json
uv run ingest auth
uv run ingest backfill --since 2025-01-01
```

`ingest auth` opens the system browser. With the default redirect, copy the full URL from the address bar after consent (it looks like `https://www.google.com/?code=...`) and paste it into the terminal.

If identity returns `ACCOUNT_NOT_LINKED`, finish Google Health app linking and run `ingest auth` again. Testing-mode refresh tokens expire after about 7 days; re-run `ingest auth`.

After gold is published to `data/health.duckdb`, restart `make api` if it was already running, then use the chat UI.

Daily catch-up: `uv run ingest sync` or `make ingest`.

## Status

| Area | State |
| --- | --- |
| Scaffold, synth gold, tools, agent SSE, chat UI + theme | Done (phase 1 without Google) |
| Google Health OAuth + real backfill | Code ready (`ingest auth` / `backfill` / `sync` / `build`). Needs your browser sign-in and the client JSON on disk |
| Eval harness (100 scenarios) | Phase 2+ |

## Theme

Light/dark toggle in the chat header. Default follows OS `prefers-color-scheme`; override stored as `mizaj-theme` in `localStorage`.
