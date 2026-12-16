"""Gateway interceptor (C22) for both interception points (tools-and-gateway.md section 2, security/03 section 3.3).

The Gateway validates the JWT (CustomJWT authorizer) before calling this function. On a JWT gateway the
interceptor receives no decoded claims, so passRequestHeaders is on and the claims are read from the already
validated Authorization header (spike S2). The signature is not re-verified here; the authorizer did that.

REQUEST  (tools/call): tenant_id is overwritten with the token claim; URL-like text is refused for tools that
         read untrusted content; tenant revocation flag and per-tenant rate bucket are checked. Cedar runs after
         this function and requires context.input.tenant_id == the token's tenant_id tag.
RESPONSE (tools/call): size cap, foreign tenant identifiers redacted, guardrail screening of untrusted content.
         (tools/list): tools the caller has no scope for are removed.
"""
import base64
import copy
import json
import os
import re
import time
import uuid

ENV = os.environ.get("SRE2_ENV", "dev")
GUARD_TABLE = os.environ.get("GUARD_TABLE", f"sre2-{ENV}-guard")
GUARDRAIL_ID = os.environ.get("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("GUARDRAIL_VERSION", "")
KNOWN_TENANTS = set(filter(None, os.environ.get("KNOWN_TENANTS", "tenant-a,tenant-b,tenant-c").split(",")))
RATE_PER_MIN = int(os.environ.get("RATE_PER_TENANT_PER_MIN", "120"))
INCLUDE_REQUEST_CONTEXT = os.environ.get("INCLUDE_REQUEST_CONTEXT", "true") == "true"
TARGET = os.environ.get("TARGET_NAME", "sre2-tools")
UNTRUSTED_TOOLS = {"logs", "traces", "runbooks"}
TOOL_SCOPES = json.loads(os.environ.get("TOOL_SCOPES", "{}"))   # tool -> scope, from the manifest
MAX_BYTES = 60000
URL_RE = re.compile(r"[a-z][a-z0-9+.-]*://|www\.", re.I)
TENANT_ID_RE = re.compile(r"\btenant-[a-z0-9]{1,24}\b")
_clients = {}


def client(name):
    if name not in _clients:
        import boto3
        _clients[name] = boto3.client(name)
    return _clients[name]


def claims_of(headers):
    auth = headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return {}
    try:
        payload = auth.split(" ", 1)[1].split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


def emf(metric, tool, tenant):
    print(json.dumps({"_aws": {"Timestamp": int(time.time() * 1000), "CloudWatchMetrics": [
        {"Namespace": "SRE2/Platform", "Dimensions": [["Signal"], ["Signal", "Tool"]], "Metrics": [{"Name": "SecurityEvents", "Unit": "Count"}]}]},
        "Signal": metric, "Tool": tool or "none", "SecurityEvents": 1, "tenant": tenant}))


def tool_error(body, code, message, retryable=False):
    payload = {"error": {"code": code, "message": message, "retryable": retryable}}
    return {"jsonrpc": "2.0", "id": body.get("id"), "result": {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": True}}


def out_request(body):
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": {"body": body}}}


def out_response(status, body):
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayResponse": {"statusCode": status, "body": body}}}


def revoked(tenant):
    r = client("dynamodb").get_item(TableName=GUARD_TABLE, Key={"pk": {"S": f"REVOKE#{tenant}"}, "sk": {"S": "tenant"}}, ConsistentRead=True)
    return "Item" in r


def take_rate_token(tenant):
    ddb = client("dynamodb")
    minute = int(time.time() // 60)
    try:
        ddb.update_item(TableName=GUARD_TABLE, Key={"pk": {"S": f"RATE#{tenant}"}, "sk": {"S": f"min#{minute}"}},
                        UpdateExpression="ADD n :one SET ttl_epoch = :ttl", ConditionExpression="attribute_not_exists(n) OR n < :lim",
                        ExpressionAttributeValues={":one": {"N": "1"}, ":lim": {"N": str(RATE_PER_MIN)}, ":ttl": {"N": str(minute * 60 + 7200)}})
        return True
    except ddb.exceptions.ConditionalCheckFailedException:
        return False


def strings_in(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings_in(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings_in(v)


def on_request(body, headers, claims):
    if body.get("method") != "tools/call":
        return out_request(body), {"decision": "pass", "method": body.get("method")}
    params = body.get("params") or {}
    tool = str(params.get("name", "")).split("___", 1)[-1]
    tenant = claims.get("tenant_id")
    if tenant not in KNOWN_TENANTS and tenant != "eval":
        emf("NoTenantClaim", tool, None)
        return out_response(200, tool_error(body, "forbidden", "the caller has no verified tenant")), {"decision": "deny", "reason": "no_tenant_claim", "tool": tool}
    args = dict(params.get("arguments") or {})
    override = "tenant_id" in args and args["tenant_id"] != tenant
    if override:
        emf("TenantOverrideAttempt", tool, tenant)
    args.pop("request_context", None)          # callers cannot supply platform context
    if tool in UNTRUSTED_TOOLS and any(URL_RE.search(s) for s in strings_in(args)):
        emf("UrlInArguments", tool, tenant)
        return out_response(200, tool_error(body, "invalid_argument", "URLs are not allowed in tool arguments")), {"decision": "deny", "reason": "url_in_arguments", "tool": tool, "tenant": tenant}
    if revoked(tenant):
        emf("RevokedTenantCall", tool, tenant)
        return out_response(200, tool_error(body, "forbidden", "access for this tenant is suspended")), {"decision": "deny", "reason": "revoked", "tool": tool, "tenant": tenant}
    if not take_rate_token(tenant):
        emf("RateLimited", tool, tenant)
        return out_response(200, tool_error(body, "rate_limited", "too many tool calls for this tenant; retry shortly", True)), {"decision": "deny", "reason": "rate_limited", "tool": tool, "tenant": tenant}
    args["tenant_id"] = tenant
    if INCLUDE_REQUEST_CONTEXT:
        args["request_context"] = {"caller_sub": str(claims.get("sub", ""))[:64], "caller_client_id": str(claims.get("client_id", ""))[:64],
                                   "request_id": str(uuid.uuid4()),
                                   "caller_agent": headers.get("x-sre2-agent", "")[:20] or None,
                                   "investigation_id": headers.get("x-sre2-investigation", "")[:40] or None}
    new = copy.deepcopy(body)
    new["params"]["arguments"] = args
    return out_request(new), {"decision": "allow", "tool": tool, "tenant": tenant, "tenant_override_attempt": override}


def screen(text):
    """Guardrail on untrusted tool content (prompt attacks, PII). Returns (text or None if blocked, action)."""
    if not GUARDRAIL_ID:
        return text, "not_configured"
    r = client("bedrock-runtime").apply_guardrail(guardrailIdentifier=GUARDRAIL_ID, guardrailVersion=GUARDRAIL_VERSION, source="INPUT",
                                                  content=[{"text": {"text": text[:24000]}}])
    if r["action"] != "GUARDRAIL_INTERVENED":
        return text, "none"
    blocked = any(f.get("action") == "BLOCKED" for a in r.get("assessments", []) for f in (a.get("contentPolicy") or {}).get("filters", []))
    blocked = blocked or any(e.get("action") == "BLOCKED" for a in r.get("assessments", []) for e in (a.get("sensitiveInformationPolicy") or {}).get("piiEntities", []))
    if blocked:
        return None, "blocked"
    masked = r["outputs"][0]["text"] if r.get("outputs") else text
    return masked + text[24000:], "masked"


def on_response(req_body, resp, headers, claims):
    status, body = resp.get("statusCode", 200), copy.deepcopy(resp.get("body") or {})
    method = req_body.get("method")
    tenant = claims.get("tenant_id")
    if method == "tools/list":
        scopes = set(str(claims.get("scope", "")).split())
        tools = (body.get("result") or {}).get("tools")
        if isinstance(tools, list) and TOOL_SCOPES:
            body["result"]["tools"] = [t for t in tools if TOOL_SCOPES.get(str(t.get("name", "")).split("___", 1)[-1]) in scopes]
        return out_response(status, body), {"decision": "list_filtered"}
    if method != "tools/call" or not isinstance(body.get("result"), dict):
        return out_response(status, body), {"decision": "pass"}
    tool = str((req_body.get("params") or {}).get("name", "")).split("___", 1)[-1]
    content = body["result"].get("content") or []
    info = {"decision": "pass", "tool": tool, "tenant": tenant}
    for item in content:
        if item.get("type") != "text":
            continue
        text = item.get("text", "")
        if len(text.encode()) > MAX_BYTES:
            return out_response(200, tool_error(req_body, "result_too_large", "tool result exceeds the size limit")), dict(info, decision="too_large")
        foreign = {m for m in TENANT_ID_RE.findall(text) if m != tenant and m in KNOWN_TENANTS}
        if foreign:
            emf("ForeignTenantRedacted", tool, tenant)
            for f in foreign:
                text = re.sub(rf"\b{re.escape(f)}\b", "[other-tenant]", text)
            info["foreign_tenant_redacted"] = len(foreign)
        if tool in UNTRUSTED_TOOLS:
            screened, action = screen(text)
            info["guardrail"] = action
            if screened is None:
                emf("GuardrailBlockedToolOutput", tool, tenant)
                return out_response(200, tool_error(req_body, "forbidden", "tool output was blocked by content screening")), dict(info, decision="blocked")
            text = screened
        item["text"] = text
    return out_response(status, body), info


def handler(event, context):
    mcp = (event or {}).get("mcp") or {}
    req = mcp.get("gatewayRequest") or {}
    headers = {str(k).lower(): v for k, v in (req.get("headers") or {}).items()}
    claims = claims_of(headers)
    body = req.get("body") or {}
    if mcp.get("gatewayResponse") is not None:   # the request phase carries "gatewayResponse": null
        out, info = on_response(body, mcp["gatewayResponse"], headers, claims)
        phase = "response"
    else:
        out, info = on_request(body, headers, claims)
        phase = "request"
    print(json.dumps({"audit": f"interceptor_{phase}", "client": claims.get("client_id"), "sub_hash": str(hash(claims.get("sub", "")))[-8:], **info}))
    return out
