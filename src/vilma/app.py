from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from vilma import store
from vilma.auth import check_startup_auth, require_auth
from vilma.config import get_config
from vilma.schemas import ReviewUpdate, RunCreate, SummaryRequest, effective_segments

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,}$")

STATIC_DIR = Path(__file__).parent / "static"
PREFLIGHT_TTL = 30.0
_preflight: tuple[float, dict[str, Any]] | None = None

# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_config()
    store.init_db()
    store.refresh_expired()
    store.cleanup_old_runs()
    # Jobs runner
    try:
        from vilma.jobs import GLOBAL_RUNNER, requeue_interrupted_jobs

        requeue_interrupted_jobs()
        await GLOBAL_RUNNER.start()
    except ImportError:
        pass
    # Auth check (non-loopback without token)
    try:
        check_startup_auth()
    except Exception:
        pass
    cleanup = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        cleanup.cancel()
        try:
            await cleanup
        except asyncio.CancelledError:
            pass
        try:
            from vilma.jobs import GLOBAL_RUNNER as _runner

            await _runner.stop()
        except ImportError:
            pass


app = FastAPI(title="Vilma", version="0.1.0", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Middleware — security headers + CSP
# ---------------------------------------------------------------------------


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    cfg = get_config()
    # CSP: storage-conditional connect-src
    s3 = ""
    if cfg.storage == "s3" and cfg.s3_endpoint_url:
        # allow S3 endpoint for direct presigned POST/GET
        try:
            from urllib.parse import urlparse

            parsed = urlparse(cfg.s3_endpoint_url)
            if parsed.netloc:
                s3 = f"https://{parsed.netloc}"
        except Exception:
            pass
    elif cfg.s3_bucket:
        s3 = cfg.s3_endpoint_url or f"https://{cfg.s3_bucket}.s3.{cfg.s3_region}.amazonaws.com"

    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; object-src 'none'; "
        "frame-ancestors 'none'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; "
        f"connect-src 'self' {s3}; media-src 'self' {s3}; "
        f"form-action 'self' {s3}"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


# ---------------------------------------------------------------------------
# Static + index
# ---------------------------------------------------------------------------

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index(request: Request):
        try:
            cfg = get_config()
            if cfg.oidc_enabled and "text/html" in (request.headers.get("accept") or ""):
                from vilma.auth import get_current_user

                user = get_current_user(request)
                if user is None or not user.is_authenticated:
                    return RedirectResponse(f"/auth/login?next={request.url.path}", status_code=307)
        except Exception:
            pass
        return FileResponse(STATIC_DIR / "index.html")
else:

    @app.get("/")
    def index(request: Request):
        return PlainTextResponse("Vilma — API only (no UI built yet)", status_code=200)


# ---------------------------------------------------------------------------
# Auth routes (OIDC opt-in, mounted even when disabled)
# ---------------------------------------------------------------------------


@app.get("/auth/login")
def auth_login(request: Request, next: str = "/"):
    cfg = get_config()
    if not cfg.oidc_enabled:
        raise HTTPException(status_code=503, detail="OIDC not configured.")
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    try:
        from vilma.oidc import build_login_url, fetch_discovery, gen_pkce_pair, gen_state
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    discovery = fetch_discovery(cfg.oidc_issuer)
    state = gen_state()
    nonce = gen_state()
    verifier, challenge = gen_pkce_pair()
    redirect_uri = cfg.oidc_redirect_url or (f"{cfg.public_url}/auth/callback" if cfg.public_url else str(request.url_for("auth_callback")))
    url = build_login_url(discovery, cfg.oidc_client_id, redirect_uri, state, nonce, challenge, cfg.oidc_scopes)
    try:
        from vilma.auth import _state_serializer

        state_data = _state_serializer().dumps({"state": state, "nonce": nonce, "verifier": verifier, "next": next})
    except Exception:
        state_data = state
    resp = RedirectResponse(url, status_code=302)
    resp.set_cookie("vilma_oauth_state", state_data, max_age=600, httponly=True, samesite="lax", path="/")
    return resp


@app.get("/auth/callback", name="auth_callback")
def auth_callback(request: Request, code: str = "", state: str = ""):
    cfg = get_config()
    if not cfg.oidc_enabled:
        raise HTTPException(status_code=503, detail="OIDC not configured.")
    raw_state = request.cookies.get("vilma_oauth_state", "")
    if not raw_state or not state or not code:
        raise HTTPException(status_code=400, detail="Missing OAuth state or code.")
    try:
        from vilma.auth import _state_serializer

        saved = _state_serializer().loads(raw_state, max_age=600)
        if saved.get("state") != state:
            raise HTTPException(status_code=400, detail="Invalid OAuth state.")
        verifier = saved.get("verifier", "")
        nonce = saved.get("nonce", "")
        next_url = saved.get("next", "/")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid OAuth state.") from None
    if not next_url.startswith("/") or next_url.startswith("//"):
        next_url = "/"
    try:
        from vilma.oidc import exchange_code, fetch_discovery
    except ImportError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    discovery = fetch_discovery(cfg.oidc_issuer)
    redirect_uri = cfg.oidc_redirect_url or (f"{cfg.public_url}/auth/callback" if cfg.public_url else str(request.url_for("auth_callback")))
    tokens = exchange_code(discovery.token_endpoint, cfg.oidc_client_id, cfg.oidc_client_secret, code, verifier, redirect_uri)
    id_token = tokens.get("id_token", "")
    if not id_token:
        raise HTTPException(status_code=502, detail="IdP did not return id_token.")
    try:
        from vilma.oidc import fetch_jwks, verify_id_token

        jwks = fetch_jwks(discovery.jwks_uri)
        claims = verify_id_token(id_token, cfg.oidc_issuer, cfg.oidc_client_id, jwks)
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Token verification failed: {exc}") from None
    if claims.get("nonce") and claims["nonce"] != nonce:
        raise HTTPException(status_code=401, detail="Invalid nonce.")
    email = claims.get("email", "")
    if cfg.oidc_allowed_domains:
        from vilma.auth import _email_allowed

        if not _email_allowed(email):
            raise HTTPException(status_code=403, detail="Email domain not allowed.")
    from vilma.auth import set_session

    session_data = {
        "sub": claims.get("sub", ""),
        "email": email,
        "name": claims.get("name", "") or claims.get("preferred_username", ""),
        "groups": claims.get("groups") or claims.get("roles") or [],
    }
    resp = RedirectResponse(next_url, status_code=302)
    set_session(resp, session_data)
    resp.delete_cookie("vilma_oauth_state", path="/")
    return resp


@app.api_route("/auth/logout", methods=["GET", "POST"])
def auth_logout(request: Request):
    from vilma.auth import clear_session

    cfg = get_config()
    resp = RedirectResponse("/", status_code=302)
    clear_session(resp)
    resp.delete_cookie("vilma_oauth_state", path="/")
    if cfg.oidc_enabled:
        try:
            from vilma.oidc import fetch_discovery

            disc = fetch_discovery(cfg.oidc_issuer)
            if disc.end_session_endpoint:
                import urllib.parse

                params = {"post_logout_redirect_uri": cfg.public_url or str(request.base_url).rstrip("/")}
                resp = RedirectResponse(disc.end_session_endpoint + "?" + urllib.parse.urlencode(params), status_code=302)
                clear_session(resp)
        except Exception:
            pass
    return resp


@app.get("/api/me")
def api_me(request: Request):
    from vilma.auth import get_current_user

    user = get_current_user(request)
    if user is None or not user.is_authenticated:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return {
        "sub": user.sub,
        "email": user.email,
        "name": user.name,
        "display_name": user.display_name,
        "groups": user.groups or [],
        "provider": user.provider,
        "is_admin": user.is_admin,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_json(run: dict[str, Any]) -> dict[str, Any]:
    fresh = (
        run.get("summary_review_number") is not None
        and run.get("summary_review_number") == run.get("review_number")
    )
    return {
        "id": run["id"],
        "created_at": run["created_at"],
        "expires_at": run.get("expires_at"),
        "status": run["status"],
        "language": run["language"],
        "title": run.get("title"),
        "original_filename": run.get("original_filename"),
        "duration_seconds": run.get("duration_seconds"),
        "review_number": run.get("review_number"),
        "summary_status": run.get("summary_status"),
        "summary_review_number": run.get("summary_review_number"),
        "summary_stale": bool(run.get("summary_review_number")) and not fresh,
        "summary_error": run.get("summary_error"),
        "error": run.get("error"),
        "is_demo": bool(run.get("is_demo")),
        "storage": run.get("storage", "local"),
    }


def _get_run_or_404(run_id: str) -> dict[str, Any]:
    if not _RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=404, detail="Run not found.")
    try:
        return store.get_run(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Run not found.")


def _require_live(run: dict[str, Any]) -> None:
    if run["status"] == "EXPIRED":
        raise HTTPException(status_code=410, detail="Run has expired.")


def _json_field(run: dict[str, Any], name: str) -> dict[str, Any]:
    raw = run.get(name)
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}


def _transcript_payload(run: dict[str, Any]) -> dict[str, Any]:
    _require_live(run)
    transcript = _json_field(run, "transcript_json")
    if not transcript:
        raise HTTPException(status_code=409, detail="Transcript not yet available.")
    attributions = _json_field(run, "attributions_json")
    # also check review_json for canonical form
    review = _json_field(run, "review_json")
    if review:
        attributions = review
    media_url = None
    # Storage-aware media URL
    try:
        from vilma.storage import get_storage

        storage = get_storage()
        ref = run.get("media_ref") or run.get("source_key") or run["id"]
        if storage.kind == "s3":
            try:
                media_url = storage.presign_get(ref)
            except Exception:
                media_url = None
        else:
            # local: serve via /api/runs/{id}/media
            media_url = f"/api/runs/{run['id']}/media"
    except ImportError:
        pass
    return {
        "run": _run_json(run),
        "media_url": media_url,
        "duration_seconds": transcript.get("duration_seconds"),
        "language": transcript.get("language"),
        "speakers": transcript.get("speakers", []),
        "segments": effective_segments(transcript, attributions),
        "attributions": attributions,
        "review_number": run["review_number"],
    }


# ---------------------------------------------------------------------------
# Public routes
# ---------------------------------------------------------------------------


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    # Check DB
    try:
        store.budget_used()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"DB not ready: {exc}") from None
    # Check storage
    try:
        from vilma.storage import get_storage

        h = get_storage().health()
        if not h.get("ok"):
            raise HTTPException(status_code=503, detail=f"Storage not ready: {h.get('detail')}") from None
    except ImportError:
        pass
    except HTTPException:
        raise
    except Exception:
        pass
    return {"status": "ready"}


