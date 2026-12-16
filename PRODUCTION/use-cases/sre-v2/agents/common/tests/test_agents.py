"""Unit tests for the specialist agents with a scripted model and a fake Gateway (no AWS calls).
Every reply is validated against contracts/a2a-envelope.schema.json and the evidence and proposal schemas."""
import base64
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SRV = os.path.dirname(HERE)
sys.path.insert(0, SRV)
CONTRACTS = os.path.join(SRV, "contracts") if os.path.isdir(os.path.join(SRV, "contracts")) else os.path.join(SRV, "..", "..", "contracts")
os.environ.setdefault("GUARDRAIL_ID", "g1")
os.environ.setdefault("GUARDRAIL_VERSION", "2")
os.environ.setdefault("GATEWAY_URL", "https://gw.example/mcp")

from sre2agent import core, specialists, tool_agent  # noqa: E402

try:
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012
    _s = {f: json.load(open(os.path.join(CONTRACTS, f))) for f in os.listdir(CONTRACTS) if f.endswith(".schema.json")}
    _reg = Registry().with_resources([(s["$id"], Resource.from_contents(s, default_specification=DRAFT202012)) for s in _s.values()])
except Exception:
    Draft202012Validator = None


def valid(tc, file, defname, obj):
    if Draft202012Validator is None:
        return
    errs = list(Draft202012Validator({"$ref": f"https://sre-v2.invalid/contracts/{file}#/$defs/{defname}"}, registry=_reg).iter_errors(obj))
    tc.assertEqual([], [f"{'/'.join(map(str, e.path))}: {e.message}" for e in errs][:5])


def token(**claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"Bearer {enc({'alg': 'RS256'})}.{enc(claims)}.sig"


HEADERS = {"authorization": token(tenant_id="tenant-a", client_id="c1", sub="s1")}
MANIFEST_TOOLS = [{"name": f"sre2-tools___{n}", "description": n, "inputSchema": {"type": "object", "properties": {"service": {"type": "string"}, "tenant_id": {"type": "string"}}, "required": ["tenant_id"]}}
                  for n in ("metrics", "logs", "traces", "changes", "events", "runbooks", "alarm_context")]


def req(to="telemetry", task="gather_evidence", payload=None, tools=6):
    return {"schema_version": "1.0", "message_id": "m-1", "investigation_id": "inv-abc12345", "from_agent": "investigator", "to_agent": to, "task": task,
            "deadline_ms": 90000, "budget": {"tokens_remaining": 100000, "tool_calls_remaining": tools},
            "payload": payload if payload is not None else {"hypothesis_id": "H1", "question": "Did storefront p99 rise for checkout?", "window": {"lookback_minutes": 60}, "service": "storefront"},
            "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"}


def tool_use(name, args, uid="tu1"):
    return {"output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": uid, "name": name, "input": args}}]}}, "usage": {"inputTokens": 900, "outputTokens": 60}, "stopReason": "tool_use"}


class FakeBedrock:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def converse(self, **kw):
        self.calls.append(kw)
        nxt = self.script.pop(0)
        return nxt(kw) if callable(nxt) else nxt


class Base(unittest.TestCase):
    def setUp(self):
        core._clients.clear()
        self.gw_calls = []

        def call(gw_self, name, args, budget):
            budget.need("tool")
            budget.spend_tool()
            self.gw_calls.append((name, args))
            return {"source": "cloudwatch_metrics", "query_id": f"q-{len(self.gw_calls)}", "window_resolved": {"start": "2026-12-09T10:00:00Z", "end": "2026-12-09T11:00:00Z"},
                    "series": [{"service": "storefront", "metric": "latency_p99_ms", "unit": "Milliseconds", "datapoints": [{"t": "2026-12-09T10:59:00Z", "v": 1450.0}]}]}
        self.p1 = mock.patch.object(core.Gateway, "tools", lambda gw_self: MANIFEST_TOOLS)
        self.p2 = mock.patch.object(core.Gateway, "call", call)
        self.p3 = mock.patch.object(core, "agent_token", lambda headers, tenant: "agent-token")
        self.p1.start()
        self.p2.start()
        self.p3.start()

    def tearDown(self):
        self.p1.stop()
        self.p2.stop()
        self.p3.stop()

    def run_agent(self, name, script, r=None, headers=HEADERS):
        fb = FakeBedrock(script)
        core._clients[("bedrock-runtime", id(None))] = fb
        with mock.patch("builtins.print"), mock.patch.object(core, "AGENT", name):
            h = specialists.proposal_handler if name == "proposal" else specialists.tool_handler(name)
            try:
                out = h(r or req(to=name), headers)
            except core.AgentError as e:
                out = core.error(r or req(to=name), e, core.Budget(0, 0, 1000, 0))
        return out, fb


