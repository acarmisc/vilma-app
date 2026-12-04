import os

import pytest

from vilma.config import _parse_storage_url, get_config


def _clean_env(monkeypatch, tmp_path):
    # isolate from host env and yaml files - brute force clear leaked env from previous yaml load
    for k in [
        "VILMA_STORAGE_URL",
        "S3_BUCKET",
        "S3_PREFIX",
        "S3_ENDPOINT_URL",
        "S3_REGION",
        "S3_ACCESS_KEY_ID",
        "S3_SECRET_ACCESS_KEY",
        "VILMA_STT_API_KEY",
        "VILMA_CHAT_API_KEY",
        "VILMA_API_KEY",
        "OPENAI_API_KEY",
        "VILMA_HOST",
        "VILMA_PORT",
        "VILMA_TOKEN",
        "VILMA_STORAGE",
        "VILMA_STT_MODEL",
        "VILMA_CHAT_MODEL",
        "VILMA_STT_BASE_URL",
        "VILMA_CHAT_BASE_URL",
        "VILMA_BUDGET_USD",
        "VILMA_RETENTION_DAYS",
    ]:
        os.environ.pop(k, None)
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VILMA_CONFIG", str(tmp_path / "nonexistent.yaml"))
    get_config.cache_clear()


def test_storage_url_parsing_basic(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("VILMA_STORAGE_URL", "s3://AK:SK@s3.eu/mybucket")
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.s3_bucket == "mybucket"
    assert cfg.s3_access_key_id == "AK"
    assert cfg.s3_secret_access_key == "SK"
    assert cfg.s3_endpoint_url == "https://s3.eu"
    assert cfg.s3_region == "auto"
    assert cfg.s3_prefix == "runs"
    get_config.cache_clear()


def test_storage_url_parsing_with_query(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "VILMA_STORAGE_URL",
        "s3://AK:SK@storage.googleapis.com/mybucket?region=auto&prefix=vilma",
    )
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.s3_bucket == "mybucket"
    assert cfg.s3_prefix == "vilma"
    assert cfg.s3_region == "auto"
    assert cfg.s3_endpoint_url == "https://storage.googleapis.com"
    get_config.cache_clear()


def test_storage_url_parsing_explicit_endpoint(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "VILMA_STORAGE_URL",
        "s3://AK:SK@s3.example.com/bucket?region=us-east-1&endpoint=https://custom.example.com&prefix=my/prefix",
    )
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.s3_bucket == "bucket"
    assert cfg.s3_region == "us-east-1"
    assert cfg.s3_prefix == "my/prefix"
    assert cfg.s3_endpoint_url == "https://custom.example.com"
    get_config.cache_clear()


def test_storage_url_parse_helper_unit():
    d = _parse_storage_url("s3://AK:SK@s3.eu/bucket")
    assert d["s3_bucket"] == "bucket"
    assert d["s3_access_key_id"] == "AK"
    assert d["s3_secret_access_key"] == "SK"
    assert d["s3_endpoint_url"] == "https://s3.eu"

    d2 = _parse_storage_url("s3://AK:SK@storage.googleapis.com/b?region=auto&prefix=vilma")
    assert d2["s3_prefix"] == "vilma"
    assert d2["s3_region"] == "auto"

    # no creds
    d3 = _parse_storage_url("s3://s3.example.com/mybucket")
    assert d3["s3_bucket"] == "mybucket"
    assert "s3_access_key_id" not in d3


def test_fallback_to_legacy_vars(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("S3_BUCKET", "legacy-bucket")
    monkeypatch.setenv("S3_PREFIX", "legacy-prefix")
    monkeypatch.setenv("S3_ENDPOINT_URL", "https://legacy.example.com")
    monkeypatch.setenv("S3_REGION", "eu-west-1")
    monkeypatch.setenv("S3_ACCESS_KEY_ID", "LEGACY_AK")
    monkeypatch.setenv("S3_SECRET_ACCESS_KEY", "LEGACY_SK")
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.s3_bucket == "legacy-bucket"
    assert cfg.s3_prefix == "legacy-prefix"
    assert cfg.s3_endpoint_url == "https://legacy.example.com"
    assert cfg.s3_region == "eu-west-1"
    assert cfg.s3_access_key_id == "LEGACY_AK"
    assert cfg.s3_secret_access_key == "LEGACY_SK"
    get_config.cache_clear()


def test_storage_url_partial_fallback(tmp_path, monkeypatch):
    # URL provides bucket and creds, legacy provides region
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("VILMA_STORAGE_URL", "s3://AK:SK@s3.example.com/mybucket")
    monkeypatch.setenv("S3_REGION", "eu-central-1")
    monkeypatch.setenv("S3_PREFIX", "should-be-overridden-by-default")
    # prefix from URL not set, so legacy prefix should be used? Actually URL has no prefix param,
    # so legacy fills it. Check our precedence: parsed > legacy.
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.s3_bucket == "mybucket"
    assert cfg.s3_region == "eu-central-1"
    # legacy prefix was set, so it should be used (URL default is runs, but legacy overrides if present)
    # Our logic: parsed has no prefix, so legacy wins.
    assert cfg.s3_prefix == "should-be-overridden-by-default"
    get_config.cache_clear()

    # URL with prefix overrides legacy
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv(
        "VILMA_STORAGE_URL", "s3://AK:SK@s3.example.com/mybucket?prefix=url-prefix"
    )
    monkeypatch.setenv("S3_PREFIX", "legacy-prefix")
    get_config.cache_clear()
    cfg2 = get_config()
    assert cfg2.s3_prefix == "url-prefix"
    get_config.cache_clear()


def test_llm_key_precedence(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    # specific wins over generic wins over openai
    monkeypatch.setenv("VILMA_STT_API_KEY", "stt-specific")
    monkeypatch.setenv("VILMA_CHAT_API_KEY", "")
    monkeypatch.setenv("VILMA_API_KEY", "generic")
    monkeypatch.setenv("OPENAI_API_KEY", "openai")
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.stt_api_key_effective == "stt-specific"
    assert cfg.chat_api_key_effective == "generic"
    assert cfg.stt_api_key_resolved == "stt-specific"
    assert cfg.chat_api_key_resolved == "generic"
    get_config.cache_clear()

    # fallback to openai when generic empty
    monkeypatch.setenv("VILMA_API_KEY", "")
    get_config.cache_clear()
    cfg2 = get_config()
    assert cfg2.chat_api_key_effective == "openai"
    assert cfg2.stt_api_key_effective == "stt-specific"  # still specific
    get_config.cache_clear()

    # generic alone
    monkeypatch.setenv("VILMA_STT_API_KEY", "")
    monkeypatch.setenv("VILMA_API_KEY", "generic2")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_config.cache_clear()
    cfg3 = get_config()
    assert cfg3.stt_api_key_effective == "generic2"
    assert cfg3.chat_api_key_effective == "generic2"
    get_config.cache_clear()


def test_storage_url_property(tmp_path, monkeypatch):
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("VILMA_STORAGE_URL", "s3://AK:SK@s3.example.com/mybucket?prefix=vilma")
    get_config.cache_clear()
    cfg = get_config()
    url = cfg.storage_url
    assert "mybucket" in url
    assert url.startswith("s3://")
    # host should be s3.example.com
    assert "s3.example.com" in url
    get_config.cache_clear()

    # empty bucket => empty url
    _clean_env(monkeypatch, tmp_path)
    get_config.cache_clear()
    cfg2 = get_config()
    assert cfg2.storage_url == ""
    get_config.cache_clear()


def test_vilma_yaml_loading_and_env_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_ALLOW_YAML_IN_TESTS", "1")
    pytest.importorskip("yaml")
    _clean_env(monkeypatch, tmp_path)
    yaml_path = tmp_path / "vilma.yaml"
    yaml_path.write_text(
        "host: 0.0.0.0\n"
        "port: 9999\n"
        "stt-model: yaml-model\n"
        "s3-bucket: yaml-bucket\n"
        "s3-region: yaml-region\n"
    )
    monkeypatch.setenv("VILMA_CONFIG", str(yaml_path))
    # env wins
    monkeypatch.setenv("VILMA_HOST", "127.0.0.1")
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.host == "127.0.0.1"  # env wins
    assert cfg.port == 9999  # from yaml
    assert cfg.stt_model == "yaml-model"
    assert cfg.s3_bucket == "yaml-bucket"
    assert cfg.s3_region == "yaml-region"
    get_config.cache_clear()

    # env not set -> yaml value
    monkeypatch.delenv("VILMA_HOST", raising=False)
    get_config.cache_clear()
    cfg2 = get_config()
    assert cfg2.host == "0.0.0.0"
    get_config.cache_clear()


def test_vilma_yaml_kebab_case(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_ALLOW_YAML_IN_TESTS", "1")
    pytest.importorskip("yaml")
    _clean_env(monkeypatch, tmp_path)
    yaml_path = tmp_path / "vilma.yaml"
    yaml_path.write_text("stt-model: kebab-model\nchat-model: kebab-chat\n")
    monkeypatch.setenv("VILMA_CONFIG", str(yaml_path))
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.stt_model == "kebab-model"
    assert cfg.chat_model == "kebab-chat"
    get_config.cache_clear()


def test_vilma_yaml_via_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_ALLOW_YAML_IN_TESTS", "1")
    pytest.importorskip("yaml")
    _clean_env(monkeypatch, tmp_path)
    # Use DATA_DIR/vilma.yaml lookup (no VILMA_CONFIG)
    monkeypatch.delenv("VILMA_CONFIG", raising=False)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "vilma.yaml").write_text("host: 9.9.9.9\n")
    monkeypatch.setenv("VILMA_DATA_DIR", str(data_dir))
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.host == "9.9.9.9"
    get_config.cache_clear()
    monkeypatch.setenv("VILMA_CONFIG", str(tmp_path / "nonexistent.yaml"))
