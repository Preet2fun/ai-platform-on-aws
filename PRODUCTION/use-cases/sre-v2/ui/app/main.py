"""SRE v2 agent UI backend-for-frontend. Design: design-and-architecture/ui-and-bff.md; flows: security/03-request-response-security-flow.md."""
from __future__ import annotations
import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import authz
from .config import Settings
from .oidc import AuthError, CognitoClient, TokenVerifier, authorize_url, logout_url, make_pkce
from .sanitize import Counter, public_record, sanitize_text, sanitize_tree, summary_row
from .sessions import Session, SessionManager
from .tenant_store import INVESTIGATION_ID
from .supervisor_client import SupervisorClient, SupervisorRejected, SupervisorUnavailable, SupervisorUnsupported, new_investigation_id

SESSION_COOKIE = "__Host-sre2_session"
LOGIN_COOKIE = "__Host-sre2_login"
TENANT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,31}$")
IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
SERVICE_HINT = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
STATIC = Path(__file__).resolve().parent.parent / "static"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; font-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
HEADERS = {
    "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
}
log = logging.getLogger("bff")


class RateLimiter:
    """Token bucket per key, in memory (one small task; WAF limits per IP in front)."""
    def __init__(self, clock=time.monotonic):
        self.clock, self.b = clock, {}

    def allow(self, key: str, per_minute: int) -> bool:
        now = self.clock()
        tokens, last = self.b.get(key, (float(per_minute), now))
        tokens = min(float(per_minute), tokens + (now - last) * per_minute / 60.0)
        if tokens < 1.0:
            self.b[key] = (tokens, now)
            return False
        self.b[key] = (tokens - 1.0, now)
        return True


@dataclass
class Deps:
    settings: Settings
    sessions: SessionManager
    verifier: TokenVerifier
    cognito: CognitoClient
    store: object
    supervisor: SupervisorClient
    limiter: RateLimiter = field(default_factory=RateLimiter)
    executor: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=8))
    clock: Callable[[], float] = time.time
    sse_open: dict = field(default_factory=dict)
    _tenants: dict = field(default_factory=dict)

    def tenant(self, tenant_id: str) -> Optional[dict]:
        """Registry item for the verified tenant, cached 60 s. None means unknown or suspended: the session is refused."""
        hit = self._tenants.get(tenant_id)
        if hit and self.clock() - hit[1] < 60:
            return hit[0]
        item = self.store.tenant_item(tenant_id)
        ok = item if item and item.get("status") == "active" else None
        self._tenants[tenant_id] = (ok, self.clock())
        return ok


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")           # a body that names a tenant (or anything else unknown) is rejected
    question: str = Field(min_length=1, max_length=500)
    service_hint: Optional[str] = Field(default=None, max_length=40)


class ChatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1000)


def err(status: int, code: str, request: Request | None = None, headers: dict | None = None) -> JSONResponse:
    rid = getattr(getattr(request, "state", None), "request_id", None)
    return JSONResponse({"error": code, "request_id": rid}, status_code=status, headers=headers)


