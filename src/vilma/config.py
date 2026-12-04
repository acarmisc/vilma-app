from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[2]

logger = logging.getLogger(__name__)

# yaml key -> env var name (env always wins)
_YAML_KEY_MAP: dict[str, str] = {
    "host": "VILMA_HOST",
    "port": "VILMA_PORT",
    "token": "VILMA_TOKEN",
    "storage": "VILMA_STORAGE",
    "storage_url": "VILMA_STORAGE_URL",
    "data_dir": "VILMA_DATA_DIR",
    "db_path": "VILMA_DB_PATH",
    "stt_base_url": "VILMA_STT_BASE_URL",
    "stt_api_key": "VILMA_STT_API_KEY",
    "stt_model": "VILMA_STT_MODEL",
    "chat_base_url": "VILMA_CHAT_BASE_URL",
    "chat_api_key": "VILMA_CHAT_API_KEY",
    "chat_model": "VILMA_CHAT_MODEL",
    "api_key": "VILMA_API_KEY",
    "budget_usd": "VILMA_BUDGET_USD",
    "retention_days": "VILMA_RETENTION_DAYS",
    "max_upload_bytes": "VILMA_MAX_UPLOAD_BYTES",
    "max_media_seconds": "VILMA_MAX_MEDIA_SECONDS",
    "max_concurrent_jobs": "VILMA_MAX_CONCURRENT_JOBS",
    "ui_lang": "VILMA_UI_LANG",
    "minutes_lang": "VILMA_MINUTES_LANG",
    # legacy S3 split vars (still supported)
    "s3_bucket": "S3_BUCKET",
    "s3_prefix": "S3_PREFIX",
    "s3_endpoint_url": "S3_ENDPOINT_URL",
    "s3_region": "S3_REGION",
    "s3_access_key_id": "S3_ACCESS_KEY_ID",
    "s3_secret_access_key": "S3_SECRET_ACCESS_KEY",
}


def _normalize_yaml_key(k: str) -> str:
    return k.strip().lower().replace("-", "_")


def _load_vilma_yaml() -> None:
    """Load flat vilma.yaml if present. Env vars always win (only set missing keys)."""
    # When VILMA_TESTING is set, only load yaml if VILMA_ALLOW_YAML_IN_TESTS is also set
    # (lets the dedicated yaml tests run, but keeps the rest of the suite isolated).
    testing = os.environ.get("VILMA_TESTING", "").strip().lower() in {"1", "true", "yes", "on"}
    if testing and not os.environ.get("VILMA_ALLOW_YAML_IN_TESTS", "").strip():
        return
    candidates: list[Path] = []
    explicit = os.environ.get("VILMA_CONFIG", "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())
    candidates.append(Path.cwd() / "vilma.yaml")
    data_dir = Path(os.environ.get("VILMA_DATA_DIR", str(PROJECT_ROOT / "data"))).expanduser()
    candidates.append(data_dir / "vilma.yaml")
    candidates.append(Path.home() / ".config" / "vilma" / "config.yaml")

    yaml_path: Path | None = None
    for p in candidates:
        if p.is_file():
            yaml_path = p
            break
    if yaml_path is None:
        return

    try:
        import yaml  # type: ignore
    except ImportError:
        logger.warning("vilma.yaml found at %s but pyyaml not installed; skipping", yaml_path)
        return

    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        logger.warning("Failed to parse %s: %s", yaml_path, exc)
        return

    if not isinstance(data, dict):
        logger.warning("vilma.yaml at %s is not a mapping; skipping", yaml_path)
        return

    for k, v in data.items():
        if not isinstance(k, str):
            continue
        env_key = _YAML_KEY_MAP.get(_normalize_yaml_key(k))
        if env_key is None:
            continue
        # env wins only if non-empty (empty string from conftest/defaults should not block yaml)
        if os.environ.get(env_key, "").strip():
            continue
        os.environ[env_key] = str(v)


def _load_dotenv() -> None:
    testing = os.environ.get("VILMA_TESTING", "").strip().lower() in {"1", "true", "yes", "on"}
    if testing and not os.environ.get("VILMA_ALLOW_YAML_IN_TESTS", "").strip():
        return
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


def _resolve_key(specific: str, generic: str = "") -> str:
    """Resolve LLM key: specific wins, then VILMA_API_KEY, then OPENAI_API_KEY."""
    if specific.strip():
        return specific.strip()
    g = generic.strip() if generic else os.environ.get("VILMA_API_KEY", "").strip()
    if g:
        return g
    return os.environ.get("OPENAI_API_KEY", "").strip()


def _parse_storage_url(raw: str | None = None) -> dict[str, str]:
    """Parse VILMA_STORAGE_URL. When called with no arg, reads env. Returns dict with s3_* keys."""
    if raw is None:
        raw = os.environ.get("VILMA_STORAGE_URL", "").strip()
    else:
        raw = raw.strip()
    if not raw:
        return {}
    parsed = urlparse(raw)
    if parsed.scheme not in ("s3", "minio", "r2"):
        logger.warning("VILMA_STORAGE_URL has unsupported scheme %r; ignoring", parsed.scheme)
        return {}
    bucket = unquote(parsed.path.lstrip("/")).strip()
    access = unquote(parsed.username or "")
    secret = unquote(parsed.password or "")
    host = parsed.hostname or ""
    port = f":{parsed.port}" if parsed.port else ""
    hostport = f"{host}{port}" if host else ""
    qs = parse_qs(parsed.query)
    prefix = (qs.get("prefix", [""])[0] or "").strip()
    region = (qs.get("region", [""])[0] or "").strip()
    endpoint = (qs.get("endpoint", [""])[0] or "").strip()
    if not endpoint and hostport:
        scheme = "http" if host in ("localhost", "127.0.0.1") else "https"
        endpoint = f"{scheme}://{hostport}"
    result: dict[str, str] = {}
    if bucket:
        result["s3_bucket"] = bucket
    if access:
        result["s3_access_key_id"] = access
    if secret:
        result["s3_secret_access_key"] = secret
    if endpoint:
        result["s3_endpoint_url"] = endpoint
    if prefix:
        result["s3_prefix"] = prefix
    if region:
        result["s3_region"] = region
    return result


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

    # OIDC
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret: str
    oidc_redirect_url: str
    oidc_scopes: str
    oidc_allowed_domains: str
    session_secret: str
    public_url: str
    admin_emails: str

    # derived / compat
    testing: bool

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)

    @property
    def session_secret_effective(self) -> str:
        if self.session_secret:
            return self.session_secret
        if self.token:
            return self.token
        return ""

    @property
    def stt_api_key_effective(self) -> str:
        return _resolve_key(self.stt_api_key, self.api_key)

    @property
    def stt_api_key_resolved(self) -> str:
        return self.stt_api_key_effective

    @property
    def chat_api_key_effective(self) -> str:
        return _resolve_key(self.chat_api_key, self.api_key)

    @property
    def chat_api_key_resolved(self) -> str:
        return self.chat_api_key_effective

    @property
    def storage_url(self) -> str:
        if not self.s3_bucket:
            return ""
        # reconstruct canonical URL from current S3 fields
        host = ""
        if self.s3_endpoint_url:
            try:
                host = urlparse(self.s3_endpoint_url).netloc or self.s3_endpoint_url
            except Exception:
                host = self.s3_endpoint_url
        if not host:
            host = "s3"
        creds = ""
        if self.s3_access_key_id:
            creds = self.s3_access_key_id
            if self.s3_secret_access_key:
                creds += f":{self.s3_secret_access_key}"
            creds += "@"
        q = []
        if self.s3_prefix != "runs":
            q.append(f"prefix={self.s3_prefix}")
        if self.s3_region != "auto":
            q.append(f"region={self.s3_region}")
        qs = ("?" + "&".join(q)) if q else ""
        return f"s3://{creds}{host}/{self.s3_bucket}{qs}"


