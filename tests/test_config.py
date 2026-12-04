from vilma.config import get_config


def test_config_prefix_and_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VILMA_TOKEN", "tok")
    monkeypatch.setenv("VILMA_STT_API_KEY", "")
    monkeypatch.setenv("VILMA_API_KEY", "fallback")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.storage == "local"
    assert cfg.stt_api_key_resolved == "fallback"
    assert cfg.chat_api_key_resolved == "fallback"
    get_config.cache_clear()


def test_config_api_key_fallback_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("VILMA_STT_API_KEY", "stt-key")
    monkeypatch.setenv("VILMA_API_KEY", "generic")
    monkeypatch.setenv("OPENAI_API_KEY", "openai")
    get_config.cache_clear()
    cfg = get_config()
    assert cfg.stt_api_key_resolved == "stt-key"
    # chat not set -> fallback generic then openai
    assert cfg.chat_api_key_resolved == "generic"
    monkeypatch.setenv("VILMA_API_KEY", "")
    get_config.cache_clear()
    cfg2 = get_config()
    assert cfg2.chat_api_key_resolved == "openai"
    get_config.cache_clear()
