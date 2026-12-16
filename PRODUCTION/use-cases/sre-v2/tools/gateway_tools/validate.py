"""Argument validation for the seven tools, mirroring contracts/tool-contract.schema.json.
The Gateway schema is a simplified subset, so this is the authoritative check (the tool does not trust the
interceptor or the model). Raises ToolError('invalid_argument', ...) on any violation."""
import os
import re
from datetime import datetime, timedelta, timezone

TENANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,31}$")
SERVICE_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
CONTAINS_RE = re.compile(r"^[A-Za-z0-9 _.:/=-]*$")
XRAY_ID_RE = re.compile(r"^1-[0-9a-f]{8}-[0-9a-f]{24}$")
SERVICES = ("storefront", "inventory", "worker")
KNOWN_TENANTS = set(filter(None, os.environ.get("KNOWN_TENANTS", "tenant-a,tenant-b,tenant-c,eval").split(",")))
PLATFORM_FIELDS = {"tenant_id", "request_context"}

METRICS = ("request_count", "error_rate", "latency_p50_ms", "latency_p99_ms", "cpu_utilization", "memory_utilization",
           "task_count", "queue_depth", "oldest_message_age_s", "healthy_host_count", "dependency_latency_ms")
STATISTICS = ("Average", "Sum", "Maximum", "Minimum", "p50", "p99")
LOG_TEMPLATES = ("error_samples", "errors_by_message", "slow_requests", "status_code_counts", "pattern_count")
TRACE_MODES = ("slow_traces", "error_traces", "trace_by_id", "dependency_summary")
CHANGE_TYPES = ("deploy", "config", "scaling", "infra")
EVENT_TYPES = ("ecs_service_event", "ecs_task_state_change", "alb_target_health")

ALLOWED = {
    "metrics": {"service", "metric", "statistic", "period_seconds", "window", "page"},
    "logs": {"service", "template", "severity", "contains", "min_latency_ms", "window", "page"},
    "traces": {"mode", "service", "trace_id", "min_duration_ms", "window", "page"},
    "changes": {"service", "change_type", "window", "page"},
    "events": {"service", "event_type", "window", "page"},
    "runbooks": {"query", "service", "limit"},
    "alarm_context": {"alarm_name", "include_seed"},
}
REQUIRED = {"metrics": ("service", "metric"), "logs": ("service", "template"), "traces": ("mode",), "runbooks": ("query",),
            "alarm_context": ("alarm_name",), "changes": (), "events": ()}


class ToolError(Exception):
    def __init__(self, code, message, retryable=False):
        super().__init__(message)
        self.code, self.message, self.retryable = code, message[:300], retryable

    def as_dict(self):
        return {"error": {"code": self.code, "message": self.message, "retryable": self.retryable}}


def bad(msg):
    raise ToolError("invalid_argument", msg)


