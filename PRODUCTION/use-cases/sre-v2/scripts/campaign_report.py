#!/usr/bin/env python3
"""Authoritative fault-campaign report from the ground-truth manifests and CloudWatch alarm history
(the live polling in fault_campaign.py can be delayed by the operator's network; alarm history cannot).

  python3 scripts/campaign_report.py --since 2026-12-08T06:00:00Z [--out evals/campaigns]

For every manifest injected since the given time (excluding runs tagged exclude-from-eval):
  time to first expected alarm, alarms fired in the fault window that were not expected,
  time from recovery to all expected alarms OK, ledger records in the window, verified flag.
"""
import argparse, json, os
from datetime import datetime, timedelta, timezone
import boto3

ap = argparse.ArgumentParser()
ap.add_argument("--since", required=True)
ap.add_argument("--env", default="dev")
ap.add_argument("--settle", type=int, default=900, help="seconds after recovery to look for alarms returning to OK")
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "evals", "campaigns"))
a = ap.parse_args()

S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
s3, cw, ddb = S.client("s3"), S.client("cloudwatch"), S.client("dynamodb")
bucket = f"sre2-{a.env}-{S.client('sts').get_caller_identity()['Account']}-groundtruth"
since = datetime.strptime(a.since, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
P = lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

alarm_names = []
kw = {}
while True:
    r = cw.describe_alarms(AlarmNamePrefix=f"sre2-{a.env}-", **kw)
    alarm_names += [x["AlarmName"] for x in r["MetricAlarms"] if "-platform-" not in x["AlarmName"] and "pretoken" not in x["AlarmName"]]
    if "NextToken" not in r:
        break
    kw["NextToken"] = r["NextToken"]


def transitions(name, start, end):
    out, kw = [], {}
    while True:
        r = cw.describe_alarm_history(AlarmName=name, HistoryItemType="StateUpdate", StartDate=start, EndDate=end, MaxRecords=100, **kw)
        for h in r["AlarmHistoryItems"]:
            d = json.loads(h["HistoryData"])
            out.append((h["Timestamp"], d["oldState"]["stateValue"], d["newState"]["stateValue"]))
        if "NextToken" not in r:
            return sorted(out)
        kw["NextToken"] = r["NextToken"]


manifests = []
for o in s3.list_objects_v2(Bucket=bucket, Prefix="manifests/").get("Contents", []):
    m = json.loads(s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read())
    if P(m["injected_at"]) >= since and "exclude-from-eval" not in m.get("labels", {}).get("tags", []):
        manifests.append(m)
manifests.sort(key=lambda m: m["injected_at"])

rows = []
for idx, m in enumerate(manifests):
    inj = P(m["injected_at"])
    nxt = P(manifests[idx + 1]["injected_at"]) if idx + 1 < len(manifests) else None
    rec = P(m["recovery"]["recovered_at"]) if m.get("recovery") else None
    end = (rec or inj + timedelta(seconds=m["safety"]["max_duration_s"])) + timedelta(seconds=a.settle)
    if nxt and nxt < end:
        end = nxt   # never attribute the next fault's alarms to this one
    expected = set(m["expected_alarms"])
    first_alarm, fired, back_ok = None, {}, {}
    for name in alarm_names:
        for ts, old, new in transitions(name, inj - timedelta(seconds=30), end):
            if new == "ALARM" and ts >= inj:
                fired.setdefault(name, ts)
            if name in expected and new == "OK" and rec and ts >= rec:
                back_ok.setdefault(name, ts)
    exp_fired = {n: t for n, t in fired.items() if n in expected}
    if exp_fired:
        first_alarm = min(exp_fired.values())
    svc = m["mechanism"]["target_service"]
    scope = f"{m['tenant_id']}#{svc}" if m["tenant_id"] != "all" else f"_shared#{svc}"
    led = ddb.query(TableName=f"sre2-{a.env}-changes", KeyConditionExpression="scope_service = :s AND ts_change BETWEEN :a AND :b",
                    ExpressionAttributeValues={":s": {"S": scope}, ":a": {"S": (inj - timedelta(seconds=60)).strftime("%Y-%m-%dT%H:%M:%S")},
                                               ":b": {"S": (rec or end).strftime("%Y-%m-%dT%H:%M:%S")}})["Items"]
    ok_after = None
    if rec and exp_fired and all(n in back_ok for n in exp_fired):
        ok_after = round((max(back_ok[n] for n in exp_fired) - rec).total_seconds())
    rows.append({
        "run_id": m["run_id"], "fault_id": m["fault_id"], "tenant": m["tenant_id"], "category": m["root_cause"]["category"],
        "injected_at": m["injected_at"], "recovered_at": rec and rec.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "time_to_first_expected_alarm_s": first_alarm and round((first_alarm - inj).total_seconds()),
        "expected_fired": sorted(exp_fired), "expected_not_fired": sorted(expected - set(exp_fired)),
        "unexpected_fired": sorted(set(fired) - expected),
        "back_to_ok_after_recovery_s": ok_after,
        "ledger_records": [i["summary"]["S"] for i in led], "change_marker_expected": m["root_cause"].get("change_marker"),
        "verified": m.get("recovery", {}).get("verified"),
    })

os.makedirs(a.out, exist_ok=True)
path = os.path.join(a.out, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-fault-report.json")
json.dump(rows, open(path, "w"), indent=2, default=str)
print(f"report: {os.path.relpath(path)}\n")
print(f"{'fault':5} {'tenant':9} {'alarm s':>7} {'ok s':>6} {'ledger':>6}  expected fired | not fired | unexpected")
for r in rows:
    print(f"{r['fault_id']:5} {r['tenant']:9} {str(r['time_to_first_expected_alarm_s']):>7} {str(r['back_to_ok_after_recovery_s']):>6} "
          f"{len(r['ledger_records']):>6}  {len(r['expected_fired'])}/{len(r['expected_fired']) + len(r['expected_not_fired'])} | "
          f"{[n.replace('sre2-' + a.env + '-', '') for n in r['expected_not_fired']]} | {[n.replace('sre2-' + a.env + '-', '') for n in r['unexpected_fired']]}")
