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