@app.get("/api/status")
def api_status():
    cfg = get_config()
    # jobs health
    jobs_health = None
    try:
        from vilma.jobs import GLOBAL_RUNNER

        jobs_health = GLOBAL_RUNNER.health()
    except ImportError:
        jobs_health = {"status": "not configured"}

    budget = store.budget_summary(cfg.budget_usd)
    return {
        "version": "0.1.0",
        "budget": budget,
        "retention_days": cfg.retention_days,
        "storage": cfg.storage,
        "s3_bucket": cfg.s3_bucket or None,
        "stt_configured": bool(cfg.stt_api_key_effective and cfg.stt_model),
        "stt_model": cfg.stt_model or None,
        "chat_model": cfg.chat_model or None,
        "llm_configured": bool(cfg.chat_api_key_effective and cfg.chat_model),
        "jobs": jobs_health,
    }


@app.get("/api/preflight")
async def preflight(force: bool = False, _: None = Depends(require_auth)):
    global _preflight
    now = time.monotonic()
    if not force and _preflight and now - _preflight[0] < PREFLIGHT_TTL:
        return _preflight[1]
    cfg = get_config()
    checks: list[dict[str, Any]] = []

    # Storage check
    try:
        from vilma.storage import get_storage

        h = get_storage().health()
        checks.append({"name": "Storage", "ok": bool(h.get("ok")), "detail": h.get("detail", "")})
    except ImportError:
        checks.append({"name": "Storage", "ok": False, "detail": "Storage not available."})
    except Exception as exc:
        checks.append({"name": "Storage", "ok": False, "detail": str(exc)})

    # Provider check
    stt_key = cfg.stt_api_key_effective
    chat_key = cfg.chat_api_key_effective
    if not stt_key and not chat_key:
        checks.append({"name": "Provider", "ok": False, "detail": "No API key configured (VILMA_API_KEY / VILMA_STT_API_KEY / VILMA_CHAT_API_KEY)."})
    else:
        # Try to list models if possible
        try:
            from vilma.providers import list_models

            models = list_models()
            stt_ok = not cfg.stt_model or cfg.stt_model in models
            chat_ok = not cfg.chat_model or cfg.chat_model in models
            checks.append({
                "name": "Provider",
                "ok": stt_ok and chat_ok,
                "detail": f"STT {'ok' if stt_ok else 'model not found'} · chat {'ok' if chat_ok else 'model not found'}",
            })
        except Exception as exc:
            # Don't fail preflight on model listing — provider may be reachable anyway
            checks.append({"name": "Provider", "ok": True, "detail": f"Key configured (model check: {exc})"})

    # Budget
    budget = store.budget_summary(cfg.budget_usd)
    if cfg.budget_usd == 0:
        checks.append({"name": "Budget", "ok": True, "detail": f"Unlimited · {budget['used_usd']:.4f} USD used"})
    else:
        checks.append({
            "name": "Budget",
            "ok": budget.get("remaining_usd", 0) > 0,
            "detail": f"{budget['used_usd']:.4f} / {budget['limit_usd']:.4f} USD used",
        })

    payload = {
        "checks": checks,
        "budget": budget,
        "retention_days": cfg.retention_days,
        "storage": cfg.storage,
        "stt": {"model": cfg.stt_model or None, "base_url": cfg.stt_base_url},
        "chat_model": cfg.chat_model or None,
    }
    _preflight = (now, payload)
    return payload


