"""Inventory: internal stock service called only by the storefront (security group restricted).

Routes: GET /healthz, GET /stock/{sku}, POST /reserve. Tenant comes from the x-tenant header set by the
storefront after it authenticated the caller; values outside the known tenant list are rejected.
Fault hooks: flag inventory.delay (F-02: delay share and timeouts, optionally one tenant).
"""
import json
import os
import random
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import common as c

STOCK_TABLE = os.environ.get("STOCK_TABLE", "")
SKUS = [f"SKU-{i:03d}" for i in range(1, 31)]
START_QTY, REFILL_BELOW = 100000, 1000

flags = c.Flags().start()
c.MemoryLeaker(flags, "inventory.memory_leak").start()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def seed():
    ddb = c.client("dynamodb")
    for t in c.TENANTS:
        for sku in SKUS:
            try:
                ddb.put_item(TableName=STOCK_TABLE, Item={"tenant_id": {"S": t}, "sku": {"S": sku}, "qty": {"N": str(START_QTY)}},
                             ConditionExpression="attribute_not_exists(sku)")
            except ddb.exceptions.ConditionalCheckFailedException:
                pass


@app.middleware("http")
async def telemetry(request: Request, call_next):
    if request.url.path == "/healthz":
        return await call_next(request)
    start = time.perf_counter()
    tenant = request.headers.get("x-tenant")
    tp = request.headers.get("traceparent")
    if tenant not in c.TENANTS:
        c.log("WARN", "request without a valid tenant", status=400)
        return JSONResponse({"error": "BadTenant"}, status_code=400)
    request.state.tenant = tenant
    route = request.url.path.strip("/").split("/")[0]
    c.set_span_attrs(**{"tenant.id": tenant, "sre2.route": route})
    tp = c.current_traceparent() or tp
    try:
        response = await call_next(request)
        status, code = response.status_code, response.headers.get("x-error-code")
    except Exception as e:
        status, code = 500, type(e).__name__
        response = JSONResponse({"error": "internal"}, status_code=500)
    ms = round((time.perf_counter() - start) * 1000, 1)
    c.log("ERROR" if status >= 500 else "INFO", "request", tenant_id=tenant, route=route, status=status, latency_ms=ms,
          trace_id=c.trace_id_of(tp), error_code=code)
    c.emf({"Latency": (ms, "Milliseconds"), "Requests": (1, "Count"), "Errors": (1 if status >= 500 else 0, "Count")},
          [["Service"], ["Service", "Tenant"]], Tenant=tenant)
    return response


def _maybe_delay(tenant):
    v = flags.get("inventory.delay", tenant=tenant)
    if not v:
        return
    if random.random() * 100 < min(float(v.get("timeout_pct", 0)), 20.0):
        time.sleep(10)  # caller times out first
        return
    if random.random() * 100 < min(float(v.get("share_pct", 100)), 100.0):
        lo, hi = int(v.get("delay_ms_min", 800)), min(int(v.get("delay_ms_max", 2500)), 2500)
        time.sleep(random.uniform(lo, max(lo, hi)) / 1000.0)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/stock/{sku}")
def stock(sku: str, request: Request):
    _maybe_delay(request.state.tenant)
    r = c.client("dynamodb").get_item(TableName=STOCK_TABLE, Key={"tenant_id": {"S": request.state.tenant}, "sku": {"S": sku}})
    if "Item" not in r:
        return JSONResponse({"error": "UnknownSku"}, status_code=404, headers={"x-error-code": "UnknownSku"})
    return {"sku": sku, "qty": int(r["Item"]["qty"]["N"])}


@app.post("/reserve")
async def reserve(request: Request):
    body = json.loads((await request.body()) or b"{}")
    return await run_in_threadpool(_reserve, request.state.tenant, str(body.get("sku", "")), int(body.get("qty", 1)))


def _reserve(tenant, sku, qty):
    _maybe_delay(tenant)
    ddb = c.client("dynamodb")
    key = {"tenant_id": {"S": tenant}, "sku": {"S": sku}}
    try:
        r = ddb.update_item(TableName=STOCK_TABLE, Key=key, UpdateExpression="SET qty = qty - :q",
                            ConditionExpression="qty >= :q", ExpressionAttributeValues={":q": {"N": str(qty)}},
                            ReturnValues="UPDATED_NEW")
    except ddb.exceptions.ConditionalCheckFailedException:
        return JSONResponse({"error": "OutOfStock"}, status_code=409, headers={"x-error-code": "OutOfStock"})
    left = int(r["Attributes"]["qty"]["N"])
    if left < REFILL_BELOW:
        ddb.update_item(TableName=STOCK_TABLE, Key=key, UpdateExpression="SET qty = :s", ExpressionAttributeValues={":s": {"N": str(START_QTY)}})
    return {"sku": sku, "reserved": qty}


if __name__ == "__main__":
    import uvicorn
    seed()
    c.log("INFO", "starting")
    uvicorn.run(app, host="0.0.0.0", port=8081, access_log=False, log_level="warning")
