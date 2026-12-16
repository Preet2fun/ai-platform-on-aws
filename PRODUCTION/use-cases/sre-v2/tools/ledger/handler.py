"""Change ledger writer (C10). EventBridge delivers real change events; this Lambda normalizes them into
the changes table (system-architecture.md 6.3, data-and-retrieval.md section 2).

Sources: CloudTrail management events (SSM PutParameter/DeleteParameter under /sre2/<env>/, ECS UpdateService on
the platform cluster, ELB ModifyTargetGroup on platform target groups) and ECS deployment state changes.

Rules:
  * tenant scope only from the SSM path /sre2/<env>/tenants/<tenant>/<key>; everything else is _shared
  * actor is recorded as a role class, never an identity, and fault injection is not marked (it looks like any
    other automation), so agents must reason from evidence
  * idempotent: the sort key carries a hash of the source event id; a repeated delivery is ignored
"""
import hashlib
import json
import os
import time

ENV = os.environ.get("SRE2_ENV", "dev")
TABLE = os.environ.get("CHANGES_TABLE", "")
CLUSTER = os.environ.get("CLUSTER_NAME", f"sre2-{ENV}")
TTL_DAYS = 30
KNOWN_TENANTS = {"tenant-a", "tenant-b", "tenant-c"}
KEY_SERVICE = {"checkout_timeout_ms": "storefront", "catalog_name": "storefront"}
HEALTH_KEYS = ("healthCheckPath", "healthCheckIntervalSeconds", "healthyThresholdCount", "unhealthyThresholdCount", "matcher", "healthCheckPort")
_clients = {}


def client(name):
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name)
    return _clients[name]


def last_segment(value):
    return str(value or "").rstrip("/").split("/")[-1]


def actor_role(identity):
    identity = identity or {}
    if "cloudformation" in str(identity.get("invokedBy", "")):
        return "deployment-pipeline"
    kind = identity.get("type")
    if kind == "IAMUser" or kind == "Root":
        return "human-operator"
    if kind == "AWSService":
        return "aws-service"
    return "automation"


def _ssm(detail):
    name = (detail.get("requestParameters") or {}).get("name", "")
    prefix = f"/sre2/{ENV}/tenants/"
    if not name.startswith(prefix):
        return None
    parts = name[len(prefix):].split("/", 1)
    if len(parts) != 2 or parts[0] not in KNOWN_TENANTS:
        return None
    tenant, key = parts
    before = after = None
    if detail["eventName"] == "PutParameter":
        try:
            hist = client("ssm").get_parameter_history(Name=name, MaxResults=50)["Parameters"]
            hist.sort(key=lambda p: p["Version"])
            after = hist[-1]["Value"] if hist else None
            before = hist[-2]["Value"] if len(hist) > 1 else None
        except Exception:
            pass
    return {"scope": tenant, "service": KEY_SERVICE.get(key, "storefront"), "tenant_id": tenant, "change_type": "config",
            "summary": f"configuration {key} changed" if detail["eventName"] == "PutParameter" else f"configuration {key} deleted",
            "before": {key: before}, "after": {key: after}}


def _ecs_update(detail):
    rp = detail.get("requestParameters") or {}
    if last_segment(rp.get("cluster")) != CLUSTER:
        return None
    service = last_segment(rp.get("service"))
    after, before = {}, {}
    if rp.get("taskDefinition"):
        after["task_definition"] = last_segment(rp["taskDefinition"])
    if rp.get("desiredCount") is not None:
        after["desired_count"] = rp["desiredCount"]
    if not after:
        return None
    try:
        svc = client("ecs").describe_services(cluster=CLUSTER, services=[service])["services"][0]
        old = [d for d in svc.get("deployments", []) if d.get("status") == "ACTIVE"]
        if old and "task_definition" in after:
            before["task_definition"] = last_segment(old[0]["taskDefinition"])
    except Exception:
        pass
    kind = "deploy" if "task_definition" in after and after.get("task_definition") != before.get("task_definition") else "scale"
    if kind == "deploy":
        summary = f"deploy of {service}: {before.get('task_definition', 'unknown')} to {after['task_definition']}"
    else:
        summary = f"{service} desired count set to {after.get('desired_count')}"
    return {"scope": "_shared", "service": service, "change_type": kind, "summary": summary, "before": before or None, "after": after}


