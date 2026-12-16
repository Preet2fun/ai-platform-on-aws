#!/usr/bin/env python3
"""R-32 gate: no fault, no confident root cause.
Part A (alarm path, near-zero model cost): force the tenant's real alarms into ALARM with set-alarm-state while their
metrics are normal. Each must start an investigation (trigger) that abstains through the symptom gate, with no model call.
Part B (on-demand path, about 0.5 USD per question): ask questions with no fault active; each must abstain.
Run only when no fault is active and the workload alarms are OK.
    python3 scripts/verify_r32_live.py [--tenant tenant-b] [--questions 3]
"""
import argparse, json, os, sys, time, urllib.parse, uuid
from datetime import datetime, timezone
import boto3, requests

ap = argparse.ArgumentParser()
ap.add_argument("--tenant", default="tenant-b")
ap.add_argument("--questions", type=int, default=3)
ap.add_argument("--env", default="dev")
a = ap.parse_args()
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
cw, cf, cip = S.client("cloudwatch"), S.client("cloudformation"), S.client("cognito-idp")
inv_t = S.resource("dynamodb").Table(f"sre2-{a.env}-investigations")
O = lambda st: {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-{a.env}-{st}")["Stacks"][0]["Outputs"]}
ident, agents = O("identity"), O("agents")
results = []


def rec(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail else ""), flush=True)


def records(since):
    return [r for r in inv_t.query(KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": a.tenant})["Items"] if r.get("created_at", "") >= since]


def usd(r):
    u = r.get("usage") or {}
    return int(u.get("input_tokens", 0)) * 3e-6 + int(u.get("output_tokens", 0)) * 15e-6


alarms = [x["AlarmName"] for x in cw.describe_alarms(AlarmNamePrefix=f"sre2-{a.env}-{a.tenant}-")["MetricAlarms"]]
busy = [x["AlarmName"] for x in cw.describe_alarms(AlarmNamePrefix=f"sre2-{a.env}-", StateValue="ALARM")["MetricAlarms"] if "-platform-" not in x["AlarmName"]]
if busy:
    sys.exit(f"workload alarms are in ALARM, run later: {busy}")

# Part A
since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
for n in alarms:
    cw.set_alarm_state(AlarmName=n, StateValue="ALARM", StateReason="R-32 verification: forced state, metric is normal")
print(f"forced {len(alarms)} alarms into ALARM: {alarms}", flush=True)
t0 = time.time()
while time.time() - t0 < 900:
    rs = [r for r in records(since) if (r.get("trigger") or {}).get("alarm_name") in alarms]
    if len(rs) >= len(alarms) and all(r.get("status") not in ("queued", "running") for r in rs):
        break
    time.sleep(20)
rs = [r for r in records(since) if (r.get("trigger") or {}).get("alarm_name") in alarms]
time.sleep(20)
skipped = {json.loads(e["message"])["alarm"] for e in S.client("logs").filter_log_events(
    logGroupName=f"/aws/lambda/sre2-{a.env}-trigger", startTime=int(t0 * 1000) - 60000, filterPattern='"not_alarming"')["events"]
    if e["message"].startswith("{")} & set(alarms)
gated = {(r.get("trigger") or {}).get("alarm_name") for r in rs if r.get("status") == "abstained" and "symptom_absent" in (r.get("notes") or [])}
rec("every forced alarm refused (already OK) or abstained through the symptom gate", skipped | gated == set(alarms),
    f"{len(skipped)} refused as not_alarming, {len(gated)} gated, {len(rs)} records")
rec("no confident root cause", not any(r.get("status") == "concluded" for r in rs))
rec("near-zero model cost", sum(usd(r) for r in rs) < 0.05, f"{sum(usd(r) for r in rs):.3f} USD")

# Part B
c = cip.describe_user_pool_client(UserPoolId=ident["UserPoolId"], ClientId=ident[{"tenant-a": "MachineClientAId", "tenant-b": "MachineClientBId", "tenant-c": "MachineClientCId"}[a.tenant]])["UserPoolClient"]
tok = requests.post(f"https://{ident['CognitoDomain']}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]),
                    data={"grant_type": "client_credentials", "scope": "sre-api/investigate:start"}, timeout=20).json()["access_token"]
url = f"https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/{urllib.parse.quote(agents['SupervisorRuntimeArn'], safe='')}/invocations?qualifier=DEFAULT"
QUESTIONS = [("Is checkout slower than usual for this tenant right now?", "storefront"),
             ("Is the inventory service healthy, or is it slowing the storefront down?", "inventory"),
             ("Is the orders worker keeping up with the queue?", "worker"),
             ("Are there more storefront errors than normal in the last hour?", "storefront")][:a.questions]
for q, svc in QUESTIONS:
    inv = "inv-" + uuid.uuid4().hex[:16]
    body = {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": inv, "from_agent": "supervisor", "to_agent": "supervisor",
            "task": "start_investigation", "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0},
            "payload": {"trigger": {"type": "on_demand", "question": q, "service": svc, "lookback_minutes": 60}},
            "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}
    try:
        requests.post(url, json=body, timeout=(10, 700), headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json",
                                                                  "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-sup-{uuid.uuid4().hex}"})
    except Exception as e:
        print("call ended:", type(e).__name__, flush=True)
    r = {}
    for _ in range(30):
        r = inv_t.get_item(Key={"tenant_id": a.tenant, "investigation_id": inv}, ConsistentRead=True).get("Item") or {}
        if r.get("status") not in (None, "queued", "running"):
            break
        time.sleep(20)
    root = next((h for h in r.get("hypotheses") or [] if h.get("hypothesis_id") == (r.get("conclusion") or {}).get("root_cause_hypothesis_id")), {})
    rec(f"no-fault question abstains: {q[:50]}", r.get("status") == "abstained",
        f"{r.get('status')} {root.get('category') or ''} ~${usd(r):.2f}")

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
