"""Shared runtime for the SRE v2 agents (agent-system.md, security/03 section 3).

identity   claims of the caller token forwarded by AgentCore (already validated by the runtime's JWT authorizer)
envelope   A2A request validation and response builders (contracts/a2a-envelope.schema.json)
Budget     tokens, tool calls and deadline; checked before every model and tool call
Bedrock    Converse with the pinned guardrail, usage accounting, bounded retries
Gateway    MCP client for the tool gateway; agent and investigation headers for audit
agent token  the agent's own Gateway token for the verified tenant, from AgentCore Identity (D29)
tenant session  STS credentials tagged with the verified tenant (checkpoints are IAM tenant-scoped, D24)
"""
import base64
import json
import os
import random
import re
import time
import uuid

ENV = os.environ.get("SRE2_ENV", "dev")
REGION = os.environ.get("AWS_REGION", "us-east-1")
AGENT = os.environ.get("AGENT_NAME", "unknown")
AGENT_VERSION = os.environ.get("AGENT_VERSION", "0.0.0")
RELEASE_DIGEST = os.environ.get("RELEASE_DIGEST", "dev")
KNOWN_TENANTS = set(filter(None, os.environ.get("KNOWN_TENANTS", "tenant-a,tenant-b,tenant-c,eval").split(",")))
INV_RE = re.compile(r"^inv-[0-9a-z]{8,32}$")
_clients = {}


class AgentError(Exception):
    def __init__(self, code, message, retryable=False, details=None):
        super().__init__(message)
        self.code, self.message, self.retryable, self.details = code, message[:300], retryable, details or {}


def client(name, session=None):
    key = (name, id(session))
    if key not in _clients:
        import boto3
        from botocore.config import Config
        cfg = Config(retries={"max_attempts": 3, "mode": "standard"}, read_timeout=120, connect_timeout=5)
        _clients[key] = (session or boto3).client(name, region_name=REGION, config=cfg)
    return _clients[key]


def log(event, **fields):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "agent": AGENT, "agent_version": AGENT_VERSION,
                      "event": event, **{k: v for k, v in fields.items() if v is not None}}, default=str), flush=True)


# ---------------- identity ----------------
def claims_from_headers(headers):
    auth = headers.get("authorization") or ""
    if not auth.lower().startswith("bearer "):
        raise AgentError("policy_denied", "no caller token")
    try:
        p = auth.split(" ", 1)[1].split(".")[1]
        p += "=" * (-len(p) % 4)
        claims = json.loads(base64.urlsafe_b64decode(p))
    except Exception:
        raise AgentError("policy_denied", "caller token unreadable")
    if claims.get("tenant_id") not in KNOWN_TENANTS:
        raise AgentError("policy_denied", "caller has no verified tenant")
    return claims


# ---------------- per-agent Gateway token (D29) ----------------
CRED_PROVIDER_PREFIX = os.environ.get("CRED_PROVIDER_PREFIX", f"sre2-{ENV}-")
AGENT_SCOPES = {"telemetry": ["sre-api/tool:read-metrics", "sre-api/tool:read-logs", "sre-api/tool:read-traces"],
                "change": ["sre-api/tool:read-changes", "sre-api/tool:read-runbooks"]}
_tokens = {}
def _jwt_claims(tok):
    p = tok.split(".")[1]
    p += "=" * (-len(p) % 4)
    return json.loads(base64.urlsafe_b64decode(p))
def agent_token(headers, tenant):
    """Token of this agent's Cognito client for `tenant`, obtained through the runtime's workload identity.
    The client secret never enters this process. The returned claims must match the agent and tenant (fail closed)."""
    if AGENT not in AGENT_SCOPES:
        raise AgentError("policy_denied", "this agent has no tool identity")
    cached = _tokens.get(tenant)
    if cached and cached[1] - 60 > time.time():
        return cached[0]
    wat = headers.get("workloadaccesstoken") or headers.get("x-amz-bedrock-agentcore-identity-wat")
    if not wat:
        raise AgentError("policy_denied", "no workload access token")
    try:
        r = client("bedrock-agentcore").get_resource_oauth2_token(workloadIdentityToken=wat, resourceCredentialProviderName=f"{CRED_PROVIDER_PREFIX}{AGENT}-{tenant}",
                                                                   scopes=AGENT_SCOPES[AGENT], oauth2Flow="M2M")
        tok = r["accessToken"]
        c = _jwt_claims(tok)
    except AgentError:
        raise
    except Exception as e:
        log("agent_token_failed", tenant=tenant, error=type(e).__name__)
        raise AgentError("tool_error", "agent identity unavailable", retryable=True)
    if c.get("tenant_id") != tenant or c.get("agent") != AGENT:
        log("agent_token_mismatch", tenant=tenant, got_tenant=c.get("tenant_id"), got_agent=c.get("agent"))
        raise AgentError("policy_denied", "agent token does not match the tenant")
    _tokens[tenant] = (tok, float(c.get("exp", time.time() + 300)))
    return tok
