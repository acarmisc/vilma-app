from __future__ import annotations

from typing import Any

from vilma.config import get_config
from vilma.storage.base import StorageError, _safe_message

try:
    import boto3  # type: ignore
    from botocore.config import Config as BotoConfig  # type: ignore
    from botocore.exceptions import ClientError  # type: ignore

    _BOTO_AVAILABLE = True
except ImportError:  # pragma: no cover
    boto3 = None  # type: ignore
    BotoConfig = None  # type: ignore
    ClientError = Exception  # type: ignore
    _BOTO_AVAILABLE = False


def _require_boto3() -> None:
    if not _BOTO_AVAILABLE:
        raise StorageError("boto3 not installed")


class S3Storage:
    kind = "s3"

    def _client(self):  # type: ignore[no-untyped-def]
        _require_boto3()
        cfg = get_config()
        kwargs: dict[str, Any] = {}
        if cfg.s3_endpoint_url:
            kwargs["endpoint_url"] = cfg.s3_endpoint_url
        # region: "auto" is not valid for boto3; use us-east-1 fallback for compat stores
        region = cfg.s3_region
        if region == "auto":
            region = "us-east-1"
        if region:
            kwargs["region_name"] = region
        if cfg.s3_access_key_id:
            kwargs["aws_access_key_id"] = cfg.s3_access_key_id
        if cfg.s3_secret_access_key:
            kwargs["aws_secret_access_key"] = cfg.s3_secret_access_key
        config = BotoConfig(
            retries={"max_attempts": 3, "mode": "adaptive"},
            connect_timeout=10,
            read_timeout=60,
            s3={"addressing_style": "virtual"},
        )
        return boto3.client("s3", config=config, **kwargs)

    def _bucket(self) -> str:
        return get_config().s3_bucket

    # ---- presign ----

    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict[str, Any]:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            raise StorageError("S3_BUCKET not configured.")
        fields: dict[str, str] = {
            "Content-Type": content_type,
            "success_action_status": "201",
        }
        conditions: list[Any] = [
            {"Content-Type": content_type},
            {"success_action_status": "201"},
            ["content-length-range", 1, max_bytes],
        ]
        try:
            result = self._client().generate_presigned_post(
                Bucket=bucket,
                Key=key,
                Fields=fields,
                Conditions=conditions,
                ExpiresIn=900,
            )
        except Exception as exc:
            raise StorageError(_safe_message(exc)) from None
        return {
            "url": result["url"],
            "fields": result["fields"],
            "max_bytes": max_bytes,
        }

    def presign_get(self, key: str, expires: int = 3600) -> str:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            raise StorageError("S3_BUCKET not configured.")
        try:
            return self._client().generate_presigned_url(
                "get_object",
                Params={"Bucket": bucket, "Key": key},
                ExpiresIn=expires,
            )
        except Exception as exc:
            raise StorageError(_safe_message(exc)) from None

    def media_url(self, key: str) -> str:
        return self.presign_get(key)

    # ---- byte ops ----

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            raise StorageError("S3_BUCKET not configured.")
        try:
            self._client().put_object(
                Bucket=bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except Exception as exc:
            raise StorageError(_safe_message(exc)) from None

    def get_bytes(self, key: str) -> bytes:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            raise StorageError("S3_BUCKET not configured.")
        try:
            return self._client().get_object(Bucket=bucket, Key=key)["Body"].read()
        except Exception as exc:
            raise StorageError(_safe_message(exc)) from None

    def delete(self, key: str) -> None:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            return
        try:
            self._client().delete_object(Bucket=bucket, Key=key)
        except Exception:
            return

    def exists(self, key: str) -> bool:
        _require_boto3()
        bucket = self._bucket()
        if not bucket:
            return False
        try:
            self._client().head_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code") if hasattr(exc, "response") else None
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            # for any other error, treat as not found to avoid leaking
            # but check _safe_message for 404-like
            if _safe_message(exc) == "S3 object not found.":
                return False
            # re-raise as StorageError for real failures? spec says exists returns bool
            return False

    def health(self) -> dict[str, Any]:
        if not _BOTO_AVAILABLE:
            return {"ok": False, "detail": "boto3 not installed"}
        bucket = self._bucket()
        if not bucket:
            return {"ok": False, "detail": "S3_BUCKET not configured."}
        try:
            self._client().head_bucket(Bucket=bucket)
            return {"ok": True, "detail": "S3 bucket reachable"}
        except Exception as exc:
            return {"ok": False, "detail": _safe_message(exc)}

    def write_upload(self, key: str, stream: Any, content_type: str, size: int) -> None:  # noqa: ARG002
        # S3 backend does not support streaming write via Vilma; upload is direct to S3 via presign.
        # Provide fallback via put_bytes for compatibility.
        if isinstance(stream, (bytes, bytearray)):
            self.put_bytes(key, bytes(stream), content_type)
            return
        if hasattr(stream, "read"):
            data = stream.read()
            if isinstance(data, str):
                data = data.encode()
            self.put_bytes(key, data or b"", content_type)
            return
        # iterable
        chunks: list[bytes] = []
        for chunk in stream:  # type: ignore[attr-defined]
            if chunk:
                chunks.append(chunk if isinstance(chunk, (bytes, bytearray)) else str(chunk).encode())
        self.put_bytes(key, b"".join(chunks), content_type)
