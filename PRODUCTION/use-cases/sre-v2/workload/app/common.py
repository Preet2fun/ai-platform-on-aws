"""Shared runtime for the SRE v2 demo workload (storefront, inventory, worker, loadgen).

Telemetry contract (data-and-retrieval.md section 5):
  * every log line is one JSON object with ts, level, service, tenant_id (when known), msg and event fields
  * metrics are Embedded Metric Format lines in namespace SRE2/Workload (extracted by CloudWatch Logs)
  * W3C traceparent is created at the storefront and carried to inventory and the queue

Fault hooks (workload-and-fault-injection.md) are read from:
  * app flags: DynamoDB table FLAGS_TABLE, refreshed every 5 s, items {flag, value(map), expires_at}
  * tenant config: SSM parameters /sre2/<env>/tenants/<tenant>/<key>, refreshed every 60 s
Nothing here ever logs a tenant key, a token or a full request body.
"""
import hmac
import json
from contextlib import contextmanager
import os
import random
import sys
import threading
import time
from datetime import datetime, timezone

ENV = os.environ.get("SRE2_ENV", "dev")
SERVICE = os.environ.get("SERVICE_NAME", "unknown")
REGION = os.environ.get("AWS_REGION", "us-east-1")
NAMESPACE = "SRE2/Workload"
TENANTS = ("tenant-a", "tenant-b", "tenant-c")
OFFLINE = os.environ.get("SRE2_OFFLINE") == "1"  # unit tests: never call AWS

_boto = {}


def client(name):
    if name not in _boto:
        import boto3
        _boto[name] = boto3.client(name, region_name=REGION)
    return _boto[name]


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def log(level, msg, **fields):
    rec = {"ts": now_iso(), "level": level, "service": SERVICE, "msg": msg}
    rec.update({k: v for k, v in fields.items() if v is not None})
    sys.stdout.write(json.dumps(rec, separators=(",", ":"), default=str) + "\n")
    sys.stdout.flush()