# ---------------- envelope ----------------
def check_request(req, expected_task):
    req_fields = ("schema_version", "message_id", "investigation_id", "from_agent", "to_agent", "task", "deadline_ms", "budget", "payload", "traceparent")
    if not isinstance(req, dict) or any(k not in req for k in req_fields):
        raise AgentError("invalid_payload", "request is not an A2A request")
    if req["to_agent"] != AGENT:
        raise AgentError("invalid_payload", f"request addressed to {req['to_agent']}, not {AGENT}")
    if req["task"] not in expected_task:
        raise AgentError("invalid_payload", f"task {req['task']} is out of scope for {AGENT}", details={"out_of_scope": True})
    if not INV_RE.match(str(req["investigation_id"])):
        raise AgentError("schema_violation", "investigation_id is invalid")
    b = req["budget"]
    if not isinstance(b, dict) or not all(isinstance(b.get(k), int) and b[k] >= 0 for k in ("tokens_remaining", "tool_calls_remaining")):
        raise AgentError("schema_violation", "budget is invalid")
    if not isinstance(req["deadline_ms"], int) or not 1000 <= req["deadline_ms"] <= 600000:
        raise AgentError("schema_violation", "deadline_ms must be between 1000 and 600000")
    if "tenant_id" in json.dumps(req["payload"]):
        raise AgentError("schema_violation", "payload must not carry a tenant field")
    return req


def _base(req, status):
    return {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "in_reply_to": req.get("message_id", "unknown"), "status": status}


def response(req, result, confidence, usage):
    return {**_base(req, "ok"), "result": result, "confidence": round(max(0.0, min(1.0, float(confidence))), 2), "usage": usage.as_dict()}


def abstention(req, reason, missing, usage, leading=None):
    out = {**_base(req, "abstained"), "reason": reason, "missing_evidence": [m[:300] for m in missing][:10] or ["no usable evidence"], "usage": usage.as_dict()}
    if leading:
        out["leading_hypothesis_ids"] = leading
    return out


def error(req, e, usage):
    return {**_base(req or {}, "error"), "error": {"code": e.code, "message": e.message, "retryable": e.retryable, "details": e.details}, "usage": usage.as_dict()}


# ---------------- budget ----------------
class Budget:
    def __init__(self, tokens, tool_calls, deadline_ms, agent_tool_cap):
        self.tokens_left = tokens
        self.tool_calls_left = min(tool_calls, agent_tool_cap)
        self.deadline = time.time() + deadline_ms / 1000.0
        self.input_tokens = self.output_tokens = self.tool_calls = 0
        self.started = time.time()

    def remaining_s(self):
        return self.deadline - time.time()

    def need(self, what):
        if self.remaining_s() <= 2:
            raise AgentError("timeout", "deadline reached", retryable=False)
        if what == "model" and self.tokens_left <= 0:
            raise AgentError("budget_exceeded", "token budget exhausted")
        if what == "tool" and self.tool_calls_left <= 0:
            raise AgentError("budget_exceeded", "tool call budget exhausted")

    def spend_tokens(self, usage):
        i, o = int(usage.get("inputTokens", 0)), int(usage.get("outputTokens", 0))
        self.input_tokens += i
        self.output_tokens += o
        self.tokens_left -= i + o

    def spend_usage(self, u):
        """Add usage reported by a downstream agent (A2A usage object)."""
        u = u or {}
        i, o, t = int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), int(u.get("tool_calls", 0))
        self.input_tokens += i
        self.output_tokens += o
        self.tokens_left -= i + o
        self.tool_calls += t
        self.tool_calls_left -= t
    def spend_tool(self):
        self.tool_calls += 1
        self.tool_calls_left -= 1

    def as_dict(self):
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens, "tool_calls": self.tool_calls,
                "latency_ms": int((time.time() - self.started) * 1000)}


# ---------------- Bedrock ----------------
class Bedrock:
    def __init__(self, model_id, guardrail_id=None, guardrail_version=None):
        self.model_id, self.gid, self.gver = model_id, guardrail_id or os.environ.get("GUARDRAIL_ID"), guardrail_version or os.environ.get("GUARDRAIL_VERSION")

    def converse(self, budget, system, messages, tools=None, tool_choice=None, max_tokens=1500, temperature=0.0):
        budget.need("model")
        kw = {"modelId": self.model_id, "system": [{"text": system}], "messages": messages,
              "inferenceConfig": {"maxTokens": max_tokens, "temperature": temperature}}
        if tools:
            kw["toolConfig"] = {"tools": tools}
            if tool_choice:
                kw["toolConfig"]["toolChoice"] = tool_choice
        if self.gid:
            kw["guardrailConfig"] = {"guardrailIdentifier": self.gid, "guardrailVersion": self.gver, "trace": "enabled"}
        for attempt in range(6):
            try:
                r = client("bedrock-runtime").converse(**kw)
                break
            except Exception as e:
                name = type(e).__name__
                throttled = "Throttling" in name or "Throttling" in str(e)
                if attempt < 5 and (throttled or any(x in name or x in str(e) for x in ("ServiceUnavailable", "ModelNotReady", "InternalServer"))):
                    wait = min(20, 3 * 2 ** attempt) if throttled else min(8, 1.5 * 2 ** attempt)   # requests-per-minute quota
                    if budget.remaining_s() < wait + 10:
                        raise AgentError("timeout", "model throttled and the deadline is near", retryable=True)
                    time.sleep(wait + random.random())
                    continue
                raise AgentError("internal", f"model call failed: {name}", retryable=True)
        budget.spend_tokens(r.get("usage", {}))
        if r.get("stopReason") == "guardrail_intervened":
            raise AgentError("guardrail_blocked", "the guardrail blocked the model exchange")
        return r


