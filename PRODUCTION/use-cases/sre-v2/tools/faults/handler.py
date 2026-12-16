"""Fault injector (C6). Actions: inject, recover, recover_all, status, verify.

Safety rules (workload-and-fault-injection.md section 2):
  * environment guard (env must be dev, account must match), one fault at a time (lock in the guard table)
  * pre-flight: no workload alarm in ALARM, load generator running long enough for a baseline
  * manifest written to the ground-truth bucket before the change, updated at recovery
  * every injection schedules its own recovery (EventBridge Scheduler, one-time) at max_duration_s
  * recover_all is idempotent and restores every mechanism even without the lock record
Reserved concurrency 1 serializes invocations. Agent roles have no permission to invoke this function.
"""
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

from catalog import CATALOG, TENANTS

ENV = os.environ.get("SRE2_ENV", "dev")
ACCOUNT = os.environ.get("ALLOWED_ACCOUNT", "")
CLUSTER = os.environ.get("CLUSTER_NAME", f"sre2-{ENV}")
FLAGS_TABLE = os.environ.get("FLAGS_TABLE", f"sre2-{ENV}-workload-flags")
GUARD_TABLE = os.environ.get("GUARD_TABLE", f"sre2-{ENV}-guard")
GT_BUCKET = os.environ.get("GROUNDTRUTH_BUCKET", "")
TG_NAME = os.environ.get("STOREFRONT_TG_NAME", f"sre2-{ENV}-storefront")
SCHEDULER_ROLE = os.environ.get("SCHEDULER_ROLE_ARN", "")
DEFAULT_CONFIG = {"checkout_timeout_ms": {"tenant-a": "2000", "tenant-b": "2000", "tenant-c": "2000"},
                  "catalog_name": {"tenant-a": "standard", "tenant-b": "premium", "tenant-c": "standard"}}
HEALTH_PATH = "/healthz"
LOCK_KEY = {"pk": {"S": "FAULT"}, "sk": {"S": "active"}}
_clients = {}


class Refused(Exception):
    pass


def client(name):
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name)
    return _clients[name]


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def ssm_name(tenant, key):
    return f"/sre2/{ENV}/tenants/{tenant}/{key}"


# ---------------- guards ----------------
def env_guard():
    if ENV != "dev":
        raise Refused("fault injection is allowed only in the dev environment")
    if ACCOUNT and client("sts").get_caller_identity()["Account"] != ACCOUNT:
        raise Refused("account does not match the configured account")


def preflight(min_baseline_s):
    alarms = client("cloudwatch").describe_alarms(AlarmNamePrefix=f"sre2-{ENV}-", StateValue="ALARM")["MetricAlarms"]
    active = [a["AlarmName"] for a in alarms if "-platform-" not in a["AlarmName"]]
    if active:
        raise Refused(f"workload alarms already in ALARM: {active[:5]}")
    svc = client("ecs").describe_services(cluster=CLUSTER, services=["loadgen"])["services"]
    if not svc or svc[0].get("runningCount", 0) < 1:
        raise Refused("load generator is not running")
    tasks = client("ecs").list_tasks(cluster=CLUSTER, serviceName="loadgen", desiredStatus="RUNNING")["taskArns"]
    if tasks:
        started = client("ecs").describe_tasks(cluster=CLUSTER, tasks=tasks)["tasks"][0].get("startedAt")
        if started and (now() - started).total_seconds() < min_baseline_s:
            raise Refused(f"load generator running for less than {min_baseline_s} s; baseline not ready")


def take_lock(run_id, fault_id, tenant, restore, schedule):
    ddb = client("dynamodb")
    item = dict(LOCK_KEY, run_id={"S": run_id}, fault_id={"S": fault_id}, tenant={"S": tenant}, started={"S": iso(now())},
                restore={"S": json.dumps(restore)}, schedule={"S": schedule})
    try:
        ddb.put_item(TableName=GUARD_TABLE, Item=item, ConditionExpression="attribute_not_exists(pk)")
    except ddb.exceptions.ConditionalCheckFailedException:
        raise Refused("another fault is active (one fault at a time)")


