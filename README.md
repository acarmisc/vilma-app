# Vilma

Turn meeting recordings into structured minutes — transcription with speaker diarization, human review, and AI-generated summary.

MIT licensed. See `LICENSE`.

## Run

```bash
# 1) configure (once)
cp .env.example .env   # fill at least VILMA_API_KEY (or VILMA_STT_API_KEY / VILMA_CHAT_API_KEY)

# 2) run
docker compose up -d --build
# -> http://localhost:8765/healthz

# dev (hot-reload, no docker):
uv run vilma serve
# -> http://127.0.0.1:8765
```

`docker compose up` uses the named volume `vilma-data` for persistence. For local dev overrides (e.g. mount source), create `docker-compose.override.yml` (gitignored) — see `docker-compose.yml` comment.

Validate compose without building: `docker compose config 2>&1 | head -30`

Prebuilt image (upcoming): `ghcr.io/acarmisc/vilma-app:latest` — `docker pull ghcr.io/acarmisc/vilma-app:latest` then `docker compose up -d` (compose already references it; local `build:` takes precedence when you build).

## Configuration

All settings via `VILMA_*` environment variables (or `.env`). See `.env.example` for the full list.

| Variable | Default | Description |
|----------|---------|-------------|
| `VILMA_HOST` | `127.0.0.1` | Bind host |
| `VILMA_PORT` | `8765` | Bind port |
| `VILMA_DATA_DIR` | `./data` | Data directory (DB + local storage) |
| `VILMA_TOKEN` | _(empty)_ | Bearer token for `Authorization: Bearer …` — required when `VILMA_HOST` is not loopback (auto-generated if missing, disabled when OIDC is on) |
| `VILMA_STORAGE_URL` | _(empty)_ | Single-URL S3: `s3://AK:SK@host:9000/bucket?prefix=runs&region=eu` (see `.env.example`) |
| `VILMA_STORAGE` | `local` | `local` or `s3` |
| `S3_BUCKET` | _(empty)_ | Legacy S3 bucket (fallback when `VILMA_STORAGE_URL` not set) |
| `S3_PREFIX` | `runs` | Key prefix |
| `S3_ENDPOINT_URL` | _(empty)_ | Custom S3 endpoint (MinIO, R2, etc.) |
| `S3_REGION` | `auto` | S3 region |
| `S3_ACCESS_KEY_ID` | _(empty)_ | S3 access key |
| `S3_SECRET_ACCESS_KEY` | _(empty)_ | S3 secret key |
| `VILMA_STT_BASE_URL` | `https://openrouter.ai/api/v1` | STT API base URL (OpenAI-compatible) |
| `VILMA_STT_API_KEY` | _(empty)_ | STT API key |
| `VILMA_STT_MODEL` | `microsoft/mai-transcribe-2.5` | STT model |
| `VILMA_CHAT_BASE_URL` | `https://openrouter.ai/api/v1` | Chat completions base URL |
| `VILMA_CHAT_API_KEY` | _(empty)_ | Chat API key |
| `VILMA_CHAT_MODEL` | _(empty)_ | Chat model |
| `VILMA_API_KEY` | _(empty)_ | Fallback key if STT/CHAT keys are empty (also reads `OPENAI_API_KEY`) |
| `VILMA_BUDGET_USD` | `0` | Budget cap in USD (`0` = unlimited) |
| `VILMA_RETENTION_DAYS` | `0` | Days to keep runs (`0` = forever) |
| `VILMA_MAX_UPLOAD_BYTES` | `2000000000` | Max upload size |
| `VILMA_MAX_MEDIA_SECONDS` | `7200` | Max media duration |
| `VILMA_MAX_CONCURRENT_JOBS` | `2` | Max concurrent transcription/summary jobs |
| `VILMA_UI_LANG` | `auto` | UI language |
| `VILMA_MINUTES_LANG` | `auto` | Minutes output language |
| `VILMA_CONFIG` | _(empty)_ | Path to `vilma.yaml` (also auto-discovers `./vilma.yaml`, etc.; requires `pip install vilma[yaml]`) |
| `VILMA_OIDC_ISSUER` | _(empty)_ | OIDC issuer URL — set with `VILMA_OIDC_CLIENT_ID` to enable login |
| `VILMA_OIDC_CLIENT_ID` | _(empty)_ | OIDC client ID |
| `VILMA_OIDC_CLIENT_SECRET` | _(empty)_ | OIDC client secret (omit for public client + PKCE) |
| `VILMA_OIDC_REDIRECT_URL` | _(empty)_ | OIDC redirect URL (defaults to `{VILMA_PUBLIC_URL}/auth/callback`) |
| `VILMA_OIDC_SCOPES` | `openid email profile` | OIDC scopes |
| `VILMA_OIDC_ALLOWED_DOMAINS` | _(empty)_ | CSV of allowed email domains |
| `VILMA_PUBLIC_URL` | _(empty)_ | Public URL of Vilma (for OIDC redirects) |
| `VILMA_ADMIN_EMAILS` | _(empty)_ | CSV of admin emails |
| `VILMA_SESSION_SECRET` | _(empty)_ | Session cookie signing secret (auto-derived from `VILMA_TOKEN` if not set) |