def _int(v, name, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
        bad(f"{name} must be an integer")
    v = int(v)
    if not lo <= v <= hi:
        bad(f"{name} must be between {lo} and {hi}")
    return v


def parse_time(s):
    try:
        t = datetime.strptime(s.replace("Z", "+00:00")[:25] if "T" in s else s, "%Y-%m-%dT%H:%M:%S%z")
    except Exception:
        try:
            t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            bad("end_time must be an ISO 8601 timestamp")
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t


def window(w, now=None):
    now = now or datetime.now(timezone.utc)
    w = w or {}
    if not isinstance(w, dict) or set(w) - {"lookback_minutes", "end_time"}:
        bad("window accepts lookback_minutes and end_time only")
    look = _int(w.get("lookback_minutes", 30), "lookback_minutes", 1, 360)
    end = parse_time(w["end_time"]) if w.get("end_time") else now
    if end > now + timedelta(minutes=1):
        bad("end_time is in the future")
    if end < now - timedelta(days=14):
        bad("end_time is older than the 14-day retention window of this platform")
    return end - timedelta(minutes=look), end


def page(p, default=50):
    p = p or {}
    if not isinstance(p, dict) or set(p) - {"limit", "cursor"}:
        bad("page accepts limit and cursor only")
    return _int(p.get("limit", default), "limit", 1, 200)


def service(v, required=True):
    if v is None and not required:
        return None
    if not isinstance(v, str) or not SERVICE_RE.match(v) or v not in SERVICES:
        bad(f"service must be one of {list(SERVICES)}")
    return v


def enum(v, name, allowed, required=True):
    if v is None and not required:
        return None
    if v not in allowed:
        bad(f"{name} must be one of {list(allowed)}")
    return v


def check(tool, args):
    """Validate the arguments of one tool call. Returns (tenant_id, clean_args)."""
    if tool not in ALLOWED:
        raise ToolError("not_found", f"unknown tool {tool}")
    if not isinstance(args, dict):
        bad("arguments must be an object")
    tenant = args.get("tenant_id")
    if not isinstance(tenant, str) or not TENANT_RE.match(tenant) or tenant not in KNOWN_TENANTS:
        raise ToolError("forbidden", "no verified tenant on the request")
    extra = set(args) - ALLOWED[tool] - PLATFORM_FIELDS
    if extra:
        bad(f"unknown arguments: {sorted(extra)}")
    for r in REQUIRED[tool]:
        if args.get(r) is None:
            bad(f"{r} is required")
    a = {k: v for k, v in args.items() if k not in PLATFORM_FIELDS}
    if tool in ("metrics", "logs", "traces", "changes", "events"):
        a["window"] = window(a.get("window"))
        a["limit"] = page(a.pop("page", None), default=50 if tool != "logs" else 20)
    if tool == "metrics":
        service(a["service"])
        enum(a["metric"], "metric", METRICS)
        enum(a.get("statistic"), "statistic", STATISTICS, required=False)
        if a.get("period_seconds") is not None and a["period_seconds"] not in (60, 300):
            bad("period_seconds must be 60 or 300")
    elif tool == "logs":
        service(a["service"])
        enum(a["template"], "template", LOG_TEMPLATES)
        enum(a.get("severity"), "severity", ("ERROR", "WARN", "INFO"), required=False)
        c = a.get("contains")
        if c is not None and (not isinstance(c, str) or len(c) > 100 or not CONTAINS_RE.match(c)):
            bad("contains allows letters, digits, spaces and _.:/=- only, at most 100 characters")
        if a.get("min_latency_ms") is not None:
            a["min_latency_ms"] = _int(a["min_latency_ms"], "min_latency_ms", 0, 600000)
    elif tool == "traces":
        enum(a["mode"], "mode", TRACE_MODES)
        service(a.get("service"), required=False)
        if a["mode"] == "trace_by_id":
            if not isinstance(a.get("trace_id"), str) or not XRAY_ID_RE.match(a["trace_id"]):
                bad("trace_id must look like 1-xxxxxxxx-xxxxxxxxxxxxxxxxxxxxxxxx")
        if a.get("min_duration_ms") is not None:
            a["min_duration_ms"] = _int(a["min_duration_ms"], "min_duration_ms", 0, 600000)
    elif tool == "changes":
        service(a.get("service"), required=False)
        enum(a.get("change_type"), "change_type", CHANGE_TYPES, required=False)
    elif tool == "events":
        service(a.get("service"), required=False)
        enum(a.get("event_type"), "event_type", EVENT_TYPES, required=False)
    elif tool == "runbooks":
        q = a["query"]
        if not isinstance(q, str) or not q.strip() or len(q) > 200:
            bad("query must be 1 to 200 characters")
        service(a.get("service"), required=False)
        a["limit"] = _int(a.get("limit", 3), "limit", 1, 5)
    elif tool == "alarm_context":
        n = a["alarm_name"]
        if not isinstance(n, str) or len(n) > 255 or not re.match(r"^[A-Za-z0-9_.:/-]+$", n):
            bad("alarm_name is not a valid alarm name")
        if a.get("include_seed") is not None and not isinstance(a["include_seed"], bool):
            bad("include_seed must be a boolean")
    return tenant, a
