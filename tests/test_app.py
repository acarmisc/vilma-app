"""Integration tests for vilma.app — ported from PoC test_api.py + new routes."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vilma.app import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VILMA_DB_PATH", str(tmp_path / "vilma.db"))
    monkeypatch.setenv("VILMA_TOKEN", "")
    monkeypatch.setenv("VILMA_API_KEY", "")
    monkeypatch.setenv("VILMA_STT_MODEL", "")
    monkeypatch.setenv("VILMA_CHAT_MODEL", "")
    from vilma.config import get_config

    get_config.cache_clear()
    from vilma import store

    store.init_db()
    with TestClient(app) as c:
        yield c
    get_config.cache_clear()


def test_healthz_and_readyz(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    r = client.get("/readyz")
    assert r.status_code == 200


def test_api_status(client):
    r = client.get("/api/status")
    assert r.status_code == 200
    assert "budget" in r.json()
    assert "storage" in r.json()


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Vilma" in r.text


def test_missing_run_is_404(client):
    r = client.get("/api/runs/nonexistent123")
    assert r.status_code == 404


def test_create_list_get_run(client):
    r = client.post("/api/runs", json={
        "filename": "meeting.mp4",
        "content_type": "video/mp4",
        "size_bytes": 1000,
        "language": "it",
    })
    assert r.status_code == 200
    run_id = r.json()["run"]["id"]
    assert "upload" in r.json()
    assert r.json()["upload"]["method"] == "PUT"

    r = client.get("/api/runs")
    assert r.status_code == 200
    assert len(r.json()["runs"]) == 1

    r = client.get(f"/api/runs/{run_id}")
    assert r.status_code == 200
    assert r.json()["run"]["id"] == run_id


def test_create_any_content_type(client):
    """Fix #5: any content type accepted."""
    for ct in ["audio/mpeg", "audio/wav", "video/webm"]:
        r = client.post("/api/runs", json={
            "filename": "audio.mp3",
            "content_type": ct,
            "size_bytes": 500,
        })
        assert r.status_code == 200, f"content_type {ct} rejected: {r.text}"


def test_upload_and_delete(client):
    r = client.post("/api/runs", json={"filename": "test.mp4", "content_type": "video/mp4", "size_bytes": 1000})
    run_id = r.json()["run"]["id"]
    r = client.put(f"/api/runs/{run_id}/upload", content=b"fake content", headers={"content-type": "video/mp4"})
    assert r.status_code == 200
    r = client.get(f"/api/runs/{run_id}/media")
    assert r.status_code == 200
    r = client.delete(f"/api/runs/{run_id}")
    assert r.status_code == 200
    assert r.json()["deleted"] == run_id
    r = client.get(f"/api/runs/{run_id}")
    assert r.status_code == 404


def test_patch_run(client):
    r = client.post("/api/runs", json={"filename": "m.mp4", "content_type": "video/mp4", "size_bytes": 500, "title": "Old"})
    run_id = r.json()["run"]["id"]
    r = client.patch(f"/api/runs/{run_id}", json={"title": "New title"})
    assert r.status_code == 200
    assert r.json()["run"]["title"] == "New title"
    r = client.patch(f"/api/runs/{run_id}", json={"meeting_date": "2026-12-04"})
    assert r.status_code == 200


def test_list_pagination_and_search(client):
    """Fix #8: limit/offset/q."""
    for i in range(3):
        client.post("/api/runs", json={"filename": f"file{i}.mp4", "content_type": "video/mp4", "size_bytes": 100, "title": f"Meeting {i}"})
    r = client.get("/api/runs?limit=2")
    assert len(r.json()["runs"]) == 2
    r = client.get("/api/runs?limit=2&offset=2")
    assert len(r.json()["runs"]) == 1
    r = client.get("/api/runs?q=Meeting 1")
    assert len(r.json()["runs"]) == 1


def test_transcript_not_ready(client):
    r = client.post("/api/runs", json={"filename": "m.mp4", "content_type": "video/mp4", "size_bytes": 500})
    run_id = r.json()["run"]["id"]
    r = client.get(f"/api/runs/{run_id}/transcript")
    assert r.status_code == 409