def _elb(detail):
    rp = detail.get("requestParameters") or {}
    arn = rp.get("targetGroupArn", "")
    name = arn.split(":targetgroup/")[-1].split("/")[0] if ":targetgroup/" in arn else ""
    if not name.startswith(f"sre2-{ENV}-"):
        return None
    service = name[len(f"sre2-{ENV}-"):]
    after = {k: rp[k] for k in HEALTH_KEYS if k in rp}
    if not after:
        return None
    return {"scope": "_shared", "service": service, "change_type": "infra", "summary": f"target group health check for {service} changed",
            "before": None, "after": after}


def _ecs_deployment_state(event):
    d = event.get("detail", {})
    arn = (event.get("resources") or [""])[0]
    if f":service/{CLUSTER}/" not in arn:
        return None
    service = last_segment(arn)
    state = d.get("eventName", "")
    return {"scope": "_shared", "service": service, "change_type": "deploy_state",
            "summary": f"{service} deployment {state.replace('SERVICE_DEPLOYMENT_', '').lower().replace('_', ' ')}",
            "before": None, "after": {"state": state, "deployment_id": d.get("deploymentId")}}


def normalize(event):
    """Return a changes-table item (plain dict) or None when the event is not a platform change."""
    dtype = event.get("detail-type", "")
    detail = event.get("detail") or {}
    if dtype == "AWS API Call via CloudTrail":
        if detail.get("errorCode"):
            return None
        source = detail.get("eventSource", "")
        name = detail.get("eventName", "")
        if source == "ssm.amazonaws.com" and name in ("PutParameter", "DeleteParameter"):
            rec = _ssm(detail)
        elif source == "ecs.amazonaws.com" and name == "UpdateService":
            rec = _ecs_update(detail)
        elif source == "elasticloadbalancing.amazonaws.com" and name == "ModifyTargetGroup":
            rec = _elb(detail)
        else:
            return None
        if rec is None:
            return None
        ts, src_id = detail.get("eventTime") or event.get("time"), detail.get("eventID") or event.get("id")
        rec.update(actor_role=actor_role(detail.get("userIdentity")), source=f"cloudtrail:{source.split('.')[0]}:{name}")
    elif dtype == "ECS Deployment State Change":
        rec = _ecs_deployment_state(event)
        if rec is None:
            return None
        ts, src_id = event.get("time"), event.get("id")
        rec.update(actor_role="aws-service", source="ecs:deployment-state")
    else:
        return None
    change_id = hashlib.sha256(str(src_id).encode()).hexdigest()[:12]
    rec.update(scope_service=f"{rec['scope']}#{rec['service']}", ts_change=f"{ts}#{change_id}", change_id=change_id,
               source_event_id=str(src_id), ts=ts, ttl_epoch=int(time.time()) + TTL_DAYS * 86400, schema_version="1")
    return rec


def to_ddb(rec):
    out = {}
    for k, v in rec.items():
        if v is None:
            continue
        if isinstance(v, (dict, list)):
            out[k] = {"S": json.dumps(v, sort_keys=True, default=str)}
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = {"N": str(v)}
        else:
            out[k] = {"S": str(v)}
    return out


def handler(event, context):
    rec = normalize(event)
    if rec is None:
        return {"stored": False}
    ddb = client("dynamodb")
    try:
        ddb.put_item(TableName=TABLE, Item=to_ddb(rec), ConditionExpression="attribute_not_exists(ts_change)")
    except ddb.exceptions.ConditionalCheckFailedException:
        return {"stored": False, "duplicate": True}
    print(json.dumps({"stored": rec["scope_service"], "type": rec["change_type"], "source": rec["source"]}))
    return {"stored": True, "scope_service": rec["scope_service"], "ts_change": rec["ts_change"]}
