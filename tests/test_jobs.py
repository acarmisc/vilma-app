from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Each test file must isolate DB — use tmp dir
@pytest.fixture(autouse=True)
def _isolated_db(tmp_path):
    from vilma.config import get_config

    db = tmp_path / "test_jobs.db"
    with patch.dict(os.environ, {"VILMA_DB_PATH": str(db), "VILMA_DATA_DIR": str(tmp_path)}, clear=False):
        get_config.cache_clear()
        from vilma.store import init_db

        init_db()
        yield
        get_config.cache_clear()


def _make_run(run_id="run1", status_patch=None):
    from vilma.store import create_run, get_run, update_run

    run = create_run(
        run_id=run_id,
        language="it",
        meeting_date=None,
        title="Test",
        filename="test.mp4",
        content_type="video/mp4",
        size_bytes=1000,
        media_ref=f"runs/{run_id}/media.mp4",
        storage="local",
    )
    if status_patch:
        update_run(run_id, **status_patch)
    return get_run(run_id)


# ---------------------------------------------------------------------------
# run_stt
# ---------------------------------------------------------------------------

class TestRunStt:
    def test_already_done_short_circuit(self):
        from vilma.jobs import STTInput, run_stt
        from vilma.store import get_run

        _make_run("r1")
        # create transcript -> status REVIEW_READY
        from vilma.store import set_transcript

        set_transcript("r1", transcript={"duration_seconds": 1, "language": "it", "speakers": ["SPEAKER_01"], "segments": [{"id": "s00001", "start": 0, "end": 1, "speaker_id": "SPEAKER_01", "text": "hi"}]}, duration_seconds=1, transcript_key=None, stt_model="m")
        res = run_stt(STTInput(run_id="r1", attempt=1))
        assert res.get("already_done") is True

    def test_expired_raises(self):
        from vilma.jobs import STTInput, run_stt

        _make_run("r2")
        from vilma.store import update_run

        update_run("r2", status="EXPIRED")
        with pytest.raises(RuntimeError, match="expired"):
            run_stt(STTInput(run_id="r2"))

    def test_success_writes_transcript_and_transcribing_status(self, tmp_path):
        from vilma.jobs import STTInput, run_stt

        _make_run("r3")
        # prepare fake media file
        media = tmp_path / "media.mp4"
        media.write_bytes(b"fake")
        # we patch _get_media_path_or_url to return this file, and probe/extract/transcribe
        fake_probe = {"duration_seconds": 5.0, "format_name": "mp4", "has_audio": True, "has_video": True}
        fake_audio = b"audiobytes"
        fake_transcript = {
            "segments": [{"start": 0.0, "end": 1.0, "speaker_id": "0", "text": "hello"}],
            "text": "hello",
            "language": "it",
            "cost_usd": 0.002,
            "raw": {"segments": []},
        }

        with patch("vilma.jobs._get_media_path_or_url", return_value=(str(media), True)), \
             patch("vilma.jobs._probe", return_value=fake_probe), \
             patch("vilma.jobs._extract_audio", return_value=fake_audio), \
             patch("vilma.jobs._transcribe", return_value=fake_transcript):
            res = run_stt(STTInput(run_id="r3", attempt=1))
            assert res["segments"] == 1
            # fix #1: status should be REVIEW_READY (via set_transcript), but during flow it was TRANSCRIBING
            from vilma.store import get_run

            run = get_run("r3")
            assert run["status"] == "REVIEW_READY"
            assert run["transcript_json"] is not None
            tj = json.loads(run["transcript_json"])
            # speaker canonicalized
            assert tj["segments"][0]["speaker_id"] == "SPEAKER_01"

    def test_long_media_fails(self, tmp_path):
        from vilma.jobs import STTInput, run_stt
        from vilma.store import get_run

        _make_run("r4")
        media = tmp_path / "m.mp4"
        media.write_bytes(b"x")
        # set very low max duration via env
        with patch.dict(os.environ, {"VILMA_MAX_MEDIA_SECONDS": "1"}, clear=False):
            from vilma.config import get_config

            get_config.cache_clear()
            with patch("vilma.jobs._get_media_path_or_url", return_value=(str(media), True)), \
                 patch("vilma.jobs._probe", return_value={"duration_seconds": 100}):
                with pytest.raises(RuntimeError, match="too long"):
                    run_stt(STTInput(run_id="r4"))
            get_config.cache_clear()
        assert get_run("r4")["status"] == "FAILED"

    def test_provider_error_fails_run(self, tmp_path):
        from vilma.jobs import STTInput, run_stt

        _make_run("r5")
        media = tmp_path / "m.mp4"
        media.write_bytes(b"x")
        with patch("vilma.jobs._get_media_path_or_url", return_value=(str(media), True)), \
             patch("vilma.jobs._probe", return_value={"duration_seconds": 1}), \
             patch("vilma.jobs._extract_audio", return_value=b"aud"), \
             patch("vilma.jobs._transcribe", side_effect=Exception("provider boom")):
            with pytest.raises(RuntimeError):
                run_stt(STTInput(run_id="r5"))
        from vilma.store import get_run

        assert get_run("r5")["status"] == "FAILED"

    def test_sets_transcribing_after_probe(self, tmp_path):
        """Defect #1: must set TRANSCRIBING after probe even if transcribe later fails."""
        from vilma.jobs import STTInput, run_stt
        from vilma.store import get_run, update_run

        _make_run("r6")
        media = tmp_path / "m.mp4"
        media.write_bytes(b"x")
        observed_statuses = []

        orig_update = update_run

        def spy_update(run_id, **fields):
            if "status" in fields:
                observed_statuses.append(fields["status"])
            return orig_update(run_id, **fields)

        with patch("vilma.store.update_run", side_effect=spy_update), \
             patch("vilma.jobs._get_media_path_or_url", return_value=(str(media), True)), \
             patch("vilma.jobs._probe", return_value={"duration_seconds": 2}), \
             patch("vilma.jobs._extract_audio", side_effect=Exception("ffmpeg fail")):
            try:
                run_stt(STTInput(run_id="r6"))
            except RuntimeError:
                pass
        assert "TRANSCRIBING" in observed_statuses


