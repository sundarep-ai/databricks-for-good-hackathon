"""Data Readiness Desk — Databricks App backend.

FastAPI serves the built React SPA (frontend/dist) and a JSON API over the
Delta tables (SqlBackend) or local CSV exports (MockBackend). Mirrors the
architecture of current_webapp.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend import DECISION_VALUES, get_backend

backend, BACKEND_MODE = get_backend()

app = FastAPI(title="Data Readiness Desk API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

STATIC_DIR = Path(__file__).parent / "frontend" / "dist"
print(f"[startup] backend={BACKEND_MODE}  static={STATIC_DIR} exists={STATIC_DIR.exists()}")


def _safe(fn, *a, **k):
    try:
        return fn(*a, **k)
    except FileNotFoundError as e:
        raise HTTPException(503, f"Data not loaded yet: {e}")
    except Exception as e:  # surface query errors as 500 with detail
        raise HTTPException(500, str(e))


# ── API ──────────────────────────────────────────────────────────────────────
@app.get("/api/health")
def health():
    return {"status": "ok", "backend": BACKEND_MODE,
            "catalog": os.environ.get("DB_CATALOG", "data_readiness"),
            "schema": os.environ.get("DB_SCHEMA", "desk")}


@app.get("/api/summary")
def summary():
    return _safe(backend.summary)


@app.get("/api/columns")
def columns():
    return _safe(backend.columns)


@app.get("/api/distributions")
def distributions():
    return _safe(backend.distributions)


@app.get("/api/map")
def map_data():
    return _safe(backend.map_data)


@app.get("/api/meta")
def meta():
    return _safe(backend.meta)


@app.get("/api/queue")
def queue(
    issue_type: str | None = Query(default=None),
    state: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    status: str = Query(default="all"),
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    return _safe(backend.queue, issue_type=issue_type, state=state, severity=severity,
                 status=status, search=search, limit=limit, offset=offset)


@app.get("/api/facilities/{uid}")
def facility(uid: str):
    res = _safe(backend.facility, uid)
    if not res or not res.get("facility") and not res.get("queue"):
        raise HTTPException(404, "Facility not found")
    return res


@app.get("/api/decisions")
def list_decisions(limit: int = Query(default=200, ge=1, le=2000)):
    return _safe(backend.list_decisions, limit=limit)


@app.post("/api/decisions")
def add_decision(body: dict):
    if "unique_id" not in body or "decision" not in body:
        raise HTTPException(400, "unique_id and decision are required")
    if body["decision"] not in DECISION_VALUES:
        raise HTTPException(400, f"decision must be one of {DECISION_VALUES}")
    return _safe(backend.add_decision, body)


# ── Chat agent (web_search + Genie) ───────────────────────────────────────────
@app.get("/api/chat/health")
def chat_health():
    import agent
    return agent.agent_health()


@app.post("/api/chat")
def chat(body: dict):
    """Stream an assistant turn as Server-Sent Events."""
    import agent
    messages = body.get("messages") or []
    if not isinstance(messages, list):
        raise HTTPException(400, "messages must be a list")

    def stream():
        try:
            for ev in agent.run_chat(messages):
                yield f"data: {json.dumps(ev)}\n\n"
        except Exception as e:  # never break the stream contract
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── Static SPA (registered last) ──────────────────────────────────────────────
if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        index = STATIC_DIR / "index.html"
        if index.exists():
            return FileResponse(index)
        raise HTTPException(404, "Frontend not built. Run: cd frontend && npm install && npm run build")