def read_lock():
    item = client("dynamodb").get_item(TableName=GUARD_TABLE, Key=LOCK_KEY, ConsistentRead=True).get("Item")
    if not item:
        return None
    return {k: v["S"] for k, v in item.items()}


def update_lock_restore(restore):
    # "restore" is a DynamoDB reserved word: always use a placeholder
    client("dynamodb").update_item(TableName=GUARD_TABLE, Key=LOCK_KEY, UpdateExpression="SET #r = :r",
                                   ExpressionAttributeNames={"#r": "restore"},
                                   ExpressionAttributeValues={":r": {"S": json.dumps(restore)}})


def release_lock():
    client("dynamodb").delete_item(TableName=GUARD_TABLE, Key=LOCK_KEY)


# ---------------- manifest ----------------
def build_manifest(fault_id, tenant, params, run_id, injected_at, software_version):
    f = CATALOG[fault_id]
    root = {"category": f["category"], "service": f["service"], "statement": f["statement"]}
    if f.get("change_marker") and not (fault_id == "F-03" and params.get("variant") == "flag"):
        root["change_marker"] = f["change_marker"]
    if fault_id == "F-03" and params.get("variant") == "ssm":
        root["change_marker"] = "tenant configuration catalog_name changed"
    m = {
        "manifest_version": "1.0", "run_id": run_id, "fault_id": fault_id, "tenant_id": tenant,
        "software_version": software_version, "injected_at": injected_at,
        "mechanism": {"type": f["mechanism"], "target_service": f["service"], "parameters": params},
        "expected_alarms": f["alarms"](ENV, tenant),
        "root_cause": root,
        "must_reject": f["must_reject"][:6],
        "expected_evidence": f["evidence"],
        "acceptable_abstention": False,
        "safety": {"max_duration_s": f["max_duration_s"], "kill_switch_used": False},
        "labels": {"difficulty": f["difficulty"], "tags": [f["category"], f"variant:{params.get('variant', 'default')}"]},
    }
    return m


def put_manifest(m):
    client("s3").put_object(Bucket=GT_BUCKET, Key=f"manifests/{m['run_id']}.json", Body=json.dumps(m, indent=2).encode(),
                            ContentType="application/json")


def get_manifest(run_id):
    return json.loads(client("s3").get_object(Bucket=GT_BUCKET, Key=f"manifests/{run_id}.json")["Body"].read())


# ---------------- mechanisms ----------------
def put_flag(name, value, ttl_s):
    from boto3.dynamodb.types import TypeSerializer
    ser = TypeSerializer()
    exp = int(time.time()) + ttl_s
    client("dynamodb").put_item(TableName=FLAGS_TABLE, Item={
        "flag": {"S": name}, "value": ser.serialize({k: v for k, v in value.items()}),
        "expires_at": {"N": str(exp)}, "ttl_epoch": {"N": str(exp + 3600)}})


def delete_flag(name):
    client("dynamodb").delete_item(TableName=FLAGS_TABLE, Key={"flag": {"S": name}})


def service_td(service):
    return client("ecs").describe_services(cluster=CLUSTER, services=[service])["services"][0]


def deploy_extra_latency(ms):
    ecs = client("ecs")
    prev = service_td("storefront")["taskDefinition"]
    td = ecs.describe_task_definition(taskDefinition=prev)["taskDefinition"]
    containers = td["containerDefinitions"]
    for c in containers:
        env = [e for e in c.get("environment", []) if e["name"] != "CHECKOUT_EXTRA_WORK_MS"]
        env.append({"name": "CHECKOUT_EXTRA_WORK_MS", "value": str(int(ms))})
        c["environment"] = env
    keys = ("family", "taskRoleArn", "executionRoleArn", "networkMode", "requiresCompatibilities", "cpu", "memory", "runtimePlatform")
    new = ecs.register_task_definition(containerDefinitions=containers, **{k: td[k] for k in keys if k in td})["taskDefinition"]["taskDefinitionArn"]
    ecs.update_service(cluster=CLUSTER, service="storefront", taskDefinition=new)
    return {"task_definition": prev}, new.split("/")[-1]


