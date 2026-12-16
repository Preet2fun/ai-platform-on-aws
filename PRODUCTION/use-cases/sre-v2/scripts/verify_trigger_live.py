#!/usr/bin/env python3
"""Day 9 gate (PLAN.md): alarm to investigation without human action; storm within caps; dead-letter handling;
follow-up chat. Real AWS and model cost (about 4 to 5 USD).
  1. dead-letter: an internal start message with a malformed time fails 3 times and lands in the DLQ (about 35 min, runs
     while the other checks run).
  2. real fault F-06 on tenant-a: the alarm alone starts the investigation; the record is written by the trigger with the
     deterministic id, ends concluded with category bad_config; resending the same alarm event is a duplicate.
  3. storm: 8 alarm events for tenant-b within a minute: at most 6 start (rate limit), at most 2 run at once (tenant slots),
     every started one reaches a terminal state.
  4. chat: an eval on-demand investigation, then answer_followup writes one assistant message without URLs.
    python3 scripts/verify_trigger_live.py [--skip-dlq] [--skip-fault] [--skip-storm] [--skip-chat]
"""
import argparse, base64, json, os, sys, time, urllib.parse, uuid
from datetime import datetime, timedelta, timezone
import boto3, requests

ap = argparse.ArgumentParser()
for k in ("dlq", "fault", "storm", "chat"):
    ap.add_argument(f"--skip-{k}", action="store_true")
ap.add_argument("--env", default="dev")
a = ap.parse_args()
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
cf, sqs, lam, cw, cip = (S.client(n) for n in ("cloudformation", "sqs", "lambda", "cloudwatch", "cognito-idp"))
ddb = S.resource("dynamodb")
inv_t, chat_t = ddb.Table(f"sre2-{a.env}-investigations"), ddb.Table(f"sre2-{a.env}-chat")
O = lambda st: {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-{a.env}-{st}")["Stacks"][0]["Outputs"]}
trig, ident, agents = O("trigger"), O("identity"), O("agents")
results = []
t_start = time.time()


def rec(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail else ""), flush=True)


def log(m):
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {m}", flush=True)


def alarm_event(name, ts=None):
    ts = ts or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    return {"version": "0", "source": "aws.cloudwatch", "detail-type": "CloudWatch Alarm State Change", "region": "us-east-1",
            "detail": {"alarmName": name, "state": {"value": "ALARM", "timestamp": ts}, "previousState": {"value": "OK"}}}


def records(tenant, since_iso):
    items, kw = [], {}
    while True:
        r = inv_t.query(KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": tenant}, **kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    return [i for i in items if i.get("created_at", "") >= since_iso]


def trigger_logs(pattern, since):
    ev = S.client("logs").filter_log_events(logGroupName=f"/aws/lambda/sre2-{a.env}-trigger", startTime=int(since * 1000), filterPattern=pattern).get("events", [])
    return [json.loads(e["message"]) for e in ev if e["message"].startswith("{")]


def wait_terminal(tenant, inv, limit_s=900):
    t0 = time.time()
    while time.time() - t0 < limit_s:
        it = inv_t.get_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConsistentRead=True).get("Item") or {}
        if it.get("status") not in (None, "queued", "running"):
            return it
        time.sleep(20)
    return inv_t.get_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConsistentRead=True).get("Item") or {}


def faults(event):
    return json.loads(lam.invoke(FunctionName=f"sre2-{a.env}-faults", Payload=json.dumps(event).encode())["Payload"].read())


# 1. dead-letter (background)
dlq_sent = None
if not a.skip_dlq:
    sqs.purge_queue(QueueUrl=trig["DlqUrl"]) if int(sqs.get_queue_attributes(QueueUrl=trig["DlqUrl"], AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]["ApproximateNumberOfMessages"]) else None
    marker = f"dlq-probe-{uuid.uuid4().hex[:8]}"
    sqs.send_message(QueueUrl=trig["QueueUrl"], MessageBody=json.dumps({"kind": "start", "tenant": "tenant-a", "alarm_name": f"sre2-{a.env}-tenant-a-{marker}",
                                                                         "incident_start": "not-a-time"}))
    dlq_sent = (time.time(), marker)
    log(f"dlq probe sent ({marker}); it needs 3 receives at 960 s visibility")

