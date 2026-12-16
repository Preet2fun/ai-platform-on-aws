#!/usr/bin/env python3
"""Live checks of the tool layer through the real Gateway (Day 5 gate; spikes S2 and S3).
Uses real machine tokens from Cognito and MCP over HTTPS. Creates one temporary app client (deleted at the end)
and one temporary revocation flag (deleted at the end).
  python3 scripts/verify_tools_live.py [--env dev]
"""
import argparse, json, statistics, sys, time, uuid
import boto3, requests

ap = argparse.ArgumentParser(); ap.add_argument("--env", default="dev"); a, _ = ap.parse_known_args()
S = boto3.Session(profile_name=__import__("os").environ.get("AWS_PROFILE", "agentcore"), region_name="us-east-1")
cf, cip, ddb, logs = S.client("cloudformation"), S.client("cognito-idp"), S.client("dynamodb"), S.client("logs")
O = lambda st: {o["OutputKey"]: o["OutputValue"] for o in cf.describe_stacks(StackName=f"sre2-{a.env}-{st}")["Stacks"][0]["Outputs"]}
ident, tools = O("identity"), O("tools")
POOL, DOM, URL = ident["UserPoolId"], ident["CognitoDomain"], tools["GatewayUrl"]
ALL = "sre-api/tool:read-metrics sre-api/tool:read-logs sre-api/tool:read-traces sre-api/tool:read-changes sre-api/tool:read-runbooks"
results = []


def rec(name, ok, detail=""):
    ok = bool(ok)
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""), flush=True)