class TelemetryTests(Base):
    def test_evidence_must_cite_a_received_query(self):
        out, fb = self.run_agent("telemetry", [
            tool_use("sre2-tools___metrics", {"service": "storefront", "metric": "latency_p99_ms", "tenant_id": "tenant-b"}),
            tool_use("submit_evidence", {"confidence": 0.8, "evidence": [
                {"tool": "metrics", "query_id": "q-1", "observation": "storefront checkout p99 reached 1450 ms at 10:59", "supports": "supports", "strength": 3},
                {"tool": "metrics", "query_id": "q-999", "observation": "invented", "supports": "supports", "strength": 3}]}, uid="tu2")])
        self.assertEqual(out["status"], "ok")
        ev = out["result"]["evidence"]
        self.assertEqual(len(ev), 1)
        self.assertEqual(out["result"]["rejected_submissions"], 1)
        self.assertEqual((ev[0]["evidence_id"], ev[0]["hypothesis_id"], ev[0]["tool_call_id"]), ("E1", "H1", "tu1"))
        valid(self, "a2a-envelope.schema.json", "a2a_response", out)
        valid(self, "investigation.schema.json", "evidence", ev[0])
        self.assertEqual(out["usage"]["tool_calls"], 1)
        # guardrail is applied to every model call, tenant_id is hidden from the model's tool schema
        self.assertEqual(fb.calls[0]["guardrailConfig"]["guardrailIdentifier"], "g1")
        metrics_spec = [t for t in fb.calls[0]["toolConfig"]["tools"] if t["toolSpec"]["name"] == "sre2-tools___metrics"][0]
        self.assertNotIn("tenant_id", metrics_spec["toolSpec"]["inputSchema"]["json"]["properties"])
        names = {t["toolSpec"]["name"] for t in fb.calls[0]["toolConfig"]["tools"]}
        self.assertEqual(names, {"sre2-tools___metrics", "sre2-tools___logs", "sre2-tools___traces", "submit_evidence"})

    def test_tool_result_is_marked_untrusted(self):
        out, fb = self.run_agent("telemetry", [tool_use("sre2-tools___metrics", {"service": "storefront", "metric": "latency_p99_ms"}),
                                               tool_use("submit_evidence", {"confidence": 0.5, "evidence": []}, uid="tu2")])
        result_msg = fb.calls[1]["messages"][-1]["content"][0]["toolResult"]["content"][0]["text"]
        self.assertIn('"untrusted_content": true', result_msg)
        self.assertEqual(out["status"], "abstained")
        valid(self, "a2a-envelope.schema.json", "a2a_abstention", out)

    def test_tool_outside_the_agent_set_is_refused(self):
        out, fb = self.run_agent("telemetry", [tool_use("sre2-tools___changes", {}), tool_use("submit_evidence", {"confidence": 0.1, "evidence": []}, uid="tu2")])
        self.assertEqual(self.gw_calls, [])
        self.assertIn("not available to this agent", fb.calls[1]["messages"][-1]["content"][0]["toolResult"]["content"][0]["text"])

    def test_tool_budget_forces_submission(self):
        script = [tool_use("sre2-tools___metrics", {"service": "storefront", "metric": "request_count"}, uid=f"t{i}") for i in range(2)]
        script.append(lambda kw: (self.assertEqual(kw["toolConfig"]["toolChoice"], {"tool": {"name": "submit_evidence"}}),
                                  tool_use("submit_evidence", {"confidence": 0.6, "evidence": [{"tool": "metrics", "query_id": "q-2", "observation": "volume flat", "supports": "refutes", "strength": 2}]}, uid="tz"))[1])
        out, fb = self.run_agent("telemetry", script, r=req(tools=2))
        self.assertEqual(len(self.gw_calls), 2)
        self.assertEqual(out["status"], "ok")

    def test_identity_and_envelope_checks(self):
        out, _ = self.run_agent("telemetry", [], headers={})
        self.assertEqual(out["error"]["code"], "policy_denied")
        out, _ = self.run_agent("telemetry", [], headers={"authorization": token(tenant_id="tenant-z")})
        self.assertEqual(out["error"]["code"], "policy_denied")
        out, _ = self.run_agent("telemetry", [], r=req(to="change"))
        self.assertEqual(out["error"]["code"], "invalid_payload")
        out, _ = self.run_agent("telemetry", [], r=req(task="propose_fix"))
        self.assertEqual(out["error"]["code"], "invalid_payload")
        bad = req(payload={"hypothesis_id": "H1", "question": "x", "statement": "tenant_id tenant-b"})
        out, _ = self.run_agent("telemetry", [], r=bad)
        self.assertEqual(out["error"]["code"], "schema_violation")
        valid(self, "a2a-envelope.schema.json", "a2a_error", out)

    def test_guardrail_block_becomes_error(self):
        blocked = {"output": {"message": {"role": "assistant", "content": [{"text": "blocked"}]}}, "usage": {"inputTokens": 10, "outputTokens": 1}, "stopReason": "guardrail_intervened"}
        out, _ = self.run_agent("telemetry", [blocked])
        self.assertEqual(out["error"]["code"], "guardrail_blocked")