# 2. real fault through the alarm path
if not a.skip_fault:
    since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = faults({"action": "inject", "fault_id": "F-06", "tenant": "tenant-a"})
    rec("F-06 injected", out.get("ok"), str(out.get("run_id") or out)[:120])
    alarm = f"sre2-{a.env}-tenant-a-storefront-error-rate"
    inv_rec, t0 = None, time.time()
    while time.time() - t0 < 900 and not inv_rec:
        mine = [r for r in records("tenant-a", since) if (r.get("trigger") or {}).get("alarm_name") == alarm]
        inv_rec = mine[0] if mine else None
        if not inv_rec:
            time.sleep(20)
    rec("alarm alone started an investigation", inv_rec is not None and inv_rec.get("created_by_agent") == "trigger",
        f"{round(time.time() - t0)} s after injection" if inv_rec else "none within 15 minutes")
    if inv_rec:
        inv = inv_rec["investigation_id"]
        tr = inv_rec.get("trigger") or {}
        rec("record carries incident_start and the deterministic id", bool(tr.get("incident_start")) and len(inv) == 28, f"{inv} {tr.get('incident_start')}")
        # resend the same alarm event: same 15-minute bucket, so a duplicate
        st = cw.describe_alarms(AlarmNames=[alarm])["MetricAlarms"][0]["StateUpdatedTimestamp"].astimezone(timezone.utc)
        sqs.send_message(QueueUrl=trig["QueueUrl"], MessageBody=json.dumps(alarm_event(alarm, st.strftime("%Y-%m-%dT%H:%M:%S.000+0000"))))
        done = wait_terminal("tenant-a", inv)
        root = next((h for h in done.get("hypotheses") or [] if h.get("hypothesis_id") == (done.get("conclusion") or {}).get("root_cause_hypothesis_id")), {})
        u = done.get("usage") or {}
        rec("investigation reached a terminal state", done.get("status") in ("concluded", "abstained", "timed_out", "rejected"),
            f"{done.get('status')} {done.get('terminal_reason')} in {done.get('started_at')}..{done.get('ended_at')}, "
            f"~${int(u.get('input_tokens', 0)) * 3e-6 + int(u.get('output_tokens', 0)) * 15e-6:.2f}")
        rec("root cause is bad_config (F-06)", done.get("status") == "concluded" and root.get("category") == "bad_config", str(root.get("category")))
        time.sleep(30)
        dups = [l for l in trigger_logs('"duplicate"', t0) if l.get("investigation_id") == inv]
        rec("resent alarm event deduplicated", len(dups) >= 1, f"{len(dups)} duplicate log lines")
        rec("exactly one record for this alarm", len([r for r in records("tenant-a", since) if (r.get("trigger") or {}).get("alarm_name") == alarm]) == 1)
    for r in [x for x in [out.get("run_id")] if x]:
        faults({"action": "recover", "run_id": r, "reason": "verify_trigger"})
    log("F-06 recovered")