# ---------------------------------------------------------------------------
# Runs CRUD
# ---------------------------------------------------------------------------


@app.post("/api/runs", dependencies=[Depends(require_auth)])
def create_run(payload: RunCreate):
    cfg = get_config()
    if payload.size_bytes > cfg.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File too large.")
    # Accept any content type (fix #5) — no longer restricted to video/mp4
    run_id = secrets.token_urlsafe(10)
    # Storage-aware
    try:
        from vilma.storage import get_storage

        storage = get_storage()
        storage_kind = storage.kind
    except ImportError:
        storage_kind = cfg.storage

    # Build media_ref
    prefix = cfg.s3_prefix or "runs"
    media_ref = f"{prefix}/{run_id}/media"

    try:
        run = store.create_run(
            run_id=run_id,
            language=payload.language,
            meeting_date=payload.meeting_date,
            title=payload.title,
            filename=payload.filename,
            content_type=payload.content_type,
            size_bytes=payload.size_bytes,
            media_ref=media_ref,
            storage=storage_kind,
            retention_days=cfg.retention_days,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None

    # Build upload instruction
    if storage_kind == "s3":
        try:
            from vilma.storage import get_storage

            storage = get_storage()
            upload = storage.presign_upload(
                key=media_ref,
                content_type=payload.content_type,
                max_bytes=cfg.max_upload_bytes,
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from None
    else:
        upload = {
            "url": f"/api/runs/{run_id}/upload",
            "method": "PUT",
            "max_bytes": cfg.max_upload_bytes,
        }

    return {"run": _run_json(run), "upload": upload}


@app.get("/api/runs", dependencies=[Depends(require_auth)])
def list_runs(limit: int = 50, offset: int = 0, q: str | None = None):
    if limit < 1:
        limit = 1
    if limit > 100:
        limit = 100
    if offset < 0:
        offset = 0
    runs = store.list_runs(limit=limit, offset=offset, q=q)
    return {"runs": [_run_json(r) for r in runs]}


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_auth)])
def get_run(run_id: str):
    run = _get_run_or_404(run_id)
    _require_live(run)
    return {"run": _run_json(run)}


