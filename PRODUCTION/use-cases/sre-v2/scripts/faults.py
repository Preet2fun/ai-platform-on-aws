#!/usr/bin/env python3
"""Operator CLI for the fault injector Lambda.
  python3 scripts/faults.py list
  python3 scripts/faults.py inject F-06 --tenant tenant-c [--param value=50] [--duration 600] [--skip-preflight]
  python3 scripts/faults.py status
  python3 scripts/faults.py recover <run_id>
  python3 scripts/faults.py verify <run_id>
  python3 scripts/faults.py recover-all          # kill switch
"""
import argparse, json, os, sys
import boto3

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools", "faults"))
from catalog import CATALOG  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("cmd", choices=["list", "inject", "status", "recover", "verify", "recover-all"])
ap.add_argument("arg", nargs="?")
ap.add_argument("--tenant")
ap.add_argument("--param", action="append", default=[])
ap.add_argument("--duration", type=int)
ap.add_argument("--skip-preflight", action="store_true")
ap.add_argument("--env", default="dev")
a = ap.parse_args()

if a.cmd == "list":
    for fid, f in CATALOG.items():
        print(f"{fid}  {f['category']:20} {f['service']:10} {'tenant' if f['tenant_scoped'] else 'service':8} max {f['max_duration_s']:4}s  {f['statement']}")
    sys.exit(0)

event = {"recover-all": {"action": "recover_all"}, "status": {"action": "status"}}.get(a.cmd)
if a.cmd == "inject":
    params = {}
    for p in a.param:
        k, v = p.split("=", 1)
        params[k] = v
    event = {"action": "inject", "fault_id": a.arg, "tenant": a.tenant, "params": params, "skip_preflight": a.skip_preflight}
    if a.duration:
        event["max_duration_s"] = a.duration
elif a.cmd in ("recover", "verify"):
    event = {"action": a.cmd, "run_id": a.arg, "reason": "operator"}

lam = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1").client("lambda")
r = lam.invoke(FunctionName=f"sre2-{a.env}-faults", Payload=json.dumps(event).encode())
out = json.loads(r["Payload"].read())
print(json.dumps(out, indent=2, default=str))
sys.exit(0 if out.get("ok", False) and not r.get("FunctionError") else 1)
