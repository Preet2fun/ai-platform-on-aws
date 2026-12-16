"""Implementations of the seven read-only tools (tools-and-gateway.md section 5).

Isolation (multi-tenancy.md section 2): every query carries the verified tenant from the request, injected by
code into a fixed template, never taken from free text. The change ledger is read with tenant-scoped STS
credentials (session tag tenant, DynamoDB LeadingKeys), so IAM denies other tenants' keys even if this code
were wrong (D24, S10). Logs, metrics and spans cannot be filtered by IAM; their isolation is the fixed
templates plus tests (risk R-01). Shared service-health signals carry no tenant data (D15).
"""
import hashlib
import json
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone

from validate import SERVICES, ToolError

ENV = os.environ.get("SRE2_ENV", "dev")
CLUSTER = os.environ.get("CLUSTER_NAME", f"sre2-{ENV}")
NS = "SRE2/Workload"
LOG_GROUP = "/sre2/{env}/workload/{svc}"
SPANS_GROUP = os.environ.get("SPANS_LOG_GROUP", "aws/spans")
CHANGES_TABLE = os.environ.get("CHANGES_TABLE", f"sre2-{ENV}-changes")
TENANT_ROLE_ARN = os.environ.get("TENANT_ROLE_ARN", "")
DATA_BUCKET = os.environ.get("DATA_BUCKET", "")
QUEUE = os.environ.get("ORDERS_QUEUE_NAME", f"sre2-{ENV}-orders")
TG_FULL = os.environ.get("STOREFRONT_TG_FULLNAME", "")
ALB_FULL = os.environ.get("ALB_FULLNAME", "")
TG_ARN = os.environ.get("STOREFRONT_TG_ARN", "")
QUERY_TIMEOUT_S = 20
MASKS = [(re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "{email}"),
         (re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "{token}"),
         (re.compile(r"\bA(KIA|SIA)[A-Z0-9]{16}\b"), "{aws_key}")]
_clients, _tenant_sessions, _runbooks = {}, {}, {"at": 0, "index": []}


def client(name):
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name)
    return _clients[name]


def iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def qid(prefix, tool_args):
    return f"q-{prefix}-" + hashlib.sha256(json.dumps(tool_args, sort_keys=True, default=str).encode()).hexdigest()[:12]


def mask(text):
    hit = False
    for rx, rep in MASKS:
        text, n = rx.subn(rep, text)
        hit = hit or n > 0
    return text, hit


def resolved(w):
    return {"start": iso(w[0]), "end": iso(w[1])}


# ---------------- tenant-scoped credentials (STS session tags) ----------------
def tenant_client(name, tenant, request_id):
    s = _tenant_sessions.get(tenant)
    if not s or s["exp"] - time.time() < 120:
        cred = client("sts").assume_role(
            RoleArn=TENANT_ROLE_ARN, RoleSessionName=f"tools-{tenant}-{request_id[:20]}"[:64], DurationSeconds=900,
            Tags=[{"Key": "tenant", "Value": tenant}])["Credentials"]
        import boto3
        sess = boto3.Session(aws_access_key_id=cred["AccessKeyId"], aws_secret_access_key=cred["SecretAccessKey"],
                             aws_session_token=cred["SessionToken"])
        s = {"session": sess, "exp": cred["Expiration"].timestamp(), "clients": {}}
        _tenant_sessions[tenant] = s
    if name not in s["clients"]:
        s["clients"][name] = s["session"].client(name)
    return s["clients"][name]


# ---------------- Logs Insights runner ----------------
def run_query(groups, query, w, limit):
    logs = client("logs")
    q = logs.start_query(logGroupNames=groups, startTime=int(w[0].timestamp()), endTime=int(w[1].timestamp()),
                         queryString=query, limit=limit)["queryId"]
    deadline = time.time() + QUERY_TIMEOUT_S
    while True:
        r = logs.get_query_results(queryId=q)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        if time.time() > deadline:
            try:
                logs.stop_query(queryId=q)
            except Exception:
                pass
            raise ToolError("timeout", "log query exceeded the time limit", retryable=True)
        time.sleep(0.5)
    if r["status"] != "Complete":
        raise ToolError("upstream_error", f"log query {r['status'].lower()}", retryable=True)
    rows = [{f["field"]: f["value"] for f in row if not f["field"].startswith("@ptr")} for row in r["results"]]
    return rows, int(r.get("statistics", {}).get("bytesScanned", 0))