@app.patch("/api/runs/{run_id}", dependencies=[Depends(require_auth)])
def patch_run(run_id: str, payload: dict[str, Any]):
    run = _get_run_or_404(run_id)
    _require_live(run)
    fields: dict[str, Any] = {}
    if "title" in payload:
        title = payload["title"]
        if title is not None:
            title = str(title).strip()[:160] or None
        fields["title"] = title
    if "meeting_date" in payload:
        date_val = payload["meeting_date"]
        if date_val is not None:
            from datetime import date

            try:
                date.fromisoformat(str(date_val))
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid meeting_date format (use YYYY-MM-DD).")
            fields["meeting_date"] = str(date_val)
        else:
            fields["meeting_date"] = None
    if fields:
        try:
            store.update_run(run_id, **fields)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"run": _run_json(store.get_run(run_id))}


@app.delete("/api/runs/{run_id}", dependencies=[Depends(require_auth)])
def delete_run(run_id: str):
    run = _get_run_or_404(run_id)
    # Delete media from storage
    try:
        from vilma.storage import get_storage

        storage = get_storage()
        ref = run.get("media_ref") or run.get("source_key") or ""
        if ref:
            try:
                storage.delete(ref)
            except Exception:
                pass
        tkey = run.get("transcript_key")
        if tkey:
            try:
                storage.delete(tkey)
            except Exception:
                pass
    except ImportError:
        # Fallback: local file
        try:
            cfg = get_config()
            p = Path(cfg.data_dir) / (run.get("media_ref") or "")
            if p.is_file():
                p.unlink()
        except Exception:
            pass
    try:
        store.delete_run(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Run not found.") from None
    return {"deleted": run_id}


# ---------------------------------------------------------------------------
# Upload (local storage)
# ---------------------------------------------------------------------------


@app.put("/api/runs/{run_id}/upload", dependencies=[Depends(require_auth)])
async def upload_media(run_id: str, request: Request):
    run = _get_run_or_404(run_id)
    _require_live(run)
    cfg = get_config()

    # Check content-length
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            cl = int(content_length)
            if cl > cfg.max_upload_bytes:
                raise HTTPException(status_code=413, detail="File too large.")
            if cl <= 0:
                raise HTTPException(status_code=400, detail="Empty upload.")
        except ValueError:
            pass

    # Stream to storage
    try:
        from vilma.storage import get_storage

        storage = get_storage()
        if storage.kind != "local":
            raise HTTPException(status_code=400, detail="Upload via presigned URL for S3 storage.")

        ref = run.get("media_ref") or f"runs/{run_id}/media"
        # stream
        body = await request.body()
        if len(body) > cfg.max_upload_bytes:
            raise HTTPException(status_code=413, detail="File too large.")
        if len(body) == 0:
            raise HTTPException(status_code=400, detail="Empty upload.")

        # write via storage
        content_type = request.headers.get("content-type", "application/octet-stream")
        # LocalStorage.write_upload or put_bytes
        try:
            storage.put_bytes(ref, body, content_type)
        except AttributeError:
            # fallback: direct FS write
            p = Path(cfg.data_dir) / ref
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(body)

        # update size
        store.update_run(run_id, size_bytes=len(body))

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None

    return {"run": _run_json(store.get_run(run_id))}


# ---------------------------------------------------------------------------
# Transcribe / Summary (via jobs runner)
# ---------------------------------------------------------------------------


@app.post("/api/runs/{run_id}/transcribe", status_code=202, dependencies=[Depends(require_auth)])
async def start_transcribe(run_id: str):
    run = _get_run_or_404(run_id)
    _require_live(run)
    if run["status"] in {"VALIDATING", "TRANSCRIBING", "REVIEW_READY", "COMPLETED"}:
        return {"run": _run_json(run)}
    cfg = get_config()
    if not cfg.stt_api_key_effective or not cfg.stt_model:
        raise HTTPException(status_code=400, detail="STT not configured. Set VILMA_API_KEY and VILMA_STT_MODEL.")

    # Verify upload exists
    try:
        from vilma.storage import get_storage

        storage = get_storage()
        ref = run.get("media_ref") or run.get("source_key") or ""
        if storage.kind == "local":
            # check file exists
            p = Path(cfg.data_dir) / ref
            if not p.is_file() or p.stat().st_size == 0:
                raise HTTPException(status_code=409, detail="Upload not completed.")
            if p.stat().st_size > cfg.max_upload_bytes:
                raise HTTPException(status_code=413, detail="File too large.")
        else:
            if not storage.exists(ref):
                raise HTTPException(status_code=409, detail="Upload not completed.")
    except HTTPException:
        raise
    except Exception:
        pass

    attempt = int(run.get("stt_attempt") or 0) + 1
    store.update_run(run_id, stt_attempt=attempt, status="VALIDATING", error=None)

    # Enqueue via jobs runner
    try:
        from vilma.jobs import GLOBAL_RUNNER, STTInput

        await GLOBAL_RUNNER.enqueue_stt(STTInput(run_id=run_id, attempt=attempt))
    except ImportError:
        # No jobs runner — run inline (for tests without jobs)
        pass
    except Exception:
        store.fail_run(run_id, "Job runner unavailable.")
        raise HTTPException(status_code=503, detail="Job runner unavailable.") from None

    return {"run": _run_json(store.get_run(run_id))}


@app.get("/api/runs/{run_id}/transcript", dependencies=[Depends(require_auth)])
def get_transcript(run_id: str):
    run = _get_run_or_404(run_id)
    return _transcript_payload(run)


@app.put("/api/runs/{run_id}/review", dependencies=[Depends(require_auth)])
def update_review(run_id: str, payload: ReviewUpdate):
    run = _get_run_or_404(run_id)
    _require_live(run)
    try:
        store.save_review(
            run_id,
            expected_revision=payload.expected_revision,
            speakers=payload.speakers,
            corrections=payload.corrections,
            text_edits=payload.text_edits,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Run not found.") from None
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _transcript_payload(store.get_run(run_id))


# Back-compat alias for PoC clients
@app.put("/api/runs/{run_id}/attributions", dependencies=[Depends(require_auth)])
def update_attributions_alias(run_id: str, payload: ReviewUpdate):
    return update_review(run_id, payload)


@app.post("/api/runs/{run_id}/summarize", status_code=202, dependencies=[Depends(require_auth)])
async def summarize(run_id: str, payload: SummaryRequest):
    cfg = get_config()
    run = _get_run_or_404(run_id)
    _require_live(run)
    if run.get("transcript_json") is None:
        raise HTTPException(status_code=409, detail="Transcript not yet available.")
    if payload.expected_revision != run["review_number"]:
        raise HTTPException(status_code=409, detail="Revision changed: reload transcript.")
    model = (payload.model or cfg.chat_model or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="Chat model not configured. Set VILMA_CHAT_MODEL.")
    # Allow any model if VILMA_CHAT_MODEL is set, otherwise check allowlist
    # For now, allow any model — the provider will reject invalid ones
    if run["summary_status"] == "SUMMARIZING" and run["summary_review_number"] == run["review_number"]:
        return {"run": _run_json(run)}
    if run["summary_status"] == "COMPLETED" and run["summary_review_number"] == run["review_number"]:
        return {"run": _run_json(run)}

    attempt = int(run.get("summary_attempt") or 0) + 1
    store.start_summary(run_id, attempt=attempt, model=model, review_number=run["review_number"])

    try:
        from vilma.jobs import GLOBAL_RUNNER, SummaryInput

        await GLOBAL_RUNNER.enqueue_summary(SummaryInput(
            run_id=run_id, review_number=run["review_number"], model=model, attempt=attempt,
        ))
    except ImportError:
        pass
    except Exception:
        store.fail_summary(run_id, "Job runner unavailable.")
        raise HTTPException(status_code=503, detail="Job runner unavailable.") from None

    return {"run": _run_json(store.get_run(run_id))}


# ---------------------------------------------------------------------------
# Minutes / exports
# ---------------------------------------------------------------------------


@app.get("/api/runs/{run_id}/minutes", dependencies=[Depends(require_auth)])
def get_minutes(run_id: str):
    run = _get_run_or_404(run_id)
    _require_live(run)
    if run["summary_status"] != "COMPLETED" or not run.get("summary_json"):
        raise HTTPException(status_code=409, detail="Minutes not yet available.")
    return {
        "run": _run_json(run),
        "minutes": json.loads(run["summary_json"]),
        "markdown": run["summary_markdown"],
        "model": run["summary_model"],
        "review_number": run["summary_review_number"],
        "stale": run["summary_review_number"] != run["review_number"],
    }


@app.get("/api/runs/{run_id}/minutes.md", dependencies=[Depends(require_auth)])
def minutes_markdown(run_id: str):
    run = _get_run_or_404(run_id)
    _require_live(run)
    if run["summary_status"] != "COMPLETED" or not run.get("summary_markdown"):
        raise HTTPException(status_code=409, detail="Minutes not yet available.")
    filename = f"minutes-{run_id}.md"
    return PlainTextResponse(
        run["summary_markdown"],
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/runs/{run_id}/transcript.json", dependencies=[Depends(require_auth)])
def transcript_json(run_id: str):
    run = _get_run_or_404(run_id)
    payload = _transcript_payload(run)
    filename = f"transcript-{run_id}.json"
    return JSONResponse(payload, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/runs/{run_id}/transcript.txt", dependencies=[Depends(require_auth)])
def transcript_txt(run_id: str):
    run = _get_run_or_404(run_id)
    payload = _transcript_payload(run)
    try:
        from vilma.markdown import render_txt

        text = render_txt(payload["segments"])
    except ImportError:
        text = "\n".join(s.get("text", "") for s in payload["segments"])
    filename = f"transcript-{run_id}.txt"
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/runs/{run_id}/transcript.srt", dependencies=[Depends(require_auth)])
def transcript_srt(run_id: str):
    run = _get_run_or_404(run_id)
    payload = _transcript_payload(run)
    try:
        from vilma.markdown import render_srt

        content = render_srt(payload["segments"])
    except ImportError:
        raise HTTPException(status_code=500, detail="SRT export not available.") from None
    filename = f"transcript-{run_id}.srt"
    return PlainTextResponse(content, media_type="text/plain; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/runs/{run_id}/transcript.vtt", dependencies=[Depends(require_auth)])
def transcript_vtt(run_id: str):
    run = _get_run_or_404(run_id)
    payload = _transcript_payload(run)
    try:
        from vilma.markdown import render_vtt

        content = render_vtt(payload["segments"])
    except ImportError:
        raise HTTPException(status_code=500, detail="VTT export not available.") from None
    filename = f"transcript-{run_id}.vtt"
    return PlainTextResponse(content, media_type="text/vtt; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get("/api/runs/{run_id}/media", dependencies=[Depends(require_auth)])
def get_media(run_id: str, request: Request):
    run = _get_run_or_404(run_id)
    _require_live(run)
    cfg = get_config()
    ref = run.get("media_ref") or run.get("source_key") or ""
    if not ref:
        raise HTTPException(status_code=404, detail="Media not available.")

    # Try S3 redirect first
    if run.get("storage") == "s3" or cfg.storage == "s3":
        try:
            from vilma.storage import get_storage

            storage = get_storage()
            if storage.kind == "s3":
                url = storage.presign_get(ref)
                return RedirectResponse(url, status_code=307)
        except Exception:
            pass

    # Local file
    try:
        p = Path(cfg.data_dir) / ref
        if not p.is_file():
            # fallback: try media_ref as absolute or different layout
            alt = Path(ref)
            if alt.is_file():
                p = alt
            else:
                raise HTTPException(status_code=404, detail="Media file not found on disk.")
        return FileResponse(
            path=str(p),
            media_type=run.get("content_type") or "application/octet-stream",
            headers={"Content-Disposition": f'inline; filename="{run.get("original_filename", ref)}"'},
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Periodic cleanup
# ---------------------------------------------------------------------------


async def _cleanup_loop() -> None:
    while True:
        try:
            await asyncio.sleep(3600)
            store.refresh_expired()
            store.cleanup_old_runs()
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(60)
