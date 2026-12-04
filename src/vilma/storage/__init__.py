from __future__ import annotations

from vilma.storage.base import (
    Storage,
    StorageError,
    media_key,
    object_key,
    parse_s3_uri,
    transcript_key,
)
from vilma.storage.local import LocalStorage

__all__ = ["Storage", "StorageError", "LocalStorage", "get_storage", "media_key", "object_key", "transcript_key", "parse_s3_uri"]


def get_storage() -> Storage:
    """Return storage backend based on fresh config.

    Reads VILMA_STORAGE from config on each call (no static cache).
    """
    from vilma.config import get_config

    cfg = get_config()
    kind = (cfg.storage or "local").strip().lower() or "local"
    if kind == "s3":
        # lazy import to avoid hard boto3 dependency
        from vilma.storage.s3 import S3Storage

        return S3Storage()  # type: ignore[return-value]
    return LocalStorage()  # type: ignore[return-value]