def start_stress(p, duration_s):
    ecs = client("ecs")
    svc = service_td("loadgen")
    net = svc["networkConfiguration"]
    env = [{"name": "MODE", "value": "stress"}, {"name": "STRESS_TENANT", "value": p["stress_tenant"]},
           {"name": "CONCURRENCY", "value": str(int(p["concurrency"]))}, {"name": "DURATION_S", "value": str(int(duration_s))},
           {"name": "ROUNDS", "value": str(int(p["rounds"]))}]
    r = ecs.run_task(cluster=CLUSTER, taskDefinition=svc["taskDefinition"], launchType="FARGATE", count=1, startedBy="sre2-faults",
                     networkConfiguration=net, overrides={"containerOverrides": [{"name": "loadgen", "environment": env}]})
    if r.get("failures"):
        raise RuntimeError(f"run_task failed: {r['failures']}")
    return {"tasks": [t["taskArn"] for t in r["tasks"]]}


def tg_arn():
    return client("elbv2").describe_target_groups(Names=[TG_NAME])["TargetGroups"][0]


def apply(fault_id, tenant, p, ttl_s):
    """Apply the mechanism. Returns (restore, software_version_hint)."""
    if fault_id == "F-01":
        return deploy_extra_latency(min(int(p["added_latency_ms"]), 1500))
    if fault_id == "F-02":
        value = {k: int(p[k]) for k in ("delay_ms_min", "delay_ms_max", "share_pct", "timeout_pct")}
        if p.get("only_tenant"):
            value["tenant"] = p["only_tenant"]
        put_flag("inventory.delay", value, ttl_s)
        return {"flags": ["inventory.delay"]}, None
    if fault_id == "F-03":
        if p.get("variant") == "ssm":
            name = ssm_name(tenant, "catalog_name")
            old = client("ssm").get_parameter(Name=name)["Parameter"]["Value"]
            client("ssm").put_parameter(Name=name, Value="legacy-catalog", Type="String", Overwrite=True)
            return {"ssm": {name: old}}, None
        put_flag("storefront.error_rate", {"tenant": tenant, "pct": min(int(p["pct"]), 50)}, ttl_s)
        return {"flags": ["storefront.error_rate"]}, None
    if fault_id == "F-04":
        target = p.get("target", "worker")
        if target not in ("worker", "storefront"):
            raise Refused("F-04 target must be worker or storefront")
        put_flag(f"{target}.memory_leak", {"mb_per_min": min(int(p["mb_per_min"]), 200)}, ttl_s)
        return {"flags": [f"{target}.memory_leak"]}, None
    if fault_id == "F-05":
        if p["stress_tenant"] not in TENANTS:
            raise Refused("unknown stress tenant")
        return start_stress(p, ttl_s), None
    if fault_id == "F-06":
        name = ssm_name(tenant, "checkout_timeout_ms")
        old = client("ssm").get_parameter(Name=name)["Parameter"]["Value"]
        client("ssm").put_parameter(Name=name, Value=str(max(int(p["value"]), 1)), Type="String", Overwrite=True)
        return {"ssm": {name: old}}, None
    if fault_id == "F-07":
        if p.get("variant") == "delay":
            put_flag("worker.processing_delay_ms", {"ms": min(int(p.get("ms", 15000)), 20000)}, ttl_s)
            return {"flags": ["worker.processing_delay_ms"]}, None
        old = service_td("worker")["desiredCount"]
        client("ecs").update_service(cluster=CLUSTER, service="worker", desiredCount=0)
        return {"desired": {"worker": max(int(old), 1)}}, None
    if fault_id == "F-08":
        tg = tg_arn()
        client("elbv2").modify_target_group(TargetGroupArn=tg["TargetGroupArn"], HealthCheckPath=p["health_check_path"])
        return {"health_check_path": tg["HealthCheckPath"]}, None
    raise Refused(f"unknown fault {fault_id}")