Provider keys can point to any OpenAI-compatible endpoint (OpenRouter, OpenAI, Groq, etc.). OIDC works with Keycloak, Auth0, Entra, or any OIDC provider.

## Usage

1. **Upload** a recording (any ffmpeg-decodable format: mp4, mov, mkv, webm, mp3, m4a, wav, ogg, flac…).
2. **Transcribe** — runs STT with diarization, then review speakers and correct attributions.
3. **Summarize** — generates structured minutes (summary, decisions, actions, open questions) with export to Markdown/JSON/TXT/SRT/VTT.

API docs are served at `GET /` (web UI) and `GET /api/status`, `GET /api/preflight`.

### API overview

- `GET /healthz`, `GET /readyz`
- `GET /api/status`, `GET /api/preflight`
- `POST /api/runs`, `GET /api/runs?limit&offset&q`, `GET /api/runs/{id}`, `DELETE /api/runs/{id}`, `PATCH /api/runs/{id}`
- `PUT /api/runs/{id}/upload`
- `POST /api/runs/{id}/transcribe`, `GET /api/runs/{id}/transcript`
- `PUT /api/runs/{id}/review` (also `PUT /api/runs/{id}/attributions`)
- `POST /api/runs/{id}/summarize`
- `GET /api/runs/{id}/minutes`, `GET /api/runs/{id}/minutes.md`
- `GET /api/runs/{id}/transcript.json`, `GET /api/runs/{id}/transcript.txt`, `GET /api/runs/{id}/transcript.srt`, `GET /api/runs/{id}/transcript.vtt`
- `GET /api/runs/{id}/media` (local: FileResponse with Range; S3: redirect to presigned URL)

Authentication: `Authorization: Bearer <VILMA_TOKEN>` on all `/api/*` except `/`, `/healthz`, `/api/status` (loopback bypasses auth); when OIDC is configured (`VILMA_OIDC_ISSUER`+`VILMA_OIDC_CLIENT_ID`), OIDC session/Bearer JWT is used instead — see `.env.example`. `GET /api/me` returns the current user; `GET /auth/login`, `/auth/callback`, `/auth/logout` handle the OIDC flow.

## Architecture

```
vilma/
  app.py        FastAPI — routes, lifespan, middleware, static
  config.py     VILMA_* env config
  store.py      SQLite (runs, revisions, ledger, jobs)
  storage/      local + S3 backends
  media.py      ffprobe / ffmpeg helpers
  providers.py  OpenAI-compatible STT + chat
  transcripts.py transcript normalization
  summarizer.py  chunked summarization + markdown
  jobs.py       in-process job runner (STT + summary)
  auth.py       Bearer token / OIDC session (cookies, allowlist)
  obs.py        health checks
  cli.py        vilma serve / version
  static/       vanilla JS UI
```

Privacy: audio leaves the machine only if you configure an external STT provider.

## License

MIT — see `LICENSE`.
