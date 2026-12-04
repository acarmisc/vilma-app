from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    # Prefer python-dotenv if available, fallback to manual parser.
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(PROJECT_ROOT / ".env", override=False)
        load_dotenv(Path.cwd() / ".env", override=False)
        return
    except ImportError:
        pass
    for env_path in (PROJECT_ROOT / ".env", Path.cwd() / ".env"):
        if not env_path.is_file():
            continue
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, "1" if default else "0").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    project_root: Path
    data_dir: Path
    db_path: Path

    host: str
    port: int
    token: str
    storage: str

    s3_bucket: str
    s3_prefix: str
    s3_endpoint_url: str
    s3_region: str
    s3_access_key_id: str
    s3_secret_access_key: str

    stt_base_url: str
    stt_api_key: str
    stt_model: str

    chat_base_url: str
    chat_api_key: str
    chat_model: str

    api_key: str

    budget_usd: float
    retention_days: int

    max_upload_bytes: int
    max_media_seconds: int
    max_concurrent_jobs: int

    ui_lang: str
    minutes_lang: str

    # derived / compat
    testing: bool

    @property
    def stt_api_key_effective(self) -> str:
        return self.stt_api_key or self.api_key or os.environ.get("OPENAI_API_KEY", "").strip()

    # aliases matching spec helpers
    @property
    def stt_api_key_resolved(self) -> str:
        return self.stt_api_key_effective

    @property
    def chat_api_key_effective(self) -> str:
        return self.chat_api_key or self.api_key or os.environ.get("OPENAI_API_KEY", "").strip()

    @property
    def chat_api_key_resolved(self) -> str:
        return self.chat_api_key_effective


@lru_cache(maxsize=1)
def get_config() -> Config:
    _load_dotenv()
    data_dir = Path(os.environ.get("VILMA_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path_raw = os.environ.get("VILMA_DB_PATH", "").strip()
    if db_path_raw:
        db_path = Path(db_path_raw).expanduser()
    else:
        db_path = data_dir / "vilma.db"
    # ensure parent dir exists if custom path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    return Config(
        project_root=PROJECT_ROOT,
        data_dir=data_dir,
        db_path=db_path,
        host=os.environ.get("VILMA_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_int("VILMA_PORT", 8765),
        token=os.environ.get("VILMA_TOKEN", "").strip(),
        storage=os.environ.get("VILMA_STORAGE", "local").strip().lower() or "local",
        s3_bucket=os.environ.get("S3_BUCKET", "").strip(),
        s3_prefix=os.environ.get("S3_PREFIX", "runs").strip("/ ") or "runs",
        s3_endpoint_url=os.environ.get("S3_ENDPOINT_URL", "").strip(),
        s3_region=os.environ.get("S3_REGION", "auto").strip() or "auto",
        s3_access_key_id=os.environ.get("S3_ACCESS_KEY_ID", "").strip(),
        s3_secret_access_key=os.environ.get("S3_SECRET_ACCESS_KEY", "").strip(),
        stt_base_url=os.environ.get("VILMA_STT_BASE_URL", "https://openrouter.ai/api/v1")
        .strip()
        .rstrip("/")
        or "https://openrouter.ai/api/v1",
        stt_api_key=os.environ.get("VILMA_STT_API_KEY", "").strip(),
        stt_model=os.environ.get("VILMA_STT_MODEL", "microsoft/mai-transcribe-2.5").strip()
        or "microsoft/mai-transcribe-2.5",
        chat_base_url=os.environ.get("VILMA_CHAT_BASE_URL", "https://openrouter.ai/api/v1")
        .strip()
        .rstrip("/")
        or "https://openrouter.ai/api/v1",
        chat_api_key=os.environ.get("VILMA_CHAT_API_KEY", "").strip(),
        chat_model=os.environ.get("VILMA_CHAT_MODEL", "").strip(),
        api_key=os.environ.get("VILMA_API_KEY", "").strip(),
        budget_usd=_float("VILMA_BUDGET_USD", 0),
        retention_days=_int("VILMA_RETENTION_DAYS", 0),
        max_upload_bytes=_int("VILMA_MAX_UPLOAD_BYTES", 2_000_000_000),
        max_media_seconds=_int("VILMA_MAX_MEDIA_SECONDS", 7200),
        max_concurrent_jobs=_int("VILMA_MAX_CONCURRENT_JOBS", 2),
        ui_lang=os.environ.get("VILMA_UI_LANG", "auto").strip() or "auto",
        minutes_lang=os.environ.get("VILMA_MINUTES_LANG", "auto").strip() or "auto",
        testing=_bool("VILMA_TESTING", False),
    )