def revert(restore):
    done = []
    if restore.get("task_definition"):
        client("ecs").update_service(cluster=CLUSTER, service="storefront", taskDefinition=restore["task_definition"])
        done.append("task_definition")
    for f in restore.get("flags", []):
        delete_flag(f)
        done.append(f"flag:{f}")
    for name, value in (restore.get("ssm") or {}).items():
        client("ssm").put_parameter(Name=name, Value=value, Type="String", Overwrite=True)
        done.append(f"ssm:{name.split('/')[-2]}/{name.split('/')[-1]}")
    for t in restore.get("tasks", []):
        try:
            client("ecs").stop_task(cluster=CLUSTER, task=t, reason="sre2 fault recovery")
        except Exception:
            pass
        done.append("stress_task")
    for svc, n in (restore.get("desired") or {}).items():
        client("ecs").update_service(cluster=CLUSTER, service=svc, desiredCount=int(n))
        done.append(f"desired:{svc}")
    if restore.get("health_check_path"):
        client("elbv2").modify_target_group(TargetGroupArn=tg_arn()["TargetGroupArn"], HealthCheckPath=restore["health_check_path"])
        done.append("health_check_path")
    return done


# ---------------- scheduling ----------------
def schedule_recovery(run_id, at, function_arn):
    name = f"sre2-{ENV}-recover-{run_id}"
    client("scheduler").create_schedule(
        Name=name, ScheduleExpression=f"at({at.strftime('%Y-%m-%dT%H:%M:%S')})", ScheduleExpressionTimezone="UTC",
        FlexibleTimeWindow={"Mode": "OFF"}, ActionAfterCompletion="DELETE",
        Target={"Arn": function_arn, "RoleArn": SCHEDULER_ROLE,
                "Input": json.dumps({"action": "recover", "run_id": run_id, "reason": "max_duration"})})
    return name


def delete_schedule(name):
    try:
        client("scheduler").delete_schedule(Name=name)
    except Exception:
        pass


# ---------------- actions ----------------
def inject(event, function_arn):
    env_guard()
    fault_id = event.get("fault_id")
    if fault_id not in CATALOG:
        raise Refused(f"unknown fault {fault_id}")
    f = CATALOG[fault_id]
    tenant = event.get("tenant") or "all"
    if f["tenant_scoped"] and tenant not in TENANTS:
        raise Refused(f"{fault_id} needs a tenant (one of {list(TENANTS)})")
    if not f["tenant_scoped"]:
        tenant = "all"
    params = dict(f["defaults"], **(event.get("params") or {}))
    duration = min(int(event.get("max_duration_s") or f["max_duration_s"]), 1200)
    if not event.get("skip_preflight"):
        preflight(int(event.get("min_baseline_s", 600)))
    run_id = "run-" + secrets.token_hex(6)
    started = now()
    schedule = f"sre2-{ENV}-recover-{run_id}"
    take_lock(run_id, fault_id, tenant, {}, schedule)
    restore = None
    try:
        version = service_td(f["service"] if f["service"] != "inventory" else "inventory")["taskDefinition"].split("/")[-1]
        manifest = build_manifest(fault_id, tenant, params, run_id, iso(now()), version)
        manifest["safety"]["max_duration_s"] = duration
        put_manifest(manifest)                       # written before the change
        restore, new_version = apply(fault_id, tenant, params, duration)
        update_lock_restore(restore)
        if new_version:
            manifest["software_version"] = new_version
            put_manifest(manifest)
        schedule_recovery(run_id, started + timedelta(seconds=duration), function_arn)
    except Exception:
        # revert from the in-memory state first: saving it may be the step that failed
        lock = read_lock() or {}
        try:
            revert(restore if restore is not None else json.loads(lock.get("restore") or "{}"))
        finally:
            release_lock()
        raise
    return {"run_id": run_id, "fault_id": fault_id, "tenant": tenant, "recover_by": iso(started + timedelta(seconds=duration)),
            "expected_alarms": manifest["expected_alarms"]}


