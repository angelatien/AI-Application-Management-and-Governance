"""Foundry Usage Dashboard API.

Serves the analytics REST API and (in production) the built React frontend
from ./static.
"""
import logging
import os

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .services import get_provider

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Foundry Usage Dashboard API", version="1.0.0")

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )

DaysParam = Query(default=7, ge=1, le=settings.max_query_days)


def _provider():
    return get_provider()


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/meta")
def meta():
    return {
        "mode": _provider().mode,
        "workspaceConfigured": not settings.demo_mode,
    }


@app.get("/api/overview")
def overview(days: int = DaysParam):
    return _run(lambda p: p.overview(days))


@app.get("/api/users")
def users(days: int = DaysParam):
    return _run(lambda p: p.users(days))


@app.get("/api/workflows")
def workflows(days: int = DaysParam):
    return _run(lambda p: p.workflows(days))


@app.get("/api/conversations")
def conversations(days: int = DaysParam,
                   limit: int = Query(default=50, ge=1, le=200)):
    return _run(lambda p: p.conversations(days, limit))


@app.get("/api/runs")
def runs(days: int = DaysParam):
    return _run(lambda p: p.runs(days))


@app.get("/api/runs/{operation_id}")
def run_detail(operation_id: str, days: int = DaysParam):
    detail = _run(lambda p: p.run_detail(operation_id, days))
    if detail is None:
        raise HTTPException(status_code=404, detail="run not found")
    return detail


@app.get("/api/diagnose")
def diagnose(days: int = Query(default=3, ge=1, le=30)):
    """Report which telemetry attributes exist and whether any user-identity
    field is populated. Use this right after connecting a real workspace."""
    if settings.demo_mode:
        return {"mode": "demo",
                "note": "Set LOG_ANALYTICS_WORKSPACE_ID to diagnose real "
                        "telemetry."}
    from .azure_client import QueryError
    from .services import diagnose_live
    try:
        return diagnose_live(days)
    except QueryError as exc:
        raise HTTPException(status_code=502,
                            detail=f"Log Analytics query failed: {exc}")


def _run(fn):
    from .azure_client import QueryError
    try:
        return fn(_provider())
    except QueryError as exc:
        raise HTTPException(status_code=502,
                            detail=f"Log Analytics query failed: {exc}")


# ---- serve built frontend (production container) --------------------------
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/assets",
              StaticFiles(directory=os.path.join(STATIC_DIR, "assets")),
              name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        candidate = os.path.normpath(os.path.join(STATIC_DIR, path))
        if path and candidate.startswith(os.path.normpath(STATIC_DIR)) \
                and os.path.isfile(candidate):
            return FileResponse(candidate)
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))