@lru_cache(maxsize=1)
def get_config() -> Config:
    _load_vilma_yaml()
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

    # VILMA_STORAGE_URL preferred; legacy split vars as fallback
    su = _parse_storage_url()
    s3_bucket = su.get("s3_bucket", os.environ.get("S3_BUCKET", "").strip())
    _prefix_raw = su.get("s3_prefix", os.environ.get("S3_PREFIX", "runs").strip("/ ") or "runs")
    s3_prefix = _prefix_raw.strip("/ ") or "runs"
    s3_endpoint_url = su.get("s3_endpoint_url", os.environ.get("S3_ENDPOINT_URL", "").strip())
    s3_region = su.get("s3_region", os.environ.get("S3_REGION", "auto").strip() or "auto")
    s3_access_key_id = su.get("s3_access_key_id", os.environ.get("S3_ACCESS_KEY_ID", "").strip())
    s3_secret_access_key = su.get(
        "s3_secret_access_key", os.environ.get("S3_SECRET_ACCESS_KEY", "").strip()
    )

    return Config(
        project_root=PROJECT_ROOT,
        data_dir=data_dir,
        db_path=db_path,
        host=os.environ.get("VILMA_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_int("VILMA_PORT", 8765),
        token=os.environ.get("VILMA_TOKEN", "").strip(),
        storage=os.environ.get("VILMA_STORAGE", "local").strip().lower() or "local",
        s3_bucket=s3_bucket,
        s3_prefix=s3_prefix,
        s3_endpoint_url=s3_endpoint_url,
        s3_region=s3_region,
        s3_access_key_id=s3_access_key_id,
        s3_secret_access_key=s3_secret_access_key,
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
        oidc_issuer=os.environ.get("VILMA_OIDC_ISSUER", "").strip().rstrip("/"),
        oidc_client_id=os.environ.get("VILMA_OIDC_CLIENT_ID", "").strip(),
        oidc_client_secret=os.environ.get("VILMA_OIDC_CLIENT_SECRET", "").strip(),
        oidc_redirect_url=os.environ.get("VILMA_OIDC_REDIRECT_URL", "").strip(),
        oidc_scopes=os.environ.get("VILMA_OIDC_SCOPES", "openid email profile").strip() or "openid email profile",
        oidc_allowed_domains=os.environ.get("VILMA_OIDC_ALLOWED_DOMAINS", "").strip(),
        session_secret=os.environ.get("VILMA_SESSION_SECRET", "").strip(),
        public_url=os.environ.get("VILMA_PUBLIC_URL", "").strip().rstrip("/"),
        admin_emails=os.environ.get("VILMA_ADMIN_EMAILS", "").strip(),
        testing=_bool("VILMA_TESTING", False),
    )