def recover(event):
    lock = read_lock()
    run_id = event.get("run_id")
    if not lock:
        return {"recovered": False, "reason": "no active fault"}
    if run_id and lock["run_id"] != run_id:
        return {"recovered": False, "reason": f"active fault is {lock['run_id']}, not {run_id}"}
    done = revert(json.loads(lock.get("restore") or "{}"))
    delete_schedule(lock.get("schedule", ""))
    release_lock()
    try:
        m = get_manifest(lock["run_id"])
        m["ended_at"] = iso(now())
        m["recovery"] = {"method": CATALOG[m["fault_id"]]["recovery"], "recovered_at": iso(now()), "verified": False}
        m["safety"]["kill_switch_used"] = event.get("reason") == "kill_switch"
        put_manifest(m)
    except Exception as e:
        print(json.dumps({"manifest_update_failed": str(e)[:200]}))
    return {"recovered": True, "run_id": lock["run_id"], "reverted": done, "reason": event.get("reason", "operator")}


def recover_all(event):
    """Kill switch. Restores every mechanism to its known-good state, with or without the lock."""
    lock = read_lock()
    out = {"lock": lock["run_id"] if lock else None}
    if lock:
        out["from_lock"] = recover({"run_id": lock["run_id"], "reason": "kill_switch"})
    flags = client("dynamodb").scan(TableName=FLAGS_TABLE, ProjectionExpression="flag").get("Items", [])
    for item in flags:
        delete_flag(item["flag"]["S"])
    out["flags_cleared"] = len(flags)
    for key, per_tenant in DEFAULT_CONFIG.items():
        for t, value in per_tenant.items():
            name = ssm_name(t, key)
            if client("ssm").get_parameter(Name=name)["Parameter"]["Value"] != value:
                client("ssm").put_parameter(Name=name, Value=value, Type="String", Overwrite=True)
    tg = tg_arn()
    if tg["HealthCheckPath"] != HEALTH_PATH:
        client("elbv2").modify_target_group(TargetGroupArn=tg["TargetGroupArn"], HealthCheckPath=HEALTH_PATH)
    if service_td("worker")["desiredCount"] < 1:
        client("ecs").update_service(cluster=CLUSTER, service="worker", desiredCount=1)
    expected_td = client("cloudformation").describe_stack_resource(
        StackName=f"sre2-{ENV}-workload", LogicalResourceId="StorefrontTask")["StackResourceDetail"]["PhysicalResourceId"]
    if service_td("storefront")["taskDefinition"] != expected_td:
        client("ecs").update_service(cluster=CLUSTER, service="storefront", taskDefinition=expected_td)
        out["storefront_restored_to"] = expected_td.split("/")[-1]
    stress = client("ecs").list_tasks(cluster=CLUSTER, startedBy="sre2-faults").get("taskArns", [])
    for t in stress:
        client("ecs").stop_task(cluster=CLUSTER, task=t, reason="sre2 kill switch")
    out["stress_tasks_stopped"] = len(stress)
    return out


def status(event):
    lock = read_lock()
    alarms = client("cloudwatch").describe_alarms(AlarmNamePrefix=f"sre2-{ENV}-", StateValue="ALARM")["MetricAlarms"]
    return {"active": lock and {k: lock[k] for k in ("run_id", "fault_id", "tenant", "started")},
            "alarms_in_alarm": [a["AlarmName"] for a in alarms]}


def verify(event):
    run_id = event["run_id"]
    m = get_manifest(run_id)
    names = m["expected_alarms"]
    states = {a["AlarmName"]: a["StateValue"] for a in client("cloudwatch").describe_alarms(AlarmNames=names)["MetricAlarms"]}
    ok = all(states.get(n) == "OK" for n in names)
    if m.get("recovery"):
        m["recovery"]["verified"] = ok
        put_manifest(m)
    return {"run_id": run_id, "verified": ok, "alarm_states": states}


ACTIONS = {"recover": recover, "recover_all": recover_all, "status": status, "verify": verify}


def handler(event, context):
    action = event.get("action")
    try:
        if action == "inject":
            out = inject(event, context.invoked_function_arn)
        elif action in ACTIONS:
            out = ACTIONS[action](event)
        else:
            raise Refused(f"unknown action {action}")
        print(json.dumps({"action": action, "result": out}, default=str))
        return {"ok": True, **out}
    except Refused as e:
        print(json.dumps({"action": action, "refused": str(e)}))
        return {"ok": False, "refused": str(e)}
