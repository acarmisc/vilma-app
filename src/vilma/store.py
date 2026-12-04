from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from .config import get_config


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(value: datetime | None = None) -> str:
    return (value or utcnow()).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(get_config().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ---------------------------------------------------------------------------
# Migrations (PRAGMA user_version)
# ---------------------------------------------------------------------------

_MIGRATIONS: list[str] = [
    # v1 — base schema (M0)
    """
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        expires_at TEXT,
        status TEXT NOT NULL,
        language TEXT NOT NULL,
        meeting_date TEXT,
        title TEXT,
        original_filename TEXT NOT NULL,
        content_type TEXT NOT NULL,
        size_bytes INTEGER,
        duration_seconds REAL,
        storage TEXT NOT NULL DEFAULT 'local',
        media_ref TEXT NOT NULL,
        source_kind TEXT NOT NULL DEFAULT 'upload',
        bucket TEXT NOT NULL DEFAULT '',
        source_key TEXT NOT NULL DEFAULT '',
        stt_model TEXT,
        transcript_key TEXT,
        transcript_json TEXT,
        speakers_json TEXT,
        review_number INTEGER NOT NULL DEFAULT 1,
        attributions_json TEXT NOT NULL DEFAULT '{}',
        review_json TEXT NOT NULL DEFAULT '{}',
        review_updated_at TEXT,
        summary_status TEXT NOT NULL DEFAULT 'IDLE',
        summary_json TEXT,
        summary_markdown TEXT,
        summary_model TEXT,
        summary_review_number INTEGER,
        summary_created_at TEXT,
        summary_attempt INTEGER NOT NULL DEFAULT 0,
        summary_error TEXT,
        stt_attempt INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        is_demo INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS revisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        revision_number INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        speakers_json TEXT NOT NULL,
        corrections_json TEXT NOT NULL,
        text_edits_json TEXT NOT NULL DEFAULT '{}',
        UNIQUE(run_id, revision_number),
        FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        phase TEXT NOT NULL,
        attempt INTEGER NOT NULL,
        amount_usd REAL NOT NULL,
        detail TEXT,
        created_at TEXT NOT NULL,
        UNIQUE(run_id, phase, attempt)
    );
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        attempt INTEGER NOT NULL DEFAULT 1,
        status TEXT NOT NULL DEFAULT 'queued',
        error TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_ledger_created ON ledger(created_at);
    CREATE INDEX IF NOT EXISTS idx_jobs_run_kind ON jobs(run_id, kind);
    CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
    """,
]


def migrate() -> None:
    with connect() as conn:
        cur = conn.execute("PRAGMA user_version")
        current = int(cur.fetchone()[0])
        for idx, sql in enumerate(_MIGRATIONS, start=1):
            if idx > current:
                conn.executescript(sql)
                conn.execute(f"PRAGMA user_version = {idx}")


def init_db() -> None:
    migrate()


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

_RUN_FIELDS = {
    "status",
    "duration_seconds",
    "size_bytes",
    "stt_model",
    "transcript_key",
    "transcript_json",
    "speakers_json",
    "review_number",
    "attributions_json",
    "review_json",
    "review_updated_at",
    "summary_status",
    "summary_json",
    "summary_markdown",
    "summary_model",
    "summary_review_number",
    "summary_created_at",
    "summary_attempt",
    "summary_error",
    "stt_attempt",
    "error",
    "media_ref",
    "storage",
    "source_kind",
    "source_key",
    "bucket",
    "expires_at",
    "title",
    "meeting_date",
}


def create_run(
    *,
    run_id: str,
    language: str,
    meeting_date: str | None,
    title: str | None,
    filename: str,
    content_type: str,
    size_bytes: int,
    media_ref: str | None = None,
    storage: str | None = None,
    source_kind: str = "upload",
    retention_days: int | None = None,
    # compat PoC kwargs
    max_speakers: int | None = None,  # ignored
    bucket: str = "",
    source_key: str = "",
    is_demo: bool = False,
) -> dict[str, Any]:
    del max_speakers
    cfg = get_config()
    if retention_days is None:
        retention_days = cfg.retention_days
    created = utcnow()
    if retention_days and retention_days > 0:
        expires: str | None = iso(created + timedelta(days=retention_days))
    else:
        expires = None
    eff_storage = (storage or cfg.storage or "local").strip().lower() or "local"
    eff_media_ref = media_ref or source_key or f"runs/{run_id}/media"
    eff_bucket = bucket or cfg.s3_bucket
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO runs (
              id, created_at, expires_at, status, language,
              meeting_date, title, original_filename, content_type, size_bytes,
              storage, media_ref, source_kind, bucket, source_key, is_demo
            ) VALUES (?, ?, ?, 'UPLOADING', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                iso(created),
                expires,
                language,
                meeting_date,
                title,
                filename,
                content_type,
                size_bytes,
                eff_storage,
                eff_media_ref,
                source_kind,
                eff_bucket,
                source_key or eff_media_ref,
                1 if is_demo else 0,
            ),
        )
    return get_run(run_id)