def tenant_literal(tenant):
    # tenant was validated against ^[a-z0-9][a-z0-9-]{2,31}$ ; it cannot break out of the string literal
    return '"' + tenant + '"'


# ---------------- metrics ----------------
def _ms(namespace, name, dims, stat, period):
    return {"Metric": {"Namespace": namespace, "MetricName": name, "Dimensions": [{"Name": k, "Value": v} for k, v in dims]},
            "Period": period, "Stat": stat}


def metrics(tenant, a, ctx):
    svc, metric, w = a["service"], a["metric"], a["window"]
    period = a.get("period_seconds") or (60 if (w[1] - w[0]) <= timedelta(hours=6) else 300)
    td = [("Service", svc), ("Tenant", tenant)]
    shared = metric in ("cpu_utilization", "memory_utilization", "task_count", "queue_depth", "oldest_message_age_s", "healthy_host_count")
    stat = a.get("statistic")
    queries, unit = None, "None"
    if metric == "task_count":
        s = client("ecs").describe_services(cluster=CLUSTER, services=[svc])["services"][0]
        dps = [{"t": iso(w[1]), "v": float(s.get("runningCount", 0))}]
        return _metrics_out(a, svc, metric, "Count", "Current", dps, period, w, tenant, shared)
    if metric in ("request_count", "error_rate", "latency_p50_ms", "latency_p99_ms"):
        base = {"request_count": "Requests", "latency_p50_ms": "Latency", "latency_p99_ms": "Latency"}
        if svc == "worker":
            base = {"request_count": "Processed", "latency_p50_ms": "ProcessingMs", "latency_p99_ms": "ProcessingMs"}
        if metric == "error_rate":
            err, req = ("Failed", "Processed") if svc == "worker" else ("Errors", "Requests")
            queries = [{"Id": "e", "MetricStat": _ms(NS, err, td, "Sum", period), "ReturnData": False},
                       {"Id": "r", "MetricStat": _ms(NS, req, td, "Sum", period), "ReturnData": False},
                       {"Id": "m", "Expression": "IF((r + e) > 0, 100 * e / (r + e), 0)" if svc == "worker" else "IF(r > 0, 100 * e / r, 0)", "Label": "error rate percent"}]
            unit, stat = "Percent", "Sum ratio"
        else:
            default = {"request_count": "Sum", "latency_p50_ms": "p50", "latency_p99_ms": "p99"}[metric]
            stat = stat or default
            queries = [{"Id": "m", "MetricStat": _ms(NS, base[metric], td, stat, period)}]
            unit = "Count" if metric == "request_count" else "Milliseconds"
    elif metric == "dependency_latency_ms":
        if svc != "storefront":
            raise ToolError("invalid_argument", "dependency_latency_ms is available for storefront (calls to inventory)")
        stat = stat or "p99"
        queries = [{"Id": "m", "MetricStat": _ms(NS, "Latency", [("Service", "inventory"), ("Tenant", tenant)], stat, period)}]
        unit = "Milliseconds"
    elif metric in ("cpu_utilization", "memory_utilization"):
        stat = stat or "Maximum"
        queries = [{"Id": "m", "MetricStat": _ms("AWS/ECS", "CPUUtilization" if metric == "cpu_utilization" else "MemoryUtilization",
                                                 [("ClusterName", CLUSTER), ("ServiceName", svc)], stat, period)}]
        unit = "Percent"
    elif metric in ("queue_depth", "oldest_message_age_s"):
        if svc != "worker":
            raise ToolError("invalid_argument", f"{metric} is available for worker (orders queue)")
        stat = stat or "Maximum"
        queries = [{"Id": "m", "MetricStat": _ms("AWS/SQS", "ApproximateNumberOfMessagesVisible" if metric == "queue_depth" else "ApproximateAgeOfOldestMessage",
                                                 [("QueueName", QUEUE)], stat, period)}]
        unit = "Count" if metric == "queue_depth" else "Seconds"
    elif metric == "healthy_host_count":
        if svc != "storefront":
            raise ToolError("invalid_argument", "healthy_host_count is available for storefront")
        stat = stat or "Minimum"
        queries = [{"Id": "m", "MetricStat": _ms("AWS/ApplicationELB", "HealthyHostCount", [("TargetGroup", TG_FULL), ("LoadBalancer", ALB_FULL)], stat, period)}]
        unit = "Count"
    r = client("cloudwatch").get_metric_data(MetricDataQueries=queries, StartTime=w[0], EndTime=w[1], ScanBy="TimestampAscending")
    res = [x for x in r["MetricDataResults"] if x["Id"] == "m"][0]
    dps = [{"t": iso(t), "v": round(float(v), 3)} for t, v in zip(res["Timestamps"], res["Values"]) if not math.isnan(v)][-360:]
    return _metrics_out(a, svc, metric, unit, stat, dps, period, w, tenant, shared)


