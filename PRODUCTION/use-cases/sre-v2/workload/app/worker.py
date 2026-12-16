"""Orders worker: consumes the orders queue and marks orders processed (all tenants, pooled).

Metrics per tenant: Processed, Failed, ProcessingMs, OrderAgeMs (time from enqueue to processing).
Fault hooks: flag worker.processing_delay_ms (F-07 variant 2), flag worker.memory_leak (F-04).
Variant 1 of F-07 (desired count 0) needs no hook.
"""
import json
import os
import signal
import time

from app import common as c

try:
    from opentelemetry import trace
    from opentelemetry.trace import SpanKind
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    _tracer = trace.get_tracer("sre2.worker")
    _prop = TraceContextTextMapPropagator()
except Exception:  # tracing libraries absent
    trace = None

QUEUE_URL = os.environ.get("ORDERS_QUEUE_URL", "")
ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "")
flags = c.Flags().start()
c.MemoryLeaker(flags, "worker.memory_leak").start()
running = True


def _stop(*_):
    global running
    running = False


def process(msg):
    tp = msg.get("MessageAttributes", {}).get("traceparent", {}).get("StringValue")
    if trace is None:
        return _process(msg)
    parent = _prop.extract({"traceparent": tp}) if tp else None
    with _tracer.start_as_current_span("orders process", context=parent, kind=SpanKind.CONSUMER,
                                       attributes={"messaging.system": "aws_sqs", "messaging.operation": "process"}):
        return _process(msg)


def _process(msg):
    attrs = msg.get("MessageAttributes", {})
    tenant = attrs.get("tenant_id", {}).get("StringValue")
    tp = c.current_traceparent() or attrs.get("traceparent", {}).get("StringValue")
    c.set_span_attrs(**{"tenant.id": tenant})
    if tenant not in c.TENANTS:
        c.log("ERROR", "message without a valid tenant", error_code="BadTenant")
        return True  # drop: cannot be attributed
    started = time.perf_counter()
    age_ms = time.time() * 1000 - int(msg["Attributes"]["SentTimestamp"])
    body = json.loads(msg["Body"])
    ok = True
    try:
        v = flags.get("worker.processing_delay_ms", tenant=tenant)
        if v:
            time.sleep(min(int(v.get("ms", 0)), 20000) / 1000.0)
        c.client("dynamodb").update_item(
            TableName=ORDERS_TABLE, Key={"tenant_id": {"S": tenant}, "order_id": {"S": body["order_id"]}},
            UpdateExpression="SET #s = :p, processed_at = :t", ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":p": {"S": "processed"}, ":t": {"N": str(int(time.time()))}})
    except Exception as e:
        ok = False
        c.log("ERROR", "order processing failed", tenant_id=tenant, order_id=body.get("order_id"), error_code=type(e).__name__,
              trace_id=c.trace_id_of(tp))
    ms = round((time.perf_counter() - started) * 1000, 1)
    c.log("INFO" if ok else "ERROR", "order processed" if ok else "order failed", tenant_id=tenant, order_id=body.get("order_id"),
          processing_ms=ms, order_age_ms=round(age_ms), trace_id=c.trace_id_of(tp))
    c.emf({"Processed": (1 if ok else 0, "Count"), "Failed": (0 if ok else 1, "Count"), "ProcessingMs": (ms, "Milliseconds"),
           "OrderAgeMs": (round(age_ms), "Milliseconds")}, [["Service"], ["Service", "Tenant"]], Tenant=tenant)
    return ok


def main():
    signal.signal(signal.SIGTERM, _stop)
    sqs = c.client("sqs")
    c.log("INFO", "starting")
    while running:
        try:
            with c.no_tracing():
                r = sqs.receive_message(QueueUrl=QUEUE_URL, MaxNumberOfMessages=10, WaitTimeSeconds=20,
                                        MessageAttributeNames=["All"], AttributeNames=["SentTimestamp"])
        except Exception as e:
            c.log("ERROR", "queue receive failed", error_code=type(e).__name__)
            time.sleep(5)
            continue
        for m in r.get("Messages", []):
            if process(m):
                with c.no_tracing():
                    sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=m["ReceiptHandle"])
    c.log("INFO", "stopped")


if __name__ == "__main__":
    main()
