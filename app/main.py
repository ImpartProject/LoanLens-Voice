"""FastAPI app: REST + guarded Live WebSocket + observability endpoints."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ephemeral, finance, pipeline, telemetry as tm
from .live import GeminiLiveBackend, LiveSessionController, MockLiveBackend
from .logging_setup import get_logger, new_id, session_id_var, trace_id_var
from .services import Services, build

log = get_logger("api")
STATIC = Path(__file__).parent / "static"
svc: Services = build()
S = svc.settings
app = FastAPI(title="LoanLens Voice", version="1.0.0", docs_url="/api/docs" if S.mock else None, redoc_url=None, openapi_url="/api/openapi.json" if S.mock else None)

if S.allow_origins:
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in S.allow_origins.split(",")], allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type", "X-Session-Token", "X-Admin-Token"])

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' ws: wss:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


# ----------------------------------------------------------------------------------------------- middleware
@app.middleware("http")
async def observe(request: Request, call_next):
    raw = request.headers.get("x-cloud-trace-context", "")
    trace = raw.split("/")[0] if raw else new_id(32)
    t_tok = trace_id_var.set(trace)
    path = request.url.path
    route_label = "/api/sessions/{id}/..." if path.startswith("/api/sessions/") else path
    t0 = time.perf_counter()
    status = 500
    try:
        with tm.span("http_request", method=request.method, path=route_label):
            resp: Response = await call_next(request)
        status = resp.status_code
        resp.headers.update({"X-Trace-Id": trace, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                             "Permissions-Policy": "microphone=(self), camera=(self), geolocation=()", "Content-Security-Policy": CSP,
                             "Cache-Control": "no-store" if path.startswith("/api") else resp.headers.get("Cache-Control", "no-cache")})
        return resp
    finally:
        dur = time.perf_counter() - t0
        tm.HTTP_REQS.inc(method=request.method, route=route_label, status=status)
        tm.HTTP_LAT.observe(dur, route=route_label)
        if not path.startswith(("/static", "/healthz", "/metrics")):
            log.info("http", extra={"event": "http", "method": request.method, "route": route_label, "status": status, "duration_ms": round(dur * 1000, 1)})
        trace_id_var.reset(t_tok)


# ----------------------------------------------------------------------------------------------- auth helpers
def _sign(sid: str) -> str:
    return sid + "." + hmac.new(S.secret_key.encode(), sid.encode(), hashlib.sha256).hexdigest()[:24]


def _verify(sid: str, token: Optional[str]) -> bool:
    return bool(token) and secrets.compare_digest(token, _sign(sid))


def session_auth(sid: str, x_session_token: Optional[str] = Header(default=None)) -> dict:
    if not _verify(sid, x_session_token):
        raise HTTPException(401, "invalid session token")
    row = svc.store.get_session(sid)
    if not row or row["status"] != "active":
        raise HTTPException(410, "session ended")
    session_id_var.set(sid)
    return row


def admin_auth(x_admin_token: Optional[str] = Header(default=None), token: Optional[str] = Query(default=None)):
    supplied = x_admin_token or token or ""
    if S.admin_token:
        if not secrets.compare_digest(supplied, S.admin_token):
            raise HTTPException(403, "admin token required")
    elif not S.mock:
        raise HTTPException(403, "admin disabled: set ADMIN_TOKEN")


def client_hash(request: Request) -> str:
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    return hashlib.sha256((ip + S.secret_key).encode()).hexdigest()[:12]


def public_doc(d: dict) -> dict:
    return {"doc_id": d["id"], "analysis": d["analysis"],
            "clauses": [{"page": c["page"], "clause_id": c["clause_id"], "heading": c["heading"], "text": c["text"][:500]} for c in d["clauses"]]}


# ----------------------------------------------------------------------------------------------- public API
@app.get("/healthz")
async def healthz():
    return {"status": "ok", "mock": S.mock, "text_model": S.text_model, "live_model": S.live_model}


@app.get("/readyz")
async def readyz():
    svc.store.get_session("x")
    return {"ready": True}


@app.post("/api/sessions")
async def create_session(request: Request, body: dict | None = None):
    ch = client_hash(request)
    if not svc.ip_limiter.allow("sess:" + ch):
        raise HTTPException(429, "too many sessions")
    lang = (body or {}).get("lang", "en")
    if lang not in S.allowed_langs:
        lang = "en"
    sid = "s_" + new_id(14)
    svc.store.create_session(sid, lang, ch)
    session_id_var.set(sid)
    svc.guard("session", "session_created", "allow", "info", f"lang={lang}", sid)
    return {"session_id": sid, "token": _sign(sid), "lang": lang, "mock": S.mock, "ttl_minutes": S.data_ttl_minutes,
            "limits": {"max_upload_mb": S.max_upload_mb, "max_pages": S.max_pages, "max_docs": S.max_docs_per_session, "token_budget": S.session_token_budget}}


@app.post("/api/sessions/{sid}/documents")
async def upload_document(sid: str, request: Request, file: UploadFile = File(...), row: dict = Depends(session_auth)):
    if not svc.ip_limiter.allow("up:" + client_hash(request), cost=2):
        raise HTTPException(429, "too many uploads")
    data = await file.read(S.max_upload_mb * 1024 * 1024 + 1)
    try:
        doc = await pipeline.ingest_document(svc, sid, file.filename or "upload", data, file.content_type or "", row["lang"])
    except pipeline.IngestError as e:
        return JSONResponse({"error": e.code, "message": e.message}, status_code=e.status)
    return {**public_doc(doc), "usage": svc.ledger.session_snapshot(sid)}


@app.get("/api/sessions/{sid}/report")
async def report(sid: str, row: dict = Depends(session_auth)):
    return {"documents": [public_doc(d) for d in svc.store.docs_for_session(sid)], "usage": svc.ledger.session_snapshot(sid)}


@app.post("/api/sessions/{sid}/chat")
async def chat(sid: str, body: dict, row: dict = Depends(session_auth)):
    lang = body.get("lang") if body.get("lang") in S.allowed_langs else row["lang"]
    return await svc.chat.turn(sid, svc.store.docs_for_session(sid), str(body.get("text", "")), lang)


@app.post("/api/sessions/{sid}/compare")
async def compare(sid: str, row: dict = Depends(session_auth)):
    offers = [{"label": d["analysis"]["filename"], "true_cost": d["analysis"]["true_cost"]} for d in svc.store.docs_for_session(sid) if d["analysis"].get("true_cost")]
    if len(offers) < 2:
        raise HTTPException(422, "Upload at least two offers with complete terms.")
    return finance.compare_offers(offers)


@app.get("/api/sessions/{sid}/usage")
async def usage(sid: str, row: dict = Depends(session_auth)):
    return {"summary": svc.ledger.session_snapshot(sid), "calls": svc.store.session_calls(sid)}


@app.post("/api/sessions/{sid}/live-token")
async def live_token(sid: str, row: dict = Depends(session_auth)):
    try:
        return ephemeral.mint(S, svc.store, svc.guard, sid, row["lang"], svc.store.docs_for_session(sid))
    except ephemeral.EphemeralDenied as e:
        raise HTTPException(403, str(e))


@app.post("/api/sessions/{sid}/live-usage")
async def live_usage(sid: str, body: dict, row: dict = Depends(session_auth)):
    """Direct (ephemeral-token) mode only: the browser reports Gemini usage_metadata. Treated as UNTRUSTED but still budgeted and flagged."""
    from .tokens import usage_from_metadata
    if not S.allow_direct_live:
        raise HTTPException(403, "direct mode disabled")
    u = usage_from_metadata(body.get("usage_metadata") or {}, live=True)
    cost = svc.ledger.record(agent="live_direct_client_reported", kind="live", model=S.live_model, usage=u, latency_ms=0.0, session_id=sid, status="ok", mock=S.mock)
    return {"recorded": True, "cost_usd": cost, "trust": "client_reported"}


@app.delete("/api/sessions/{sid}")
async def delete_session(sid: str, row: dict = Depends(session_auth)):
    for d in svc.store.docs_for_session(sid):
        svc.blobs.delete(f"{sid}/{d['id']}")
    n = svc.store.purge_session(sid)
    svc.chat.forget(sid)
    svc.guard("session", "user_deleted_data", "allow", "info", f"docs={n}", sid)
    return {"deleted_documents": n}


# ----------------------------------------------------------------------------------------------- Live voice
@app.websocket("/ws/live")
async def ws_live(ws: WebSocket, session: str = Query(...), token: str = Query(...), lang: str = Query("en")):
    if not _verify(session, token):
        await ws.close(code=4401); return
    row = svc.store.get_session(session)
    origin = ws.headers.get("origin", "")
    if S.allow_origins and origin and origin not in [o.strip() for o in S.allow_origins.split(",")] and origin.split("://")[-1] != ws.headers.get("host", ""):
        await ws.close(code=4403); return
    if not row or row["status"] != "active":
        await ws.close(code=4410); return
    await ws.accept()
    session_id_var.set(session)
    trace_id_var.set(new_id(32))
    lang = lang if lang in S.allowed_langs else row["lang"]
    docs = svc.store.docs_for_session(session)
    if not docs:
        await ws.send_json({"type": "error", "message": "Upload a document first."}); await ws.close(); return
    if tm.LIVE_ACTIVE.v.get((), 0) >= S.max_live_sessions:
        svc.guard("budget", "max_live_sessions", "block", "medium", "capacity", session)
        await ws.send_json({"type": "error", "message": "The service is busy. Please try again in a minute."}); await ws.close(code=1013); return
    try:
        svc.ledger.check_budget(session)
    except Exception as e:  # noqa: BLE001
        await ws.send_json({"type": "guardrail", "rule": "budget", "message": "Usage limit reached for this session."}); await ws.close(); return

    if S.mock:
        factory = lambda system, lg, handle: MockLiveBackend(S, svc.gw, docs, lg)   # noqa: E731
    else:
        factory = lambda system, lg, handle: GeminiLiveBackend(S, system, lg, handle)  # noqa: E731

    async def recv():
        msg = await ws.receive()
        if msg["type"] == "websocket.disconnect":
            return None
        if msg.get("bytes") is not None:
            return ("bytes", msg["bytes"])
        try:
            return ("json", json.loads(msg.get("text") or "{}"))
        except json.JSONDecodeError:
            return ("json", {})

    ctrl = LiveSessionController(settings=S, store=svc.store, ledger=svc.ledger, guard=svc.guard, session_id=session, lang=lang, docs=docs,
                                 backend_factory=factory, send_json=ws.send_json, send_bytes=ws.send_bytes, limiter=svc.limiter, mock=S.mock)
    try:
        await ctrl.run(recv)
    finally:
        try:
            await ws.close()
        except Exception:  # noqa: BLE001
            pass


# ----------------------------------------------------------------------------------------------- observability + admin
@app.get("/metrics", dependencies=[Depends(admin_auth)])
async def metrics():
    return PlainTextResponse(tm.REGISTRY.render(), media_type="text/plain; version=0.0.4")


@app.get("/api/admin/usage", dependencies=[Depends(admin_auth)])
async def admin_usage(hours: int = 24):
    since = time.time() - max(1, min(hours, 24 * 30)) * 3600
    out = svc.store.usage_summary(since)
    out["budgets"] = {"session_tokens": S.session_token_budget, "session_usd": S.session_cost_budget_usd, "daily_usd": S.daily_cost_budget_usd}
    out["today_cost_usd"] = svc.store.cost_since(time.mktime(time.gmtime(time.time())[:3] + (0, 0, 0, 0, 0, 0)))
    out["pricing_models"] = list(svc.pricing.cfg["models"].keys())
    out["usd_inr"] = svc.pricing.usd_inr
    out["mock"] = S.mock
    return out


@app.get("/api/admin/guardrails", dependencies=[Depends(admin_auth)])
async def admin_guardrails(hours: int = 24):
    return svc.store.guardrail_summary(time.time() - hours * 3600)


@app.get("/api/admin/calls", dependencies=[Depends(admin_auth)])
async def admin_calls(limit: int = 100):
    return svc.store.recent_calls(min(limit, 500))


@app.get("/api/admin/traces", dependencies=[Depends(admin_auth)])
async def admin_traces(limit: int = 20):
    return svc.store.recent_traces(min(limit, 100))


@app.get("/api/admin/evals", dependencies=[Depends(admin_auth)])
async def admin_evals():
    return svc.store.recent_evals(10)


@app.get("/api/admin/latency", dependencies=[Depends(admin_auth)])
async def admin_latency():
    return {"gemini_call_p50_s": tm.LLM_LAT.quantile(0.5, agent="explainer", kind="generate"), "live_first_audio_p95_s": tm.LIVE_TTFB.quantile(0.95),
            "active_live_sessions": tm.LIVE_ACTIVE.v.get((), 0)}


# ----------------------------------------------------------------------------------------------- background janitor + static
@app.on_event("startup")
async def _startup():
    async def janitor():
        while True:
            try:
                n = pipeline.purge(svc)
                if n:
                    log.info("purged_expired", extra={"event": "purge", "documents": n})
            except Exception:  # noqa: BLE001
                log.exception("janitor_error")
            await asyncio.sleep(60)
    asyncio.create_task(janitor())
    log.info("startup", extra={"event": "startup", "mock": S.mock, "text_model": S.text_model, "live_model": S.live_model})


app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")


@app.get("/admin")
async def admin_page():
    return FileResponse(STATIC / "admin.html")


@app.get("/sw.js")
async def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="application/javascript", headers={"Service-Worker-Allowed": "/"})


@app.get("/manifest.webmanifest")
async def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")