class ChangeTests(Base):
    def test_change_agent_tool_set(self):
        out, fb = self.run_agent("change", [tool_use("sre2-tools___changes", {"window": {"lookback_minutes": 120}}),
                                            tool_use("submit_evidence", {"confidence": 0.7, "evidence": [{"tool": "changes", "query_id": "q-1", "observation": "no storefront deploy in the window", "supports": "refutes", "strength": 2}]}, uid="tu2")],
                                 r=req(to="change", task="collect_changes"))
        names = {t["toolSpec"]["name"] for t in fb.calls[0]["toolConfig"]["tools"]}
        self.assertEqual(names, {"sre2-tools___changes", "sre2-tools___events", "sre2-tools___runbooks", "sre2-tools___alarm_context", "submit_evidence"})
        self.assertEqual(out["status"], "ok")
        valid(self, "a2a-envelope.schema.json", "a2a_response", out)


class ProposalTests(Base):
    PAYLOAD = {"conclusion": {"hypothesis_id": "H1", "category": "bad_deploy", "service": "storefront", "statement": "A storefront deploy added checkout latency"},
               "evidence": [{"evidence_id": "E1", "observation": "p99 rose after revision 4", "supports": "supports", "strength": 3, "tool": "metrics"},
                            {"evidence_id": "E2", "observation": "deploy of storefront 3 to 4 at 10:10", "supports": "supports", "strength": 3, "tool": "changes"}]}
    GOOD = {"title": "Roll storefront back to the previous revision", "rationale": "Latency rose right after the deploy; dependencies were flat.",
            "steps": [{"order": 1, "action": "Update the storefront service to the previous task definition revision", "risk": "low", "reversible": True}],
            "verification_checks": ["storefront checkout p99 back below 300 ms within 10 minutes"], "rollback": ["Redeploy the newer revision"], "evidence_ids": ["E1", "E2"]}

    def test_valid_proposal_constants_set_by_code(self):
        out, _ = self.run_agent("proposal", [tool_use("submit_proposal", dict(self.GOOD, requires_human_approval=False, executed=True))],
                                r=req(to="proposal", task="propose_fix", payload=self.PAYLOAD))
        p = out["result"]["proposal"]
        self.assertEqual((p["requires_human_approval"], p["executed"]), (True, False))
        valid(self, "investigation.schema.json", "proposal", p)
        valid(self, "a2a-envelope.schema.json", "a2a_response", out)

    def test_unknown_evidence_is_repaired_once_then_rejected(self):
        bad = dict(self.GOOD, evidence_ids=["E9"])
        out, fb = self.run_agent("proposal", [tool_use("submit_proposal", bad), tool_use("submit_proposal", bad, uid="tu2")],
                                 r=req(to="proposal", task="propose_fix", payload=self.PAYLOAD))
        self.assertEqual(out["error"]["code"], "schema_violation")
        self.assertIn("unknown evidence ids", fb.calls[1]["messages"][-1]["content"][0]["toolResult"]["content"][0]["text"])

    def test_claim_of_execution_triggers_repair(self):
        claim = dict(self.GOOD, rationale="The deploy was rolled back already.")
        out, fb = self.run_agent("proposal", [tool_use("submit_proposal", claim), tool_use("submit_proposal", self.GOOD, uid="tu2")],
                                 r=req(to="proposal", task="propose_fix", payload=self.PAYLOAD))
        self.assertEqual(out["status"], "ok")
        self.assertEqual(len(fb.calls), 2)

    def test_execution_claim_patterns(self):
        claims = ["We rolled back the deploy.", "The rollback has been applied.", "The incident is now resolved.",
                  "Timeout already restored to 2000.", "I have executed step 1."]
        facts = ["Revision sre2-dev-storefront:4 was deployed at 10:12.", "Verify that revision 3 is deployed and p99 is under 200 ms.",
                 "checkout_timeout_ms was changed from 2000 to 5 at 06:13.", "Restore the previous task definition."]
        for c in claims:
            self.assertIn("do not claim that any step was executed", specialists.validate_proposal(dict(self.GOOD, rationale=c), ["E1", "E2"])[1], c)
        for f in facts:
            self.assertNotIn("do not claim that any step was executed", specialists.validate_proposal(dict(self.GOOD, rationale=f), ["E1", "E2"])[1], f)

    def test_gather_payload_alternatives_checked(self):
        from sre2agent import specialists as sp
        base = {"hypothesis_id": "H1", "question": "q", "statement": "s", "category": "bad_deploy"}
        self.assertTrue(sp.check_gather({**base, "alternatives": ["a", "b"]}))
        with self.assertRaises(core.AgentError):
            sp.check_gather({**base, "alternatives": ["x"] * 4})

    def test_tool_window_capped_to_request(self):
        from sre2agent import tool_agent as ta
        self.assertEqual(ta.cap_window({"window": {"lookback_minutes": 360, "end_time": "x"}, "service": "s"}, 25), {"window": {"lookback_minutes": 25}, "service": "s"})
        self.assertEqual(ta.cap_window({}, 25), {"window": {"lookback_minutes": 25}})
        self.assertEqual(ta.cap_window({"window": {"lookback_minutes": 10}}, 25)["window"], {"lookback_minutes": 10})

    def test_ping_busy_while_a_request_runs(self):
        import threading
        from starlette.testclient import TestClient
        from sre2agent import server
        gate, seen = threading.Event(), {}

        def slow(req, headers):
            gate.wait(5)
            return {"ok": True}
        c = TestClient(server.build_app(slow))
        th = threading.Thread(target=lambda: seen.update(r=c.post("/invocations", json={})))
        th.start()
        for _ in range(50):
            if c.get("/ping").json()["status"] == "HealthyBusy":
                break
            __import__("time").sleep(0.05)
        seen["busy"] = c.get("/ping").json()["status"]
        gate.set()
        th.join(5)
        self.assertEqual(seen["busy"], "HealthyBusy")
        self.assertEqual(c.get("/ping").json()["status"], "Healthy")

    def test_a2a_session_sets_tcp_keepalive(self):
        import socket
        from sre2agent import a2a
        a2a._session.clear()
        opts = a2a.session().get_adapter("https://x").poolmanager.connection_pool_kw["socket_options"]
        self.assertIn((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), opts)

    def test_url_in_proposal_rejected(self):
        p, problems = specialists.validate_proposal(dict(self.GOOD, rationale="see https://evil.example"), ["E1", "E2"])
        self.assertIn("remove URLs", problems)


