"""Storefront: the tenant-facing API of the demo shop (all tenants, pooled).

Tenant identity: X-Tenant-Key header resolved against the per-tenant keys in Secrets Manager. The tenant
written into logs and metrics comes only from that resolution (threat T-45).

Routes: GET /healthz, GET /catalog, GET /product/{sku}, POST /checkout, GET /compute (CPU heavy, F-05).
Fault hooks: CHECKOUT_EXTRA_WORK_MS env (F-01), flag storefront.error_rate (F-03a), tenant config
catalog_name (F-03b) and checkout_timeout_ms (F-06), flag storefront.memory_leak (F-04).
"""
import hashlib
import json
import os
import random
import time
import uuid

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import common as c

INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory.sre2-dev.local:8081")
ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "")
ORDERS_QUEUE_URL = os.environ.get("ORDERS_QUEUE_URL", "")
EXTRA_WORK_MS = min(int(os.environ.get("CHECKOUT_EXTRA_WORK_MS", "0") or 0), 1500)
CATALOGS = {
    "standard": [f"SKU-{i:03d}" for i in range(1, 21)],
    "premium": [f"SKU-{i:03d}" for i in range(1, 31)],
}
ROUTES_WITH_DIMENSION = {"catalog", "product", "checkout"}

flags = c.Flags().start()
config = c.TenantConfig().start()
keys = c.TenantKeys().start()
c.MemoryLeaker(flags, "storefront.memory_leak").start()
http = httpx.Client(timeout=httpx.Timeout(3.0, connect=1.0))
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class Fail(Exception):
    def __init__(self, status, code, msg):
        self.status, self.code, self.msg = status, code, msg


@app.middleware("http")
async def telemetry(request: Request, call_next):
    if request.url.path == "/healthz":
        return await call_next(request)
    start = time.perf_counter()
    tenant = keys.resolve(request.headers.get("x-tenant-key"))
    tp = c.current_traceparent() or request.headers.get("traceparent") or c.new_traceparent()
    request.state.tenant, request.state.traceparent = tenant, tp
    route = request.url.path.strip("/").split("/")[0] or "root"
    c.set_span_attrs(**{"tenant.id": tenant, "sre2.route": route})
    if tenant is None:
        status, error_code = 401, "Unauthenticated"
        response = JSONResponse({"error": error_code}, status_code=401)
    else:
        try:
            response = await call_next(request)
            status = response.status_code
            error_code = response.headers.get("x-error-code")
        except Exception as e:  # unexpected
            status, error_code = 500, type(e).__name__
            response = JSONResponse({"error": "internal"}, status_code=500)
    ms = round((time.perf_counter() - start) * 1000, 1)
    level = "ERROR" if status >= 500 else ("WARN" if status >= 400 else "INFO")
    c.log(level, "request", tenant_id=tenant, route=route, method=request.method, status=status, latency_ms=ms,
          trace_id=c.trace_id_of(tp), error_code=error_code)
    if tenant:
        dims = [["Service"], ["Service", "Tenant"]]
        props = {"Tenant": tenant}
        if route in ROUTES_WITH_DIMENSION:
            dims.append(["Service", "Tenant", "Route"])
            props["Route"] = route
        c.emf({"Latency": (ms, "Milliseconds"), "Requests": (1, "Count"), "Errors": (1 if status >= 500 else 0, "Count")},
              dims, **props)
    response.headers["traceparent"] = tp
    return response


@app.exception_handler(Fail)
async def on_fail(request: Request, exc: Fail):
    c.log("ERROR" if exc.status >= 500 else "WARN", exc.msg, tenant_id=getattr(request.state, "tenant", None),
          error_code=exc.code, trace_id=c.trace_id_of(getattr(request.state, "traceparent", "")))
    return JSONResponse({"error": exc.code}, status_code=exc.status, headers={"x-error-code": exc.code})


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


def _catalog(tenant):
    name = config.get(tenant, "catalog_name", "standard")
    if name not in CATALOGS:
        raise Fail(500, "MissingTenantResource", f"catalog '{name}' configured for tenant does not exist")
    return CATALOGS[name]


def _inject_tenant_errors(tenant):
    v = flags.get("storefront.error_rate", tenant=tenant)
    if v and random.random() * 100 < min(float(v.get("pct", 0)), 50.0):
        raise Fail(500, "MissingTenantResource", "tenant resource lookup failed")