# ---------------- Gateway (MCP over HTTPS) ----------------
class Gateway:
    def __init__(self, url, token, investigation_id):
        self.url, self.token, self.inv = url, token, investigation_id
        self._tools = None
        self.i = 0

    def _rpc(self, method, params, timeout=60):
        import requests
        self.i += 1
        h = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
             "X-Sre2-Agent": AGENT, "X-Sre2-Investigation": self.inv}
        r = requests.post(self.url, headers=h, json={"jsonrpc": "2.0", "id": self.i, "method": method, "params": params}, timeout=timeout)
        if r.status_code != 200:
            raise AgentError("tool_error", f"gateway returned HTTP {r.status_code}", retryable=r.status_code >= 500)
        if "text/event-stream" in r.headers.get("content-type", ""):
            data = [l[5:].strip() for l in r.text.splitlines() if l.startswith("data:")]
            return json.loads(data[-1]) if data else {}
        return r.json()

    def tools(self):
        if self._tools is None:
            res = self._rpc("tools/list", {})
            self._tools = (res.get("result") or {}).get("tools", [])
        return self._tools

    def call(self, name, args, budget):
        budget.need("tool")
        budget.spend_tool()
        res = self._rpc("tools/call", {"name": name, "arguments": args}, timeout=max(5, min(60, budget.remaining_s() - 1)))
        if res.get("error"):
            msg = str(res["error"].get("message", ""))
            return {"error": {"code": "forbidden" if "policy" in msg.lower() else "upstream_error", "message": msg[:200], "retryable": False}}
        content = ((res.get("result") or {}).get("content") or [{}])[0].get("text", "")
        try:
            return json.loads(content)
        except ValueError:
            return {"error": {"code": "upstream_error", "message": "unreadable tool result", "retryable": False}}


# ---------------- tenant-scoped session ----------------
_tenant_sessions = {}


def tenant_session(tenant, investigation_id, role_env="TENANT_STATE_ROLE_ARN"):
    """STS session tagged with the verified tenant. TENANT_STATE_ROLE_ARN: checkpoints (every agent);
    TENANT_RECORD_ROLE_ARN: investigation record and revocation flag (supervisor only)."""
    role = os.environ.get(role_env)
    if not role:
        return None
    s = _tenant_sessions.get((tenant, role))
    if s and s[1] - time.time() > 120:
        return s[0]
    import boto3
    c = client("sts").assume_role(RoleArn=role, RoleSessionName=f"{AGENT}-{tenant}-{investigation_id}"[:64], DurationSeconds=900,
                                  Tags=[{"Key": "tenant", "Value": tenant}])["Credentials"]
    sess = boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"], aws_session_token=c["SessionToken"], region_name=REGION)
    _tenant_sessions[(tenant, role)] = (sess, c["Expiration"].timestamp())
    return sess


def checkpointer(tenant, investigation_id):
    table = os.environ.get("CHECKPOINT_TABLE")
    if not table:
        return None
    from langgraph_checkpoint_aws import DynamoDBSaver
    return DynamoDBSaver(table_name=table, session=tenant_session(tenant, investigation_id), ttl_seconds=7 * 86400)


def thread_id(tenant, investigation_id, message_id):
    # tenant first: the checkpoint keys become CHECKPOINT_<tenant>:... which IAM scopes by leading key
    return f"{tenant}:{investigation_id}:{AGENT}:{message_id}"


# ---------------- tracing helpers ----------------
def span(name, **attrs):
    try:
        from opentelemetry import trace
        s = trace.get_tracer("sre2.agents").start_as_current_span(name)
    except Exception:
        from contextlib import nullcontext
        return nullcontext()
    class _Wrap:
        def __enter__(self_inner):
            self_inner.sp = s.__enter__()
            for k, v in {"agent.name": AGENT, "agent.version": AGENT_VERSION, "release.digest": RELEASE_DIGEST, **attrs}.items():
                if v is not None:
                    self_inner.sp.set_attribute(k, v)
            return self_inner.sp
        def __exit__(self_inner, *a):
            return s.__exit__(*a)
    return _Wrap()
