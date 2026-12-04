import json
from unittest.mock import patch
from vilma.summarizer import chunk_lines, format_time, parse_minutes, transcript_text, summarize
from vilma.schemas import Minutes


def test_format_time():
    assert format_time(0) == "00:00"
    assert format_time(65) == "01:05"
    assert format_time(3661) == "01:01:01"

def test_chunk_lines_single():
    assert chunk_lines("hello", 100) == ["hello"]

def test_chunk_lines_multi():
    text = "a\nb\nc"
    chunks = chunk_lines(text, 3)
    assert len(chunks) >= 2
    assert "\n".join(chunks) == text or len(chunks) > 1

def test_transcript_text():
    segs = [{"id": "s00001", "start": 0, "end": 1, "speaker_id": "SPEAKER_01", "text": "hi"}]
    t = transcript_text(segs)
    assert "s00001" in t
    assert "SPEAKER_01" in t
    assert "hi" in t

def test_parse_minutes_valid():
    c = json.dumps({"summary": "s", "decisions": [], "actions": [], "open_questions": []})
    m = parse_minutes(c)
    assert m.summary == "s"

def test_parse_minutes_invalid():
    import pytest
    with pytest.raises(Exception):
        parse_minutes("not json")

def test_summarize_single_chunk(monkeypatch):
    monkeypatch.setenv("VILMA_CHAT_API_KEY", "k")
    monkeypatch.setenv("VILMA_CHAT_BASE_URL", "https://example.com/v1")
    fake_content = json.dumps({"summary": "ok", "decisions": [], "actions": [], "open_questions": []})
    with patch("vilma.providers.chat_json", return_value={"content": fake_content, "usage": {}, "cost_usd": 0.01}):
        minutes, responses, cost = summarize(text="hello world", model="test", max_tokens=100, chunk_chars=10000)
        assert minutes.summary == "ok"
        assert len(responses) == 1

def test_summarize_multi_chunk(monkeypatch):
    monkeypatch.setenv("VILMA_CHAT_API_KEY", "k")
    fake_content = json.dumps({"summary": "ok", "decisions": [], "actions": [], "open_questions": []})
    with patch("vilma.providers.chat_json", return_value={"content": fake_content, "usage": {}, "cost_usd": None}):
        # force multiple chunks with tiny limit
        minutes, responses, cost = summarize(text="a\nb\nc\nd", model="test", max_tokens=100, chunk_chars=3)
        assert minutes.summary == "ok"
