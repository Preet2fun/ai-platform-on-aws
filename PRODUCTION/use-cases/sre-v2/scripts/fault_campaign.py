#!/usr/bin/env python3
"""Live fault smoke campaign (Day 4 gate): inject each fault, measure time to alarm, recover, measure time back
to OK, check the change ledger marker and look for alarms outside the expected set. No model tokens are used.

  python3 scripts/fault_campaign.py --faults F-06,F-03 [--hold 120] [--out evals/campaigns]
Writes <out>/<timestamp>-fault-smoke.json and prints a summary table.
"""
import argparse, json, os, sys, time
from datetime import datetime, timezone
import boto3
from botocore.config import Config

ap = argparse.ArgumentParser()
ap.add_argument("--faults", default="F-06,F-03,F-02,F-01,F-07,F-08,F-04,F-05")
ap.add_argument("--tenant-faults", default="F-03=tenant-b,F-06=tenant-c")
ap.add_argument("--hold", type=int, default=120, help="seconds to keep the fault after the first expected alarm")
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "evals", "campaigns"))
ap.add_argument("--env", default="dev")
a = ap.parse_args()

S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
CFG = Config(retries={"max_attempts": 10, "mode": "standard"}, connect_timeout=10, read_timeout=130)
lam, cw, ddb = (S.client(n, config=CFG) for n in ("lambda", "cloudwatch", "dynamodb"))
FN = f"sre2-{a.env}-faults"
TENANT_FOR = dict(x.split("=") for x in a.tenant_faults.split(",") if x)


def call(event):
    r = lam.invoke(FunctionName=FN, Payload=json.dumps(event).encode())
    return json.loads(r["Payload"].read())


def alarm_states(prefix):
    for attempt in range(6):   # survive network drops between the operator machine and AWS
        try:
            return _alarm_states(prefix)
        except Exception as e:
            log(f"alarm poll failed ({type(e).__name__}); retrying")
            time.sleep(15)
    return {}


def _alarm_states(prefix):
    out, kw = {}, {}
    while True:
        r = cw.describe_alarms(AlarmNamePrefix=prefix, **kw)
        out.update({x["AlarmName"]: x["StateValue"] for x in r["MetricAlarms"]})
        if "NextToken" not in r:
            return out
        kw["NextToken"] = r["NextToken"]


def workload_alarms_ok(prefix):
    return [n for n, s in alarm_states(prefix).items() if s == "ALARM" and "-platform-" not in n]


def ledger_since(scope_service, since_iso):
    r = ddb.query(TableName=f"sre2-{a.env}-changes", KeyConditionExpression="scope_service = :s AND ts_change >= :t",
                  ExpressionAttributeValues={":s": {"S": scope_service}, ":t": {"S": since_iso}})
    return [{"ts": i["ts_change"]["S"].split("#")[0], "type": i["change_type"]["S"], "summary": i["summary"]["S"]} for i in r["Items"]]


def log(msg):
    print(f"{datetime.now(timezone.utc).strftime('%H:%M:%S')} {msg}", flush=True)


prefix = f"sre2-{a.env}-"
results = []
for fid in [f.strip() for f in a.faults.split(",") if f.strip()]:
    rec = {"fault_id": fid}
    for _ in range(40):  # wait for a clean start (all workload alarms OK)
        busy = workload_alarms_ok(prefix)
        if not busy:
            break
        log(f"{fid}: waiting for alarms to clear {busy[:3]}")
        time.sleep(30)
    start = datetime.now(timezone.utc)
    out = call({"action": "inject", "fault_id": fid, "tenant": TENANT_FOR.get(fid)})
    if not out.get("ok"):
        rec["error"] = out
        results.append(rec)
        log(f"{fid}: inject refused {out}")
        continue
    run_id, expected = out["run_id"], out["expected_alarms"]
    rec.update(run_id=run_id, tenant=out["tenant"], expected_alarms=expected, injected_at=start.isoformat())
    log(f"{fid}: injected {run_id}, expecting {expected}")
    detect, deadline = None, time.time() + 1100
    seen_alarm = set()
    while time.time() < deadline:
        st = alarm_states(prefix)
        seen_alarm |= {n for n, s in st.items() if s == "ALARM" and "-platform-" not in n}
        if any(st.get(n) == "ALARM" for n in expected):
            detect = (datetime.now(timezone.utc) - start).total_seconds()
            break
        if not call({"action": "status"}).get("active"):
            log(f"{fid}: auto-recovered before any expected alarm")
            break
        time.sleep(20)
    rec["time_to_alarm_s"] = round(detect) if detect else None
    if detect:
        log(f"{fid}: first expected alarm after {round(detect)} s; holding {a.hold} s")
        end_hold = time.time() + a.hold
        while time.time() < end_hold:
            st = alarm_states(prefix)
            seen_alarm |= {n for n, s in st.items() if s == "ALARM" and "-platform-" not in n}
            time.sleep(20)
    rec["alarms_seen"] = sorted(seen_alarm)
    rec["unexpected_alarms"] = sorted(seen_alarm - set(expected))
    rec["expected_fired"] = sorted(seen_alarm & set(expected))
    rec["recover"] = call({"action": "recover", "run_id": run_id, "reason": "campaign"})
    rec_t = time.time()
    back_ok = None
    while time.time() - rec_t < 1200:
        st = alarm_states(prefix)
        if all(st.get(n) != "ALARM" for n in expected):
            back_ok = round(time.time() - rec_t)
            break
        time.sleep(30)
    rec["time_back_to_ok_s"] = back_ok
    rec["verify"] = call({"action": "verify", "run_id": run_id})
    since = start.strftime("%Y-%m-%dT%H:%M:%S")
    scope = {"F-03": f"{out['tenant']}#storefront", "F-06": f"{out['tenant']}#storefront"}.get(fid, f"_shared#{ {'F-04': 'worker', 'F-07': 'worker', 'F-02': 'inventory'}.get(fid, 'storefront') }")
    rec["ledger"] = ledger_since(scope, since)
    results.append(rec)
    log(f"{fid}: back to OK after {back_ok} s; ledger entries {len(rec['ledger'])}; unexpected {rec['unexpected_alarms']}")
    time.sleep(120)

os.makedirs(a.out, exist_ok=True)
path = os.path.join(a.out, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-fault-smoke.json")
json.dump(results, open(path, "w"), indent=2, default=str)
print(f"\nreport: {path}")
print(f"{'fault':6} {'alarm s':>8} {'ok s':>6} {'ledger':>6}  expected fired / unexpected")
for r in results:
    print(f"{r['fault_id']:6} {str(r.get('time_to_alarm_s')):>8} {str(r.get('time_back_to_ok_s')):>6} {len(r.get('ledger', [])):>6}  "
          f"{r.get('expected_fired')} / {r.get('unexpected_alarms')} {r.get('error', '')}")
sys.exit(0 if all(r.get("time_to_alarm_s") for r in results) else 1)
