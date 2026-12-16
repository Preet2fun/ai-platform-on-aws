"""AgentCore Runtime HTTP contract: GET /ping, POST /invocations on port 8080.
The runtime's JWT authorizer validates the caller token before the request reaches this process; the
Authorization header is forwarded through the runtime's request header allow-list.
/ping reports HealthyBusy while a request is in flight. AgentCore treats a Healthy session as idle-eligible and ends
it after the idle timeout even while a long request is still running (D31)."""
import json
import threading
import traceback

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import core

_inflight = {"n": 0}
_lock = threading.Lock()


def _busy(delta):
    with _lock:
        _inflight["n"] += delta


def build_app(handle):
    """handle(request_dict, headers_lowercase) -> response dict. Exceptions become A2A errors."""

    async def ping(_):
        return JSONResponse({"status": "HealthyBusy" if _inflight["n"] > 0 else "Healthy"})

    async def invocations(request: Request):
        headers = {k.lower(): v for k, v in request.headers.items()}
        try:
            req = json.loads(await request.body() or b"{}")
        except ValueError:
            req = {}
        _busy(1)
        try:
            from starlette.concurrency import run_in_threadpool
            out = await run_in_threadpool(handle, req, headers)
        except core.AgentError as e:
            out = core.error(req, e, core.Budget(0, 0, 1000, 0))
        except Exception as e:  # never leak internals
            core.log("unhandled", error=type(e).__name__, trace=traceback.format_exc()[-600:])
            out = core.error(req, core.AgentError("internal", "the agent failed", retryable=True), core.Budget(0, 0, 1000, 0))
        finally:
            _busy(-1)
        return JSONResponse(out)

    return Starlette(routes=[Route("/ping", ping, methods=["GET"]), Route("/invocations", invocations, methods=["POST"])])


def run(handle):
    import uvicorn
    uvicorn.run(build_app(handle), host="0.0.0.0", port=8080, log_level="warning", access_log=False)
