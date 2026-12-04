from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from vilma.transcripts import normalize_segments


class ProviderError(Exception):
    def __init__(self, msg: str, status: int | None = None, retryable: bool = False):
        super().__init__(msg)
        self.status = status
        self.retryable = retryable


# ------------------------------------------------------------------ helpers

def _headers(content_type: str | None = None, *, api_key: str) -> dict[str, str]:
    h: dict[str, str] = {"Authorization": f"Bearer {api_key}"}
    if content_type:
        h["Content-Type"] = content_type
    return h


def _require_key(key: str) -> None:
    if not key:
        raise ProviderError("API key not configured.", status=401, retryable=False)


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _retryable_status(code: int) -> bool:
    return code in (429, 500, 502, 503, 504)


def _http_error_message(exc: HTTPError, *, include_body: bool) -> str:
    if exc.code in (401, 403):
        return "Invalid API key or model not authorized."
    if exc.code == 404:
        return "Model not available."
    if exc.code == 429:
        return "Rate limit reached."
    if include_body:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
            msg = payload.get("error", {}).get("message") if isinstance(payload.get("error"), dict) else None
            msg = msg or payload.get("message")
            if isinstance(msg, str) and msg:
                return msg[:300]
        except Exception:
            pass
    return f"Upstream error ({exc.code})."


def _stt_config() -> tuple[str, str, str]:
    from vilma.config import get_config

    cfg = get_config()
    base_url = os.environ.get("VILMA_STT_BASE_URL", cfg.stt_base_url).strip().rstrip("/") or cfg.stt_base_url
    api_key = cfg.stt_api_key_effective
    model = os.environ.get("VILMA_STT_MODEL", cfg.stt_model).strip() or cfg.stt_model
    return base_url, api_key, model


def _chat_config() -> tuple[str, str, str]:
    from vilma.config import get_config

    cfg = get_config()
    base_url = os.environ.get("VILMA_CHAT_BASE_URL", cfg.chat_base_url).strip().rstrip("/") or cfg.chat_base_url
    api_key = cfg.chat_api_key_effective
    model = os.environ.get("VILMA_CHAT_MODEL", cfg.chat_model).strip() or cfg.chat_model
    return base_url, api_key, model


def _cost_from_response(payload: dict, headers: Any) -> float | None:
    # Check headers first
    for h in ("x-litellm-response-cost", "x-openrouter-cost"):
        v = headers.get(h) if hasattr(headers, "get") else None
        n = _number(v)
        if n is not None and n > 0:
            return n
    usage = payload.get("usage", {}) if isinstance(payload, dict) else {}
    if isinstance(usage, dict):
        for k in ("cost", "cost_usd"):
            n = _number(usage.get(k))
            if n is not None and n > 0:
                return n
    return None


def _do_request(request: Request, *, timeout: int = 30) -> tuple[dict, Any]:
    """Execute request with retry on retryable statuses."""
    max_attempts = 4
    for attempt in range(max_attempts):
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
                headers = response.headers
                return payload, headers
        except HTTPError as exc:
            if _retryable_status(exc.code) and attempt < max_attempts - 1:
                retry_after = exc.headers.get("Retry-After") if hasattr(exc, "headers") else None
                try:
                    delay = float(retry_after) if retry_after else (2**attempt)
                except (TypeError, ValueError):
                    delay = 2**attempt
                delay = min(delay, 30)
                time.sleep(delay)
                continue
            raise
        except (URLError, TimeoutError):
            if attempt < max_attempts - 1:
                time.sleep(2**attempt)
                continue
            raise
    raise ProviderError("Request failed after retries.")


# ------------------------------------------------------------------ public