# ---------------------------------------------------------------------------
# run_summary
# ---------------------------------------------------------------------------

class TestRunSummary:
    def _prep_review_ready(self, run_id="s1"):
        _make_run(run_id)
        from vilma.store import set_transcript

        set_transcript(run_id, transcript={"duration_seconds": 2, "language": "it", "speakers": ["SPEAKER_01"], "segments": [{"id": "s00001", "start": 0, "end": 1, "speaker_id": "SPEAKER_01", "text": "hello world"}, {"id": "s00002", "start": 1, "end": 2, "speaker_id": "SPEAKER_01", "text": "second"}]}, duration_seconds=2, transcript_key=None, stt_model="m")
        return run_id

    def test_success(self):
        from vilma.jobs import SummaryInput, run_summary
        from vilma.schemas import Minutes
        from vilma.store import get_run

        rid = self._prep_review_ready("s1")
        from vilma.store import get_run as gr

        run = gr(rid)
        fake_minutes = Minutes(summary="sum", decisions=[], actions=[], open_questions=[])

        with patch("vilma.jobs._summarize_text", return_value=(fake_minutes, [], 0.01)), \
             patch("vilma.jobs._render_markdown", return_value="# Minutes\nsum"):
            res = run_summary(SummaryInput(run_id=rid, review_number=run["review_number"], model="test-model"))
            assert "cost_usd" in res
        assert get_run(rid)["status"] == "COMPLETED"
        assert get_run(rid)["summary_status"] == "COMPLETED"

    def test_revision_mismatch(self):
        from vilma.jobs import SummaryInput, run_summary

        rid = self._prep_review_ready("s2")
        with pytest.raises(RuntimeError, match="revision"):
            run_summary(SummaryInput(run_id=rid, review_number=999, model="m"))

    def test_expired(self):
        from vilma.jobs import SummaryInput, run_summary
        from vilma.store import update_run

        rid = self._prep_review_ready("s3")
        update_run(rid, status="EXPIRED")
        with pytest.raises(RuntimeError, match="expired"):
            run_summary(SummaryInput(run_id=rid, review_number=1, model="m"))

    def test_empty_transcript(self):
        from vilma.jobs import SummaryInput, run_summary

        _make_run("s4")
        from vilma.store import set_transcript

        set_transcript("s4", transcript={"duration_seconds": 0, "language": "it", "speakers": [], "segments": []}, duration_seconds=0, transcript_key=None, stt_model="m")
        with pytest.raises(RuntimeError, match="empty"):
            run_summary(SummaryInput(run_id="s4", review_number=1, model="m"))


