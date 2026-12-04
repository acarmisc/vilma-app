from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TEST_DIR = Path(tempfile.mkdtemp(prefix="vilma-tests-"))
os.environ.setdefault("VILMA_TESTING", "1")
os.environ.setdefault("VILMA_DATA_DIR", str(_TEST_DIR))
os.environ.setdefault("VILMA_DB_PATH", str(_TEST_DIR / "vilma.db"))
# clear legacy PoC vars if present
for k in ("DB_PATH", "DATA_DIR", "APP_TESTING", "APP_START_WORKER", "TEMPORAL_ENABLED"):
    os.environ.pop(k, None)
os.environ.setdefault("S3_BUCKET", "")
os.environ.setdefault("VILMA_STT_API_KEY", "")
os.environ.setdefault("VILMA_STT_MODEL", "")
os.environ.setdefault("VILMA_CHAT_API_KEY", "")
os.environ.setdefault("VILMA_CHAT_MODEL", "")
os.environ.setdefault("VILMA_API_KEY", "")
os.environ.setdefault("VILMA_CONFIG", str(_TEST_DIR / "nonexistent.yaml"))

import pytest
from vilma.config import get_config as _get_config

@pytest.fixture(autouse=True)
def _isolate_config_env():
    # snapshot vilma-related env that _load_vilma_yaml may mutate directly
    keys = [k for k in os.environ if k.startswith("VILMA_") or k.startswith("S3_") or k == "OPENAI_API_KEY"]
    snapshot = {k: os.environ[k] for k in keys}
    yield
    # restore snapshot (remove keys added by yaml loader)
    current_keys = [k for k in os.environ if k.startswith("VILMA_") or k.startswith("S3_") or k == "OPENAI_API_KEY"]
    for k in current_keys:
        if k not in snapshot:
            os.environ.pop(k, None)
    for k, v in snapshot.items():
        os.environ[k] = v
    _get_config.cache_clear()
