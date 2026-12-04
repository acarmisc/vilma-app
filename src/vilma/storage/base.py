from __future__ import annotations

from typing import Any, Protocol
from urllib.parse import unquote, urlparse

from vilma.config import get_config


class StorageError(Exception):
    """User-facing storage error (English)."""


class Storage(Protocol):
    kind: str  # "local" | "s3"

    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict[str, Any]: ...
    def presign_get(self, key: str, expires: int = 3600) -> str: ...
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...
    def get_bytes(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
    def exists(self, key: str) -> bool: ...
    def health(self) -> dict[str, Any]: ...
    def media_url(self, key: str) -> str: ...
    def write_upload(self, key: str, stream: Any, content_type: str, size: int) -> None: ...


# ---- key helpers (S3-compatible layout) ----


def object_key(run_id: str, leaf: str) -> str:
    prefix = get_config().s3_prefix
    return f"{prefix}/{run_id}/{leaf}"


def media_key(run_id: str) -> str:
    return object_key(run_id, "source.mp4")


def transcript_key(run_id: str) -> str:
    return object_key(run_id, "transcript.json")


def raw_transcript_key(run_id: str) -> str:
    return transcript_key(run_id)


def parse_s3_uri(uri: str) -> tuple[str, str]:
    """Parse s3://bucket/key or https://bucket.s3.* URLs.

    Returns (bucket, key).
    """
    parsed = urlparse(uri)
    if parsed.scheme == "s3":
        return parsed.netloc, unquote(parsed.path.lstrip("/"))
    host = parsed.netloc
    path = unquote(parsed.path.lstrip("/"))
    if host.startswith("s3.") or host.startswith("s3-"):
        bucket, _, key = path.partition("/")
        return bucket, key
    if ".s3." in host:
        bucket = host.split(".s3.", 1)[0]
        return bucket, path
    # fallback: treat host as bucket
    return host, path


def _safe_message(exc: Exception) -> str:
    code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
    # boto3 ClientError stores response dict; also handle string code fallback
    if not code and hasattr(exc, "args") and exc.args:
        # some errors embed code in args
        code = str(exc.args[0]) if exc.args else None
    if code in {"AccessDenied", "AccessDeniedException"}:
        return "Missing AWS permission."
    if code in {"ExpiredToken", "ExpiredTokenException"}:
        return "AWS session expired."
    if code in {"NoSuchKey", "404", "NotFound", "NoSuchBucket"}:
        return "S3 object not found."
    if code in {"Throttling", "ThrottlingException"}:
        return "AWS service temporarily throttled."
    return "AWS error."
