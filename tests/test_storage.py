from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import pytest

from vilma.config import get_config
from vilma.storage import get_storage, media_key, object_key, transcript_key
from vilma.storage.base import StorageError, _safe_message, parse_s3_uri
from vilma.storage.local import LocalStorage


def _cfg(tmp_path, monkeypatch, storage="local", s3_bucket="", s3_prefix="runs"):
    monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VILMA_STORAGE", storage)
    monkeypatch.setenv("S3_BUCKET", s3_bucket)
    monkeypatch.setenv("S3_PREFIX", s3_prefix)
    # ensure no leftover
    monkeypatch.setenv("S3_ENDPOINT_URL", "")
    get_config.cache_clear()
    return get_config()


def test_object_key_uses_prefix(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, s3_prefix="mydata")
    assert object_key("abc123", "source.mp4") == "mydata/abc123/source.mp4"
    get_config.cache_clear()


def test_media_key_and_transcript_key(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, s3_prefix="runs")
    assert media_key("run1") == "runs/run1/source.mp4"
    assert transcript_key("run1") == "runs/run1/transcript.json"
    get_config.cache_clear()


def test_local_put_get_delete_exists(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("r1", "source.mp4")
    assert not store.exists(key)
    store.put_bytes(key, b"hello", "video/mp4")
    assert store.exists(key)
    assert store.get_bytes(key) == b"hello"
    store.delete(key)
    assert not store.exists(key)
    get_config.cache_clear()


def test_local_get_missing_raises(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    with pytest.raises(StorageError, match="S3 object not found"):
        store.get_bytes("runs/missing/source.mp4")
    get_config.cache_clear()


def test_local_write_upload_bytes(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("r2", "source.mp4")
    store.write_upload(key, b"bytes-data", "video/mp4", size=10)
    assert store.get_bytes(key) == b"bytes-data"
    get_config.cache_clear()


def test_local_write_upload_stream(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("r3", "source.mp4")
    stream = io.BytesIO(b"streamed-content")
    store.write_upload(key, stream, "video/mp4", size=16)
    assert store.get_bytes(key) == b"streamed-content"
    get_config.cache_clear()


def test_local_write_upload_iterable(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("r3b", "source.mp4")

    def gen():
        yield b"hello "
        yield b"world"

    store.write_upload(key, gen(), "video/mp4", size=11)
    assert store.get_bytes(key) == b"hello world"
    get_config.cache_clear()


def test_local_write_upload_too_large(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    monkeypatch.setenv("VILMA_MAX_UPLOAD_BYTES", "5")
    get_config.cache_clear()
    store = LocalStorage()
    key = object_key("r4", "source.mp4")
    with pytest.raises(StorageError, match="File too large"):
        store.write_upload(key, b"123456", "video/mp4", size=6)
    get_config.cache_clear()
    monkeypatch.delenv("VILMA_MAX_UPLOAD_BYTES", raising=False)


def test_local_presign_shape(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("myrun", "source.mp4")
    out = store.presign_upload(key, "video/mp4", max_bytes=1000)
    assert out["url"] == "/api/runs/myrun/upload"
    assert out["fields"] == {}
    assert out["max_bytes"] == 1000
    get_config.cache_clear()


def test_local_health_ok(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    h = store.health()
    assert h["ok"] is True
    assert "writable" in h["detail"].lower() or "local" in h["detail"].lower()
    get_config.cache_clear()


def test_local_media_url_file_scheme(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("r5", "source.mp4")
    store.put_bytes(key, b"x", "video/mp4")
    url = store.media_url(key)
    assert url.startswith("file://")
    assert "r5" in url
    # presign_get is same
    assert store.presign_get(key).startswith("file://")
    get_config.cache_clear()


def test_local_presign_get_missing_still_returns_path(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch)
    store = LocalStorage()
    key = object_key("ghost", "source.mp4")
    url = store.presign_get(key)
    assert url.startswith("file://")
    get_config.cache_clear()


def test_get_storage_local(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="local")
    s = get_storage()
    assert s.kind == "local"
    get_config.cache_clear()


def test_get_storage_s3(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="my-bucket")
    s = get_storage()
    assert s.kind == "s3"
    get_config.cache_clear()


def test_get_storage_reads_fresh_config(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="local")
    assert get_storage().kind == "local"
    monkeypatch.setenv("VILMA_STORAGE", "s3")
    monkeypatch.setenv("S3_BUCKET", "bkt")
    get_config.cache_clear()
    assert get_storage().kind == "s3"
    get_config.cache_clear()


# ---- S3 mock tests ----


def test_s3_presign_upload_shape(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="my-bucket")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    mock_client = MagicMock()
    mock_client.generate_presigned_post.return_value = {
        "url": "https://my-bucket.s3.amazonaws.com/",
        "fields": {"key": "runs/r1/source.mp4"},
    }
    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch("vilma.storage.s3.S3Storage._client", return_value=mock_client):
        s = S3Storage()
        out = s.presign_upload("runs/r1/source.mp4", "video/mp4", max_bytes=1234)
        assert out["url"] == "https://my-bucket.s3.amazonaws.com/"
        assert out["max_bytes"] == 1234
        # verify conditions included content-length-range
        args, kwargs = mock_client.generate_presigned_post.call_args
        assert kwargs["Bucket"] == "my-bucket"
        assert kwargs["Key"] == "runs/r1/source.mp4"
        conditions = kwargs["Conditions"]
        assert {"Content-Type": "video/mp4"} in conditions
        assert ["content-length-range", 1, 1234] in conditions
    get_config.cache_clear()


def test_s3_presign_get_shape(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt2")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    mock_client = MagicMock()
    mock_client.generate_presigned_url.return_value = "https://presigned.example.com/file"
    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch("vilma.storage.s3.S3Storage._client", return_value=mock_client):
        s = S3Storage()
        url = s.presign_get("runs/r1/source.mp4", expires=600)
        assert url == "https://presigned.example.com/file"
        mock_client.generate_presigned_url.assert_called_once()
    get_config.cache_clear()


def test_s3_put_get_delete_exists(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt3")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    mock_client = MagicMock()
    mock_client.get_object.return_value = {"Body": MagicMock(read=lambda: b"s3-data")}
    mock_client.head_object.return_value = {}

    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch("vilma.storage.s3.S3Storage._client", return_value=mock_client):
        s = S3Storage()
        s.put_bytes("runs/r1/source.mp4", b"s3-data", "video/mp4")
        mock_client.put_object.assert_called_once_with(
            Bucket="bkt3", Key="runs/r1/source.mp4", Body=b"s3-data", ContentType="video/mp4"
        )
        assert s.get_bytes("runs/r1/source.mp4") == b"s3-data"
        assert s.exists("runs/r1/source.mp4") is True
        s.delete("runs/r1/source.mp4")
        mock_client.delete_object.assert_called_once()

    get_config.cache_clear()


def test_s3_exists_not_found(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt4")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    err = Exception("NoSuchKey")
    err.response = {"Error": {"Code": "NoSuchKey"}}  # type: ignore[attr-defined]

    mock_client = MagicMock()
    mock_client.head_object.side_effect = err

    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch("vilma.storage.s3.S3Storage._client", return_value=mock_client):
        s = S3Storage()
        assert s.exists("runs/missing/file") is False
    get_config.cache_clear()


def test_s3_health_ok_and_fail(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt5")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    mock_client = MagicMock()
    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch("vilma.storage.s3.S3Storage._client", return_value=mock_client):
        s = S3Storage()
        h = s.health()
        assert h["ok"] is True

        # failure
        err = Exception("AccessDenied")
        err.response = {"Error": {"Code": "AccessDenied"}}  # type: ignore[attr-defined]
        mock_client.head_bucket.side_effect = err
        h2 = s.health()
        assert h2["ok"] is False
        assert "permission" in h2["detail"].lower() or "aws" in h2["detail"].lower()
    get_config.cache_clear()


def test_s3_health_boto_not_installed(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt6")
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    # simulate missing boto3
    with patch.object(s3mod, "_BOTO_AVAILABLE", False):
        s = S3Storage()
        h = s.health()
        assert h["ok"] is False
        assert "boto3 not installed" in h["detail"]

        # other methods should raise StorageError
        with pytest.raises(StorageError, match="boto3 not installed"):
            s.presign_upload("k", "video/mp4", 100)
        with pytest.raises(StorageError, match="boto3 not installed"):
            s.presign_get("k")
        with pytest.raises(StorageError, match="boto3 not installed"):
            s.put_bytes("k", b"x", "video/mp4")
        with pytest.raises(StorageError, match="boto3 not installed"):
            s.get_bytes("k")
    get_config.cache_clear()


def test_safe_message_mapping():
    cases = [
        ("AccessDenied", "Missing AWS permission."),
        ("AccessDeniedException", "Missing AWS permission."),
        ("ExpiredToken", "AWS session expired."),
        ("NoSuchKey", "S3 object not found."),
        ("404", "S3 object not found."),
        ("Throttling", "AWS service temporarily throttled."),
        ("UnknownCode", "AWS error."),
    ]
    for code, expected in cases:
        exc = MagicMock()
        exc.response = {"Error": {"Code": code}}
        assert _safe_message(exc) == expected


def test_parse_s3_uri():
    assert parse_s3_uri("s3://my-bucket/path/to/file.mp4") == ("my-bucket", "path/to/file.mp4")
    assert parse_s3_uri("https://my-bucket.s3.amazonaws.com/path/to/file") == ("my-bucket", "path/to/file")
    # virtual hosted vs path style
    bucket, key = parse_s3_uri("https://s3.eu-west-1.amazonaws.com/my-bucket/key/file")
    assert bucket == "my-bucket"
    assert key == "key/file"


def test_s3_endpoint_url_passed(tmp_path, monkeypatch):
    _cfg(tmp_path, monkeypatch, storage="s3", s3_bucket="bkt")
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://localhost:9000")
    monkeypatch.setenv("S3_REGION", "us-east-1")
    get_config.cache_clear()
    from vilma.storage import s3 as s3mod
    from vilma.storage.s3 import S3Storage

    mock_boto_client = MagicMock()
    fake_config = MagicMock()
    with patch.object(s3mod, "_BOTO_AVAILABLE", True), patch.object(s3mod, "boto3") as mock_boto, patch.object(s3mod, "BotoConfig", return_value=fake_config):
        mock_boto.client.return_value = mock_boto_client
        mock_boto_client.generate_presigned_post.return_value = {"url": "http://localhost:9000/bkt", "fields": {}}
        s = S3Storage()
        client = s._client()
        assert mock_boto.client.called
        call_kwargs = mock_boto.client.call_args[1]
        assert call_kwargs.get("endpoint_url") == "http://localhost:9000"
    get_config.cache_clear()
    monkeypatch.delenv("S3_ENDPOINT_URL", raising=False)