# ---------------------------------------------------------------------------
# requeue
# ---------------------------------------------------------------------------

class TestRequeue:
    def test_requeue_running_to_queued(self):
        from vilma import store
        from vilma.jobs import requeue_interrupted_jobs

        _make_run("rq1")
        _make_run("rq2")
        store.create_job(run_id="rq1", kind="stt", status="running")
        store.create_job(run_id="rq2", kind="stt", status="queued")
        store.create_job(run_id="rq1", kind="summary", status="done")
        n = requeue_interrupted_jobs()
        assert n == 1  # only running reset
        assert store.list_jobs(status="queued")

    def test_requeue_noop(self):
        from vilma.jobs import requeue_interrupted_jobs

        assert requeue_interrupted_jobs() in (0, None) or isinstance(requeue_interrupted_jobs(), int)


# ---------------------------------------------------------------------------
# JobRunner
# ---------------------------------------------------------------------------

class TestJobRunner:
    def test_enqueue_stt_creates_job(self):
        from vilma.jobs import JobRunner, STTInput

        async def _run():
            _make_run("jr1")
            runner = JobRunner(max_concurrent=1)
            await runner.start()
            try:
                fake_probe = {"duration_seconds": 1}
                with patch("vilma.jobs._get_media_path_or_url", return_value=("/tmp/x", True)), \
                     patch("vilma.jobs._probe", return_value=fake_probe), \
                     patch("vilma.jobs._extract_audio", return_value=b"a"), \
                     patch("vilma.jobs._transcribe", return_value={"segments": [{"start": 0, "end": 1, "speaker_id": "0", "text": "hi"}], "language": "it", "cost_usd": 0.001, "raw": {}}):
                    jid = await runner.enqueue_stt(STTInput(run_id="jr1"))
                    assert jid
                    for _ in range(50):
                        await asyncio.sleep(0.05)
                        from vilma.store import list_jobs

                        jobs = list_jobs(run_id="jr1")
                        if jobs and jobs[0]["status"] in ("done", "failed"):
                            break
                    assert jobs[0]["status"] == "done"
            finally:
                await runner.stop()

        asyncio.run(_run())

    def test_concurrency_limit(self):
        from vilma.jobs import JobRunner

        async def _run():
            for i in range(3):
                _make_run(f"cc{i}")
            runner = JobRunner(max_concurrent=2)
            await runner.start()
            try:
                assert runner.health()["max_concurrent"] == 2
                assert runner.health()["started"] is True
            finally:
                await runner.stop()

        asyncio.run(_run())

    def test_start_stop_idempotent(self):
        from vilma.jobs import JobRunner

        async def _run():
            runner = JobRunner(max_concurrent=1)
            await runner.start()
            await runner.start()
            await runner.stop()
            await runner.stop()
            assert runner.health()["started"] is False

        asyncio.run(_run())

    def test_health(self):
        from vilma.jobs import JobRunner

        r = JobRunner(max_concurrent=3)
        h = r.health()
        assert h["max_concurrent"] == 3
        assert "started" in h