def _metrics_out(a, svc, metric, unit, stat, dps, period, w, tenant, shared):
    return {"source": "cloudwatch_metrics", "query_id": qid("metrics", {**a, "window": resolved(w)}), "window_resolved": resolved(w),
            "series": [{"service": svc, "metric": metric, "unit": unit, "statistic": str(stat), "datapoints": dps}],
            "page": {"returned": len(dps), "truncated": False, "next_cursor": None},
            "_meta": {"period_seconds": period, "scope": "shared service health" if shared else "tenant"}}


# ---------------- logs ----------------
LOG_FIELDS = "fields @timestamp, level, msg, route, status, latency_ms, trace_id, error_code"


def logs(tenant, a, ctx):
    svc, tpl, w, limit = a["service"], a["template"], a["window"], a["limit"]
    base = f"filter tenant_id = {tenant_literal(tenant)}"
    if a.get("contains"):
        base += f' and @message like "{a["contains"]}"'
    sev = a.get("severity")
    if tpl == "error_samples":
        q = f'{LOG_FIELDS} | {base} and level = "{sev or "ERROR"}" | sort @timestamp desc | limit {limit}'
    elif tpl == "errors_by_message":
        lv = f'level = "{sev}"' if sev else 'level in ["ERROR", "WARN"]'
        q = f"{base} and {lv} | stats count(*) as n, max(@timestamp) as last_seen by error_code, msg | sort n desc | limit {limit}"
    elif tpl == "slow_requests":
        q = f'{LOG_FIELDS} | {base} and msg = "request" and latency_ms >= {int(a.get("min_latency_ms", 1000))} | sort latency_ms desc | limit {limit}'
    elif tpl == "status_code_counts":
        q = f'{base} and msg = "request" | stats count(*) as n by status, route | sort n desc | limit {limit}'
    else:  # pattern_count
        q = f"{base} | stats count(*) as n by bin(1m) | limit {limit}"
    raw, scanned = run_query([LOG_GROUP.format(env=ENV, svc=svc)], q, w, limit)
    rows, redacted = [], False
    for r in raw:
        if tpl in ("errors_by_message", "status_code_counts", "pattern_count"):
            msg = r.get("msg") or (f"status {r.get('status')} on {r.get('route')}" if tpl == "status_code_counts" else "matching log lines")
            ts = r.get("last_seen") or r.get("bin(1m)") or iso(w[1])
            fields = {"count": int(float(r.get("n", 0)))}
            if r.get("error_code"):
                fields["error_type"] = r["error_code"][:60]
            if r.get("status"):
                fields["status"] = int(float(r["status"]))
            if r.get("route"):
                fields["route"] = r["route"][:60]
        else:
            msg, ts = r.get("msg", ""), r.get("@timestamp", iso(w[1]))
            fields = {}
            for src, dst, cast in (("trace_id", "trace_id", str), ("status", "status", lambda v: int(float(v))),
                                   ("route", "route", str), ("latency_ms", "latency_ms", float), ("error_code", "error_type", str)):
                if r.get(src) not in (None, ""):
                    try:
                        fields[dst] = cast(r[src])
                    except ValueError:
                        pass
        msg, hit = mask(str(msg)[:500])
        redacted = redacted or hit
        rows.append({"timestamp": _ts(ts), "level": r.get("level", "INFO" if tpl != "error_samples" else "ERROR"), "message": msg, "fields": fields})
    return {"source": "cloudwatch_logs", "query_id": qid("logs", {**a, "window": resolved(w)}), "window_resolved": resolved(w),
            "untrusted_content": True, "rows": rows, "scanned_bytes": scanned, "redactions_applied": redacted,
            "page": {"returned": len(rows), "truncated": len(rows) >= limit, "next_cursor": None}}


