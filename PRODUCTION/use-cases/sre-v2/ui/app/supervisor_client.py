"""Port to the supervisor runtime (the investigation API delivered by Day 8).
The supervisor speaks the A2A envelope of contracts/a2a-envelope.schema.json: task `start_investigation`, the investigation id chosen by the
caller, the trigger inside the payload, and no tenant field (it derives the tenant from the bearer token it validated). The BFF forwards the
user's access token. One call runs the whole investigation (minutes), so the BFF makes it from a background thread and the browser follows
progress through the investigations table. The supervisor today accepts only `start_investigation`; chat and cancel report `unsupported`
until Day 8 adds those tasks (Settings.supervisor_tasks). Until the runtime ARN is set the port reports `unavailable`; nothing is faked."""
from __future__ import annotations
import hashlib
import urllib.parse
import uuid
import httpx

from .config import Settings


class SupervisorUnavailable(Exception):
    pass


class SupervisorRejected(Exception):
    def __init__(self, status: int):
        super().__init__(f"supervisor returned {status}")
        self.status = status


class SupervisorUnsupported(Exception):
    pass


def runtime_session_id(tenant: str, investigation_id: str) -> str:
    """AgentCore needs a session id of at least 33 characters. Deterministic per tenant and investigation."""
    return "bff-" + hashlib.sha256(f"{tenant}|{investigation_id}".encode()).hexdigest()[:40]


def new_investigation_id() -> str:
    return "inv-" + uuid.uuid4().hex[:16]


def keepalive_options() -> list:
    """TCP keepalive so a connection that carries no bytes for minutes (an investigation runs 2 to 9 minutes before the reply) is not dropped:
    the NAT gateway forgets connections idle for 350 seconds (D31). First probe after 60 seconds, then every 30."""
    import socket
    opts = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    for name, value in (("TCP_KEEPIDLE", 60), ("TCP_KEEPALIVE", 60), ("TCP_KEEPINTVL", 30), ("TCP_KEEPCNT", 5)):
        if hasattr(socket, name):                       # Linux has TCP_KEEPIDLE, macOS has TCP_KEEPALIVE
            opts.append((socket.IPPROTO_TCP, getattr(socket, name), value))
    return opts


class SupervisorClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.http = http or httpx.Client(transport=httpx.HTTPTransport(socket_options=keepalive_options(), retries=0))

    @property
    def url(self) -> str:
        if self.s.supervisor_url:
            return self.s.supervisor_url
        if self.s.supervisor_runtime_arn:
            return f"https://bedrock-agentcore.{self.s.region}.amazonaws.com/runtimes/{urllib.parse.quote(self.s.supervisor_runtime_arn, safe='')}/invocations?qualifier=DEFAULT"
        return ""

    @property
    def configured(self) -> bool:
        return bool(self.url)

    def supports(self, task: str) -> bool:
        return task in self.s.supervisor_tasks

    def _envelope(self, task: str, investigation_id: str, payload: dict) -> dict:
        return {"schema_version": "1.0", "message_id": str(uuid.uuid4()), "investigation_id": investigation_id, "from_agent": "supervisor", "to_agent": "supervisor",
                "task": task, "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0}, "payload": payload,
                "traceparent": "00-" + uuid.uuid4().hex + "-" + uuid.uuid4().hex[:16] + "-01"}

    def _call(self, access_token: str, tenant: str, investigation_id: str, body: dict, timeout: float) -> dict:
        if not self.configured:
            raise SupervisorUnavailable("supervisor runtime not configured")
        try:
            r = self.http.post(self.url, json=body, timeout=httpx.Timeout(timeout, connect=10.0), headers={
                "Authorization": f"Bearer {access_token}", "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": f"{investigation_id}-supervisor-{uuid.uuid4().hex}",
                "X-Sre2-Investigation": investigation_id, "Content-Type": "application/json"})
        except httpx.HTTPError as exc:
            raise SupervisorUnavailable(type(exc).__name__) from exc
        if r.status_code >= 500:
            raise SupervisorUnavailable(f"status {r.status_code}")
        if r.status_code >= 400:
            raise SupervisorRejected(r.status_code)
        try:
            data = r.json()
        except ValueError as exc:
            raise SupervisorUnavailable("non-json reply") from exc
        return data if isinstance(data, dict) else {}

    def start(self, access_token: str, tenant: str, investigation_id: str, question: str, service_hint: str | None) -> dict:
        trigger = {"type": "on_demand", "question": question}
        if service_hint:
            trigger["service"] = service_hint
        return self._call(access_token, tenant, investigation_id, self._envelope("start_investigation", investigation_id, {"trigger": trigger}), self.s.start_timeout_s)

    def followup(self, access_token: str, tenant: str, investigation_id: str, message: str) -> dict:
        if not self.supports("answer_followup"):
            raise SupervisorUnsupported("answer_followup")
        return self._call(access_token, tenant, investigation_id, self._envelope("answer_followup", investigation_id, {"message": message}), self.s.followup_timeout_s)

    def cancel(self, access_token: str, tenant: str, investigation_id: str) -> dict:
        if not self.supports("cancel_investigation"):
            raise SupervisorUnsupported("cancel_investigation")
        return self._call(access_token, tenant, investigation_id, self._envelope("cancel_investigation", investigation_id, {}), self.s.supervisor_timeout_s)