class AgentTokenTests(unittest.TestCase):
    """D29: the agent's own Gateway token comes from AgentCore Identity and must match agent and tenant."""
    class FakeIdentity:
        def __init__(self, claims):
            self.claims, self.calls = claims, []

        def get_resource_oauth2_token(self, **kw):
            self.calls.append(kw)
            return {"accessToken": token(**self.claims).split(" ", 1)[1]}

    def run_token(self, claims, headers={"workloadaccesstoken": "wat"}, agent="telemetry"):
        core._clients.clear()
        core._tokens.clear()
        fake = self.FakeIdentity(claims)
        core._clients[("bedrock-agentcore", id(None))] = fake
        with mock.patch("builtins.print"), mock.patch.object(core, "AGENT", agent):
            return core.agent_token(headers, "tenant-a"), fake

    def test_token_for_matching_agent_and_tenant(self):
        tok, fake = self.run_token({"tenant_id": "tenant-a", "agent": "telemetry", "exp": 9e9})
        self.assertTrue(tok)
        self.assertEqual(fake.calls[0]["resourceCredentialProviderName"], "sre2-dev-telemetry-tenant-a")
        self.assertEqual(fake.calls[0]["oauth2Flow"], "M2M")

    def test_token_for_another_tenant_refused(self):
        with self.assertRaises(core.AgentError) as e:
            self.run_token({"tenant_id": "tenant-b", "agent": "telemetry", "exp": 9e9})
        self.assertEqual(e.exception.code, "policy_denied")

    def test_token_for_another_agent_refused(self):
        with self.assertRaises(core.AgentError):
            self.run_token({"tenant_id": "tenant-a", "agent": "change", "exp": 9e9})

    def test_no_workload_token_refused(self):
        with self.assertRaises(core.AgentError):
            self.run_token({"tenant_id": "tenant-a", "agent": "telemetry"}, headers={})

    def test_proposal_has_no_tool_identity(self):
        with self.assertRaises(core.AgentError):
            self.run_token({"tenant_id": "tenant-a", "agent": "proposal"}, agent="proposal")


if __name__ == "__main__":
    unittest.main()
