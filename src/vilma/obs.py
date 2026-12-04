from __future__ import annotations

from typing import Any


def _storage_health() -> dict[str, Any]:
    # Try storage backend health
    for mod in ("vilma.storage",):
        try:
            import importlib

            m = importlib.import_module(mod)
            for attr in ("health", "health_check", "get_storage"):
                fn = getattr(m, attr, None)
                if callable(fn):
                    try:
                        if attr == "get_storage":
                            st = fn()
                            hfn = getattr(st, "health", None)
                            if callable(hfn):
                                return hfn()
                            return {"status": "ok", "backend": getattr(st, "kind", "unknown")}
                        else:
                            return fn()
                    except Exception as exc:
                        return {"status": "error", "error": str(exc)[:500]}
        except ImportError:
            continue
    return {"status": "ok", "backend": "local"}


def _db_health() -> dict[str, Any]:
    try:
        from vilma import store

        # cheap probe
        store.budget_used()
        return {"status": "ok"}
    except Exception as exc:
        return {"status": "error", "error": str(exc)[:500]}


def health_check() -> dict[str, Any]:
    """Liveness: always ok if process is up."""
    return {"status": "ok"}


def ready_check() -> dict[str, Any]:
    """Readiness: db + storage reachable."""
    db = _db_health()
    storage = _storage_health()
    ok = db.get("status") == "ok" and storage.get("status") == "ok"
    return {
        "status": "ok" if ok else "error",
        "db": db,
        "storage": storage,
    }
