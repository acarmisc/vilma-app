from __future__ import annotations

import hmac
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

# ---------------------------------------------------------------------------
# Loopback
# ---------------------------------------------------------------------------


def is_loopback(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    if host in ("127.0.0.1", "::1", "localhost"):
        return True
    return False


# ---------------------------------------------------------------------------
# Static token (legacy, always supported)
# ---------------------------------------------------------------------------


def get_token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    if auth:
        parts = auth.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            tok = parts[1].strip()
            if tok:
                return tok
    tok = request.headers.get("x-vilma-token") or request.headers.get("X-Vilma-Token") or ""
    if tok.strip():
        return tok.strip()
    tok = request.query_params.get("token") or ""
    if tok.strip():
        return tok.strip()
    return None


def verify_token(token: str | None) -> bool:
    from vilma.config import get_config

    cfg = get_config()
    expected = (cfg.token or "").strip()
    if not expected:
        return True
    if not token:
        return False
    return hmac.compare_digest(token, expected)


async def require_auth(request: Request) -> None:
    """Legacy token gate — delegates to unified require_user when OIDC enabled."""
    from vilma.config import get_config

    try:
        if get_config().oidc_enabled:
            user = get_current_user(request)
            if user is None or not user.is_authenticated:
                # Browser → redirect to login; API → 401
                if "text/html" in (request.headers.get("accept") or ""):

                    raise HTTPException(status_code=307, headers={"Location": "/auth/login?next=" + request.url.path})
                raise HTTPException(status_code=401, detail="Unauthorized")
            return
    except HTTPException:
        raise
    except Exception:
        pass
    if is_loopback(request):
        return
    token = get_token_from_request(request)
    if not verify_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def check_startup_auth() -> str | None:
    """If bind is non-loopback and VILMA_TOKEN empty and OIDC off, generate one."""
    from vilma.config import get_config

    cfg = get_config()
    if cfg.token or cfg.oidc_enabled:
        return None
    host = (cfg.host or "").strip()
    if host in {"127.0.0.1", "localhost", "::1"} or host == "":
        return None
    token = generate_token()
    msg = (
        f"[vilma] VILMA_TOKEN not set for non-loopback host {host!r} — "
        f"generated ephemeral token: {token}\n"
        f"[vilma] Set VILMA_TOKEN env var to persist it."
    )
    print(msg, file=sys.stderr)
    try:
        p = Path(cfg.data_dir) / ".vilma_token"
        if not p.exists():
            p.write_text(token + "\n", encoding="utf-8")
            try:
                p.chmod(0o600)
            except OSError:
                pass
            print(f"[vilma] Token saved to {p} (chmod 600)", file=sys.stderr)
    except OSError:
        pass
    return token


# ---------------------------------------------------------------------------
# OIDC — User + session cookie (itsdangerous) + helpers
# ---------------------------------------------------------------------------

SESSION_COOKIE = "vilma_session"
OAUTH_STATE_COOKIE = "vilma_oauth_state"


@dataclass
class User:
    sub: str
    email: str = ""
    name: str = ""
    groups: list[str] | None = None
    provider: str = "anonymous"  # oidc | token | anonymous
    is_admin: bool = False

    @property
    def is_authenticated(self) -> bool:
        return self.provider != "anonymous" and bool(self.sub)

    @property
    def display_name(self) -> str:
        return self.name or self.email or self.sub


def _session_secret() -> str:
    from vilma.config import get_config

    cfg = get_config()
    s = cfg.session_secret_effective
    if s:
        return s
    # Derive from oidc client secret as last resort (stable across restarts if those envs persist)
    if cfg.oidc_client_secret:
        return cfg.oidc_client_secret
    # Ephemeral — sessions invalidate on restart if no secret configured (acceptable)
    return "vilma-ephemeral-session-key-change-me"


def _serializer():
    try:
        from itsdangerous import URLSafeTimedSerializer
    except ImportError as exc:
        raise RuntimeError("itsdangerous not installed — install with: pip install vilma[oidc]") from exc
    return URLSafeTimedSerializer(_session_secret(), salt="vilma-session")


def _state_serializer():
    try:
        from itsdangerous import URLSafeTimedSerializer
    except ImportError as exc:
        raise RuntimeError("itsdangerous not installed") from exc
    return URLSafeTimedSerializer(_session_secret(), salt="vilma-oauth-state")


def set_session(response: Any, data: dict[str, Any], max_age: int = 43200) -> None:
    """Set signed session cookie on response (12h default)."""
    token = _serializer().dumps(data)
    secure = False
    # Caller can override via response.request context; default to not Secure for local dev
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


def get_session(request: Request) -> dict[str, Any] | None:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        return None
    try:
        return _serializer().loads(raw, max_age=43200)
    except Exception:
        return None


def clear_session(response: Any) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def _email_allowed(email: str) -> bool:
    from vilma.config import get_config

    allowed = (get_config().oidc_allowed_domains or "").strip()
    if not allowed:
        return True
    domains = [d.strip().lower().lstrip("@") for d in allowed.split(",") if d.strip()]
    if not domains:
        return True
    # email may be empty (some IdPs) → deny if allowlist set
    if not email:
        return False
    domain = email.split("@")[-1].lower() if "@" in email else ""
    return domain in domains


def _is_admin_email(email: str) -> bool:
    from vilma.config import get_config

    admins = (get_config().admin_emails or "").strip()
    if not admins or not email:
        return False
    admin_set = {a.strip().lower() for a in admins.split(",") if a.strip()}
    return email.lower() in admin_set


def get_current_user(request: Request) -> User | None:
    """Unified user resolution: OIDC session → Bearer JWT → static token → anonymous."""
    from vilma.config import get_config

    cfg = get_config()

    # 1) OIDC session cookie
    if cfg.oidc_enabled:
        sess = get_session(request)
        if sess and sess.get("sub"):
            email = sess.get("email", "")
            if not _email_allowed(email):
                return User(sub="", provider="anonymous")
            return User(
                sub=sess["sub"],
                email=email,
                name=sess.get("name", ""),
                groups=sess.get("groups", []),
                provider="oidc",
                is_admin=_is_admin_email(email),
            )
        # 1b) Bearer JWT (API clients with OIDC tokens)
        bearer = get_token_from_request(request)
        if bearer:
            claims = _verify_bearer_jwt(bearer)
            if claims:
                email = claims.get("email", "")
                if not _email_allowed(email):
                    return None
                return User(
                    sub=claims.get("sub", ""),
                    email=email,
                    name=claims.get("name", "") or claims.get("preferred_username", ""),
                    groups=claims.get("groups") or claims.get("roles") or [],
                    provider="oidc",
                    is_admin=_is_admin_email(email),
                )

    # 2) Static token
    tok = get_token_from_request(request)
    if tok and verify_token(tok):
        # verify_token returns True when no token required (empty VILMA_TOKEN) → treat as anonymous
        if cfg.token:
            return User(sub="token", email="", provider="token")
        # No token configured — anonymous pass (but mark as authenticated for loopback compat)
        return User(sub="anonymous", provider="anonymous")

    # 3) No auth — anonymous (loopback bypass handled by caller)
    if not cfg.token and not cfg.oidc_enabled:
        return User(sub="anonymous", provider="anonymous")
    return None


def _verify_bearer_jwt(token: str) -> dict[str, Any] | None:
    """Verify Bearer JWT via OIDC JWKS. Returns claims or None."""
    from vilma.config import get_config

    cfg = get_config()
    if not cfg.oidc_enabled:
        return None
    try:
        from vilma.oidc import fetch_discovery, fetch_jwks, verify_id_token

        disc = fetch_discovery(cfg.oidc_issuer)
        jwks = fetch_jwks(disc.jwks_uri)
        # audience: client_id (standard) — try client_id
        claims = verify_id_token(token, cfg.oidc_issuer, cfg.oidc_client_id, jwks)
        return claims
    except Exception:
        return None
