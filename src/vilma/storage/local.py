from __future__ import annotations

from pathlib import Path
from typing import Any

from vilma.config import get_config
from vilma.storage.base import StorageError


def _run_id_from_key(key: str) -> str:
    parts = key.strip("/").split("/")
    if len(parts) >= 2:
        return parts[1]
    return parts[0] if parts else "unknown"


class LocalStorage:
    kind = "local"

    def _root(self) -> Path:
        cfg = get_config()
        return (cfg.data_dir / cfg.s3_prefix).resolve()

    def _path(self, key: str) -> Path:
        cfg = get_config()
        # key already contains prefix (e.g. runs/<run_id>/source.mp4)
        # Resolve against data_dir to avoid double-prefix issues.
        # If key starts with prefix, data_dir/key = root/run_id/leaf which is correct.
        # If key does not contain prefix, fall back to root/key.
        prefix = cfg.s3_prefix
        if key.startswith(prefix + "/") or key == prefix:
            return (cfg.data_dir / key).resolve()
        return (self._root() / key).resolve()

    # ---- presign (local: direct PUT to Vilma) ----

    def presign_upload(self, key: str, content_type: str, max_bytes: int) -> dict[str, Any]:
        run_id = _run_id_from_key(key)
        return {
            "url": f"/api/runs/{run_id}/upload",
            "fields": {},
            "max_bytes": max_bytes,
        }

    def presign_get(self, key: str, expires: int = 3600) -> str:
        # local: file:// absolute path (expires ignored)
        return f"file://{self._path(key)}"

    def media_url(self, key: str) -> str:
        return self.presign_get(key)

    # ---- byte ops ----

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:  # noqa: ARG002
        dest = self._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def get_bytes(self, key: str) -> bytes:
        p = self._path(key)
        if not p.is_file():
            raise StorageError("S3 object not found.")
        return p.read_bytes()

    def delete(self, key: str) -> None:
        p = self._path(key)
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
        # try to clean up empty parent dirs up to root
        try:
            root = self._root()
            parent = p.parent
            # only clean if under root
            while parent != root and parent != root.parent and parent.is_dir():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        except Exception:
            pass

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def health(self) -> dict[str, Any]:
        root = self._root()
        try:
            root.mkdir(parents=True, exist_ok=True)
            # test writability
            probe = root / ".healthcheck"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return {"ok": True, "detail": "local storage writable"}
        except Exception as exc:
            return {"ok": False, "detail": str(exc)}

    def write_upload(self, key: str, stream: Any, content_type: str, size: int) -> None:  # noqa: ARG002
        cfg = get_config()
        if size > cfg.max_upload_bytes:
            raise StorageError(f"File too large: {size} > {cfg.max_upload_bytes} bytes")
        dest = self._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)

        # stream may be bytes, file-like with .read(), or iterable of chunks
        if isinstance(stream, (bytes, bytearray)):
            dest.write_bytes(bytes(stream))
            return

        # file-like
        if hasattr(stream, "read"):
            # stream.read may return bytes incrementally
            with open(dest, "wb") as out:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
            return

        # iterable of bytes
        with open(dest, "wb") as out:
            for chunk in stream:  # type: ignore[attr-defined]
                if chunk:
                    out.write(chunk)