def _ts(v):
    v = str(v)
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return iso(datetime.strptime(v, fmt).replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    return v if "T" in v else iso(datetime.now(timezone.utc))


# ---------------- traces (Transaction Search span records) ----------------
SPAN_FIELDS = "fields traceId, spanId, parentSpanId, name, kind, durationNano, status.code, resource.attributes.service.name, attributes.tenant.id, attributes.http.response.status_code, attributes.rpc.service, attributes.server.address, attributes.aws.remote.service"


def xray_to_hex(xid):
    p = xid.split("-")
    return p[1] + p[2]


def hex_to_xray(h):
    return f"1-{h[:8]}-{h[8:]}"


def traces(tenant, a, ctx):
    mode, w, limit = a["mode"], a["window"], min(a["limit"], 20)
    ns = 'resource.attributes.service.namespace = "sre2"'
    ten = f"attributes.tenant.id = {tenant_literal(tenant)}"
    svc = f' and resource.attributes.service.name = "{a["service"]}"' if a.get("service") else ""
    scanned = 0
    if mode == "trace_by_id":
        hexid = xray_to_hex(a["trace_id"])
        roots, s = run_query([SPANS_GROUP], f'{SPAN_FIELDS} | filter {ns} and traceId = "{hexid}" and {ten} | limit 1', w, 1)
        scanned += s
        if not roots:
            raise ToolError("not_found", "no trace with this id for your tenant in the window")
        ids = [hexid]
    elif mode in ("slow_traces", "error_traces"):
        cond = f"durationNano >= {int(a.get('min_duration_ms', 0)) * 1000000}"
        if mode == "error_traces":
            cond = '(status.code = "ERROR" or attributes.http.response.status_code >= 500)'
        roots, s = run_query([SPANS_GROUP], f'{SPAN_FIELDS} | filter {ns} and {ten} and kind = "SERVER"{svc} and {cond} | sort durationNano desc | limit {limit}', w, limit)
        scanned += s
        ids = list(dict.fromkeys(r["traceId"] for r in roots if r.get("traceId")))[:limit]
    else:  # dependency_summary
        roots, s = run_query([SPANS_GROUP], f'fields traceId | filter {ns} and {ten} and kind = "SERVER"{svc} | limit 100', w, 100)
        scanned += s
        ids = list(dict.fromkeys(r["traceId"] for r in roots if r.get("traceId")))[:100]
    spans = []
    if ids:
        id_list = ", ".join(f'"{i}"' for i in ids if re.match(r"^[0-9a-f]{32}$", i))
        spans, s = run_query([SPANS_GROUP], f"{SPAN_FIELDS} | filter {ns} and traceId in [{id_list}] | limit 2000", w, 2000)
        scanned += s
    by_trace = {}
    for sp in spans:
        by_trace.setdefault(sp["traceId"], []).append(sp)
    out = {"source": "xray", "query_id": qid("traces", {**a, "window": resolved(w)}), "window_resolved": resolved(w),
           "untrusted_content": True, "traces": [], "page": {"returned": 0, "truncated": False, "next_cursor": None}}
    if mode == "dependency_summary":
        edges = {}
        index = {sp.get("spanId"): sp for sp in spans}
        for sp in spans:
            parent = index.get(sp.get("parentSpanId"))
            frm = (parent or sp).get("resource.attributes.service.name", "unknown")
            to = sp.get("attributes.aws.remote.service") or sp.get("attributes.rpc.service") or (sp.get("resource.attributes.service.name") if parent and parent.get("resource.attributes.service.name") != sp.get("resource.attributes.service.name") else None)
            if sp.get("kind") != "CLIENT" and not (parent and to):
                continue
            to = to or sp.get("attributes.server.address", "").split(".")[0] or sp.get("name", "unknown")
            e = edges.setdefault((frm, to[:60]), [])
            e.append((float(sp.get("durationNano", 0)) / 1e6, _is_err(sp)))
        out["dependency_summary"] = [{"from": f, "to": t, "p99_ms": round(_p(v, 99), 1), "error_rate": round(sum(1 for _, er in v if er) / len(v), 3)}
                                     for (f, t), v in sorted(edges.items())][:50]
        out["page"]["returned"] = len(out["dependency_summary"])
        out["_meta"] = {"traces_considered": len(ids), "scanned_bytes": scanned}
        return out
    for tid in ids:
        sps = sorted(by_trace.get(tid, []), key=lambda x: float(x.get("durationNano", 0)), reverse=True)
        if not sps:
            continue
        root = next((x for x in sps if not x.get("parentSpanId")), sps[0])
        errored = any(_is_err(x) for x in sps)
        out["traces"].append({"trace_id": hex_to_xray(tid), "duration_ms": round(float(root.get("durationNano", 0)) / 1e6, 1),
                              "status": "fault" if errored else "ok", "root_service": root.get("resource.attributes.service.name", "unknown"),
                              "spans": [{"span_id": x.get("spanId", ""), "service": x.get("resource.attributes.service.name", "unknown"),
                                         "operation": mask(str(x.get("name", "")))[0][:120], "duration_ms": round(float(x.get("durationNano", 0)) / 1e6, 1),
                                         "error": _is_err(x)} for x in sps[:50]]})
    out["page"]["returned"] = len(out["traces"])
    out["_meta"] = {"sampling": "about 10 percent of requests", "scanned_bytes": scanned}
    return out


def _is_err(sp):
    try:
        return sp.get("status.code") == "ERROR" or int(float(sp.get("attributes.http.response.status_code", 0))) >= 500
    except ValueError:
        return False


def _p(vals, pct):
    xs = sorted(d for d, _ in vals)
    return xs[min(len(xs) - 1, int(math.ceil(pct / 100 * len(xs))) - 1)] if xs else 0.0


# ---------------- changes (tenant-scoped credentials) ----------------
TYPE_MAP = {"deploy": "deploy", "config": "config", "scale": "scaling", "infra": "infra"}


def actor(role, change_type):
    if role == "human-operator":
        return "human"
    if change_type == "config":
        return "config-role"
    if change_type == "scaling":
        return "autoscaling"
    return "deploy-role"


def changes(tenant, a, ctx):
    w, limit = a["window"], a["limit"]
    ddb = tenant_client("dynamodb", tenant, ctx.get("request_id", "x"))
    svcs = [a["service"]] if a.get("service") else list(SERVICES)
    items = []
    for scope in [f"{tenant}#{s}" for s in svcs] + [f"_shared#{s}" for s in svcs]:
        r = ddb.query(TableName=CHANGES_TABLE, KeyConditionExpression="scope_service = :s AND ts_change BETWEEN :a AND :b",
                      ExpressionAttributeValues={":s": {"S": scope}, ":a": {"S": iso(w[0])}, ":b": {"S": iso(w[1]) + "~"}},
                      ScanIndexForward=False, Limit=limit)
        items += r["Items"]
    out = []
    for i in items:
        ct = TYPE_MAP.get(i.get("change_type", {}).get("S"))
        if not ct or (a.get("change_type") and ct != a["change_type"]):
            continue
        rec = {"change_id": i["change_id"]["S"], "time": i["ts_change"]["S"].split("#")[0], "change_type": ct,
               "service": i["scope_service"]["S"].split("#", 1)[1], "actor_role": actor(i.get("actor_role", {}).get("S"), ct),
               "summary": i["summary"]["S"][:300], "source_event_id": i.get("source_event_id", {}).get("S", "")}
        for k in ("before", "after"):
            if i.get(k, {}).get("S"):
                rec[k] = i[k]["S"][:200]
        out.append(rec)
    out.sort(key=lambda r: r["time"], reverse=True)
    return {"source": "change_ledger", "query_id": qid("changes", {**a, "window": resolved(w)}), "window_resolved": resolved(w),
            "changes": out[:limit], "page": {"returned": min(len(out), limit), "truncated": len(out) > limit, "next_cursor": None}}


# ---------------- events (shared service health) ----------------
def events(tenant, a, ctx):
    w, limit = a["window"], a["limit"]
    svcs = [a["service"]] if a.get("service") else list(SERVICES)
    kinds = [a["event_type"]] if a.get("event_type") else ["ecs_service_event", "ecs_task_state_change", "alb_target_health"]
    ecs, out = client("ecs"), []
    if "ecs_service_event" in kinds:
        for s in ecs.describe_services(cluster=CLUSTER, services=svcs)["services"]:
            for e in s.get("events", [])[:100]:
                if w[0] <= e["createdAt"] <= w[1]:
                    out.append({"time": iso(e["createdAt"]), "event_type": "ecs_service_event", "service": s["serviceName"],
                                "message": e["message"].replace(f"(service {s['serviceName']})", "").strip()[:300]})
    if "ecs_task_state_change" in kinds:
        for svc in svcs:
            arns = ecs.list_tasks(cluster=CLUSTER, serviceName=svc, desiredStatus="STOPPED").get("taskArns", [])[:50]
            if not arns:
                continue
            for t in ecs.describe_tasks(cluster=CLUSTER, tasks=arns)["tasks"]:
                at = t.get("stoppedAt") or t.get("stoppingAt")
                if not at or not (w[0] <= at <= w[1]):
                    continue
                c = (t.get("containers") or [{}])[0]
                detail = {"stop_code": t.get("stopCode", ""), "reason": (c.get("reason") or t.get("stoppedReason", ""))[:200]}
                if c.get("exitCode") is not None:
                    detail["exit_code"] = int(c["exitCode"])
                out.append({"time": iso(at), "event_type": "ecs_task_state_change", "service": svc,
                            "message": f"task stopped: {t.get('stoppedReason', '')}"[:300], "detail": detail})
    if "alb_target_health" in kinds and "storefront" in svcs and TG_ARN:
        for d in client("elbv2").describe_target_health(TargetGroupArn=TG_ARN)["TargetHealthDescriptions"]:
            th = d["TargetHealth"]
            out.append({"time": iso(w[1]), "event_type": "alb_target_health", "service": "storefront",
                        "message": f"target {th['State']}" + (f": {th.get('Description', '')}" if th.get("Description") else "")[:300],
                        "detail": {"target_state": th["State"], "reason": th.get("Reason", "")[:200]}})
    out.sort(key=lambda e: e["time"], reverse=True)
    return {"source": "ecs_events", "query_id": qid("events", {**a, "window": resolved(w)}), "window_resolved": resolved(w),
            "events": out[:limit], "page": {"returned": min(len(out), limit), "truncated": len(out) > limit, "next_cursor": None},
            "_meta": {"scope": "shared service health (no tenant data)"}}


# ---------------- runbooks ----------------
WORD = re.compile(r"[a-z0-9_]+")


def _index():
    if time.time() - _runbooks["at"] > 300 or not _runbooks["index"]:
        body = client("s3").get_object(Bucket=DATA_BUCKET, Key="runbooks/index.json")["Body"].read()
        _runbooks.update(at=time.time(), index=json.loads(body)["sections"])
    return _runbooks["index"]


def runbooks(tenant, a, ctx):
    terms = WORD.findall(a["query"].lower())
    scored = []
    for s in _index():
        if s.get("tenant_scope", "shared") not in ("shared", tenant):
            continue
        if a.get("service") and a["service"] not in s.get("services", []):
            continue
        hay = (s["title"] + " " + s.get("section", "") + " " + " ".join(s.get("tags", [])) + " " + s["text"]).lower()
        words = WORD.findall(hay)
        score = sum(math.log(1 + words.count(t)) * (3 if t in s.get("tags", []) else 1) for t in terms)
        if score > 0:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    out = [{"runbook_id": f"{s['runbook_id']}@{s['version']}", "title": s["title"][:150], "section": s.get("section", "")[:150],
            "text": s["text"][:2000], "updated_at": s["updated_at"]} for _, s in scored[:a["limit"]]]
    return {"source": "runbook_store", "query_id": qid("runbooks", a), "untrusted_content": True, "runbooks": out,
            "_meta": {"low_confidence": not scored or scored[0][0] < 1.0}}


# ---------------- alarm context ----------------
def alarm_context(tenant, a, ctx):
    cw = client("cloudwatch")
    found = cw.describe_alarms(AlarmNames=[a["alarm_name"]])["MetricAlarms"]
    if not found:
        raise ToolError("not_found", "alarm not found")
    al = found[0]
    tags = {t["Key"]: t["Value"] for t in cw.list_tags_for_resource(ResourceARN=al["AlarmArn"])["Tags"]}
    if tags.get("tenant") not in (tenant, "shared") or tags.get("sre2:investigate") != "true":
        raise ToolError("not_found", "alarm not found")   # never confirm that another tenant's alarm exists
    hist = cw.describe_alarm_history(AlarmName=al["AlarmName"], HistoryItemType="StateUpdate", MaxRecords=20)["AlarmHistoryItems"]
    history = []
    for h in hist:
        d = json.loads(h["HistoryData"])
        history.append({"time": iso(h["Timestamp"]), "state": d["newState"]["stateValue"], "reason": d["newState"].get("stateReason", "")[:300]})
    out = {"source": "cloudwatch_alarms", "query_id": qid("alarm", a), "alarm": {
        "name": al["AlarmName"], "state": al["StateValue"], "reason": al.get("StateReason", "")[:500], "state_updated": iso(al["StateUpdatedTimestamp"]),
        "metric": al.get("MetricName") or "metric math", "threshold": float(al.get("Threshold", 0)), "service": tags.get("service", ""), "history": history}}
    if a.get("include_seed", True):
        end = datetime.now(timezone.utc)
        w = (end - timedelta(minutes=60), end)
        ch = changes(tenant, {"window": w, "limit": 50}, ctx)["changes"]
        top, total, affected = [], 0, []
        for svc in SERVICES:
            rows = logs(tenant, {"service": svc, "template": "errors_by_message", "window": (end - timedelta(minutes=30), end), "limit": 5}, ctx)["rows"]
            n = sum(r["fields"].get("count", 0) for r in rows)
            total += n
            if n:
                affected.append(svc)
            top += [f"{svc}: {r['message'][:180]}" for r in rows]
        out["seed"] = {"recent_change_count": len(ch), "error_log_count": total, "top_error_messages": top[:5], "affected_services": affected[:10]}
    return out


TOOLS = {"metrics": metrics, "logs": logs, "traces": traces, "changes": changes, "events": events, "runbooks": runbooks, "alarm_context": alarm_context}
