#!/usr/bin/env python3
"""IAM-layer isolation check (Day 6 gate). Evaluates the deployed policies with the IAM policy simulator,
including session-tag and DynamoDB leading-key context, so the result reflects the real policy text.
  python3 scripts/verify_iam_isolation.py [--env dev]
Covers: tools tenant-data role (changes table), tools role (no direct table access, no writes),
interceptor role (guard table key prefixes), agents never able to invoke the fault injector (checked once agents exist).
"""
import argparse, sys
import boto3

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); a = ap.parse_args()
S = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
iam, sts = S.client("iam"), S.client("sts")
acct = sts.get_caller_identity()["Account"]
R = f"arn:aws:iam::{acct}:role/sre2-{a.env}"
CHANGES = f"arn:aws:dynamodb:us-east-1:{acct}:table/sre2-{a.env}-changes"
GUARD = f"arn:aws:dynamodb:us-east-1:{acct}:table/sre2-{a.env}-guard"
results = []


def sim(role, action, resource, ctx=None):
    entries = [{"ContextKeyName": k, "ContextKeyValues": v if isinstance(v, list) else [v], "ContextKeyType": "stringList" if isinstance(v, list) else "string"}
               for k, v in (ctx or {}).items()]
    r = iam.simulate_principal_policy(PolicySourceArn=f"{R}-{role}", ActionNames=[action], ResourceArns=[resource], ContextEntries=entries)
    return r["EvaluationResults"][0]["EvalDecision"]


def expect(name, decision, want):
    ok = (decision == "allowed") == (want == "allow")
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + f"{name} :: {decision}")


tag = lambda t, keys: {"aws:PrincipalTag/tenant": t, "dynamodb:LeadingKeys": keys}
expect("tenant-a session reads tenant-a changes", sim("tools-tenant-data", "dynamodb:Query", CHANGES, tag("tenant-a", ["tenant-a#storefront"])), "allow")
expect("tenant-a session reads shared changes", sim("tools-tenant-data", "dynamodb:Query", CHANGES, tag("tenant-a", ["_shared#storefront"])), "allow")
expect("tenant-a session denied tenant-b changes", sim("tools-tenant-data", "dynamodb:Query", CHANGES, tag("tenant-a", ["tenant-b#storefront"])), "deny")
expect("tenant-a session denied a mixed batch", sim("tools-tenant-data", "dynamodb:GetItem", CHANGES, tag("tenant-a", ["tenant-a#storefront", "tenant-c#storefront"])), "deny")
expect("prefix trick denied (key tenant-ab#storefront under tag tenant-a)", sim("tools-tenant-data", "dynamodb:Query", CHANGES, tag("tenant-a", ["tenant-ab#storefront"])), "deny")
expect("tenant-data role cannot write changes", sim("tools-tenant-data", "dynamodb:PutItem", CHANGES, tag("tenant-a", ["tenant-a#storefront"])), "deny")
expect("tenant-data role cannot Scan", sim("tools-tenant-data", "dynamodb:Scan", CHANGES, {"aws:PrincipalTag/tenant": "tenant-a"}), "deny")
expect("tools role has no direct table access", sim("tools", "dynamodb:Query", CHANGES), "deny")
expect("tools role cannot write logs of the workload", sim("tools", "logs:PutLogEvents", f"arn:aws:logs:us-east-1:{acct}:log-group:/sre2/{a.env}/workload/storefront:log-stream:x"), "deny")
expect("tools role cannot change the workload", sim("tools", "ecs:UpdateService", f"arn:aws:ecs:us-east-1:{acct}:service/sre2-{a.env}/storefront"), "deny")
expect("tools role cannot invoke the fault injector", sim("tools", "lambda:InvokeFunction", f"arn:aws:lambda:us-east-1:{acct}:function:sre2-{a.env}-faults"), "deny")
expect("tools role cannot read ground truth", sim("tools", "s3:GetObject", f"arn:aws:s3:::sre2-{a.env}-{acct}-groundtruth/manifests/x.json"), "deny")
expect("tools role reads runbooks", sim("tools", "s3:GetObject", f"arn:aws:s3:::sre2-{a.env}-{acct}-data/runbooks/index.json"), "allow")
expect("tools role cannot read other data prefixes", sim("tools", "s3:GetObject", f"arn:aws:s3:::sre2-{a.env}-{acct}-data/eval/datasets/x"), "deny")
expect("interceptor reads revocation flags", sim("tools-interceptor", "dynamodb:GetItem", GUARD, {"dynamodb:LeadingKeys": ["REVOKE#tenant-a"]}), "allow")
expect("interceptor cannot touch the fault lock", sim("tools-interceptor", "dynamodb:GetItem", GUARD, {"dynamodb:LeadingKeys": ["FAULT"]}), "deny")
expect("interceptor cannot touch budget rows", sim("tools-interceptor", "dynamodb:UpdateItem", GUARD, {"dynamodb:LeadingKeys": ["BUDGET#tenant-a"]}), "deny")
expect("permission boundary blocks IAM changes by the tools role", sim("tools", "iam:PutRolePolicy", f"{R}-tools"), "deny")
print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
