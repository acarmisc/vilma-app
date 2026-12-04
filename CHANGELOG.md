# Changelog

All notable changes to this project are documented here. Format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-04

Initial public release.

### Added

- **Ingest:** upload via `POST /api/runs` + `PUT /api/runs/{id}/upload` for local storage, or direct presigned POST for S3/MinIO/GCS; any ffmpeg-decodable format.
- **Transcribe:** STT with diarization via OpenAI-compatible endpoint (OpenRouter default, `microsoft/mai-transcribe-2.5`), retry on 429/5xx, canonical `SPEAKER_01` normalization.
- **Review:** `PUT /api/runs/{id}/review` (aliases `attributions`) — rename speakers, re-attribute segments, edit text; `PATCH /api/runs/{id}` for title/date; optimistic concurrency on `review_number`.
- **Minutes:** `POST /api/runs/{id}/summarize` (map-reduce, JSON repair) → `GET /api/runs/{id}/minutes`, `minutes.md`, `transcript.{json,txt,srt,vtt}`.
- **Runs:** CRUD + `DELETE`, `?limit&offset&q` search, `GET /healthz`/`/readyz`/`/api/status`/`/api/preflight`, expiry via `RETENTION_DAYS`.
- **Storage:** `local` (default, `VILMA_DATA_DIR`) + S3-compatible (single-URL `VILMA_STORAGE_URL` with legacy `S3_*` fallback).
- **Config:** `VILMA_*` env vars + optional `vilma.yaml` (`VILMA_CONFIG` > `./vilma.yaml` > `DATA_DIR/vilma.yaml`).
- **Auth:** `VILMA_TOKEN` static (loopback bypass; non-loopback auto-generates) + **OIDC** (PKCE, discovery/JWKS 1h cache, PyJWT RS256/ES256, session cookie via `itsdangerous`): `/auth/login`, `/auth/callback`, `/auth/logout`, `/api/me` + `VILMA_OIDC_*` / `VILMA_ADMIN_EMAILS` / email domain allowlist.
- **UI:** neobrutalist vanilla JS (rebrand from PoC “Minute PoC”), i18n `en`/`it`, search/delete, 4 transcript download formats.
- **Deploy:** multi-stage `Dockerfile` (non-root, healthcheck), single `docker-compose.yml` with named volume `vilma-data`.
- **Tests:** 157 passing (unit + integration).

### Ported from

Proof-of-concept at `abstract-ces/scratch/video-minute` — all new code is standalone, MIT-licensed, no internal references.