def test_transcribe_requires_config(client):
    r = client.post("/api/runs", json={"filename": "m.mp4", "content_type": "video/mp4", "size_bytes": 500})
    run_id = r.json()["run"]["id"]
    client.put(f"/api/runs/{run_id}/upload", content=b"fake", headers={"content-type": "video/mp4"})
    r = client.post(f"/api/runs/{run_id}/transcribe")
    assert r.status_code == 400


def test_full_transcribe_review_export_flow(client, monkeypatch):
    monkeypatch.setenv("VILMA_API_KEY", "test-key")
    monkeypatch.setenv("VILMA_STT_MODEL", "test-model")
    monkeypatch.setenv("VILMA_CHAT_MODEL", "test-chat")
    from vilma.config import get_config

    get_config.cache_clear()
    r = client.post("/api/runs", json={"filename": "m.mp4", "content_type": "video/mp4", "size_bytes": 500})
    run_id = r.json()["run"]["id"]
    client.put(f"/api/runs/{run_id}/upload", content=b"fake", headers={"content-type": "video/mp4"})
    fake_probe = {"duration_seconds": 5.0, "format_name": "mp4", "has_audio": True}
    fake_transcribe = {
        "segments": [{"start": 0.0, "end": 2.0, "speaker_id": "spk0", "text": "Hello world"}],
        "text": "Hello world", "language": "en", "usage": {}, "cost_usd": 0.001, "raw": {},
    }
    with patch("vilma.jobs._probe", return_value=fake_probe), \
         patch("vilma.jobs._extract_audio", return_value=b"audio"), \
         patch("vilma.jobs._transcribe", return_value=fake_transcribe):
        r = client.post(f"/api/runs/{run_id}/transcribe")
        assert r.status_code == 202
        import time

        time.sleep(0.8)
        r = client.get(f"/api/runs/{run_id}")
        assert r.json()["run"]["status"] == "REVIEW_READY"
        r = client.get(f"/api/runs/{run_id}/transcript")
        assert r.status_code == 200
        assert len(r.json()["segments"]) == 1
        rn = r.json()["review_number"]
        r = client.put(f"/api/runs/{run_id}/review", json={
            "expected_revision": rn, "speakers": {"SPEAKER_01": "Alice"}, "corrections": {},
        })
        assert r.status_code == 200
        assert r.json()["review_number"] == 2
        r = client.put(f"/api/runs/{run_id}/attributions", json={
            "expected_revision": 2, "speakers": {"SPEAKER_01": "Alice"}, "corrections": {},
        })
        assert r.status_code == 200
        for ext in ("json", "txt", "srt", "vtt"):
            r = client.get(f"/api/runs/{run_id}/transcript.{ext}")
            assert r.status_code == 200, f"transcript.{ext} failed: {r.text[:200]}"
        fake_minutes = {
            "summary": "Summary here.",
            "decisions": [{"text": "Decided X", "segment_ids": ["s00001"]}],
            "actions": [], "open_questions": [],
        }
        import vilma.schemas

        mins = vilma.schemas.Minutes.model_validate(fake_minutes)
        with patch("vilma.jobs._summarize_text", return_value=(mins, [], 0.001)):
            r = client.post(f"/api/runs/{run_id}/summarize", json={"expected_revision": 3})
            assert r.status_code == 202
            time.sleep(0.8)
            r = client.get(f"/api/runs/{run_id}/minutes")
            assert r.status_code == 200
            assert r.json()["minutes"]["summary"] == "Summary here."
            r = client.get(f"/api/runs/{run_id}/minutes.md")
            assert r.status_code == 200
            assert "Summary here" in r.text
    get_config.cache_clear()


def test_csp_headers(client):
    r = client.get("/api/status")
    assert "Content-Security-Policy" in r.headers
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_delete_nonexistent(client):
    r = client.delete("/api/runs/doesnotexist123")
    assert r.status_code == 404
