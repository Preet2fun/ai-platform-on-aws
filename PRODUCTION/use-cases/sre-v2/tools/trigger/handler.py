"""Alarm trigger and sweeper for SRE v2 (orchestration-and-workflows.md sections 2, 3 and 6; D31).

handler(event)  SQS batch of one message. Message kinds:
  EventBridge "CloudWatch Alarm State Change" to ALARM
      tenant alarm sre2-<env>-<tenant>-...  -> one start for that tenant
      shared alarm sre2-<env>-shared-...    -> one queue message per active tenant (fan-out, D15)
  {"kind": "start", tenant, alarm_name, incident_start}  (fan-out or sweeper retry)
  A start: tenant must be in the registry and active -> per-tenant rate limit (6 per hour) -> deterministic
  investigation id from alarm, tenant and 15-minute bucket (dedupe) -> record `queued` (conditional) -> supervisor
  called with the tenant's machine token. Malformed or unknown-tenant events are logged as quarantined and
  dropped (never retried). Transport errors raise, so SQS retries (3 receives, then the dead-letter queue).
sweep(event)    every 2 minutes: `queued` older than 2 minutes is re-sent once; `running` past 12 minutes is
  marked timed_out / wall_clock and its concurrency slots are freed; `queued` past 12 minutes is rejected / concurrency.
Standard library plus boto3 only.
"""
import base64
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

ENV = os.environ.get("SRE2_ENV", "dev")
REGION = os.environ.get("AWS_REGION", "us-east-1")
PREFIX = f"sre2-{ENV}-"
RATE_PER_HOUR = int(os.environ.get("RATE_PER_HOUR", "6"))
BUCKET_SECONDS = 900
EVAL_MINUTES = 3                 # alarms use 3 one-minute evaluation periods; the symptom started that much earlier
QUEUED_RETRY_S = 120
RUNNING_LIMIT_S = 720
QUEUED_LIMIT_S = 1800            # an alarm may wait up to 30 minutes for the single investigation slot (D34)
SERVICES = ("storefront", "inventory", "worker")
_clients, _tokens, _registry = {}, {}, {"at": 0, "items": []}


def client(name):
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name, region_name=REGION)
    return _clients[name]


def table(env_name):
    import boto3
    return boto3.resource("dynamodb", region_name=REGION).Table(os.environ[env_name])


def log(event, **f):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "component": "trigger", "event": event, **f}, default=str), flush=True)


