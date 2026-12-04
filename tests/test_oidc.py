from __future__ import annotations

import base64
import hashlib
import json
import time
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# PKCE + state helpers (pure, no config needed)
# ---------------------------------------------------------------------------


class TestPKCE:
    def test_gen_pkce_pair(self):
        from vilma.oidc import gen_pkce_pair

        v, c = gen_pkce_pair()
        assert len(v) > 20
        assert len(c) > 20
        # challenge is S256 of verifier
        expected = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
        assert c == expected

    def test_gen_state(self):
        from vilma.oidc import gen_state

        a = gen_state()
        b = gen_state()
        assert a != b
        assert len(a) >= 16


class TestLoginURL:
    def test_build_login_url(self):
        from vilma.oidc import OidcDiscovery, build_login_url

        disc = OidcDiscovery(
            issuer="https://auth.example.com",
            authorization_endpoint="https://auth.example.com/auth",
            token_endpoint="https://auth.example.com/token",
            jwks_uri="https://auth.example.com/jwks",
        )
        url = build_login_url(disc, "my-client", "https://app/cb", "st", "nn", "ch123")
        assert "response_type=code" in url
        assert "code_challenge=ch123" in url
        assert "state=st" in url
        assert "nonce=nn" in url


# ---------------------------------------------------------------------------
# JWT verify (needs real RSA key — generate ephemeral)
# ---------------------------------------------------------------------------


def _make_rsa_jwk_and_token(claims: dict, kid="test-kid"):
    """Create an RSA key, JWK, and signed JWT for testing."""
    from cryptography.hazmat.primitives import hashes  # noqa: F401
    from cryptography.hazmat.primitives.asymmetric import rsa

    import jwt

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = key.public_key()
    numbers = public.public_numbers()
    # Build JWK
    def _b64u(n: int) -> str:
        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(b).decode().rstrip("=")

    jwk = {
        "kty": "RSA",
        "kid": kid,
        "alg": "RS256",
        "n": _b64u(numbers.n),
        "e": _b64u(numbers.e),
    }
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})
    return jwk, token


class TestVerifyIdToken:
    def test_valid(self):
        from vilma.oidc import verify_id_token

        now = int(time.time())
        claims_in = {
            "iss": "https://auth.example.com",
            "aud": "my-client",
            "sub": "user123",
            "email": "a@example.com",
            "exp": now + 3600,
            "iat": now,
        }
        jwk, token = _make_rsa_jwk_and_token(claims_in)
        out = verify_id_token(token, "https://auth.example.com", "my-client", [jwk])
        assert out["sub"] == "user123"

    def test_expired(self):
        from vilma.oidc import verify_id_token

        now = int(time.time())
        claims_in = {
            "iss": "https://auth.example.com",
            "aud": "my-client",
            "sub": "u1",
            "exp": now - 10,
            "iat": now - 3600,
        }
        jwk, token = _make_rsa_jwk_and_token(claims_in)
        with pytest.raises(Exception):
            verify_id_token(token, "https://auth.example.com", "my-client", [jwk])

    def test_wrong_audience(self):
        from vilma.oidc import verify_id_token

        now = int(time.time())
        claims_in = {
            "iss": "https://auth.example.com",
            "aud": "my-client",
            "sub": "u1",
            "exp": now + 3600,
            "iat": now,
        }
        jwk, token = _make_rsa_jwk_and_token(claims_in)
        with pytest.raises(Exception):
            verify_id_token(token, "https://auth.example.com", "other-client", [jwk])


# ---------------------------------------------------------------------------
# Session cookie
# ---------------------------------------------------------------------------