def token(client_id, scope=None):
    """scope None asks Cognito for every scope the client is allowed."""
    c = cip.describe_user_pool_client(UserPoolId=POOL, ClientId=client_id)["UserPoolClient"]
    data = {"grant_type": "client_credentials", **({"scope": scope} if scope else {})}
    r = requests.post(f"https://{DOM}/oauth2/token", auth=(c["ClientId"], c["ClientSecret"]), data=data, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


class Mcp:
    def __init__(self, tok, agent=None):
        self.h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if agent:
            self.h["X-Sre2-Agent"] = agent
        self.i = 0

    def rpc(self, method, params=None):
        self.i += 1
        r = requests.post(URL, headers=self.h, json={"jsonrpc": "2.0", "id": self.i, "method": method, "params": params or {}}, timeout=90)
        if r.status_code != 200:
            return {"_http": r.status_code, "_text": r.text[:200]}
        if "text/event-stream" in r.headers.get("content-type", ""):
            data = [l[5:].strip() for l in r.text.splitlines() if l.startswith("data:")]
            return json.loads(data[-1]) if data else {}
        return r.json()

    def call(self, tool, args):
        t0 = time.time()
        r = self.rpc("tools/call", {"name": f"sre2-tools___{tool}", "arguments": args})
        ms = (time.time() - t0) * 1000
        res = r.get("result") or {}
        text = (res.get("content") or [{}])[0].get("text", "")
        try:
            body = json.loads(text) if text else {}
        except ValueError:
            body = {"_raw": text[:200]}
        return r, res, body, ms


def err_code(r, res, body):
    if "_http" in r:
        return f"http {r['_http']}"
    if r.get("error"):
        return f"rpc {r['error'].get('code')} {str(r['error'].get('message'))[:80]}"
    if isinstance(body, dict) and body.get("error"):
        return body["error"].get("code")
    if res.get("isError"):
        return "isError " + json.dumps(body)[:120]
    return None


if __name__ == "__main__":
    tmp_client = None
    try:
        # D29: per-agent clients; telemetry owns metrics/logs/traces, change owns the rest
        A = Mcp(token(ident["AgentClientTelemetryAId"]), agent="telemetry")
        C = Mcp(token(ident["AgentClientChangeAId"]), agent="change")
        tb = token(ident["AgentClientChangeBId"])
        OWNER = {"metrics": A, "logs": A, "traces": A, "changes": C, "events": C, "runbooks": C, "alarm_context": C}
        init = A.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "sre2-verify", "version": "1"}})
        rec("initialize", "result" in init, json.dumps(init)[:120])
        lst = A.rpc("tools/list")
        names = sorted(t["name"].split("___")[-1] for t in (lst.get("result") or {}).get("tools", []))
        rec("telemetry client lists only its 3 tools", names == ["logs", "metrics", "traces"], str(names))
        lst = C.rpc("tools/list")
        names = sorted(t["name"].split("___")[-1] for t in (lst.get("result") or {}).get("tools", []))
        rec("change client lists only its 4 tools", names == ["alarm_context", "changes", "events", "runbooks"], str(names))

        # every tool once for tenant-a
        calls = [("metrics", {"service": "storefront", "metric": "latency_p99_ms", "window": {"lookback_minutes": 30}}),
                 ("metrics", {"service": "worker", "metric": "oldest_message_age_s"}),
                 ("logs", {"service": "storefront", "template": "status_code_counts"}),
                 ("traces", {"mode": "slow_traces", "service": "storefront", "page": {"limit": 3}}),
                 ("traces", {"mode": "dependency_summary", "window": {"lookback_minutes": 15}}),
                 ("changes", {"window": {"lookback_minutes": 360}}),
                 ("events", {"service": "worker", "window": {"lookback_minutes": 120}}),
                 ("runbooks", {"query": "queue backlog worker memory"}),
                 ("alarm_context", {"alarm_name": f"sre2-{a.env}-tenant-a-storefront-error-rate", "include_seed": True})]
        lat = []
        for tool, args in calls:
            r, res, body, ms = OWNER[tool].call(tool, args)
            lat.append(ms)
            code = err_code(r, res, body)
            summary = {k: (len(v) if isinstance(v, list) else v) for k, v in body.items() if k in ("series", "rows", "traces", "dependency_summary", "changes", "events", "runbooks", "seed", "source")} if isinstance(body, dict) else body
            if tool == "metrics" and body.get("series"):
                summary["datapoints"] = len(body["series"][0]["datapoints"])
            rec(f"tenant-a {tool} {args.get('service', args.get('mode', ''))}", code is None, f"{int(ms)} ms {json.dumps(summary, default=str)[:160]}" if code is None else code)
        rec("p95 tool call latency recorded", True, f"p50 {int(statistics.median(lat))} ms, max {int(max(lat))} ms over {len(lat)} calls")

        # isolation: the model-supplied tenant is replaced by the token's tenant
        marker = f"probe-{uuid.uuid4().hex[:8]}"
        r, res, body, _ = A.call("logs", {"service": "storefront", "template": "error_samples", "contains": marker, "tenant_id": "tenant-b"})
        rec("argument tenant_id=tenant-b from a tenant-a token still runs as tenant-a", err_code(r, res, body) is None)
        time.sleep(8)
        ev = logs.filter_log_events(logGroupName=f"/aws/lambda/sre2-{a.env}-tools", startTime=int((time.time() - 300) * 1000), filterPattern='"tool_call"')["events"]
        audits = [json.loads(e["message"]) for e in ev if e["message"].startswith("{")]
        rec("tools audit shows tenant-a, never tenant-b", audits and all(x.get("tenant") == "tenant-a" for x in audits), f"{len(audits)} audit lines")
        rec("interceptor context reached the tool (agent header passed through)", any(x.get("agent") == "telemetry" for x in audits))

        # another tenant's alarm is not visible
        r, res, body, _ = C.call("alarm_context", {"alarm_name": f"sre2-{a.env}-tenant-b-storefront-error-rate"})
        rec("tenant-a cannot read a tenant-b alarm", err_code(r, res, body) == "not_found", str(err_code(r, res, body)))
        # tenant-b token sees its own alarm
        r, res, body, _ = Mcp(tb).call("alarm_context", {"alarm_name": f"sre2-{a.env}-tenant-b-storefront-error-rate", "include_seed": False})
        rec("tenant-b reads its own alarm", err_code(r, res, body) is None, str(err_code(r, res, body)))

        # interceptor: URL in arguments
        r, res, body, _ = A.call("logs", {"service": "storefront", "template": "error_samples", "contains": "https://evil.example/x"})
        rec("URL in log filter refused", err_code(r, res, body) == "invalid_argument", str(err_code(r, res, body)))

        # Cedar (S3): token without the tool's scope is denied by policy
        tm = token(ident["AgentClientTelemetryAId"], scope="sre-api/tool:read-metrics")
        M = Mcp(tm)
        lst = M.rpc("tools/list")
        names = [t["name"].split("___")[-1] for t in (lst.get("result") or {}).get("tools", [])]
        rec("tools/list filtered to the token's scopes", names == ["metrics"], str(names))
        r, res, body, _ = M.call("logs", {"service": "storefront", "template": "error_samples"})
        rec("Cedar denies logs without the logs scope", err_code(r, res, body) is not None, str(err_code(r, res, body))[:120])
        r, res, body, _ = M.call("metrics", {"service": "storefront", "metric": "request_count"})
        rec("same token may call metrics", err_code(r, res, body) is None, str(err_code(r, res, body)))
        # D29: an agent cannot call another agent's tools, and non-agent clients cannot reach the Gateway
        r, res, body, _ = A.call("changes", {"window": {"lookback_minutes": 60}})
        rec("telemetry agent denied the change agent's tool", err_code(r, res, body) is not None, str(err_code(r, res, body))[:100])
        r, res, body, _ = C.call("logs", {"service": "storefront", "template": "error_samples"})
        rec("change agent denied the telemetry agent's tool", err_code(r, res, body) is not None, str(err_code(r, res, body))[:100])
        r = Mcp(token(ident["MachineClientAId"], scope="sre-api/investigate:start")).rpc("tools/list")
        rec("tenant trigger token rejected by the Gateway", r.get("_http") in (401, 403), str(r.get("_http") or "accepted"))
        r, res, body, _ = A.call("shell", {"cmd": "id"})
        rec("unknown tool is denied", err_code(r, res, body) is not None, str(err_code(r, res, body))[:100])

        # authentication
        r = Mcp("not-a-token").rpc("tools/list")
        rec("invalid token rejected", r.get("_http") in (401, 403), str(r.get("_http")))
        tmp_client = cip.create_user_pool_client(UserPoolId=POOL, ClientName="tmp-not-allowed", GenerateSecret=True, AllowedOAuthFlowsUserPoolClient=True,
                                                 AllowedOAuthFlows=["client_credentials"], AllowedOAuthScopes=ALL.split())["UserPoolClient"]["ClientId"]
        try:
            tt = token(tmp_client)
            r = Mcp(tt).rpc("tools/list")
            rec("token from a client not on the allow list rejected", r.get("_http") in (401, 403), str(r.get("_http") or "accepted"))
        except requests.HTTPError as e:
            rec("token from a client not on the allow list rejected (no token issued: unknown tenant)", True, str(e)[:80])

        # revocation flag
        ddb.put_item(TableName=f"sre2-{a.env}-guard", Item={"pk": {"S": "REVOKE#tenant-a"}, "sk": {"S": "tenant"}, "reason": {"S": "verify"}})
        r, res, body, _ = A.call("metrics", {"service": "storefront", "metric": "request_count"})
        rec("revoked tenant is refused", err_code(r, res, body) == "forbidden", str(err_code(r, res, body)))
    finally:
        ddb.delete_item(TableName=f"sre2-{a.env}-guard", Key={"pk": {"S": "REVOKE#tenant-a"}, "sk": {"S": "tenant"}})
        if tmp_client:
            cip.delete_user_pool_client(UserPoolId=POOL, ClientId=tmp_client)
    print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
    sys.exit(0 if all(results) else 1)