def _cond_failed(e):
    return getattr(e, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


# ---------------- parsing ----------------
class Quarantine(Exception):
    pass


def parse_alarm(event):
    """Return (scope, alarm_name, service, incident_start) for an ALARM state change, or None for other transitions."""
    if event.get("source") != "aws.cloudwatch" or event.get("detail-type") != "CloudWatch Alarm State Change":
        raise Quarantine("not an alarm state change")
    d = event.get("detail") or {}
    name = str(d.get("alarmName", ""))
    if (d.get("state") or {}).get("value") != "ALARM":
        return None
    if not name.startswith(PREFIX) or len(name) > 200:
        raise Quarantine("alarm outside the sre2 naming scheme")
    rest = name[len(PREFIX):]
    scope = "shared" if rest.startswith("shared-") else "-".join(rest.split("-")[:2])
    service = next((s for s in SERVICES if f"-{s}-" in name), None)
    try:
        ts = datetime.fromisoformat(str((d.get("state") or {}).get("timestamp", "")).replace("Z", "+00:00").split(".")[0].replace("+0000", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
    except ValueError:
        ts = datetime.now(timezone.utc)
    start = (ts - timedelta(minutes=EVAL_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return scope, name, service, start


def investigation_id(alarm_name, tenant, incident_start):
    t = datetime.strptime(incident_start, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    bucket = int(t // BUCKET_SECONDS)
    return "inv-" + hashlib.sha256(f"{alarm_name}|{tenant}|{bucket}".encode()).hexdigest()[:24]


# ---------------- registry and identity ----------------
def registry():
    if time.time() - _registry["at"] > 60:
        items, kw = [], {}
        t = table("TENANTS_TABLE")
        while True:
            r = t.scan(**kw)
            items += r.get("Items", [])
            if "LastEvaluatedKey" not in r:
                break
            kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
        _registry.update(at=time.time(), items=items)
    return {i["tenant_id"]: i for i in _registry["items"] if i.get("tenant_id") not in ("eval",) and i.get("machine_role", "trigger") == "trigger"}


def machine_token(row):
    cid = row["machine_client_id"]
    cached = _tokens.get(cid)
    if cached and cached[1] - 120 > time.time():
        return cached[0]
    c = client("cognito-idp").describe_user_pool_client(UserPoolId=os.environ["USER_POOL_ID"], ClientId=cid)["UserPoolClient"]
    basic = base64.b64encode(f"{cid}:{c['ClientSecret']}".encode()).decode()
    req = urllib.request.Request(f"https://{os.environ['COGNITO_DOMAIN']}/oauth2/token", method="POST",
                                 data=urllib.parse.urlencode({"grant_type": "client_credentials", "scope": "sre-api/investigate:start"}).encode(),
                                 headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15) as r:
        body = json.loads(r.read())
    _tokens[cid] = (body["access_token"], time.time() + int(body.get("expires_in", 3600)))
    return body["access_token"]


# ---------------- guards owned by the trigger ----------------
def rate_ok(tenant, now=None):
    """Sliding-window limit: starts in the current hour plus the previous hour weighted by the part of it that is still
    inside the last 60 minutes must stay under RATE_PER_HOUR. A plain clock-hour counter lets up to twice the limit
    through across an hour boundary (seen in the Day 9 storm test)."""
    now = time.time() if now is None else now
    cur_key, prev_key = time.strftime("hour#%Y%m%d%H", time.gmtime(now)), time.strftime("hour#%Y%m%d%H", time.gmtime(now - 3600))
    g = table("GUARD_TABLE")
    prev = int((g.get_item(Key={"pk": f"RATE#{tenant}", "sk": prev_key}).get("Item") or {}).get("n", 0))
    weight = 1 - (now % 3600) / 3600
    allowed = RATE_PER_HOUR - int(prev * weight + 0.999)
    if allowed <= 0:
        return False
    try:
        g.update_item(Key={"pk": f"RATE#{tenant}", "sk": cur_key}, ConditionExpression="attribute_not_exists(n) OR n < :max",
                      UpdateExpression="ADD n :one SET ttl_epoch = :t",
                      ExpressionAttributeValues={":one": 1, ":max": allowed, ":t": int(now) + 7200})
        return True
    except Exception as e:
        if _cond_failed(e):
            return False
        raise


def write_queued(tenant, inv, trigger):
    """Create the record as queued. Returns False when it already exists (dedupe)."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    item = {"tenant_id": tenant, "investigation_id": inv, "trigger": trigger, "status": "queued", "created_at": now,
            "status_created": f"queued#{now}", "usage": {"input_tokens": 0, "output_tokens": 0, "tool_calls": 0, "latency_ms": 0},
            "schema_version": "1.0", "created_by_agent": "trigger", "classification": "tenant-confidential", "retention_class": "evidence",
            "ttl_epoch": int(time.time()) + 90 * 86400, "record_version": 1, "dispatch_attempts": 1}
    try:
        from decimal import Decimal
        item = json.loads(json.dumps(item), parse_float=Decimal)       # DynamoDB refuses Python floats (symptom values)
        table("INVESTIGATIONS_TABLE").put_item(Item=item, ConditionExpression="attribute_not_exists(investigation_id)")
        return True
    except Exception as e:
        if _cond_failed(e):
            return False
        raise


# ---------------- alarm check and symptom (R-32) ----------------
SYMPTOM_MINUTES = 15
OPS = {"GreaterThanThreshold": lambda v, t: v > t, "GreaterThanOrEqualToThreshold": lambda v, t: v >= t,
       "LessThanThreshold": lambda v, t: v < t, "LessThanOrEqualToThreshold": lambda v, t: v <= t}


def describe_alarm(name):
    r = client("cloudwatch").describe_alarms(AlarmNames=[name], AlarmTypes=["MetricAlarm"])["MetricAlarms"]
    return r[0] if r else None


def metric_symptom(alarm, now=None):
    """Datapoints of the alarm's own metric in the last SYMPTOM_MINUTES and how many breach the threshold.
    Returns None when it cannot be computed (the gate then does not apply)."""
    op = OPS.get(alarm.get("ComparisonOperator"))
    if op is None:
        return None
    if alarm.get("Metrics"):
        queries = [{k: v for k, v in m.items() if k in ("Id", "Expression", "MetricStat", "ReturnData", "Label")} for m in alarm["Metrics"]]
    else:
        stat = {"Metric": {"Namespace": alarm["Namespace"], "MetricName": alarm["MetricName"], "Dimensions": alarm.get("Dimensions", [])},
                "Period": int(alarm.get("Period", 60)), "Stat": alarm.get("ExtendedStatistic") or alarm.get("Statistic") or "Average"}
        queries = [{"Id": "m", "MetricStat": stat, "ReturnData": True}]
    end = datetime.fromtimestamp(now or time.time(), timezone.utc)
    r = client("cloudwatch").get_metric_data(MetricDataQueries=queries, StartTime=end - timedelta(minutes=SYMPTOM_MINUTES), EndTime=end)
    returned = {q["Id"] for q in queries if q.get("ReturnData", True)}
    values = [v for res in r.get("MetricDataResults", []) if res.get("Id") in returned for v in res.get("Values", [])]
    thr = float(alarm["Threshold"])
    return {"datapoints": len(values), "breaching": sum(1 for v in values if op(v, thr)), "max": round(max(values), 3) if values else None,
            "threshold": thr, "minutes": SYMPTOM_MINUTES}


# ---------------- incident correlation (D34) ----------------
CORRELATE_SECONDS = 900
SLOT_WAIT_S = 60


def open_incident(tenant, now=None):
    """An alarm investigation of this tenant created in the last 15 minutes, still open or already finished (a finished
    run covered the same incident). Rejected runs do not count."""
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime((now or time.time()) - CORRELATE_SECONDS))
    t = table("INVESTIGATIONS_TABLE")
    for status in ("running", "queued", "concluded", "abstained", "timed_out"):
        items = t.query(IndexName="gsi-status-time", KeyConditionExpression="tenant_id = :t AND begins_with(status_created, :s)",
                        ExpressionAttributeValues={":t": tenant, ":s": f"{status}#"}).get("Items", [])
        for it in sorted(items, key=lambda i: i.get("created_at", "")):
            if (it.get("trigger") or {}).get("type") == "alarm" and it.get("created_at", "") >= since:
                return it
    return None


def attach(tenant, inv, alarm_name):
    table("INVESTIGATIONS_TABLE").update_item(Key={"tenant_id": tenant, "investigation_id": inv},
                                              UpdateExpression="SET related_alarms = list_append(if_not_exists(related_alarms, :empty), :a)",
                                              ExpressionAttributeValues={":empty": [], ":a": [alarm_name]})


# ---------------- supervisor ----------------
def call_supervisor(token, inv, trigger, timeout_s):
    arn = os.environ["SUPERVISOR_RUNTIME_ARN"]
    body = {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": inv, "from_agent": "supervisor", "to_agent": "supervisor",
            "task": "start_investigation", "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0},
            "payload": {"trigger": trigger}, "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}
    url = f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/{urllib.parse.quote(arn, safe='')}/invocations?qualifier=DEFAULT"
    req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "X-Sre2-Investigation": inv,
        "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-supervisor-{uuid.uuid4().hex}"})
    with urllib.request.urlopen(req, timeout=timeout_s) as r:
        return json.loads(r.read())


def start(tenant, alarm_name, service, incident_start, context=None, retry=False):
    alarm = describe_alarm(alarm_name)
    if alarm is None:
        log("quarantined", reason="alarm does not exist", tenant=tenant, alarm=alarm_name)
        return "quarantined"
    if not retry and alarm.get("StateValue") != "ALARM":
        log("not_alarming", tenant=tenant, alarm=alarm_name, state=alarm.get("StateValue"))
        return "not_alarming"
    try:
        symptom = metric_symptom(alarm)
    except Exception as e:
        log("symptom_unavailable", alarm=alarm_name, error=type(e).__name__)
        symptom = None
    reg = registry()
    row = reg.get(tenant)
    if not row or row.get("status") != "active" or not row.get("machine_client_id"):
        log("quarantined", reason="unknown or inactive tenant", tenant=tenant, alarm=alarm_name)
        return "quarantined"
    inv = investigation_id(alarm_name, tenant, incident_start)
    trigger = {"type": "alarm", "alarm_name": alarm_name, "lookback_minutes": 60, "incident_start": incident_start, **({"service": service} if service else {}),
               **({"symptom": symptom} if symptom else {})}
    if not retry:
        same = open_incident(tenant)
        if same and same["investigation_id"] != inv:
            attach(tenant, same["investigation_id"], alarm_name)
            log("correlated", tenant=tenant, alarm=alarm_name, investigation_id=same["investigation_id"])
            return "correlated"
        if not rate_ok(tenant):
            log("rate_limited", tenant=tenant, alarm=alarm_name, investigation_id=inv)
            return "rate_limited"
        if not write_queued(tenant, inv, trigger):
            log("duplicate", tenant=tenant, alarm=alarm_name, investigation_id=inv)
            return "duplicate"
    left = (context.get_remaining_time_in_millis() / 1000 - 15) if context else 840
    try:
        out = call_supervisor(machine_token(row), inv, trigger, max(30, left))
    except Exception as e:
        # the record stays queued; the sweeper re-dispatches it once. A timeout here usually means the run continues.
        log("supervisor_call_failed", tenant=tenant, investigation_id=inv, error=type(e).__name__)
        return "dispatch_failed"
    res = out.get("result") or {}
    # all investigation slots busy or the model breaker open (D34): try again in a minute instead of failing; the record
    # stays queued meanwhile and the sweeper rejects it only after QUEUED_LIMIT_S
    if res.get("status") == "rejected" and res.get("retryable"):
        client("sqs").send_message(QueueUrl=os.environ["QUEUE_URL"], DelaySeconds=SLOT_WAIT_S, MessageBody=json.dumps(
            {"kind": "start", "retry": True, "tenant": tenant, "alarm_name": alarm_name, "service": service, "incident_start": incident_start}))
        log("requeued", tenant=tenant, investigation_id=inv, reason=res.get("terminal_reason"))
        return "requeued"
    log("dispatched", tenant=tenant, alarm=alarm_name, investigation_id=inv, status=res.get("status") or out.get("status"),
        reason=res.get("terminal_reason") or (out.get("error") or {}).get("code"))
    return res.get("status") or out.get("status")


def handler(event, context=None):
    results = []
    for rec in event.get("Records", []):
        try:
            msg = json.loads(rec["body"])
        except ValueError:
            log("quarantined", reason="message is not JSON")
            continue
        try:
            if msg.get("kind") == "start":
                results.append(start(msg["tenant"], msg["alarm_name"], msg.get("service"), msg["incident_start"], context, retry=bool(msg.get("retry"))))
                continue
            parsed = parse_alarm(msg)
            if parsed is None:
                continue
            scope, name, service, incident_start = parsed
            if describe_alarm(name) is None:
                raise Quarantine("alarm does not exist")
            if scope == "shared":
                q = os.environ["QUEUE_URL"]
                for tenant, row in sorted(registry().items()):
                    if row.get("status") == "active":
                        client("sqs").send_message(QueueUrl=q, MessageBody=json.dumps({"kind": "start", "tenant": tenant, "alarm_name": name,
                                                                                       "service": service, "incident_start": incident_start}))
                log("fanned_out", alarm=name)
                results.append("fanned_out")
            else:
                results.append(start(scope, name, service, incident_start, context))
        except Quarantine as q:
            log("quarantined", reason=str(q))
        except KeyError as k:
            log("quarantined", reason=f"missing field {k}")
    return {"results": results}


# ---------------- sweeper ----------------
def _slots_free(inv):
    g = table("GUARD_TABLE")
    for scope in [f"CONC#{t}" for t in registry()] + ["CONC#global"]:
        for it in g.query(KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": scope}).get("Items", []):
            if it.get("investigation_id") == inv:
                g.delete_item(Key={"pk": it["pk"], "sk": it["sk"]})


def sweep(event=None, context=None):
    t = table("INVESTIGATIONS_TABLE")
    now = time.time()
    out = {"retried": 0, "timed_out": 0}
    for tenant in registry():
        for status in ("queued", "running"):
            items = t.query(IndexName="gsi-status-time", KeyConditionExpression="tenant_id = :t AND begins_with(status_created, :s)",
                            ExpressionAttributeValues={":t": tenant, ":s": f"{status}#"}).get("Items", [])
            for it in items:
                since = it.get("started_at") if status == "running" else it.get("created_at")
                age = now - datetime.strptime(str(since), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
                inv = it["investigation_id"]
                if status == "queued" and age > QUEUED_RETRY_S and int(it.get("dispatch_attempts", 1)) < 2:
                    try:
                        t.update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s = :q AND dispatch_attempts < :two",
                                      UpdateExpression="ADD dispatch_attempts :one", ExpressionAttributeNames={"#s": "status"},
                                      ExpressionAttributeValues={":q": "queued", ":two": 2, ":one": 1})
                    except Exception as e:
                        if _cond_failed(e):
                            continue
                        raise
                    tr = it.get("trigger") or {}
                    client("sqs").send_message(QueueUrl=os.environ["QUEUE_URL"], MessageBody=json.dumps(
                        {"kind": "start", "retry": True, "tenant": tenant, "alarm_name": tr.get("alarm_name"), "service": tr.get("service"),
                         "incident_start": tr.get("incident_start")}, default=str))
                    out["retried"] += 1
                    log("sweep_retry", tenant=tenant, investigation_id=inv)
                elif (status == "running" and age > RUNNING_LIMIT_S) or (status == "queued" and age > QUEUED_LIMIT_S):
                    end = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    # never started (refused for concurrency twice) versus started but never finished
                    final, why = ("rejected", "concurrency") if status == "queued" else ("timed_out", "wall_clock")
                    try:
                        t.update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s = :cur",
                                      UpdateExpression="SET #s = :to, terminal_reason = :w, ended_at = :e, status_created = :sc",
                                      ExpressionAttributeNames={"#s": "status"},
                                      ExpressionAttributeValues={":cur": status, ":to": final, ":w": why, ":e": end, ":sc": f"{final}#{end}"})
                    except Exception as e:
                        if _cond_failed(e):
                            continue
                        raise
                    _slots_free(inv)
                    out["timed_out"] += 1
                    log("sweep_timed_out", tenant=tenant, investigation_id=inv, was=status)
    return out