def _expire_if_due(row: sqlite3.Row) -> sqlite3.Row:
    if row["status"] == "EXPIRED":
        return row
    expires_at = row["expires_at"]
    if expires_at is None:
        return row
    try:
        if datetime.fromisoformat(expires_at) > utcnow():
            return row
    except (ValueError, TypeError):
        return row
    with connect() as conn:
        conn.execute(
            """
            UPDATE runs
            SET status = 'EXPIRED', transcript_json = NULL, transcript_key = NULL,
                speakers_json = NULL, summary_json = NULL, summary_markdown = NULL,
                attributions_json = '{}', review_json = '{}', error = NULL
            WHERE id = ? AND status != 'EXPIRED'
            """,
            (row["id"],),
        )
        conn.execute("DELETE FROM revisions WHERE run_id = ?", (row["id"],))
    return get_run(row["id"], skip_expiry=True)


def get_run(run_id: str, *, skip_expiry: bool = False) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise KeyError(run_id)
    if not skip_expiry:
        row = _expire_if_due(row)
    return dict(row)


def list_runs(limit: int = 50, offset: int = 0, q: str | None = None) -> list[dict[str, Any]]:
    refresh_expired()
    q = (q or "").strip()
    with connect() as conn:
        if q:
            like = f"%{q}%"
            rows = conn.execute(
                """
                SELECT id, created_at, expires_at, status, language, title,
                       original_filename, duration_seconds, review_number,
                       summary_status, summary_review_number, summary_error, error,
                       is_demo
                FROM runs
                WHERE title LIKE ? OR original_filename LIKE ? OR id LIKE ?
                ORDER BY created_at DESC LIMIT ? OFFSET ?
                """,
                (like, like, like, limit, offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, expires_at, status, language, title,
                       original_filename, duration_seconds, review_number,
                       summary_status, summary_review_number, summary_error, error,
                       is_demo
                FROM runs ORDER BY created_at DESC LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
    return [dict(row) for row in rows]


def update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    unknown = set(fields) - _RUN_FIELDS
    if unknown:
        raise ValueError(f"Unknown fields: {sorted(unknown)}")
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE runs SET {assignments} WHERE id = ?",
            (*fields.values(), run_id),
        )


def delete_run(run_id: str) -> None:
    with connect() as conn:
        cur = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
        if cur.rowcount == 0:
            raise KeyError(run_id)


def fail_run(run_id: str, message: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE runs SET status = 'FAILED', error = ?
            WHERE id = ? AND status NOT IN ('REVIEW_READY', 'COMPLETED', 'EXPIRED', 'FAILED')
            """,
            (message, run_id),
        )


# ---------------------------------------------------------------------------
# Budget ledger (atomic)
# ---------------------------------------------------------------------------


def reserve_budget(
    *, run_id: str, phase: str, attempt: int, amount_usd: float, limit_usd: float, detail: str
) -> bool:
    # limit 0 => unlimited
    if limit_usd == 0:
        limit_ok = True
    else:
        limit_ok = False  # checked inside transaction
    amount = round(max(0.0, amount_usd), 6)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT 1 FROM ledger WHERE run_id = ? AND phase = ? AND attempt = ?",
            (run_id, phase, attempt),
        ).fetchone()
        if existing:
            conn.commit()
            return True
        if not limit_ok and limit_usd != 0:
            used = conn.execute("SELECT COALESCE(SUM(amount_usd), 0) FROM ledger").fetchone()[0]
            if used + amount > limit_usd:
                conn.rollback()
                return False
        conn.execute(
            """
            INSERT INTO ledger (run_id, phase, attempt, amount_usd, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (run_id, phase, attempt, amount, detail, iso()),
        )
        conn.commit()
    return True


def settle_budget(*, run_id: str, phase: str, attempt: int, amount_usd: float) -> None:
    amount = round(max(0.0, amount_usd), 6)
    with connect() as conn:
        conn.execute(
            "UPDATE ledger SET amount_usd = ? WHERE run_id = ? AND phase = ? AND attempt = ?",
            (amount, run_id, phase, attempt),
        )


def budget_used() -> float:
    with connect() as conn:
        return float(conn.execute("SELECT COALESCE(SUM(amount_usd), 0) FROM ledger").fetchone()[0])


def budget_summary(limit_usd: float) -> dict[str, float]:
    used = round(budget_used(), 4)
    if limit_usd == 0:
        return {"limit_usd": 0, "used_usd": used, "remaining_usd": float("inf")}
    return {
        "limit_usd": round(limit_usd, 4),
        "used_usd": used,
        "remaining_usd": round(max(0.0, limit_usd - used), 4),
    }


# ---------------------------------------------------------------------------
# Transcript / review / summary
# ---------------------------------------------------------------------------


def set_transcript(
    run_id: str,
    *,
    transcript: dict[str, Any],
    duration_seconds: float,
    transcript_key: str | None,
    stt_model: str,
) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE runs SET status = 'REVIEW_READY', transcript_json = ?,
                speakers_json = ?, duration_seconds = ?, transcript_key = ?,
                stt_model = ?, review_number = 1, attributions_json = '{}',
                review_json = '{}', review_updated_at = ?, error = NULL
            WHERE id = ? AND status != 'EXPIRED'
            """,
            (
                json.dumps(transcript, ensure_ascii=False),
                json.dumps(transcript.get("speakers", []), ensure_ascii=False),
                duration_seconds,
                transcript_key,
                stt_model,
                iso(),
                run_id,
            ),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO revisions
              (run_id, revision_number, created_at, speakers_json, corrections_json, text_edits_json)
            VALUES (?, 1, ?, '{}', '{}', '{}')
            """,
            (run_id, iso()),
        )


def save_review(
    run_id: str,
    *,
    expected_revision: int,
    speakers: dict[str, str],
    corrections: dict[str, str],
    text_edits: dict[str, str] | None = None,
) -> int:
    text_edits = text_edits or {}
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status, review_number, transcript_json FROM runs WHERE id = ?", (run_id,)
        ).fetchone()
        if row is None:
            conn.rollback()
            raise KeyError(run_id)
        if row["status"] not in ("REVIEW_READY", "COMPLETED"):
            conn.rollback()
            raise ValueError("Transcript not available for review.")
        if row["review_number"] != expected_revision:
            conn.rollback()
            raise RuntimeError("Revision changed: reload transcript.")
        transcript = json.loads(row["transcript_json"] or "{}")
        known_speakers = set(transcript.get("speakers") or [])
        segment_ids = {item["id"] for item in transcript.get("segments", [])}
        if not set(speakers).issubset(known_speakers):
            conn.rollback()
            raise ValueError("Unknown speaker in name map.")
        if not set(corrections).issubset(segment_ids):
            conn.rollback()
            raise ValueError("Unknown segment in corrections.")
        if not set(corrections.values()).issubset(known_speakers):
            conn.rollback()
            raise ValueError("Unknown speaker in corrections.")
        if text_edits and not set(text_edits).issubset(segment_ids):
            conn.rollback()
            raise ValueError("Unknown segment in text edits.")
        next_revision = expected_revision + 1
        cleaned_speakers = {k: v.strip() for k, v in speakers.items()}
        cleaned_text_edits = {k: v.strip() for k, v in text_edits.items()}
        review_payload = {
            "speakers": cleaned_speakers,
            "corrections": corrections,
            "text_edits": cleaned_text_edits,
        }
        # keep attributions_json for backward compat (speakers+corrections), review_json is canonical
        conn.execute(
            """
            UPDATE runs SET review_number = ?, attributions_json = ?, review_json = ?, review_updated_at = ?
            WHERE id = ?
            """,
            (
                next_revision,
                json.dumps(
                    {"speakers": cleaned_speakers, "corrections": corrections}, ensure_ascii=False
                ),
                json.dumps(review_payload, ensure_ascii=False),
                iso(),
                run_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO revisions (run_id, revision_number, created_at, speakers_json, corrections_json, text_edits_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                next_revision,
                iso(),
                json.dumps(cleaned_speakers, ensure_ascii=False),
                json.dumps(corrections, ensure_ascii=False),
                json.dumps(cleaned_text_edits, ensure_ascii=False),
            ),
        )
        conn.commit()
    return next_revision


# compat alias
save_attributions = save_review


def start_summary(run_id: str, *, attempt: int, model: str, review_number: int) -> None:
    update_run(
        run_id,
        summary_attempt=attempt,
        summary_model=model,
        summary_review_number=review_number,
        summary_status="SUMMARIZING",
        summary_error=None,
    )


def finish_summary(
    run_id: str,
    *,
    minutes: dict[str, Any],
    markdown: str,
    model: str,
    review_number: int,
) -> None:
    update_run(
        run_id,
        status="COMPLETED",
        summary_status="COMPLETED",
        summary_json=json.dumps(minutes, ensure_ascii=False),
        summary_markdown=markdown,
        summary_model=model,
        summary_review_number=review_number,
        summary_created_at=iso(),
        summary_error=None,
    )


def fail_summary(run_id: str, message: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            UPDATE runs SET summary_status = 'FAILED', summary_error = ?
            WHERE id = ? AND summary_status = 'SUMMARIZING'
            """,
            (message, run_id),
        )


def refresh_expired() -> None:
    now = iso()
    with connect() as conn:
        rows = conn.execute(
            "SELECT id FROM runs WHERE expires_at IS NOT NULL AND expires_at <= ? AND status != 'EXPIRED'",
            (now,),
        ).fetchall()
    for row in rows:
        get_run(row["id"])


def cleanup_old_runs() -> None:
    # Delete runs whose expires_at is >1 day in the past; for NULL expiry (keep forever) never delete
    cutoff = iso(utcnow() - timedelta(days=1))
    with connect() as conn:
        conn.execute(
            "DELETE FROM revisions WHERE run_id IN (SELECT id FROM runs WHERE expires_at IS NOT NULL AND expires_at < ?)",
            (cutoff,),
        )
        conn.execute("DELETE FROM runs WHERE expires_at IS NOT NULL AND expires_at < ?", (cutoff,))


# ---------------------------------------------------------------------------
# Jobs (M0 schema, runner in M1)
# ---------------------------------------------------------------------------


def create_job(
    *, run_id: str, kind: str, attempt: int = 1, status: str = "queued"
) -> dict[str, Any]:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO jobs (run_id, kind, attempt, status, created_at) VALUES (?, ?, ?, ?, ?)",
            (run_id, kind, attempt, status, iso()),
        )
        jid = cur.lastrowid
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
        return dict(row)


def get_job(job_id: int) -> dict[str, Any]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row is None:
        raise KeyError(job_id)
    return dict(row)


def list_jobs(run_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    with connect() as conn:
        if run_id and status:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ? AND status = ? ORDER BY created_at DESC",
                (run_id, status),
            ).fetchall()
        elif run_id:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ? ORDER BY created_at DESC", (run_id,)
            ).fetchall()
        elif status:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def update_job(job_id: int, **fields: Any) -> None:
    allowed = {"status", "error", "started_at", "finished_at", "attempt"}
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Unknown job fields: {unknown}")
    if not fields:
        return
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", (*fields.values(), job_id))


def requeue_interrupted_jobs() -> int:
    now = iso()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE jobs SET status = 'queued', started_at = NULL WHERE status = 'running'"
        )
        # also reset runs that were left in transient states? For M0 nothing else.
        return cur.rowcount or 0