def create_app(d: Deps) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    s = d.settings
    version = hashlib.sha256(b"".join((STATIC / n).read_bytes() for n in ("app.js", "styles.css") if (STATIC / n).exists())).hexdigest()[:10]

    # ------------------------------------------------------------------ middleware
    @app.middleware("http")
    async def envelope(request: Request, call_next):
        request.state.request_id = uuid.uuid4().hex[:16]
        request.state.session = None
        started = time.monotonic()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            cl = request.headers.get("content-length")
            if cl is None:
                resp = err(411, "length_required", request)
            elif not cl.isdigit() or int(cl) > s.max_body_bytes:
                resp = err(413, "body_too_large", request)
            else:
                resp = None
        else:
            resp = None
        if resp is None:
            try:
                resp = await call_next(request)
            except Exception:                                    # no stack trace to the client; request id only
                log.exception("unhandled", extra={"request_id": request.state.request_id})
                resp = err(500, "internal_error", request)
        for k, v in HEADERS.items():
            resp.headers[k] = v
        resp.headers["X-Request-Id"] = request.state.request_id
        if request.url.path.startswith(("/api/", "/auth/")):
            resp.headers["Cache-Control"] = "no-store"
        sess: Session | None = request.state.session
        route = getattr(request.scope.get("route"), "path", "unmatched")
        print(json.dumps({"ts": int(time.time()), "request_id": request.state.request_id, "tenant": sess.tenant if sess else None,
                          "user": sess.user_hash if sess else None, "route": route, "method": request.method, "status": resp.status_code,
                          "ms": int((time.monotonic() - started) * 1000)}), flush=True)
        return resp

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        code = {401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
        detail = exc.detail if isinstance(exc.detail, str) and re.fullmatch(r"[a-z_]{3,40}", exc.detail) else code
        return err(exc.status_code, detail, request, getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return err(422, "invalid_request", request)           # never echo the input back

    # ------------------------------------------------------------------ session helpers
    def cookie_kwargs() -> dict:
        return {"httponly": True, "secure": True, "samesite": "lax", "path": "/"}

    def current(request: Request, touch: bool = True) -> Session:
        sess = d.sessions.load(request.cookies.get(SESSION_COOKIE), touch=touch)
        if sess is None or not authz.is_human_role(sess.role):
            raise HTTPException(401, "unauthenticated")
        if d.tenant(sess.tenant) is None:                       # suspended or removed tenant: no session
            d.sessions.destroy(sess)
            raise HTTPException(401, "unauthenticated")
        request.state.session = sess
        return sess

    def current_touch(request: Request) -> Session:
        return current(request, True)

    def csrf(request: Request, sess: Session) -> None:
        sent = request.headers.get("x-csrf-token", "")
        if not sent or not hmac.compare_digest(sent, sess.csrf):
            raise HTTPException(403, "csrf_failed")
        origin = request.headers.get("origin")
        if origin is not None and origin != s.origin:
            raise HTTPException(403, "csrf_failed")
        site = request.headers.get("sec-fetch-site")
        if site is not None and site not in ("same-origin", "none"):
            raise HTTPException(403, "csrf_failed")
        if not request.headers.get("content-type", "").lower().startswith("application/json"):
            raise HTTPException(415, "unsupported_media_type")

    def require(action: str, mutating: bool = False):
        def dep(request: Request, sess: Session = Depends(current_touch)) -> Session:
            if not authz.allowed(sess.role, action):
                raise HTTPException(403, "forbidden")
            if mutating:
                csrf(request, sess)          # before body validation: a forged request learns nothing about the schema
            if not d.limiter.allow(f"u:{sess.sub}", s.rate_user_per_min):
                raise HTTPException(429, "rate_limited", headers={"Retry-After": "30"})
            return sess
        return dep

    def fresh_token(sess: Session) -> str:
        if sess.access_exp - d.clock() > 120:
            return sess.access_token
        try:
            tok = d.cognito.refresh(sess.refresh_token)
            claims = d.verifier.verify(tok["access_token"], "access")
            if claims.get("tenant_id") != sess.tenant or claims.get("sub") != sess.sub or not authz.is_human_role(str(claims.get("role"))):
                raise AuthError("claims changed")
        except (AuthError, KeyError):
            d.sessions.destroy(sess)
            raise HTTPException(401, "unauthenticated")
        sess.access_token, sess.access_exp, sess.role = tok["access_token"], float(claims["exp"]), str(claims["role"])   # role changes apply at refresh
        sess.id_token = tok.get("id_token", sess.id_token)
        d.sessions.save(sess)
        return sess.access_token

    def clean_cookie(resp: Response, name: str) -> None:
        resp.delete_cookie(name, path="/", secure=True, httponly=True, samesite="lax")

    def fail_page(request: Request) -> HTMLResponse:
        html = ("<!doctype html><meta charset=utf-8><title>Sign-in failed</title><p>Sign-in could not be completed.</p>"
                f"<p><a href=\"/\">Back to start</a></p><p>Request id: {request.state.request_id}</p>")
        r = HTMLResponse(html, status_code=400)
        clean_cookie(r, LOGIN_COOKIE)
        return r

    # ------------------------------------------------------------------ health and static
    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return PlainTextResponse("ok")

    def index():
        html = (STATIC / "index.html").read_text().replace("__V__", version)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    app.get("/", include_in_schema=False)(index)
    app.get("/signed-out", include_in_schema=False)(index)

    @app.get("/static/{name}", include_in_schema=False)
    def static(name: str):
        if name not in ("app.js", "styles.css"):                # explicit allow-list, no path traversal surface
            raise HTTPException(404, "not_found")
        media = "text/javascript; charset=utf-8" if name.endswith(".js") else "text/css; charset=utf-8"
        return Response((STATIC / name).read_bytes(), media_type=media, headers={"Cache-Control": "public, max-age=31536000, immutable"})

    # ------------------------------------------------------------------ authentication
    @app.get("/auth/login", include_in_schema=False)
    def login():
        state, nonce, bind = d.sessions.begin_login()
        verifier, challenge = make_pkce()
        d.sessions.save_login(state, nonce, bind, verifier)
        resp = RedirectResponse(authorize_url(s, state, nonce, challenge), status_code=302)
        resp.set_cookie(LOGIN_COOKIE, bind, max_age=s.login_ttl_s, **cookie_kwargs())
        return resp

    @app.get("/auth/callback", include_in_schema=False)
    def callback(request: Request, code: str = Query(default="", max_length=2048), state: str = Query(default="", max_length=256),
                 error: str = Query(default="", max_length=64)):
        pending = d.sessions.take_login(state, request.cookies.get(LOGIN_COOKIE, "")) if state else None
        if error or not code or pending is None:
            return fail_page(request)
        try:
            tok = d.cognito.exchange_code(code, pending["verifier"])
            idc = d.verifier.verify(tok["id_token"], "id", nonce=pending["nonce"])
            acc = d.verifier.verify(tok["access_token"], "access")
            tenant, role, sub = acc.get("tenant_id"), acc.get("role"), acc.get("sub")
            if not sub or sub != idc.get("sub") or not isinstance(tenant, str) or not TENANT_ID.match(tenant) or not authz.is_human_role(str(role)):
                raise AuthError("claims")
            if idc.get("tenant_id") not in (None, tenant):
                raise AuthError("claims differ")
            if d.tenant(tenant) is None:
                raise AuthError("tenant not active")
        except (AuthError, KeyError, ValueError) as exc:
            log.warning("login refused: %s", exc)
            return fail_page(request)
        sid, sess = d.sessions.create(tenant, str(role), sub, tok["access_token"], tok["id_token"], tok.get("refresh_token", ""), float(acc["exp"]))
        resp = RedirectResponse("/", status_code=302)           # fixed target: no redirect parameter exists
        clean_cookie(resp, LOGIN_COOKIE)
        resp.set_cookie(SESSION_COOKIE, sid, **cookie_kwargs())     # session cookie: no max-age, server enforces the limits
        request.state.session = sess
        return resp

    @app.post("/auth/logout")
    def logout(request: Request):
        sess = d.sessions.load(request.cookies.get(SESSION_COOKIE), touch=False)
        if sess:
            request.state.session = sess
            csrf(request, sess)
            if sess.refresh_token:
                d.cognito.revoke(sess.refresh_token)            # invalidates every token from this sign-in
            d.sessions.destroy(sess)
        resp = JSONResponse({"logout_url": logout_url(s)})
        clean_cookie(resp, SESSION_COOKIE)
        return resp

    @app.get("/api/session")
    def session_info(sess: Session = Depends(current_touch)):
        t = d.tenant(sess.tenant) or {}
        return {"authenticated": True, "role": sess.role, "tenant_name": sanitize_text(str(t.get("display_name") or ""))[:80],
                "csrf_token": sess.csrf, "capabilities": authz.capabilities(sess.role),
                "services": sorted(str(x) for x in (t.get("services") or [])), "investigation_api_ready": d.supervisor.configured,
                "features": {"start": d.supervisor.configured and d.supervisor.supports("start_investigation"), "chat": d.supervisor.configured and d.supervisor.supports("answer_followup"),
                             "cancel": d.supervisor.configured and d.supervisor.supports("cancel_investigation")},
                "idle_timeout_s": s.idle_timeout_s, "expires_at": int(sess.abs_exp)}

    # ------------------------------------------------------------------ investigations
    def owner_of(tenant, investigation_id, item):
        return d.sessions.owner(tenant, investigation_id) or ((item.get("record") or {}).get("trigger") or {}).get("requested_by_sub")

    def not_found(request):
        return err(404, "not_found", request)

    @app.get("/api/investigations")
    def list_investigations(request: Request, limit: int = Query(default=20, ge=1, le=50), cursor: str = Query(default="", max_length=400),
                            sess: Session = Depends(require("investigations.list"))):
        try:
            items, nxt = d.store.list_investigations(sess.tenant, limit, cursor or None)
        except ValueError:
            return err(400, "bad_cursor", request)
        c = Counter()
        rows = [summary_row(i, sess.role, c) for i in items]
        return {"items": rows, "next_cursor": nxt, "links_removed": c.links_removed}

    @app.get("/api/investigations/{investigation_id}")
    def get_investigation(investigation_id: str, request: Request, sess: Session = Depends(require("investigations.read"))):
        item = d.store.get_investigation(sess.tenant, investigation_id)
        if item is None:
            return not_found(request)                            # other tenants' ids look exactly like missing ones
        if item.get("record_s3_key"):
            return err(502, "record_stored_externally", request)  # large-record archive read is not built yet (D40)
        c = Counter()
        rec = public_record(item, sess.role, c)
        if c.links_removed or c.html_removed:
            print(json.dumps({"event": "output_sanitized", "request_id": request.state.request_id, "links_removed": c.links_removed, "html_removed": c.html_removed}), flush=True)
        return {"record": rec, "can_cancel": d.supervisor.supports("cancel_investigation") and authz.can_cancel(sess.role, sess.sub, owner_of(sess.tenant, investigation_id, item)),
                "sanitized": {"links_removed": c.links_removed, "html_removed": c.html_removed}}

    @app.post("/api/investigations", status_code=202)
    def start_investigation(body: StartBody, request: Request, idempotency_key: str = Header(default="", alias="Idempotency-Key"),
                            sess: Session = Depends(require("investigations.start", True))):
        if not IDEMPOTENCY_KEY.match(idempotency_key):
            return err(400, "idempotency_key_required", request)
        if not d.limiter.allow(f"start:u:{sess.sub}", s.rate_start_user_per_min) or not d.limiter.allow(f"start:t:{sess.tenant}", s.rate_start_tenant_per_min):
            return err(429, "rate_limited", request, {"Retry-After": "60"})
        hint = body.service_hint
        if hint is not None:
            services = {str(x) for x in ((d.tenant(sess.tenant) or {}).get("services") or [])}
            if not SERVICE_HINT.match(hint) or hint not in services:
                return err(422, "invalid_service_hint", request)
        if not d.supervisor.configured:
            return err(503, "investigation_service_unavailable", request)
        if not d.supervisor.supports("start_investigation"):
            return err(501, "not_supported_yet", request)
        token = fresh_token(sess)
        prior = d.sessions.claim_idempotency(sess.tenant, sess.sub, idempotency_key)
        if prior is not None:
            if prior.get("state") == "done":
                return JSONResponse(prior["result"], status_code=200, headers={"Idempotent-Replay": "true"})
            return err(409, "request_in_progress", request)
        inv = new_investigation_id()
        d.sessions.set_owner(sess.tenant, inv, sess.sub)
        tenant, question = sess.tenant, body.question.strip()

        def work():
            """The supervisor call runs the whole investigation, so it cannot be made inside the request (CloudFront allows 60 seconds).
            The investigation record is the source of truth; this thread only reports a failure to start."""
            try:
                d.supervisor.start(token, tenant, inv, question, hint)
            except SupervisorRejected as exc:
                log.warning("supervisor rejected the start: %s", exc.status)
            except SupervisorUnavailable as exc:
                log.warning("supervisor unavailable: %s", exc)
            except Exception as exc:
                log.warning("start failed: %s", type(exc).__name__)
        d.executor.submit(work)
        result = {"investigation_id": inv, "status": "starting"}
        d.sessions.finish_idempotency(sess.tenant, sess.sub, idempotency_key, result)
        return result

    @app.post("/api/investigations/{investigation_id}/cancel", status_code=202)
    def cancel_investigation(investigation_id: str, request: Request, sess: Session = Depends(require("investigations.cancel", True))):
        item = d.store.get_investigation(sess.tenant, investigation_id)
        if item is None:
            return not_found(request)
        if d.supervisor.configured and not d.supervisor.supports("cancel_investigation"):
            return err(501, "not_supported_yet", request)
        if not authz.can_cancel(sess.role, sess.sub, owner_of(sess.tenant, investigation_id, item)):
            return err(403, "forbidden", request)
        if item.get("status") not in ("queued", "running"):
            return err(409, "not_running", request)
        if not d.supervisor.configured:
            return err(503, "investigation_service_unavailable", request)
        if not d.supervisor.supports("cancel_investigation"):
            return err(501, "not_supported_yet", request)
        try:
            res = d.supervisor.cancel(fresh_token(sess), sess.tenant, investigation_id)
        except SupervisorUnsupported:
            return err(501, "not_supported_yet", request)
        except SupervisorUnavailable:
            return err(503, "investigation_service_unavailable", request)
        except SupervisorRejected:
            return err(502, "upstream_error", request)
        return {"status": str(res.get("status", "cancel_requested"))[:20]}

    # ------------------------------------------------------------------ chat
    @app.get("/api/investigations/{investigation_id}/chat")
    def chat_transcript(investigation_id: str, request: Request, sess: Session = Depends(require("chat.read"))):
        if d.store.get_investigation(sess.tenant, investigation_id) is None:
            return not_found(request)
        c = Counter()
        rows = [{"id": r["sk"], "role": "assistant" if r.get("role") == "assistant" else "user", "content": sanitize_text(str(r.get("content", "")), c)}
                for r in d.store.chat_list(sess.tenant, investigation_id)]
        return {"messages": rows, "links_removed": c.links_removed}

    @app.post("/api/investigations/{investigation_id}/chat", status_code=202)
    def chat_send(investigation_id: str, body: ChatBody, request: Request, sess: Session = Depends(require("chat.send", True))):
        record = d.store.get_investigation(sess.tenant, investigation_id)
        if record is None:
            return not_found(request)
        if not d.supervisor.configured:
            return err(503, "investigation_service_unavailable", request)
        if not d.supervisor.supports("answer_followup"):
            return err(501, "not_supported_yet", request)
        if record.get("status") not in ("concluded", "abstained", "timed_out", "rejected"):
            return err(409, "not_finished", request)         # the supervisor answers from finished records only (D31)
        message = body.message.strip()
        if not message:
            return err(422, "invalid_request", request)
        token = fresh_token(sess)
        msg_id = d.store.chat_append(sess.tenant, investigation_id, message)
        tenant = sess.tenant

        def work():
            try:
                d.supervisor.followup(token, tenant, investigation_id, message)
            except Exception as exc:                              # the user must not wait forever for an answer that will not come
                log.warning("followup failed: %s", type(exc).__name__)
                try:
                    d.store.chat_append_assistant(tenant, investigation_id, "The follow-up could not be answered. Please try again.")
                except Exception:
                    log.warning("could not record the follow-up failure")
        d.executor.submit(work)
        return {"accepted": True, "message_id": msg_id}

    # ------------------------------------------------------------------ usage (tenant-admin)
    @app.get("/api/usage")
    def usage(sess: Session = Depends(require("usage.read"))):
        b = sanitize_tree(d.store.budget_today(sess.tenant), Counter())
        t = d.tenant(sess.tenant) or {}
        return {"day": time.strftime("%Y-%m-%d", time.gmtime()), "spent_usd": b.get("spent_usd", 0), "investigations": b.get("investigations", 0),
                "tokens_in": b.get("tokens_in", 0), "tokens_out": b.get("tokens_out", 0),
                "daily_budget_usd": sanitize_tree(t.get("daily_budget_usd"), Counter()), "max_concurrent": sanitize_tree(t.get("max_concurrent"), Counter())}

    # ------------------------------------------------------------------ server-sent events
    @app.get("/api/events")
    async def events(request: Request, sess: Session = Depends(require("events.stream"))):
        sid = request.cookies.get(SESSION_COOKIE)
        if d.sse_open.get(sess.sid_hash, 0) >= s.sse_max_per_session or sum(d.sse_open.values()) >= s.sse_max_total:
            return err(429, "too_many_streams", request)
        d.sse_open[sess.sid_hash] = d.sse_open.get(sess.sid_hash, 0) + 1

        async def gen():
            try:
                seen: dict[str, tuple] = {}
                n = 0
                started = time.monotonic()
                yield "retry: 5000\n\n"
                while time.monotonic() - started < s.sse_max_seconds:
                    if await request.is_disconnected():
                        return
                    live = await run_in_threadpool(d.sessions.load, sid, False)     # SSE never extends the idle timer
                    if live is None or await run_in_threadpool(d.tenant, live.tenant) is None:
                        yield "event: session_expired\ndata: {}\n\n"
                        return
                    rows = await run_in_threadpool(d.store.status_snapshot, sess.tenant)
                    sent = False
                    for r in reversed(rows):
                        ev = {"investigation_id": str(r.get("investigation_id", "")), "status": sanitize_text(str(r.get("status", "")))[:20],
                              "terminal_reason": sanitize_text(str(r.get("terminal_reason", "")))[:30] or None,
                              "phase": sanitize_text(str(r.get("phase", "")))[:40] or None}      # ids and status only, never evidence text
                        key = (ev["status"], ev["phase"], ev["terminal_reason"])
                        if seen.get(ev["investigation_id"]) != key:
                            seen[ev["investigation_id"]] = key
                            n += 1
                            sent = True
                            yield f"id: {n}\nevent: status\ndata: {json.dumps(ev)}\n\n"
                    if not sent:
                        yield ": ping\n\n"
                    await asyncio.sleep(s.sse_poll_seconds)
                yield "event: reconnect\ndata: {}\n\n"
            finally:
                d.sse_open[sess.sid_hash] = max(0, d.sse_open.get(sess.sid_hash, 1) - 1)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})

    return app
