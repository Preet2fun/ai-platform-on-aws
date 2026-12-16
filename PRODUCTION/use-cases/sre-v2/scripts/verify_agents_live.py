#!/usr/bin/env python3
"""Day 7 gate: each specialist agent returns schema-valid output on three real questions (live telemetry).
Calls the AgentCore runtimes over HTTPS with a real tenant machine token (JWT inbound), the same way the
investigator will. Run inside the agent test image so jsonschema is available:
  docker run --rm -v ~/.aws:/root/.aws:ro -v "$PWD":/w -w /w sre2-dev-agent-telemetry:test python scripts/verify_agents_live.py
"""
import json, os, sys, time, urllib.parse, uuid
import boto3, requests

S = boto3.Session(profile_name=os.environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
cf, cip = S.client("cloudformation"), S.client("cognito-idp")
O = lambda st: {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-dev-{st}")["Stacks"][0]["Outputs"]}
ident, agents = O("identity"), O("agents")
PRICE_IN, PRICE_OUT = 3.0 / 1e6, 15.0 / 1e6   # Sonnet 4.6 global, VERIFIED in D14
results, total = [], {"in": 0, "out": 0}

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
C = "contracts"
_s = {f: json.load(open(os.path.join(C, f))) for f in os.listdir(C) if f.endswith(".schema.json")}
REG = Registry().with_resources([(s["$id"], Resource.from_contents(s, default_specification=DRAFT202012)) for s in _s.values()])


def schema_errors(file, d, obj):
    v = Draft202012Validator({"$ref": f"https://sre-v2.invalid/contracts/{file}#/$defs/{d}"}, registry=REG)
    return [f"{'/'.join(map(str, e.path))}: {e.message}" for e in v.iter_errors(obj)][:3]


def rec(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""), flush=True)


def token():
    c = cip.describe_user_pool_client(UserPoolId=ident["UserPoolId"], ClientId=ident["MachineClientAId"])["UserPoolClient"]
    r = requests.post(f"https://{ident['CognitoDomain']}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]),
                      data={"grant_type": "client_credentials", "scope": "sre-api/investigate:start sre-api/tool:read-metrics sre-api/tool:read-logs sre-api/tool:read-traces sre-api/tool:read-changes sre-api/tool:read-runbooks"}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def invoke(arn, body, tok, inv):
    url = f"https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/{urllib.parse.quote(arn, safe='')}/invocations?qualifier=DEFAULT"
    h = {"Content-Type": "application/json", "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-{uuid.uuid4().hex}"[:100], "X-Sre2-Investigation": inv}
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    t0 = time.time()
    r = requests.post(url, headers=h, json=body, timeout=180)
    return r, time.time() - t0


def a2a(to, task, payload, tools=6):
    inv = "inv-" + uuid.uuid4().hex[:12]
    return inv, {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": inv, "from_agent": "investigator", "to_agent": to, "task": task,
                 "deadline_ms": 120000, "budget": {"tokens_remaining": 80000, "tool_calls_remaining": tools}, "payload": payload,
                 "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}


tok = token()
r, _ = invoke(agents["TelemetryRuntimeArn"], {}, None, "inv-noauth0000")
rec("runtime refuses a call without a token", r.status_code in (401, 403), str(r.status_code))

cases = [
    ("telemetry", "gather_evidence", {"hypothesis_id": "H1", "question": "Is storefront checkout latency for this tenant elevated in the last 60 minutes compared with the hour before?", "service": "storefront", "window": {"lookback_minutes": 120}}),
    ("telemetry", "gather_evidence", {"hypothesis_id": "H2", "question": "Are there storefront errors for this tenant in the last 30 minutes, and which error codes?", "service": "storefront", "window": {"lookback_minutes": 30}}),
    ("telemetry", "gather_evidence", {"hypothesis_id": "H3", "question": "Is the orders queue backing up, and is the worker processing orders normally?", "service": "worker", "window": {"lookback_minutes": 60}}),
    ("change", "collect_changes", {"hypothesis_id": "H1", "question": "What changed for storefront in the last 6 hours (deploys, configuration, scaling, infrastructure)?", "service": "storefront", "window": {"lookback_minutes": 360}}),
    ("change", "collect_changes", {"hypothesis_id": "H2", "question": "Were there any worker task stops, out-of-memory kills or scaling changes in the last 2 hours?", "service": "worker", "window": {"lookback_minutes": 120}}),
    ("change", "gather_evidence", {"hypothesis_id": "H3", "question": "What is the state and recent history of alarm sre2-dev-tenant-a-storefront-error-rate, and which runbook applies to storefront errors for a single tenant?", "window": {"lookback_minutes": 120}}),
]
EV = lambda *xs: [{"evidence_id": f"E{i + 1}", "tool": t, "observation": o, "supports": "supports", "strength": 3} for i, (t, o) in enumerate(xs)]
proposals = [
    {"conclusion": {"hypothesis_id": "H1", "category": "bad_deploy", "service": "storefront", "statement": "A storefront deploy added about 1.2 s to the checkout path"},
     "evidence": EV(("metrics", "storefront checkout p99 rose from 95 ms to 1450 ms at 10:14 for this tenant; inventory p99 flat"), ("changes", "deploy of storefront sre2-dev-storefront:3 to sre2-dev-storefront:4 at 10:12"))},
    {"conclusion": {"hypothesis_id": "H1", "category": "bad_config", "service": "storefront", "statement": "The tenant checkout_timeout_ms was set to 5"},
     "evidence": EV(("changes", "checkout_timeout_ms changed from 2000 to 5 for this tenant at 06:13"), ("logs", "62 CheckoutTimeout errors citing checkout_timeout_ms=5 after 06:14"))},
    {"conclusion": {"hypothesis_id": "H1", "category": "queue_backlog", "service": "worker", "statement": "The orders worker was scaled to zero and stopped consuming"},
     "evidence": EV(("changes", "worker desired count set to 0 at 07:44"), ("metrics", "oldest message age rose linearly to 420 s; storefront healthy"))},
]
for p in proposals:
    cases.append(("proposal", "propose_fix", p))

for agent, task, payload in cases:
    inv, body = a2a(agent, task, payload, tools=6 if agent == "telemetry" else 5)
    r, secs = invoke(agents[f"{agent[0].upper() + agent[1:]}RuntimeArn"], body, tok, inv)
    try:
        out = r.json()
    except ValueError:
        out = {"_raw": r.text[:300]}
    status = out.get("status")
    d = {"ok": "a2a_response", "abstained": "a2a_abstention", "error": "a2a_error"}.get(status)
    errs = schema_errors("a2a-envelope.schema.json", d, out) if d else ["no status"]
    if status == "ok" and agent != "proposal":
        for ev in out["result"]["evidence"]:
            errs += schema_errors("investigation.schema.json", "evidence", ev)
    if status == "ok" and agent == "proposal":
        errs += schema_errors("investigation.schema.json", "proposal", out["result"]["proposal"])
    u = out.get("usage") or {}
    total["in"] += u.get("input_tokens", 0)
    total["out"] += u.get("output_tokens", 0)
    if status == "ok":
        summary = (f"{len(out['result'].get('evidence', []))} evidence, rejected {out['result'].get('rejected_submissions', 0)}, first: "
                   + (out["result"]["evidence"][0]["observation"][:110] if out["result"].get("evidence") else out["result"]["proposal"]["title"][:110]))
    else:
        summary = json.dumps(out.get("error") or {"reason": out.get("reason"), "missing": (out.get("missing_evidence") or [])[:1]})[:160]
    rec(f"{agent} {payload.get('hypothesis_id', '')} {task}: {status}, schema-valid, within budget",
        r.status_code == 200 and status in ("ok", "abstained") and not errs and u.get("tool_calls", 0) <= (6 if agent == "telemetry" else 5),
        f"{secs:.1f}s tools={u.get('tool_calls')} tokens={u.get('input_tokens')}/{u.get('output_tokens')} {summary} {errs[:1] if errs else ''}")
cost = total["in"] * PRICE_IN + total["out"] * PRICE_OUT
print(f"\ntokens in {total['in']} out {total['out']}  estimated model cost ${cost:.3f}")
print(f"{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