def emf(metrics, dimensions, **props):
    """Write one EMF line. metrics: {name: (value, unit)}; dimensions: list of dimension-name lists."""
    rec = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": NAMESPACE,
                "Dimensions": dimensions,
                "Metrics": [{"Name": n, "Unit": u} for n, (_, u) in metrics.items()],
            }],
        },
        "Service": SERVICE,
        "event": "metrics",
    }
    rec.update({n: v for n, (v, _) in metrics.items()})
    rec.update(props)
    sys.stdout.write(json.dumps(rec, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return rec


def new_traceparent():
    return f"00-{random.getrandbits(128):032x}-{random.getrandbits(64):016x}-01"


def current_traceparent():
    """W3C traceparent of the active OpenTelemetry span, or None when tracing is not active."""
    try:
        from opentelemetry import trace
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{'01' if ctx.trace_flags.sampled else '00'}"
    except Exception:
        pass
    return None


def set_span_attrs(**attrs):
    """Attach attributes (for example tenant.id) to the active span; no-op without tracing."""
    try:
        from opentelemetry import trace
        span = trace.get_current_span()
        for k, v in attrs.items():
            if v is not None:
                span.set_attribute(k, v)
    except Exception:
        pass


@contextmanager
def no_tracing():
    """Suppress spans for background work (config refresh, queue polling): noise and cost, no evidence."""
    try:
        from opentelemetry.instrumentation.utils import suppress_instrumentation
    except Exception:
        yield
        return
    with suppress_instrumentation():
        yield


def trace_id_of(traceparent):
    parts = (traceparent or "").split("-")
    return parts[1] if len(parts) == 4 and len(parts[1]) == 32 else None


class Refreshing:
    """Background-refreshed snapshot. load() returns the new value; errors keep the last good value."""

    def __init__(self, period_s, load, name):
        self.period, self.load, self.name = period_s, load, name
        self.value, self.loaded_at = {}, 0.0
        self._lock = threading.Lock()

    def start(self):
        self.refresh()
        threading.Thread(target=self._loop, daemon=True, name=f"refresh-{self.name}").start()
        return self

    def _loop(self):
        while True:
            time.sleep(self.period)
            self.refresh()

    def refresh(self):
        if OFFLINE:
            return
        try:
            with no_tracing():
                v = self.load()
            with self._lock:
                self.value, self.loaded_at = v, time.time()
        except Exception as e:  # keep the last good value
            log("WARN", f"{self.name} refresh failed", error=type(e).__name__)

    def get(self):
        with self._lock:
            return self.value


def _load_flags():
    table = os.environ.get("FLAGS_TABLE")
    if not table:
        return {}
    out, kwargs = {}, {}
    from boto3.dynamodb.types import TypeDeserializer
    des = TypeDeserializer()
    while True:
        resp = client("dynamodb").scan(TableName=table, **kwargs)
        for item in resp.get("Items", []):
            d = {k: des.deserialize(v) for k, v in item.items()}
            out[d["flag"]] = d
        if "LastEvaluatedKey" not in resp:
            return out
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]


class Flags:
    def __init__(self, period_s=5, loader=_load_flags):
        self._r = Refreshing(period_s, loader, "flags")

    def start(self):
        self._r.start()
        return self

    def get(self, name, tenant=None, now=None):
        """Return the flag value map if present, unexpired and (when the flag names a tenant) matching."""
        item = self._r.get().get(name)
        if not item:
            return None
        exp = item.get("expires_at")
        if exp is not None and float(exp) < (now or time.time()):
            return None
        value = item.get("value") or {}
        scope = value.get("tenant")
        if scope and tenant and scope != tenant:
            return None
        return value


def _load_tenant_config():
    prefix = f"/sre2/{ENV}/tenants/"
    out, kwargs = {}, {}
    while True:
        resp = client("ssm").get_parameters_by_path(Path=prefix, Recursive=True, **kwargs)
        for p in resp["Parameters"]:
            rest = p["Name"][len(prefix):].split("/", 1)
            if len(rest) == 2:
                out.setdefault(rest[0], {})[rest[1]] = p["Value"]
        if "NextToken" not in resp:
            return out
        kwargs["NextToken"] = resp["NextToken"]


class TenantConfig:
    def __init__(self, period_s=60, loader=_load_tenant_config):
        self._r = Refreshing(period_s, loader, "tenant-config")

    def start(self):
        self._r.start()
        return self

    def get(self, tenant, key, default=None):
        return self._r.get().get(tenant, {}).get(key, default)


def _load_keys():
    sid = os.environ.get("TENANT_KEYS_SECRET")
    if not sid:
        return {}
    return json.loads(client("secretsmanager").get_secret_value(SecretId=sid)["SecretString"])


class TenantKeys:
    """Maps a presented API key to a tenant with constant-time comparison. Keys never leave this object."""

    def __init__(self, period_s=300, loader=_load_keys):
        self._r = Refreshing(period_s, loader, "tenant-keys")

    def start(self):
        self._r.start()
        return self

    def resolve(self, presented):
        if not presented:
            return None
        found = None
        for tenant, key in self._r.get().items():
            if tenant in TENANTS and hmac.compare_digest(str(key), str(presented)):
                found = tenant
        return found

    def key_for(self, tenant):
        return self._r.get().get(tenant)


class MemoryLeaker:
    """Fault F-04: retain memory at a flag-controlled rate; release when the flag is cleared."""

    def __init__(self, flags, flag_name):
        self.flags, self.flag_name, self.held = flags, flag_name, []

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="leaker").start()
        return self

    def _loop(self):
        while True:
            time.sleep(10)
            v = self.flags.get(self.flag_name)
            if not v:
                if self.held:
                    self.held = []
                    log("INFO", "memory released")
                continue
            mb = min(float(v.get("mb_per_min", 20)), 200.0) / 6.0
            self.held.append(bytearray(int(mb * 1024 * 1024)))
