from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Any

import httpx

# ---------------------------------------------------------------------------
# Discovery (cached 1h)
# ---------------------------------------------------------------------------

_DISCOVERY_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_JWKS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CACHE_TTL = 3600.0


@dataclass
class OidcDiscovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None = None
    userinfo_endpoint: str | None = None


def fetch_discovery(issuer: str) -> OidcDiscovery:
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    now = time.monotonic()
    if issuer in _DISCOVERY_CACHE:
        ts, data = _DISCOVERY_CACHE[issuer]
        if now - ts < _CACHE_TTL:
            return _dict_to_discovery(issuer, data)
    resp = httpx.get(url, timeout=10.0, follow_redirects=True)
    resp.raise_for_status()
    data = resp.json()
    _DISCOVERY_CACHE[issuer] = (now, data)
    return _dict_to_discovery(issuer, data)


def _dict_to_discovery(issuer: str, data: dict[str, Any]) -> OidcDiscovery:
    return OidcDiscovery(
        issuer=data.get("issuer") or issuer,
        authorization_endpoint=data["authorization_endpoint"],
        token_endpoint=data["token_endpoint"],
        jwks_uri=data["jwks_uri"],
        end_session_endpoint=data.get("end_session_endpoint"),
        userinfo_endpoint=data.get("userinfo_endpoint"),
    )


def fetch_jwks(jwks_uri: str) -> list[dict[str, Any]]:
    now = time.monotonic()
    if jwks_uri in _JWKS_CACHE:
        ts, keys = _JWKS_CACHE[jwks_uri]
        if now - ts < _CACHE_TTL:
            return keys
    resp = httpx.get(jwks_uri, timeout=10.0)
    resp.raise_for_status()
    keys = resp.json().get("keys", [])
    _JWKS_CACHE[jwks_uri] = (now, keys)
    return keys


def _clear_caches() -> None:
    _DISCOVERY_CACHE.clear()
    _JWKS_CACHE.clear()


# ---------------------------------------------------------------------------
# JWT verify (RS256/ES256 via PyJWT)
# ---------------------------------------------------------------------------


def verify_id_token(token: str, issuer: str, audience: str, jwks: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify OIDC id_token/access_token against JWKS. Raises on failure."""
    try:
        import jwt  # PyJWT
    except ImportError as exc:
        raise RuntimeError("PyJWT not installed — install with: pip install vilma[oidc]") from exc

    # Decode header to get kid
    header = jwt.get_unverified_header(token)
    kid = header.get("kid")
    alg = header.get("alg", "RS256")

    # Find matching JWK
    jwk_data: dict[str, Any] | None = None
    if kid:
        for k in jwks:
            if k.get("kid") == kid:
                jwk_data = k
                break
    if jwk_data is None and jwks:
        # fallback: single-key JWKS
        jwk_data = jwks[0]
    if jwk_data is None:
        raise ValueError("No matching JWK found")

    # Build public key from JWK
    key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk_data) if alg.startswith("RS") else jwt.PyJWK(jwk_data).key

    claims = jwt.decode(
        token,
        key=key,
        algorithms=[alg],
        issuer=issuer,
        audience=audience,
        options={"require": ["exp", "iss"]},
        leeway=0,
    )
    return claims


# ---------------------------------------------------------------------------
# PKCE + state
# ---------------------------------------------------------------------------


def gen_pkce_pair() -> tuple[str, str]:
    """Return (verifier, challenge) for S256 PKCE."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def gen_state() -> str:
    return secrets.token_urlsafe(16)


def build_login_url(
    discovery: OidcDiscovery,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    pkce_challenge: str,
    scopes: str = "openid email profile",
) -> str:
    import urllib.parse

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge,
        "code_challenge_method": "S256",
    }
    return discovery.authorization_endpoint + "?" + urllib.parse.urlencode(params)


def exchange_code(
    token_endpoint: str,
    client_id: str,
    client_secret: str,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    data: dict[str, str] = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
    }
    if client_secret:
        data["client_secret"] = client_secret
    resp = httpx.post(token_endpoint, data=data, timeout=15.0)
    resp.raise_for_status()
    return resp.json()
