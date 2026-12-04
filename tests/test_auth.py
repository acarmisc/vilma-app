from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import Request


def _req(host="127.0.0.1", headers=None, query_string=b""):
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/runs",
        "headers": [],
        "query_string": query_string,
        "client": (host, 12345),
        "server": ("127.0.0.1", 8765),
        "scheme": "http",
    }
    if headers:
        for k, v in headers.items():
            scope["headers"].append((k.lower().encode(), v.encode()))
    return Request(scope)


# ---------------------------------------------------------------------------
# get_token_from_request
# ---------------------------------------------------------------------------

class TestGetToken:
    def test_bearer(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"authorization": "Bearer mytoken123"})
        assert get_token_from_request(req) == "mytoken123"

    def test_bearer_case_insensitive(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"authorization": "bearer abc"})
        assert get_token_from_request(req) == "abc"

    def test_bearer_extra_spaces(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"authorization": "  Bearer   tok  "})
        assert get_token_from_request(req) == "tok"

    def test_x_vilma_token_header(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"x-vilma-token": "xtok"})
        assert get_token_from_request(req) == "xtok"

    def test_query_param(self):
        from vilma.auth import get_token_from_request

        req = _req(query_string=b"token=qtoken")
        assert get_token_from_request(req) == "qtoken"

    def test_bearer_takes_precedence_over_query(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"authorization": "Bearer hdr"}, query_string=b"token=query")
        assert get_token_from_request(req) == "hdr"

    def test_no_token(self):
        from vilma.auth import get_token_from_request

        req = _req()
        assert get_token_from_request(req) is None

    def test_empty_bearer(self):
        from vilma.auth import get_token_from_request

        req = _req(headers={"authorization": "Bearer   "})
        assert get_token_from_request(req) is None


# ---------------------------------------------------------------------------
# is_loopback
# ---------------------------------------------------------------------------

class TestIsLoopback:
    def test_127(self):
        from vilma.auth import is_loopback

        assert is_loopback(_req(host="127.0.0.1")) is True

    def test_ipv6(self):
        from vilma.auth import is_loopback

        assert is_loopback(_req(host="::1")) is True

    def test_localhost(self):
        from vilma.auth import is_loopback

        assert is_loopback(_req(host="localhost")) is True

    def test_external(self):
        from vilma.auth import is_loopback

        assert is_loopback(_req(host="192.168.1.10")) is False
        assert is_loopback(_req(host="0.0.0.0")) is False

    def test_testserver_not_loopback(self):
        from vilma.auth import is_loopback

        assert is_loopback(_req(host="testserver")) is False


# ---------------------------------------------------------------------------
# verify_token
# ---------------------------------------------------------------------------

class TestVerifyToken:
    def test_no_token_required_when_env_empty(self):
        from vilma.auth import verify_token
        from vilma.config import get_config

        get_config.cache_clear()
        with patch.dict(os.environ, {"VILMA_TOKEN": ""}, clear=False):
            get_config.cache_clear()
            assert verify_token(None) is True
            assert verify_token("anything") is True
        get_config.cache_clear()

    def test_valid_token(self):
        from vilma.auth import verify_token
        from vilma.config import get_config

        with patch.dict(os.environ, {"VILMA_TOKEN": "secrettok"}, clear=False):
            get_config.cache_clear()
            assert verify_token("secrettok") is True
        get_config.cache_clear()

    def test_invalid_token(self):
        from vilma.auth import verify_token
        from vilma.config import get_config

        with patch.dict(os.environ, {"VILMA_TOKEN": "secrettok"}, clear=False):
            get_config.cache_clear()
            assert verify_token("wrong") is False
            assert verify_token(None) is False
            assert verify_token("") is False
        get_config.cache_clear()

    def test_compare_digest_used(self):
        from vilma.auth import verify_token
        from vilma.config import get_config

        with patch.dict(os.environ, {"VILMA_TOKEN": "abc"}, clear=False):
            get_config.cache_clear()
            # verify it doesn't do simple equality timing leak — just check correctness
            assert verify_token("abc") is True
            assert verify_token("abd") is False
        get_config.cache_clear()


