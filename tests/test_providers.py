import json
import os
from unittest.mock import MagicMock, patch, mock_open
import pytest
from vilma.providers import ProviderError, estimate_cost, extract_json


def test_extract_json_plain():
    assert extract_json('{"a": 1}') == {"a": 1}

def test_extract_json_fence():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}

def test_extract_json_embedded():
    assert extract_json('hello {"a": 1} world') == {"a": 1}

def test_extract_json_no_json():
    with pytest.raises(ValueError):
        extract_json("no json here")

def test_extract_json_not_object():
    with pytest.raises(ValueError):
        extract_json("[1,2]")

def test_estimate_cost_fallback():
    assert estimate_cost({"prompt_tokens": 100}, 0.05) == 0.05
    assert estimate_cost({"prompt_tokens": 100}, None) == 0.0

def test_estimate_cost_priced(monkeypatch):
    monkeypatch.setenv("VILMA_LLM_INPUT_USD_PER_MTOK", "1.0")
    monkeypatch.setenv("VILMA_LLM_OUTPUT_USD_PER_MTOK", "2.0")
    c = estimate_cost({"prompt_tokens": 1000000, "completion_tokens": 1000000}, None)
    assert c == 3.0


# -- transcribe / chat_json mocked via urlopen --

def _mock_response(payload, headers=None):
    m = MagicMock()
    m.__enter__ = lambda s: s
    m.__exit__ = MagicMock(return_value=False)
    m.headers = headers or {}
    # json.load will read from m
    # We patch urlopen to return this
    m._payload = payload
    return m

def test_transcribe_success(monkeypatch):
    monkeypatch.setenv("VILMA_STT_API_KEY", "test-key")
    monkeypatch.setenv("VILMA_STT_BASE_URL", "https://example.com/v1")
    payload = {"text": "hi", "language": "it", "segments": [{"start": 0, "end": 1, "speaker_id": "s1", "text": "hi"}], "usage": {}, "words": []}
    import vilma.providers as prov
    fake_resp = _mock_response(payload, {"x-openrouter-cost": "0.01"})
    with patch.object(prov, "urlopen", return_value=fake_resp):
        with patch("json.load", return_value=payload):
            r = prov.transcribe(b"fakeaudio")
            assert r["text"] == "hi"
            assert len(r["segments"]) == 1
            assert r["cost_usd"] == 0.01

def test_chat_json_success(monkeypatch):
    monkeypatch.setenv("VILMA_CHAT_API_KEY", "test-key")
    monkeypatch.setenv("VILMA_CHAT_BASE_URL", "https://example.com/v1")
    payload = {"choices": [{"message": {"content": '{"summary":"ok","decisions":[],"actions":[],"open_questions":[]}'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    import vilma.providers as prov
    from vilma.config import get_config as _gc
    _gc.cache_clear()
    fake_resp = _mock_response(payload, {})
    with patch.object(prov, "urlopen", return_value=fake_resp):
        with patch("json.load", return_value=payload):
            r = prov.chat_json([{"role": "user", "content": "hi"}])
            assert "summary" in r["content"]
    _gc.cache_clear()

def test_transcribe_no_key(monkeypatch):
    monkeypatch.setenv("VILMA_STT_API_KEY", "")
    monkeypatch.setenv("VILMA_API_KEY", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    # clear config cache
    from vilma.config import get_config
    get_config.cache_clear()
    import vilma.providers as prov
    with pytest.raises(ProviderError):
        prov.transcribe(b"x")
    get_config.cache_clear()

def test_retryable_status():
    from vilma.providers import _retryable_status
    assert _retryable_status(429) is True
    assert _retryable_status(500) is True
    assert _retryable_status(400) is False
