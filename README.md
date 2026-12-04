# Vilma

Vilma turns meeting recordings into structured minutes: transcription with speaker diarization, human review, and AI-generated summary.

> MIT licensed. Early scaffolding (M0) — see `docs/piano-implementazione.md` for the full plan.

## Quick start (M0)

```bash
pip install -e .
vilma --help
vilma version
vilma serve
```

Environment is configured via `VILMA_*` variables (see `VILMA_HOST`, `VILMA_PORT`, `VILMA_DATA_DIR`, `VILMA_TOKEN`, `VILMA_STORAGE`, `S3_*`, `VILMA_STT_*`, `VILMA_CHAT_*`, `VILMA_BUDGET_USD`, `VILMA_RETENTION_DAYS`, …).

More docs will land in M2.
