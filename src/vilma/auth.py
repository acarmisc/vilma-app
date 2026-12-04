from __future__ import annotations

import hmac
import secrets
import sys
from pathlib import Path

from fastapi import HTTPException, Request


def is_loopback(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    # Starlette Request also exposes headers host; prefer client.host
    # but fallback to header Host/x-forwarded-for not needed — loopback check is client IP only.
    if host in ("127.0.0.1", "::1", "localhost"):
        return True
    # Also check Host header for direct calls without proxy (e.g. TestClient may set host as "testserver")
    # testclient uses "testserver" — not loopback, but tests set VILMA_TOKEN explicitly when needed.
    return False


def get_token_from_request(request: Request) -> str | None:
    # 1. Authorization: Bearer <token>
    auth = request.headers.get("authorization") or request.headers.get("Authorization") or ""
    if auth:
        parts = auth.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            tok = parts[1].strip()
            if tok:
                return tok
    # 2. X-Vilma-Token header (case-insensitive)
    tok = request.headers.get("x-vilma-token") or request.headers.get("X-Vilma-Token") or ""
    if tok.strip():
        return tok.strip()
    # 3. ?token= query param
    tok = request.query_params.get("token") or ""
    if tok.strip():
        return tok.strip()
    return None


def verify_token(token: str | None) -> bool:
    from vilma.config import get_config

    cfg = get_config()
    expected = (cfg.token or "").strip()
    if not expected:
        # No auth required when VILMA_TOKEN not set
        return True
    if not token:
        return False
    return hmac.compare_digest(token, expected)


async def require_auth(request: Request) -> None:
    if is_loopback(request):
        return
    token = get_token_from_request(request)
    if not verify_token(token):
        raise HTTPException(status_code=401, detail="Unauthorized")


def generate_token() -> str:
    return secrets.token_urlsafe(32)


def check_startup_auth() -> str | None:
    """If bind is non-loopback and VILMA_TOKEN empty, generate one.

    Prints to stderr and optionally saves to data_dir/.vilma_token.
    Returns generated token or None.
    """
    from vilma.config import get_config

    cfg = get_config()
    if cfg.token:
        return None
    host = (cfg.host or "").strip()
    # loopback hosts that do NOT require token
    loopback_hosts = {"127.0.0.1", "localhost", "::1"}
    if host in loopback_hosts or host == "":
        return None
    # non-loopback without token → generate
    token = generate_token()
    msg = (
        f"[vilma] VILMA_TOKEN not set for non-loopback host {host!r} — "
        f"generated ephemeral token: {token}\n"
        f"[vilma] Set VILMA_TOKEN env var to persist it."
    )
    print(msg, file=sys.stderr)
    # Try to persist to data_dir/.vilma_token (best-effort, never fail startup)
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
