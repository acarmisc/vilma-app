from __future__ import annotations

from datetime import timedelta

import pytest

from vilma import store
from vilma.config import get_config


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_DB_PATH", str(tmp_path / "test.db"))
    get_config.cache_clear()
    store.init_db()
    yield
    get_config.cache_clear()


TRANSCRIPT = {
    "duration_seconds": 12.0,
    "language": "it",
    "speakers": ["speaker_1", "speaker_2"],
    "segments": [
        {"id": "s00001", "start": 0.0, "end": 4.0, "speaker_id": "speaker_1", "text": "Ciao"},
        {"id": "s00002", "start": 4.0, "end": 8.0, "speaker_id": "speaker_2", "text": "Bene"},
    ],
}


def make_run(run_id="run-1", title=None, **kw):
    return store.create_run(
        run_id=run_id,
        language="it",
        meeting_date=None,
        title=title,
        filename="test.mp4",
        content_type="video/mp4",
        size_bytes=100,
        media_ref=f"runs/{run_id}/media",
        retention_days=7,
        **kw,
    )


def test_review_increments_and_validates(db):
    make_run()
    store.set_transcript(
        "run-1",
        transcript=TRANSCRIPT,
        duration_seconds=12.0,
        transcript_key=None,
        stt_model="test-model",
    )
    revision = store.save_review(
        "run-1",
        expected_revision=1,
        speakers={"speaker_1": "Giulia"},
        corrections={"s00002": "speaker_1"},
    )
    assert revision == 2
    run = store.get_run("run-1")
    assert run["review_number"] == 2
    # compat alias
    assert run["attributions_json"]
    with pytest.raises(RuntimeError):
        store.save_review("run-1", expected_revision=1, speakers={}, corrections={})
    with pytest.raises(ValueError):
        store.save_review(
            "run-1", expected_revision=2, speakers={}, corrections={"s99999": "speaker_1"}
        )
    # text_edits
    rev3 = store.save_review(
        "run-1", expected_revision=2, speakers={}, corrections={}, text_edits={"s00001": "Ciao!"}
    )
    assert rev3 == 3


def test_text_edits_validation(db):
    make_run()
    store.set_transcript(
        "run-1", transcript=TRANSCRIPT, duration_seconds=12.0, transcript_key=None, stt_model="m"
    )
    with pytest.raises(ValueError):
        store.save_review(
            "run-1", expected_revision=1, speakers={}, corrections={}, text_edits={"bad-id": "x"}
        )


def test_budget_is_reserved_atomically(db):
    make_run()
    assert store.reserve_budget(
        run_id="run-1", phase="stt", attempt=1, amount_usd=1.0, limit_usd=1.5, detail="test"
    )
    assert not store.reserve_budget(
        run_id="run-1", phase="stt", attempt=2, amount_usd=1.0, limit_usd=1.5, detail="test"
    )
    assert store.budget_used() == 1.0
    store.settle_budget(run_id="run-1", phase="stt", attempt=1, amount_usd=0.4)
    assert store.budget_used() == 0.4


def test_budget_unlimited_when_zero(db):
    make_run()
    # limit 0 => unlimited
    assert store.reserve_budget(
        run_id="run-1", phase="stt", attempt=1, amount_usd=10.0, limit_usd=0, detail="x"
    )
    assert store.reserve_budget(
        run_id="run-1", phase="stt", attempt=2, amount_usd=999.0, limit_usd=0, detail="x"
    )
    assert store.budget_used() == 1009.0


def test_expiry_deletes_content_and_cleanup_removes_metadata(db):
    make_run()
    store.set_transcript(
        "run-1", transcript=TRANSCRIPT, duration_seconds=12.0, transcript_key=None, stt_model="m"
    )
    past = store.iso(store.utcnow() - timedelta(seconds=1))
    with store.connect() as conn:
        conn.execute("UPDATE runs SET expires_at = ? WHERE id = 'run-1'", (past,))
    run = store.get_run("run-1")
    assert run["status"] == "EXPIRED"
    assert run["transcript_json"] is None

    older = store.iso(store.utcnow() - timedelta(days=3))
    with store.connect() as conn:
        conn.execute("UPDATE runs SET expires_at = ? WHERE id = 'run-1'", (older,))
    store.cleanup_old_runs()
    with pytest.raises(KeyError):
        store.get_run("run-1")


def test_retention_zero_means_never_expires(db):
    # retention 0 => expires_at NULL, refresh_expired must not expire it
    store.create_run(
        run_id="run-2",
        language="it",
        meeting_date=None,
        title=None,
        filename="a.mp4",
        content_type="video/mp4",
        size_bytes=10,
        retention_days=0,
    )
    run = store.get_run("run-2")
    assert run["expires_at"] is None
    store.refresh_expired()
    run2 = store.get_run("run-2")
    assert run2["status"] == "UPLOADING"


def test_delete_run(db):
    make_run()
    store.delete_run("run-1")
    with pytest.raises(KeyError):
        store.get_run("run-1")
    with pytest.raises(KeyError):
        store.delete_run("run-1")


def test_jobs_lifecycle(db):
    make_run()
    j = store.create_job(run_id="run-1", kind="transcribe")
    assert j["status"] == "queued"
    fetched = store.get_job(j["id"])
    assert fetched["run_id"] == "run-1"
    store.update_job(j["id"], status="running", started_at=store.iso())
    store.update_job(j["id"], status="done", finished_at=store.iso())
    jobs = store.list_jobs(run_id="run-1")
    assert len(jobs) == 1
    assert jobs[0]["status"] == "done"


def test_list_runs_pagination_and_search(db):
    for i in range(5):
        make_run(run_id=f"r{i}", **{"title": f"Meeting {i}" if i % 2 == 0 else "Other"})
    results = store.list_runs(limit=2, offset=0)
    assert len(results) == 2
    results2 = store.list_runs(limit=10, offset=0, q="Meeting")
    assert all("Meeting" in r["title"] for r in results2)
    assert len(results2) == 3