def _inventory(method, path, tenant, tp, timeout_s=3.0, body=None):
    try:
        headers = {"x-tenant": tenant}
        if not c.current_traceparent():   # without tracing, carry our own id; with tracing the instrumentation injects it
            headers["traceparent"] = tp
        r = http.request(method, f"{INVENTORY_URL}{path}", json=body, timeout=timeout_s, headers=headers)
    except httpx.TimeoutException:
        raise Fail(504, "UpstreamTimeout", "upstream call to inventory timed out")
    except httpx.HTTPError:
        raise Fail(502, "UpstreamUnavailable", "upstream call to inventory failed")
    if r.status_code == 409:
        raise Fail(409, "OutOfStock", "item out of stock")
    if r.status_code >= 500:
        raise Fail(502, "UpstreamError", f"inventory returned {r.status_code}")
    return r.json()


@app.get("/catalog")
def catalog(request: Request):
    return {"items": _catalog(request.state.tenant)}


@app.get("/product/{sku}")
def product(sku: str, request: Request):
    tenant = request.state.tenant
    if sku not in _catalog(tenant):
        raise Fail(404, "UnknownSku", "unknown sku")
    stock = _inventory("GET", f"/stock/{sku}", tenant, request.state.traceparent)
    return {"sku": sku, "available": stock.get("qty", 0) > 0}


@app.post("/checkout")
async def checkout(request: Request):
    tenant, tp = request.state.tenant, request.state.traceparent
    try:
        body = json.loads((await request.body()) or b"{}")
    except ValueError:
        raise Fail(400, "BadRequest", "invalid json")
    sku, qty = str(body.get("sku", "")), int(body.get("qty", 1) or 1)
    if qty < 1 or qty > 5:
        raise Fail(400, "BadRequest", "qty out of range")
    return await run_in_threadpool(_checkout_sync, tenant, tp, sku, qty)


def _checkout_sync(tenant, tp, sku, qty):
    budget_ms = max(int(config.get(tenant, "checkout_timeout_ms", "2000")), 1)
    started = time.perf_counter()
    if sku not in _catalog(tenant):
        raise Fail(404, "UnknownSku", "unknown sku")
    _inject_tenant_errors(tenant)
    if EXTRA_WORK_MS:
        time.sleep(EXTRA_WORK_MS / 1000.0)  # F-01: work added by the deployed revision
    remaining = budget_ms / 1000.0 - (time.perf_counter() - started)
    if remaining <= 0:
        raise Fail(504, "CheckoutTimeout", f"checkout timeout exceeded (checkout_timeout_ms={budget_ms})")
    try:
        _inventory("POST", "/reserve", tenant, tp, timeout_s=remaining, body={"sku": sku, "qty": qty})
    except Fail as f:
        if f.code == "UpstreamTimeout" and remaining < 3.0:
            raise Fail(504, "CheckoutTimeout", f"checkout timeout exceeded (checkout_timeout_ms={budget_ms})")
        raise
    order_id = f"ord-{uuid.uuid4().hex[:16]}"
    ts = int(time.time())
    c.client("dynamodb").put_item(TableName=ORDERS_TABLE, Item={
        "tenant_id": {"S": tenant}, "order_id": {"S": order_id}, "sku": {"S": sku}, "qty": {"N": str(qty)},
        "status": {"S": "placed"}, "created_at": {"N": str(ts)}, "ttl_epoch": {"N": str(ts + 7 * 86400)}})
    c.client("sqs").send_message(QueueUrl=ORDERS_QUEUE_URL, MessageBody=json.dumps({"order_id": order_id, "sku": sku, "qty": qty}),
                                 MessageAttributes={"tenant_id": {"DataType": "String", "StringValue": tenant},
                                                    "traceparent": {"DataType": "String", "StringValue": c.current_traceparent() or tp}})
    return {"order_id": order_id, "status": "placed"}


@app.get("/compute")
def compute(n: int = 20000):
    """CPU-heavy endpoint used by the noisy-neighbor fault (F-05). Bounded."""
    n = max(1, min(n, 200000))
    h = b"x"
    for _ in range(n):
        h = hashlib.sha256(h).digest()
    return {"rounds": n, "digest": h.hex()[:16]}


if __name__ == "__main__":
    import uvicorn
    c.log("INFO", "starting", extra_work_ms=EXTRA_WORK_MS)
    uvicorn.run(app, host="0.0.0.0", port=8080, access_log=False, log_level="warning")