# ---------------------------------------------------------------------------
# require_auth
# ---------------------------------------------------------------------------

class TestRequireAuth:
    def test_loopback_bypass(self):
        import asyncio

        from vilma.auth import require_auth
        from vilma.config import get_config

        async def _run():
            with patch.dict(os.environ, {"VILMA_TOKEN": "secret"}, clear=False):
                get_config.cache_clear()
                await require_auth(_req(host="127.0.0.1"))
            get_config.cache_clear()

        asyncio.run(_run())

    def test_non_loopback_no_token_401(self):
        import asyncio

        from fastapi import HTTPException

        from vilma.auth import require_auth
        from vilma.config import get_config

        async def _run():
            with patch.dict(os.environ, {"VILMA_TOKEN": "secret"}, clear=False):
                get_config.cache_clear()
                with pytest.raises(HTTPException) as ei:
                    await require_auth(_req(host="10.0.0.1"))
                assert ei.value.status_code == 401
            get_config.cache_clear()

        asyncio.run(_run())

    def test_non_loopback_valid_token(self):
        import asyncio

        from vilma.auth import require_auth
        from vilma.config import get_config

        async def _run():
            with patch.dict(os.environ, {"VILMA_TOKEN": "secret"}, clear=False):
                get_config.cache_clear()
                await require_auth(_req(host="10.0.0.1", headers={"authorization": "Bearer secret"}))
            get_config.cache_clear()

        asyncio.run(_run())

    def test_no_token_required_when_disabled(self):
        import asyncio

        from vilma.auth import require_auth
        from vilma.config import get_config

        async def _run():
            with patch.dict(os.environ, {"VILMA_TOKEN": ""}, clear=False):
                get_config.cache_clear()
                await require_auth(_req(host="10.0.0.1"))
            get_config.cache_clear()

        asyncio.run(_run())


# ---------------------------------------------------------------------------
# generate_token
# ---------------------------------------------------------------------------

class TestGenerateToken:
    def test_unique_and_long(self):
        from vilma.auth import generate_token

        a = generate_token()
        b = generate_token()
        assert a != b
        assert len(a) >= 32

    def test_urlsafe(self):
        from vilma.auth import generate_token

        t = generate_token()
        # urlsafe: only alphanum + - _
        assert all(c.isalnum() or c in "-_" for c in t)


# ---------------------------------------------------------------------------
# check_startup_auth
# ---------------------------------------------------------------------------

class TestCheckStartupAuth:
    def test_loopback_no_generation(self):
        from vilma.auth import check_startup_auth
        from vilma.config import get_config

        with patch.dict(os.environ, {"VILMA_TOKEN": "", "VILMA_HOST": "127.0.0.1"}, clear=False):
            get_config.cache_clear()
            assert check_startup_auth() is None
        get_config.cache_clear()

    def test_non_loopback_generates(self, capsys):
        from vilma.auth import check_startup_auth
        from vilma.config import get_config

        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"VILMA_TOKEN": "", "VILMA_HOST": "0.0.0.0", "VILMA_DATA_DIR": td}, clear=False):
                get_config.cache_clear()
                tok = check_startup_auth()
                assert tok is not None and len(tok) >= 20
                # file saved
                assert (Path(td) / ".vilma_token").exists()
            get_config.cache_clear()

    def test_existing_token_no_generation(self):
        from vilma.auth import check_startup_auth
        from vilma.config import get_config

        with patch.dict(os.environ, {"VILMA_TOKEN": "already", "VILMA_HOST": "0.0.0.0"}, clear=False):
            get_config.cache_clear()
            assert check_startup_auth() is None
        get_config.cache_clear()