class TestSession:
    def test_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_SESSION_SECRET", "test-secret-123")
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path))
        from vilma.config import get_config

        get_config.cache_clear()
        from vilma.auth import get_session, set_session, SESSION_COOKIE

        from fastapi import Request
        from fastapi.responses import JSONResponse

        resp = JSONResponse({"ok": True})
        set_session(resp, {"sub": "u1", "email": "a@b.com"})
        # Extract cookie
        cookie_val = None
        for k, v in resp.headers.items():
            if k.lower() == "set-cookie" and SESSION_COOKIE in v:
                # value is vilma_session=<token>; ...
                cookie_val = v.split(f"{SESSION_COOKIE}=")[1].split(";")[0]
                break
        assert cookie_val is not None

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"cookie", f"{SESSION_COOKIE}={cookie_val}".encode())],
            "query_string": b"",
            "client": ("127.0.0.1", 1234),
            "server": ("127.0.0.1", 8765),
            "scheme": "http",
        }
        req = Request(scope)
        sess = get_session(req)
        assert sess is not None
        assert sess["sub"] == "u1"
        get_config.cache_clear()

    def test_email_domain_allowlist(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_SESSION_SECRET", "test-secret-123")
        monkeypatch.setenv("VILMA_OIDC_ISSUER", "https://auth.example.com")
        monkeypatch.setenv("VILMA_OIDC_CLIENT_ID", "vilma")
        monkeypatch.setenv("VILMA_OIDC_ALLOWED_DOMAINS", "example.com")
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path))
        from vilma.config import get_config

        get_config.cache_clear()
        from vilma.auth import _email_allowed

        assert _email_allowed("a@example.com") is True
        assert _email_allowed("a@other.com") is False
        assert _email_allowed("") is False
        get_config.cache_clear()
        # No allowlist → all allowed
        monkeypatch.setenv("VILMA_OIDC_ALLOWED_DOMAINS", "")
        get_config.cache_clear()
        assert _email_allowed("a@other.com") is True
        get_config.cache_clear()


# ---------------------------------------------------------------------------
# OIDC callback validation (state mismatch)
# ---------------------------------------------------------------------------


class TestAuthCallback:
    def test_callback_missing_state_400(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_OIDC_ISSUER", "https://auth.example.com")
        monkeypatch.setenv("VILMA_OIDC_CLIENT_ID", "vilma")
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path))
        from vilma.config import get_config

        get_config.cache_clear()
        from fastapi.testclient import TestClient

        from vilma.app import app

        with TestClient(app) as c:
            r = c.get("/auth/callback?code=abc&state=xyz")
            assert r.status_code == 400
        get_config.cache_clear()

    def test_login_when_oidc_disabled_503(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_OIDC_ISSUER", "")
        monkeypatch.setenv("VILMA_OIDC_CLIENT_ID", "")
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path))
        from vilma.config import get_config

        get_config.cache_clear()
        from fastapi.testclient import TestClient

        from vilma.app import app

        with TestClient(app) as c:
            r = c.get("/auth/login")
            assert r.status_code == 503
        get_config.cache_clear()

    def test_api_me_unauthenticated_401(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "oidc_me"))
        monkeypatch.setenv("VILMA_DB_PATH", str(tmp_path / "oidc_me.db"))
        monkeypatch.setenv("VILMA_OIDC_ISSUER", "https://auth.example.com")
        monkeypatch.setenv("VILMA_OIDC_CLIENT_ID", "vilma")
        from vilma.config import get_config

        get_config.cache_clear()
        from vilma import store

        store.init_db()
        from fastapi.testclient import TestClient

        from vilma.app import app

        with TestClient(app) as c:
            r = c.get("/api/me")
            assert r.status_code == 401
        get_config.cache_clear()

    def test_api_me_with_session(self, tmp_path, monkeypatch):
        monkeypatch.setenv("VILMA_DATA_DIR", str(tmp_path / "oidc_me2"))
        monkeypatch.setenv("VILMA_DB_PATH", str(tmp_path / "oidc_me2.db"))
        monkeypatch.setenv("VILMA_OIDC_ISSUER", "https://auth.example.com")
        monkeypatch.setenv("VILMA_OIDC_CLIENT_ID", "vilma")
        monkeypatch.setenv("VILMA_SESSION_SECRET", "test-secret-oidc-me")
        from vilma.config import get_config

        get_config.cache_clear()
        from vilma import store

        store.init_db()
        from vilma.auth import SESSION_COOKIE, set_session

        from fastapi.responses import JSONResponse

        # Create a session cookie manually
        resp = JSONResponse({"ok": True})
        set_session(resp, {"sub": "user-123", "email": "a@example.com", "name": "Alice", "groups": ["devs"]})
        cookie_val = None
        for k, v in resp.headers.items():
            if k.lower() == "set-cookie" and SESSION_COOKIE in v:
                cookie_val = v.split(f"{SESSION_COOKIE}=")[1].split(";")[0]
                break
        assert cookie_val is not None

        from fastapi.testclient import TestClient

        from vilma.app import app

        with TestClient(app, cookies={SESSION_COOKIE: cookie_val}) as c:
            r = c.get("/api/me")
            assert r.status_code == 200
            assert r.json()["sub"] == "user-123"
            assert r.json()["email"] == "a@example.com"
        get_config.cache_clear()
