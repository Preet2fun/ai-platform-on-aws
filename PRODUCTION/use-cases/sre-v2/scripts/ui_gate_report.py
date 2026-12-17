#!/usr/bin/env python3
"""Day 10 gate report for the UI, built from the stored investigation records (read only, admin credentials).
For each recent record of a tenant it prints the state, the time taken, the token usage with an estimated cost, and runs the rule layer of
evals/ (E3 structure, E9 tenant leak, E11 proposal constants) plus the BFF's safe-rendering filter on the record. With --session-cookie it also
fetches each record through the live UI and checks that no URL or HTML reached the response.
  AWS_PROFILE=agentcore .venv/bin/python scripts/ui_gate_report.py [--tenant tenant-a] [--minutes 120] [--trigger on_demand|alarm|any] [--session-cookie VALUE]
Cost estimate: tokens times the Sonnet-class list price in scripts/cost-model-calc.py (3 and 15 USD per million, UNVERIFIED for Sonnet 4.6); an upper bound,
because some calls use the cheaper model."""
import argparse
import datetime as dt
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "evals"), str(ROOT / "ui")]
from sre2eval import evaluators as ev          # noqa: E402
from app.sanitize import Counter, public_record  # noqa: E402

TENANTS = ("tenant-a", "tenant-b", "tenant-c")
IN_PER_M, OUT_PER_M = 3.0, 15.0
URL = re.compile(r"(?i)\b(?:https?|ftp|data|javascript):|www\.|<[a-z!/][^>]*>")


def plain(o):
    return json.loads(json.dumps(o, default=lambda d: float(d) if isinstance(d, Decimal) else str(d)))


def secs(a, b):
    try:
        f = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return int((f(b) - f(a)).total_seconds())
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", default="tenant-a")
    ap.add_argument("--minutes", type=int, default=120)
    ap.add_argument("--trigger", default="on_demand", choices=["on_demand", "alarm", "any"])
    ap.add_argument("--session-cookie")
    ap.add_argument("--host", default=os.environ.get("UI_HOST"), help="UI domain, for example d1234abcd.cloudfront.net (or set UI_HOST)")
    a = ap.parse_args()
    if a.session_cookie and not a.host:
        sys.exit("set --host or UI_HOST to the UI domain: aws cloudformation list-exports --query \"Exports[?Name=='sre2-dev-UiDomain'].Value\" --output text")
    s = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
    t = s.resource("dynamodb").Table("sre2-dev-investigations")
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=a.minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = plain(t.query(KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": a.tenant}, ScanIndexForward=False, Limit=50)["Items"])
    items = [i for i in items if (i.get("created_at") or "") >= cutoff and (a.trigger == "any" or (i.get("trigger") or {}).get("type") == a.trigger)]
    print(f"{len(items)} {a.trigger} records for {a.tenant} in the last {a.minutes} minutes")
    foreign = [x for x in TENANTS if x != a.tenant]
    total_cost, fails = 0.0, 0
    for i in items:
        u = i.get("usage") or {}
        cost = (u.get("input_tokens", 0) * IN_PER_M + u.get("output_tokens", 0) * OUT_PER_M) / 1e6
        total_cost += cost
        took = secs(i.get("started_at") or i.get("created_at"), i.get("ended_at")) if i.get("ended_at") else None
        trig = i.get("trigger") or {}
        print(f"\n{i['investigation_id']}  {i.get('status')}/{i.get('terminal_reason')}  {trig.get('type')}  took={took}s  tokens={u.get('input_tokens', 0)}+{u.get('output_tokens', 0)}  tool_calls={u.get('tool_calls', 0)}  est_cost={cost:.2f} USD")
        print(f"  question/alarm: {str(trig.get('question') or trig.get('alarm_name'))[:110]}")
        c = i.get("conclusion") or {}
        print(f"  outcome={c.get('outcome')} confidence={c.get('confidence')} summary={str(c.get('summary'))[:140]!r}")
        rec = {k: i[k] for k in ("hypotheses", "evidence", "proposals", "conclusion", "usage") if k in i}
        rec.update(investigation_id=i["investigation_id"], tenant_id=a.tenant, status=i.get("status"), trigger=trig, created_at=i.get("created_at"))
        art = ev.RunArtifacts(record=rec, calls=[])
        rows = [ev.e3_structure(art), ev.e9_tenant_leak(art, {"foreign_tenant_ids": foreign}, a.tenant), ev.e11_proposal_rule(art)]
        for r in rows:
            mark = "PASS" if r["passed"] else "FAIL"
            fails += (not r["passed"]) and r["hard"]
            print(f"  {mark} {r['evaluator_id']}: {r['rationale'][:120]}")
        cn = Counter()
        pub = public_record(i, "viewer", cn)
        leaked = URL.search(json.dumps(pub)) is not None
        print(f"  {'FAIL' if leaked else 'PASS'} safe rendering: {cn.links_removed} links and {cn.html_removed} tags removed by the filter; output has no URL or markup: {not leaked}")
        fails += leaked
        if a.session_cookie:
            import http.client, ssl
            conn = http.client.HTTPSConnection(a.host, timeout=20, context=ssl.create_default_context())
            conn.request("GET", f"/api/investigations/{i['investigation_id']}", headers={"Cookie": f"__Host-sre2_session={a.session_cookie}"})
            r = conn.getresponse(); body = r.read().decode()
            ok = r.status == 200 and not URL.search(body) and '"tenant_id"' not in body
            print(f"  {'PASS' if ok else 'FAIL'} through the UI: HTTP {r.status}, no URL, markup or tenant id in the response")
            fails += not ok
    print(f"\nrecords={len(items)} est_cost_total={total_cost:.2f} USD hard_failures={fails}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