def transcribe(audio: bytes, *, model: str | None = None, language: str | None = None) -> dict:
    base_url, api_key, default_model = _stt_config()
    _require_key(api_key)
    model = model or default_model

    fields: list[tuple[str, str]] = [
        ("model", model),
        ("response_format", "verbose_json"),
    ]
    # Only send language if not auto/empty
    if language and language not in ("auto", ""):
        fields.append(("language", language))
    fields.append(("diarize", "true"))
    # Send both forms for compat
    fields.append(("timestamp_granularities", "segment"))
    fields.append(("timestamp_granularities[]", "segment"))

    boundary = f"----vilma-{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode()
    )
    chunks.append(audio)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    body = b"".join(chunks)

    request = Request(
        f"{base_url}/audio/transcriptions",
        data=body,
        headers=_headers(f"multipart/form-data; boundary={boundary}", api_key=api_key),
        method="POST",
    )
    try:
        payload, headers = _do_request(request, timeout=120)
    except HTTPError as exc:
        raise ProviderError(_http_error_message(exc, include_body=True), status=exc.code, retryable=_retryable_status(exc.code)) from None
    except (URLError, TimeoutError):
        raise ProviderError("STT gateway unreachable.", retryable=True) from None

    usage = payload.get("usage", {}) if isinstance(payload, dict) else {}
    normalized = normalize_segments(payload)
    cost = _cost_from_response(payload, headers)
    if cost is None:
        cost = _number(usage.get("cost")) if isinstance(usage, dict) else None

    return {
        "segments": normalized,
        "text": payload.get("text", "") if isinstance(payload, dict) else "",
        "language": payload.get("language") if isinstance(payload, dict) else None,
        "usage": usage if isinstance(usage, dict) else {},
        "cost_usd": cost,
        "raw": payload,
    }


def chat_json(messages: list[dict], *, model: str | None = None, max_tokens: int = 3000) -> dict:
    base_url, api_key, default_model = _chat_config()
    _require_key(api_key)
    model = model or default_model

    use_json_mode = os.environ.get("VILMA_JSON_MODE", "").strip().lower() in ("1", "true", "yes", "on")

    def _make_payload(with_json_mode: bool) -> dict:
        p: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        if with_json_mode:
            p["response_format"] = {"type": "json_object"}
        return p

    def _do_chat(with_json_mode: bool) -> dict:
        payload = _make_payload(with_json_mode)
        request = Request(
            f"{base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers=_headers("application/json", api_key=api_key),
            method="POST",
        )
        try:
            result, headers = _do_request(request)
        except HTTPError as exc:
            # If json mode caused 400, caller handles fallback
            raise ProviderError(_http_error_message(exc, include_body=False), status=exc.code, retryable=_retryable_status(exc.code)) from None
        except (URLError, TimeoutError):
            raise ProviderError("Chat gateway unreachable.", retryable=True) from None

        try:
            content = result["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError("Gateway response missing content.") from None
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        usage = result.get("usage") or {}
        cost = _cost_from_response(result, headers)
        if cost is None and isinstance(usage, dict):
            cost = _number(usage.get("cost"))
        return {"content": content, "usage": usage if isinstance(usage, dict) else {}, "cost_usd": cost}

    if use_json_mode:
        try:
            return _do_chat(True)
        except ProviderError as exc:
            if exc.status == 400:
                return _do_chat(False)
            raise
    return _do_chat(False)


def list_models() -> list[str]:
    base_url, api_key, _ = _chat_config()
    # Fallback to STT config if chat has no key
    if not api_key:
        base_url, api_key, _ = _stt_config()
    _require_key(api_key)
    request = Request(
        f"{base_url}/models",
        headers=_headers("application/json", api_key=api_key),
        method="GET",
    )
    try:
        payload, _ = _do_request(request)
    except HTTPError as exc:
        raise ProviderError(_http_error_message(exc, include_body=False), status=exc.code) from None
    except (URLError, TimeoutError):
        raise ProviderError("Gateway unreachable.") from None
    data = payload.get("data", []) if isinstance(payload, dict) else []
    return sorted(item["id"] for item in data if isinstance(item, dict) and isinstance(item.get("id"), str))


def estimate_cost(usage: dict, fallback_cost: float | None) -> float:
    if fallback_cost is not None and fallback_cost > 0:
        return float(fallback_cost)
    # Try env-based pricing if available
    input_price = _number(os.environ.get("VILMA_LLM_INPUT_USD_PER_MTOK"), 0) or 0
    output_price = _number(os.environ.get("VILMA_LLM_OUTPUT_USD_PER_MTOK"), 0) or 0
    if input_price or output_price:
        inp = _number(usage.get("prompt_tokens"), 0) or 0
        out = _number(usage.get("completion_tokens"), 0) or 0
        return round(inp * input_price / 1_000_000 + out * output_price / 1_000_000, 6)
    return 0.0


def extract_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].lstrip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end < start:
        raise ValueError("No JSON in response.")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("JSON response is not an object.")
    return value
