"""A2A client: call another agent runtime over HTTPS with the caller's token (contracts/a2a-envelope.schema.json).
Target runtime ARNs come from the runtime's environment (privileged configuration set by CloudFormation),
never from model output or message content (agent-system.md section 8)."""
import json
import os
import urllib.parse
import uuid
from . import core

RUNTIME_ENV = {"investigator": "INVESTIGATOR_RUNTIME_ARN", "telemetry": "TELEMETRY_RUNTIME_ARN",
               "change": "CHANGE_RUNTIME_ARN", "proposal": "PROPOSAL_RUNTIME_ARN"}
STATUSES = ("ok", "abstained", "error")


_session = {}


def session():
    """HTTP session with TCP keepalive. Calls between runtimes pass through the AgentCore interface endpoint, and
    PrivateLink drops TCP connections idle for 350 seconds; an investigation can run longer than that with no bytes
    flowing until the reply (D31)."""
    if "s" not in _session:
        import socket
        import requests
        from requests.adapters import HTTPAdapter
        from urllib3.connection import HTTPConnection
        opts = HTTPConnection.default_socket_options + [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
        for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPINTVL", 30), ("TCP_KEEPCNT", 5)):
            if hasattr(socket, name):
                opts.append((socket.IPPROTO_TCP, getattr(socket, name), value))

        class KeepAlive(HTTPAdapter):
            def init_poolmanager(self, *a, **kw):
                kw["socket_options"] = opts
                return super().init_poolmanager(*a, **kw)
        s = requests.Session()
        s.mount("https://", KeepAlive(pool_connections=4, pool_maxsize=8))
        _session["s"] = s
    return _session["s"]


def request(to, task, payload, investigation_id, deadline_ms, tokens, tool_calls, traceparent=None):
    if "tenant_id" in json.dumps(payload):
        raise core.AgentError("schema_violation", "payload must not carry a tenant field")
    return {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": investigation_id, "from_agent": core.AGENT,
            "to_agent": to, "task": task, "deadline_ms": int(max(1000, min(600000, deadline_ms))),
            "budget": {"tokens_remaining": int(max(0, tokens)), "tool_calls_remaining": int(max(0, tool_calls))}, "payload": payload,
            "traceparent": traceparent or ("00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01")}


def call(to, body, caller_token, timeout_s):
    """POST the A2A request to the target runtime. Returns the parsed A2A reply; transport failures become an error reply."""
    arn = os.environ.get(RUNTIME_ENV.get(to, ""), "")
    if not arn.startswith("arn:aws:bedrock-agentcore:"):
        raise core.AgentError("internal", f"no runtime configured for {to}")
    url = f"https://bedrock-agentcore.{core.REGION}.amazonaws.com/runtimes/{urllib.parse.quote(arn, safe='')}/invocations?qualifier=DEFAULT"
    inv = body["investigation_id"]
    h = {"Authorization": f"Bearer {caller_token}", "Content-Type": "application/json", "X-Sre2-Investigation": inv,
         "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{inv}-{to}-{uuid.uuid4().hex}"}
    try:
        r = session().post(url, headers=h, json=body, timeout=(10, timeout_s))
    except Exception as e:
        core.log("a2a_transport_error", to=to, investigation_id=inv, error=type(e).__name__)
        return _err(body, "timeout" if "Timeout" in type(e).__name__ else "internal", f"{to} unreachable")
    if r.status_code != 200:
        core.log("a2a_http_error", to=to, investigation_id=inv, http=r.status_code, body=r.text[:200])
        return _err(body, "internal", f"{to} returned HTTP {r.status_code}")
    try:
        out = r.json()
    except ValueError:
        return _err(body, "schema_violation", f"{to} reply is not JSON")
    if not isinstance(out, dict) or out.get("status") not in STATUSES or out.get("in_reply_to") != body["message_id"]:
        return _err(body, "schema_violation", f"{to} reply is not an A2A reply to this request")
    return out


def _err(body, code, message):
    return {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "in_reply_to": body["message_id"], "status": "error",
            "error": {"code": code, "message": message, "retryable": code in ("timeout", "internal"), "details": {}}, "usage": {}}