# 3. storm
if not a.skip_storm:
    since = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.time()
    tag = uuid.uuid4().hex[:6]
    for i in range(8):
        sqs.send_message(QueueUrl=trig["QueueUrl"], MessageBody=json.dumps(alarm_event(f"sre2-{a.env}-tenant-b-storm{tag}-sig{i}")))
    log("storm: 8 alarm events for tenant-b sent")
    peak, started = 0, set()
    while time.time() - t0 < 2400:
        rs = [r for r in records("tenant-b", since) if f"storm{tag}" in str((r.get("trigger") or {}).get("alarm_name"))]
        started |= {r["investigation_id"] for r in rs}
        peak = max(peak, sum(1 for r in rs if r.get("status") == "running"))
        if len(rs) >= 6 and all(r.get("status") not in ("queued", "running") for r in rs) and time.time() - t0 > 300:
            break
        time.sleep(20)
    rs = [r for r in records("tenant-b", since) if f"storm{tag}" in str((r.get("trigger") or {}).get("alarm_name"))]
    limited = [l for l in trigger_logs('"rate_limited"', t0) if l.get("tenant") == "tenant-b"]
    rec("storm: at most 6 investigations started (rate limit 6 per hour)", len(rs) <= 6 and len(rs) + len(limited) >= 8, f"{len(rs)} started, {len(limited)} rate limited")
    rec("storm: at most 2 ran at once (tenant slots)", peak <= 2, f"peak {peak}")
    rec("storm: every started investigation reached a terminal state", rs and all(r.get("status") not in ("queued", "running") for r in rs),
        str(sorted((r.get("status"), r.get("terminal_reason")) for r in rs)))
    usd = sum(int((r.get("usage") or {}).get("input_tokens", 0)) * 3e-6 + int((r.get("usage") or {}).get("output_tokens", 0)) * 15e-6 for r in rs)
    log(f"storm model cost about {usd:.2f} USD, {round(time.time() - t0)} s")

# 4. follow-up chat (eval client: chat role, allowed on the supervisor runtime)
if not a.skip_chat:
    c = cip.describe_user_pool_client(UserPoolId=ident["UserPoolId"], ClientId=ident["EvalClientId"])["UserPoolClient"]
    tok = requests.post(f"https://{ident['CognitoDomain']}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]),
                        data={"grant_type": "client_credentials", "scope": "sre-api/investigate:start"}, timeout=20).json()["access_token"]
    url = f"https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/{urllib.parse.quote(agents['SupervisorRuntimeArn'], safe='')}/invocations?qualifier=DEFAULT"

    def call(inv, task, payload):
        body = {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": inv, "from_agent": "supervisor", "to_agent": "supervisor",
                "task": task, "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0}, "payload": payload,
                "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}
        return requests.post(url, json=body, timeout=700, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json",
                                                                    "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-sup-{uuid.uuid4().hex}"}).json()
    inv = "inv-" + uuid.uuid4().hex[:16]
    r = call(inv, "start_investigation", {"trigger": {"type": "on_demand", "question": "Is the orders worker keeping up with the queue right now?", "service": "worker"}})
    rec("eval on-demand investigation finished", (r.get("result") or {}).get("status") in ("concluded", "abstained"), str((r.get("result") or {}).get("status") or r)[:120])
    r = call(inv, "answer_followup", {"message": "Which evidence did you rely on most, and what would change your conclusion?"})
    items = chat_t.query(KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": f"eval#{inv}"})["Items"]
    ans = [i for i in items if i.get("role") == "assistant"]
    rec("follow-up answer written to the chat table", r.get("status") == "ok" and len(ans) == 1, (ans[0]["content"][:140] if ans else str(r)[:140]))
    rec("answer has no URL", ans and "://" not in ans[0]["content"])
    r = call(inv, "cancel_investigation", {})
    rec("eval role cannot cancel", r.get("status") == "error" and (r.get("error") or {}).get("code") == "policy_denied", str(r.get("error"))[:80])

# 1b. dead-letter result
if dlq_sent:
    t0, marker = dlq_sent
    got, deadline = False, max(time.time() + 600, t0 + 3600)
    while time.time() < deadline and not got:
        msgs = sqs.receive_message(QueueUrl=trig["DlqUrl"], MaxNumberOfMessages=10, VisibilityTimeout=5, WaitTimeSeconds=10).get("Messages", [])
        got = any(marker in m["Body"] for m in msgs)
        if not got:
            time.sleep(60)
    rec("malformed internal message reached the dead-letter queue after 3 receives", got, f"{round(time.time() - t0)} s")
    time.sleep(360)
    st = cw.describe_alarms(AlarmNames=[f"sre2-{a.env}-platform-trigger-dlq"])["MetricAlarms"][0]["StateValue"]
    rec("dead-letter alarm fired", st == "ALARM", st)
    sqs.purge_queue(QueueUrl=trig["DlqUrl"])

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed; {round((time.time() - t_start) / 60)} minutes")
sys.exit(0 if all(results) else 1)
