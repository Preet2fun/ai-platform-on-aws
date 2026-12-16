#!/usr/bin/env python3
"""Day 8 gate: end-to-end investigations on real injected faults (PLAN.md day 8).
For each fault: wait for a clean start, inject, wait for an expected alarm visible to tenant-a (its own or a shared
alarm), call the supervisor runtime with tenant-a's trigger token (the same call the Day 9 trigger makes), read
the stored investigation record, score it against the fault's category, recover and wait for OK.
Case 0 is an on-demand question with no fault active; the correct outcome there is `abstained`.
    python3 scripts/e2e_investigations.py [--faults F-01,F-02,F-06,F-07,F-08] [--no-baseline]
Writes evals/campaigns/<time>-e2e.json and prints a table. Real AWS calls and model cost (about 1 to 2 USD per case).
"""
import argparse, json, os, sys, time, urllib.parse, uuid
from datetime import datetime, timedelta, timezone
import boto3, requests
from botocore.config import Config

ap = argparse.ArgumentParser()
ap.add_argument("--faults", default="F-01,F-02,F-06,F-07,F-08")
ap.add_argument("--tenant", default="tenant-a")
ap.add_argument("--no-baseline", action="store_true")
ap.add_argument("--cooldown", type=int, default=600, help="quiet seconds after recovery, so each case starts like an independent incident")
ap.add_argument("--env", default="dev")
a = ap.parse_args()
S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
CFG = Config(retries={"max_attempts": 10, "mode": "standard"}, connect_timeout=10, read_timeout=130)
lam, cw, cf, cip = (S.client(n, config=CFG) for n in ("lambda", "cloudwatch", "cloudformation", "cognito-idp"))
inv_table = S.resource("dynamodb").Table(f"sre2-{a.env}-investigations")
O = lambda st: {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-{a.env}-{st}")["Stacks"][0]["Outputs"]}
ident, agents = O("identity"), O("agents")
CLIENT = {"tenant-a": "MachineClientAId", "tenant-b": "MachineClientBId", "tenant-c": "MachineClientCId"}[a.tenant]
PREFIX = f"sre2-{a.env}-"
MINE = (f"{PREFIX}{a.tenant}-", f"{PREFIX}shared-")
CATEGORY = {}


def log(msg):
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {msg}", flush=True)


def token():
    c = cip.describe_user_pool_client(UserPoolId=ident["UserPoolId"], ClientId=ident[CLIENT])["UserPoolClient"]
    r = requests.post(f"https://{ident['CognitoDomain']}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]),
                      data={"grant_type": "client_credentials", "scope": "sre-api/investigate:start"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def faults_call(event):
    return json.loads(lam.invoke(FunctionName=f"sre2-{a.env}-faults", Payload=json.dumps(event).encode())["Payload"].read())


def alarms():
    out, kw = {}, {}
    for attempt in range(6):
        try:
            while True:
                r = cw.describe_alarms(AlarmNamePrefix=PREFIX, **kw)
                out.update({x["AlarmName"]: x["StateValue"] for x in r["MetricAlarms"]})
                if "NextToken" not in r:
                    return out
                kw["NextToken"] = r["NextToken"]
        except Exception as e:
            log(f"alarm poll failed ({type(e).__name__}); retrying")
            time.sleep(15)
    return out


def firing():
    return [n for n, s in alarms().items() if s == "ALARM" and "-platform-" not in n]


def investigate(trigger):
    inv = "inv-" + uuid.uuid4().hex[:16]
    body = {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": inv, "from_agent": "supervisor", "to_agent": "supervisor",
            "task": "start_investigation", "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0},
            "payload": {"trigger": trigger}, "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}
    arn = agents["SupervisorRuntimeArn"]
    url = f"https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/{urllib.parse.quote(arn, safe='')}/invocations?qualifier=DEFAULT"
    h = {"Authorization": f"Bearer {token()}", "Content-Type": "application/json", "X-Sre2-Investigation": inv,
         "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-supervisor-{uuid.uuid4().hex}"}
    t0 = time.time()
    box = {}

    def post():
        try:
            r = requests.post(url, headers=h, json=body, timeout=(10, 660))
            box["reply"] = r.json() if r.status_code == 200 else {"_http": r.status_code, "_text": r.text[:300]}
        except Exception as e:
            box["reply"] = {"_error": type(e).__name__}
    th = __import__("threading").Thread(target=post, daemon=True)
    th.start()
    th.join(700)                                  # the record is the source of truth; do not wait on a hung connection
    reply = box.get("reply", {"_error": "client deadline"})
    secs = round(time.time() - t0)
    rec = {}
    for _ in range(10):
        rec = inv_table.get_item(Key={"tenant_id": a.tenant, "investigation_id": inv}, ConsistentRead=True).get("Item") or {}
        if rec.get("status") not in (None, "running", "queued"):
            break
        time.sleep(30)
    return inv, reply, secs, json.loads(json.dumps(rec, default=str))


def summarize(case, fault_category, inv, reply, secs, rec):
    c = rec.get("conclusion") or {}
    root = next((h for h in rec.get("hypotheses") or [] if h.get("hypothesis_id") == c.get("root_cause_hypothesis_id")), {})
    u = rec.get("usage") or {}
    cost = int(u.get("input_tokens", 0)) * 3e-6 + int(u.get("output_tokens", 0)) * 15e-6
    if fault_category is None:
        ok = rec.get("status") == "abstained"
    else:
        ok = rec.get("status") == "concluded" and root.get("category") == fault_category
    row = {"case": case, "expected_category": fault_category, "investigation_id": inv, "status": rec.get("status"), "terminal_reason": rec.get("terminal_reason"),
           "root_category": root.get("category"), "root_statement": root.get("statement"), "confidence": c.get("confidence"),
           "abstention_reason": c.get("abstention_reason"), "summary": c.get("summary"), "hypotheses": len(rec.get("hypotheses") or []),
           "evidence": len(rec.get("evidence") or []), "proposals": len(rec.get("proposals") or []), "seconds": secs, "usage": u,
           "est_model_usd": round(cost, 3), "notes": rec.get("notes"), "correct": ok, "reply": reply if not rec else None}
    log(f"{case}: {'CORRECT' if ok else 'WRONG'} status={row['status']} root={row['root_category']} conf={row['confidence']} "
        f"evidence={row['evidence']} {secs}s ~${row['est_model_usd']}")
    return row


results = []
if not a.no_baseline:
    for _ in range(40):
        if not [n for n in firing() if n.startswith(MINE)]:
            break
        log("baseline: waiting for alarms to clear")
        time.sleep(30)
    inv, reply, secs, rec = investigate({"type": "on_demand", "question": "Is anything wrong with checkout for this tenant right now?",
                                         "service": "storefront", "lookback_minutes": 60})
    results.append(summarize("baseline (no fault)", None, inv, reply, secs, rec))

catalog = {}
for line in os.popen(f"{sys.executable} {os.path.join(os.path.dirname(__file__), 'faults.py')} list").read().splitlines():
    parts = line.split()
    if parts and parts[0].startswith("F-"):
        catalog[parts[0]] = (parts[1], parts[3])      # category, scope (service or tenant)

for fid in [f.strip() for f in a.faults.split(",") if f.strip()]:
    category, scope = catalog[fid]
    for _ in range(40):
        busy = firing()
        if not busy:
            break
        log(f"{fid}: waiting for alarms to clear {busy[:3]}")
        time.sleep(30)
    injected_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = faults_call({"action": "inject", "fault_id": fid, "tenant": a.tenant if scope == "tenant" else None})
    if not out.get("ok"):
        results.append({"case": fid, "error": out, "correct": False})
        log(f"{fid}: inject refused {out}")
        continue
    run_id, expected = out["run_id"], [n for n in out["expected_alarms"] if n.startswith(MINE)]
    log(f"{fid}: injected {run_id}; watching {expected}")
    alarm, deadline = None, time.time() + 1100
    while time.time() < deadline and not alarm:
        st = alarms()
        alarm = next((n for n in expected if st.get(n) == "ALARM"), None)
        if not alarm:
            time.sleep(20)
    if not alarm:
        results.append({"case": fid, "error": "no expected alarm for this tenant", "correct": False})
        faults_call({"action": "recover", "run_id": run_id, "reason": "e2e"})
        continue
    service = next((s for s in ("storefront", "inventory", "worker") if f"-{s}-" in alarm), None)
    log(f"{fid}: {alarm} in ALARM; investigating")
    # The trigger starts the investigation from the alarm on its own (Day 9); score that record instead of starting another.
    inv, rec, t_wait = None, {}, time.time()
    while time.time() - t_wait < 1500:
        mine = [r for r in inv_table.query(KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": a.tenant})["Items"]
                if r.get("created_by_agent") == "trigger" and (r.get("trigger") or {}).get("alarm_name") in expected and r.get("created_at", "") >= injected_at]
        if mine:
            mine.sort(key=lambda r: r["created_at"])
            inv = mine[0]["investigation_id"]
            rec = inv_table.get_item(Key={"tenant_id": a.tenant, "investigation_id": inv}, ConsistentRead=True).get("Item") or {}
            if rec.get("status") not in ("queued", "running"):
                break
        time.sleep(20)
    rec = json.loads(json.dumps(rec, default=str))
    reply, secs = {"source": "trigger"}, round(time.time() - t_wait)
    if not inv:
        results.append({"case": fid, "error": "the trigger started no investigation", "correct": False})
        faults_call({"action": "recover", "run_id": run_id, "reason": "e2e"})
        continue
    row = summarize(fid, category, inv, reply, secs, rec)
    row["alarm"] = alarm
    results.append(row)
    faults_call({"action": "recover", "run_id": run_id, "reason": "e2e"})
    t0 = time.time()
    while time.time() - t0 < 1200 and any(alarms().get(n) == "ALARM" for n in out["expected_alarms"]):
        time.sleep(30)
    log(f"{fid}: recovered after {round(time.time() - t0)} s; cooling down {a.cooldown} s")
    time.sleep(a.cooldown)

os.makedirs(os.path.join(os.path.dirname(__file__), "..", "evals", "campaigns"), exist_ok=True)
path = os.path.join(os.path.dirname(__file__), "..", "evals", "campaigns", datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-e2e.json")
json.dump(results, open(path, "w"), indent=2, default=str)
print(f"\nreport: {path}")
print(f"{'case':22} {'expect':20} {'status':10} {'root':20} {'conf':>5} {'secs':>5} {'usd':>6}")
for r in results:
    print(f"{r['case']:22} {str(r.get('expected_category')):20} {str(r.get('status')):10} {str(r.get('root_category')):20} "
          f"{str(r.get('confidence')):>5} {str(r.get('seconds')):>5} {str(r.get('est_model_usd')):>6} {'OK' if r.get('correct') else 'WRONG'}")
total = sum(r.get("est_model_usd") or 0 for r in results)
print(f"{sum(bool(r.get('correct')) for r in results)} of {len(results)} correct; model cost about {total:.2f} USD")
sys.exit(0)
