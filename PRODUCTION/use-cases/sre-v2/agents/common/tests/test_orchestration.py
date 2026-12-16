"""Tests for the code-owned rules, the investigator graph and the supervisor (fake specialists, model and tables)."""
import base64
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sre2agent import a2a, core, investigator, rules, supervisor  # noqa: E402


def tok(**claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"Bearer {enc({'alg': 'RS256'})}.{enc(claims)}.sig"


def ev(h, tool, supports="supports", strength=3, q="q"):
    return {"evidence_id": "E1", "hypothesis_id": h, "tool": tool, "tool_call_id": "t", "query_id": q, "observation": f"{tool} says {supports}",
            "supports": supports, "strength": strength}


class RuleTests(unittest.TestCase):
    def test_two_tools_one_strong_confirms(self):
        self.assertEqual(rules.assess("H1", [ev("H1", "metrics"), ev("H1", "changes", strength=2)])[0], "confirmed")

    def test_one_tool_is_not_enough(self):
        self.assertEqual(rules.assess("H1", [ev("H1", "metrics"), ev("H1", "metrics", q="q2")])[0], "inconclusive")

    def test_strong_refutation_blocks_thin_support(self):
        e = [ev("H1", "metrics"), ev("H1", "changes", strength=2), ev("H1", "logs", "refutes", 3)]
        self.assertEqual(rules.assess("H1", e)[0], "inconclusive")

    def test_one_refutation_does_not_veto_strong_support(self):
        e = [ev("H1", "metrics"), ev("H1", "changes"), ev("H1", "traces"), ev("H1", "logs", "refutes", 3)]
        self.assertEqual(rules.assess("H1", e)[0], "confirmed")

    def test_incident_window(self):
        import time as _t
        start = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(_t.time() - 600))
        self.assertTrue(20 <= investigator.window_minutes({"incident_start": start}) <= 22)
        self.assertEqual(investigator.window_minutes({"lookback_minutes": 45}), 45)
        with self.assertRaises(core.AgentError):
            investigator.check_payload({"trigger": {"type": "alarm", "alarm_name": "a", "incident_start": "2001-01-01T00:00:00Z"}})

    def test_strong_refutation_rejects(self):
        self.assertEqual(rules.assess("H1", [ev("H1", "logs", "refutes", 3), ev("H1", "metrics", strength=2)])[0], "rejected")

    def test_triage_evidence_never_counts(self):
        hyps = [{"hypothesis_id": "H1", "statement": "s", "category": "bad_deploy"}]
        _, root, reason = rules.decide(hyps, [ev("H0", "metrics"), ev("H0", "changes")])
        self.assertIsNone(root)
        self.assertEqual(reason, "insufficient_evidence")

    def test_no_change_does_not_refute_a_dependency_failure(self):
        e = [ev("H1", "metrics"), ev("H1", "traces"), ev("H1", "changes", "refutes", 3), ev("H1", "events", "refutes", 3)]
        self.assertEqual(rules.assess("H1", e, "dependency_failure")[0], "confirmed")
        self.assertEqual(rules.assess("H1", e, "bad_deploy")[0], "inconclusive")

    def test_runbooks_never_count(self):
        self.assertEqual(rules.assess("H1", [ev("H1", "metrics"), ev("H1", "runbooks")], "bad_deploy")[0], "inconclusive")

    def test_confirmed_unknown_is_an_abstention(self):
        hyps = [{"hypothesis_id": "H1", "statement": "nothing abnormal", "category": "unknown"}]
        self.assertEqual(rules.decide(hyps, [ev("H1", "metrics"), ev("H1", "changes")])[1:], (None, "insufficient_evidence"))

    def test_change_causes_need_a_change_record(self):
        e = [ev("H1", "logs"), ev("H1", "traces"), ev("H1", "metrics")]
        self.assertEqual(rules.assess("H1", e, "bad_config")[0], "inconclusive")
        self.assertEqual(rules.assess("H1", e + [ev("H1", "changes", strength=2)], "bad_config")[0], "confirmed")
        self.assertEqual(rules.assess("H1", e, "dependency_failure")[0], "confirmed")

    def test_conflicting_categories(self):
        hyps = [{"hypothesis_id": "H1", "statement": "a", "category": "bad_deploy"}, {"hypothesis_id": "H2", "statement": "b", "category": "bad_config"}]
        e = [ev("H1", "metrics"), ev("H1", "changes"), ev("H2", "logs"), ev("H2", "changes", q="q2")]
        self.assertEqual(rules.decide(hyps, e)[1:], (None, "conflicting_evidence"))


class FakeBedrock:
    def __init__(self, plans, conclusion=None):
        self.plans, self.conclusion, self.calls = list(plans), conclusion, []

    def converse(self, budget, system, messages, tools=None, tool_choice=None, max_tokens=1500, temperature=0.0):
        name = tool_choice["tool"]["name"]
        self.calls.append(name)
        budget.spend_tokens({"inputTokens": 1000, "outputTokens": 100})
        data = self.plans.pop(0) if name == "submit_plan" else self.conclusion
        return {"output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": "u", "name": name, "input": data}}]}}}


def specialist(confirm_h=None):
    """Fake A2A call: telemetry and change support confirm_h strongly; everything else gets weak neutral evidence."""
    seen = []

    def call(to, body, token, timeout_s):
        seen.append((to, body))
        p = body["payload"]
        reply = {"schema_version": "1.0", "message_id": "r", "in_reply_to": body["message_id"], "status": "ok", "confidence": 0.8,
                 "usage": {"input_tokens": 500, "output_tokens": 50, "tool_calls": 2}}
        if to == "proposal":
            reply["result"] = {"proposal": {"proposal_id": "prop-1", "title": "Roll back", "rationale": "r", "steps": [], "verification_checks": [],
                                            "evidence_ids": [p["evidence"][0]["evidence_id"]], "requires_human_approval": True, "executed": False}}
            return reply
        tool = "metrics" if to == "telemetry" else "changes"
        strong = p["hypothesis_id"] == confirm_h
        reply["result"] = {"hypothesis_id": p["hypothesis_id"], "evidence": [
            {**ev(p["hypothesis_id"], tool, "supports" if strong else "neutral", 3 if strong else 1, q=f"q-{to}-{len(seen)}"), "evidence_id": "E1"}]}
        return reply
    call.seen = seen
    return call


PLAN = {"hypotheses": [{"hypothesis_id": "H1", "statement": "new storefront revision slowed checkout", "category": "bad_deploy", "service": "storefront"},
                       {"hypothesis_id": "H2", "statement": "inventory is slow", "category": "dependency_failure", "service": "inventory"}],
        "requests": [{"hypothesis_id": "H1", "agent": "telemetry", "question": "p99 before and after"},
                     {"hypothesis_id": "H1", "agent": "change", "question": "deploys in window"},
                     {"hypothesis_id": "H2", "agent": "telemetry", "question": "inventory latency"}]}
CONC = {"summary": "Revision 4 added 1.2 s to checkout.", "timeline": [{"time": "10:12", "event": "deploy", "evidence_ids": ["E3", "E99"]}], "limitations": []}


class InvestigatorTests(unittest.TestCase):
    def run_graph(self, plans, call):
        budget = core.Budget(550000, 40, 540000, 60)
        br = FakeBedrock(plans, CONC)
        with mock.patch("builtins.print"), mock.patch.object(investigator, "prompt", lambda: "p"):
            g = investigator.build("caller-token", "inv-abc12345", br, budget, None, call=call)
            state = g.invoke({"seed": {"type": "alarm", "alarm_name": "sre2-dev-tenant-a-storefront-latency-p99", "service": "storefront", "lookback_minutes": 60}},
                             config={"recursion_limit": 20})
        return state, br, budget

    def test_confirmed_root_cause_concludes_and_proposes(self):
        call = specialist(confirm_h="H1")
        state, br, budget = self.run_graph([PLAN], call)
        c = state["conclusion"]
        self.assertEqual((c["outcome"], c["root_cause_hypothesis_id"]), ("concluded", "H1"))
        self.assertGreaterEqual(c["confidence"], 0.6)
        self.assertTrue(all(i != "E99" for t in c["timeline"] for i in t["evidence_ids"]), "unknown evidence ids are dropped")
        self.assertEqual([e["evidence_id"] for e in state["evidence"]], [f"E{i}" for i in range(1, len(state["evidence"]) + 1)])
        self.assertEqual(len(state["proposals"]), 1)
        self.assertEqual(br.calls, ["submit_plan", "submit_conclusion"])
        self.assertEqual(sorted(to for to, _ in call.seen[:2]), ["change", "telemetry"], "triage first (parallel, any order)")
        self.assertTrue(all("tenant_id" not in json.dumps(b["payload"]) for _, b in call.seen))
        self.assertGreater(budget.input_tokens, 2000, "specialist usage is counted")

    def test_no_confirmation_after_two_rounds_abstains(self):
        state, br, _ = self.run_graph([PLAN, PLAN], specialist(confirm_h=None))
        c = state["conclusion"]
        self.assertEqual(c["outcome"], "abstained")
        self.assertEqual(c["abstention_reason"], "insufficient_evidence")
        self.assertEqual(br.calls, ["submit_plan", "submit_plan"], "two rounds, no conclusion call")
        self.assertEqual(state["proposals"], [])

    def test_specialist_failure_is_a_note_not_a_crash(self):
        def failing(to, body, token, timeout_s):
            return a2a._err(body, "internal", f"{to} down")
        state, _, _ = self.run_graph([PLAN, PLAN], failing)
        self.assertEqual(state["conclusion"]["outcome"], "abstained")
        self.assertTrue(any("unavailable" in n for n in state["notes"]))

    def test_invalid_hypotheses_and_requests_dropped(self):
        bad = {"hypotheses": [{"hypothesis_id": "H0", "statement": "x", "category": "bad_deploy"}, {"hypothesis_id": "H1", "statement": "x", "category": "made_up"}],
               "requests": [{"hypothesis_id": "H7", "agent": "telemetry", "question": "q"}, {"hypothesis_id": "H1", "agent": "shell", "question": "q"}]}
        call = specialist()
        state, _, _ = self.run_graph([bad, bad], call)
        self.assertEqual(state["hypotheses"], [])
        self.assertEqual(len(call.seen), 2, "only the two triage calls ran")

    def test_one_hypothesis_per_category_and_alternatives_sent(self):
        plan = {"hypotheses": [{"hypothesis_id": "H1", "statement": "deploy A", "category": "bad_deploy"},
                               {"hypothesis_id": "H2", "statement": "deploy B", "category": "bad_deploy"},
                               {"hypothesis_id": "H3", "statement": "config", "category": "bad_config"}],
                "requests": [{"hypothesis_id": "H1", "agent": "telemetry", "question": "q"}, {"hypothesis_id": "H1", "agent": "change", "question": "q"},
                             {"hypothesis_id": "H2", "agent": "change", "question": "q"}]}
        call = specialist(confirm_h="H1")
        state, _, _ = self.run_graph([plan], call)
        self.assertEqual([h["hypothesis_id"] for h in state["hypotheses"]], ["H1", "H3"])
        sent = [b["payload"] for to, b in call.seen if b["payload"].get("hypothesis_id") == "H1"]
        self.assertEqual(sent[0]["alternatives"], ["config"])
        self.assertEqual(len(call.seen), 2 + 2 + 1, "triage, the two H1 requests, the proposal; the H2 request is dropped")

    def test_symptom_gate(self):
        self.assertTrue(investigator.symptom_absent({"type": "alarm", "symptom": {"datapoints": 5, "breaching": 0}}))
        self.assertFalse(investigator.symptom_absent({"type": "alarm", "symptom": {"datapoints": 5, "breaching": 2}}))
        self.assertFalse(investigator.symptom_absent({"type": "alarm", "symptom": {"datapoints": 1, "breaching": 0}}), "too little data: no gate")
        self.assertFalse(investigator.symptom_absent({"type": "on_demand"}))
        with self.assertRaises(core.AgentError):
            investigator.check_payload({"trigger": {"type": "alarm", "alarm_name": "a", "symptom": {"datapoints": "x", "breaching": 0}}})

    def test_payload_checks(self):
        with self.assertRaises(core.AgentError):
            investigator.check_payload({"trigger": {"type": "alarm", "alarm_name": "x y"}})
        with self.assertRaises(core.AgentError):
            investigator.check_payload({"trigger": {"type": "on_demand", "question": ""}})
        with self.assertRaises(core.AgentError):
            investigator.check_payload({"trigger": {"type": "alarm", "alarm_name": "a", "service": "db"}})


class CondFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    """Small in-memory table: put_item with attribute_not_exists or expiry conditions, get, query by pk, update and delete."""
    def __init__(self, items=None, key=("tenant_id", "investigation_id")):
        self.key, self.items, self.updates = key, {}, []
        for it in (items or []):
            self.items[tuple(it[k] for k in key)] = dict(it)

    def _k(self, d):
        return tuple(d[k] for k in self.key)

    def put_item(self, Item, ConditionExpression=None, ExpressionAttributeValues=None):
        k, cur, v = self._k(Item), self.items.get(self._k(Item)), ExpressionAttributeValues or {}
        if ConditionExpression and cur is not None:
            ok = ("expires < :now" in ConditionExpression and cur.get("expires", 0) < v.get(":now", 0)) or \
                 ("investigation_id = :inv" in ConditionExpression and cur.get("investigation_id") == v.get(":inv"))
            if not ok:
                raise CondFailed()
        self.items[k] = dict(Item)

    def get_item(self, Key, ConsistentRead=False):
        it = self.items.get(self._k(Key))
        return {"Item": it} if it else {}

    def delete_item(self, Key, ConditionExpression=None, ExpressionAttributeValues=None):
        it = self.items.get(self._k(Key))
        if it and (not ConditionExpression or it.get("investigation_id") == ExpressionAttributeValues[":inv"]):
            del self.items[self._k(Key)]

    def update_item(self, Key, ConditionExpression=None, UpdateExpression="", ExpressionAttributeNames=None, ExpressionAttributeValues=None, ReturnValues=None):
        self.updates.append(UpdateExpression)
        v, k = ExpressionAttributeValues or {}, self._k(Key)
        cur = self.items.setdefault(k, dict(Key))
        if ConditionExpression and "#s" in ConditionExpression:
            allowed = [v[x] for x in (":r", ":q") if x in v and x in ConditionExpression]
            if cur.get("status") not in allowed:
                raise CondFailed()
        if UpdateExpression.startswith("ADD"):
            for name, ref in (("spent_usd", ":c"), ("investigations", ":n"), ("fails", ":one")):
                if ref in v and name in UpdateExpression:
                    cur[name] = cur.get(name, 0) + v[ref]
            return {"Attributes": cur}
        for ref in (":s", ":t"):
            if ref in v and isinstance(v[ref], str):
                cur["status"] = v[ref]
                break
        else:
            if ":r" in v and "SET #s = :r" in UpdateExpression:
                cur["status"] = v[":r"]
        for name, ref in (("terminal_reason", ":why"), ("terminal_reason", ":c")):
            if ref in v and isinstance(v[ref], str):
                cur[name] = v[ref]
        return {}

    def query(self, **kw):
        pk = kw["ExpressionAttributeValues"][":p"]
        rows = sorted((it for it in self.items.values() if it.get("pk") == pk), key=lambda x: x["sk"], reverse=not kw.get("ScanIndexForward", True))
        return {"Items": rows[:kw.get("Limit", 100)]}


def sup_req(trigger=None, inv="inv-abc12345", task="start_investigation", payload=None):
    return {"schema_version": "1.0", "message_id": "m1", "investigation_id": inv, "from_agent": "supervisor", "to_agent": "supervisor",
            "task": task, "deadline_ms": 600000, "budget": {"tokens_remaining": 0, "tool_calls_remaining": 0},
            "payload": payload if payload is not None else {"trigger": trigger}, "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"}


OK_REPLY = {"schema_version": "1.0", "message_id": "r", "status": "ok", "confidence": 0.8, "usage": {"input_tokens": 100000, "output_tokens": 5000, "tool_calls": 9},
            "result": {"hypotheses": [], "evidence": [], "proposals": [], "conclusion": {"outcome": "concluded", "root_cause_hypothesis_id": "H1",
                       "summary": "s", "confidence": 0.8, "timeline": [], "limitations": []}}}


class SupervisorTests(unittest.TestCase):
    ALARM = {"type": "alarm", "alarm_name": "sre2-dev-tenant-a-storefront-latency-p99", "service": "storefront"}

    def setUp(self):
        self.t = {"inv": FakeTable(), "guard": FakeTable(key=("pk", "sk")), "chat": FakeTable(key=("pk", "sk")),
                  "tenants": FakeTable([{"tenant_id": "tenant-a", "daily_budget_usd": 30, "max_concurrent": 2}], key=("tenant_id",))}
        self.calls = []

    def run_sup(self, req, role="trigger", tenant="tenant-a", reply=None, bedrock=None):
        def call(to, body, token, timeout_s):
            self.calls.append((to, body))
            if callable(reply):
                return reply(body)
            return {**(reply or OK_REPLY), "in_reply_to": body["message_id"]}
        patches = [mock.patch("builtins.print"), mock.patch.object(core, "AGENT", "supervisor"),
                   mock.patch.object(supervisor, "tables", lambda t, i: self.t), mock.patch.object(a2a, "call", call),
                   mock.patch.object(supervisor.chat, "prompt", lambda: "p")]
        if bedrock:
            core._clients[("bedrock-runtime", id(None))] = bedrock
        for p in patches:
            p.start()
        try:
            return supervisor.handler(req, {"authorization": tok(tenant_id=tenant, role=role)})
        except core.AgentError as e:
            return {"status": "error", "error": {"code": e.code}}
        finally:
            for p in patches:
                p.stop()

    def rec(self, inv="inv-abc12345"):
        return self.t["inv"].items.get(("tenant-a", inv))

    def test_alarm_run_writes_terminal_record_spend_and_frees_slots(self):
        out = self.run_sup(sup_req(self.ALARM))
        self.assertEqual(out["result"]["status"], "concluded")
        self.assertEqual(self.rec()["status"], "concluded")
        self.assertNotIn("requested_by", json.dumps(self.calls[0][1]["payload"]))
        b = self.t["guard"].items[("BUDGET#tenant-a", __import__("time").strftime("day#%Y%m%d", __import__("time").gmtime()))]
        self.assertAlmostEqual(float(b["spent_usd"]), 0.375, places=3)
        self.assertFalse([k for k in self.t["guard"].items if k[0].startswith("CONC#")], "slots released")

    def test_other_tenants_alarm_denied(self):
        out = self.run_sup(sup_req({**self.ALARM, "alarm_name": "sre2-dev-tenant-b-storefront-latency-p99"}))
        self.assertEqual(out["error"]["code"], "policy_denied")
        self.assertEqual(self.calls, [])

    def test_viewer_cannot_start(self):
        self.assertEqual(self.run_sup(sup_req(self.ALARM), role="viewer")["error"]["code"], "policy_denied")

    def test_revoked_tenant_refused(self):
        self.t["guard"].items[("REVOKE#tenant-a", "tenant")] = {"pk": "REVOKE#tenant-a", "sk": "tenant"}
        self.assertEqual(self.run_sup(sup_req(self.ALARM))["error"]["code"], "policy_denied")
        self.assertEqual(self.calls, [])

    def test_repeat_returns_existing_record(self):
        self.t["inv"].items[("tenant-a", "inv-abc12345")] = {"tenant_id": "tenant-a", "investigation_id": "inv-abc12345", "status": "concluded"}
        out = self.run_sup(sup_req(self.ALARM))
        self.assertTrue(out["result"]["duplicate"])
        self.assertEqual(self.calls, [])

    def test_investigator_error_times_out_record_and_counts_a_failure(self):
        out = self.run_sup(sup_req(self.ALARM), reply={"status": "error", "error": {"code": "internal"}, "usage": {}})
        self.assertEqual((out["result"]["status"], out["result"]["terminal_reason"]), ("timed_out", "internal_error"))
        self.assertTrue(any(k[0] == "BREAKER#model" for k in self.t["guard"].items))

    def test_concurrency_full_rejects_without_record(self):
        for i in range(2):
            self.t["guard"].items[("CONC#tenant-a", f"slot#{i}")] = {"pk": "CONC#tenant-a", "sk": f"slot#{i}", "investigation_id": f"inv-other{i}xxxx", "expires": 9e12}
        out = self.run_sup(sup_req(self.ALARM))
        self.assertEqual((out["result"]["status"], out["result"]["terminal_reason"], out["result"]["retryable"]), ("rejected", "concurrency", True))
        self.assertIsNone(self.rec(), "no record, so the trigger can retry the same id")

    def test_expired_slot_is_reused(self):
        self.t["guard"].items[("CONC#tenant-a", "slot#0")] = {"pk": "CONC#tenant-a", "sk": "slot#0", "investigation_id": "inv-old00000", "expires": 1}
        self.t["guard"].items[("CONC#tenant-a", "slot#1")] = {"pk": "CONC#tenant-a", "sk": "slot#1", "investigation_id": "inv-old00001", "expires": 9e12}
        self.assertEqual(self.run_sup(sup_req(self.ALARM))["result"]["status"], "concluded")

    def test_daily_budget_rejects_with_record(self):
        import time as _t
        self.t["guard"].items[("BUDGET#tenant-a", _t.strftime("day#%Y%m%d", _t.gmtime()))] = {"pk": "BUDGET#tenant-a", "sk": _t.strftime("day#%Y%m%d", _t.gmtime()), "spent_usd": 30.5}
        out = self.run_sup(sup_req(self.ALARM))
        self.assertEqual(out["result"]["terminal_reason"], "daily_budget")
        self.assertEqual(self.rec()["status"], "rejected")
        self.assertEqual(self.calls, [])

    def test_open_breaker_rejects(self):
        self.t["guard"].items[("BREAKER#model", "open")] = {"pk": "BREAKER#model", "sk": "open", "until": 9e12}
        out = self.run_sup(sup_req(self.ALARM))
        self.assertEqual((out["result"]["status"], out["result"]["terminal_reason"]), ("rejected", "internal_error"))

    def test_cancel_running_then_late_result_discarded(self):
        def reply(body):
            self.run_sup(sup_req(task="cancel_investigation", payload={}), role="operator")   # operator cancels mid-run
            return {**OK_REPLY, "in_reply_to": body["message_id"]}
        out = self.run_sup(sup_req(self.ALARM), reply=reply)
        self.assertEqual((out["result"]["status"], out["result"]["terminal_reason"]), ("timed_out", "cancelled"))
        self.assertEqual(self.rec()["status"], "timed_out")

    def test_cancel_finished_is_a_no_op_and_viewer_cannot_cancel(self):
        self.t["inv"].items[("tenant-a", "inv-abc12345")] = {"tenant_id": "tenant-a", "investigation_id": "inv-abc12345", "status": "concluded"}
        self.assertFalse(self.run_sup(sup_req(task="cancel_investigation", payload={}), role="operator")["result"]["cancelled"])
        self.assertEqual(self.run_sup(sup_req(task="cancel_investigation", payload={}), role="viewer")["error"]["code"], "policy_denied")

    def test_followup_answers_from_record_and_writes_chat(self):
        self.t["inv"].items[("tenant-a", "inv-abc12345")] = {"tenant_id": "tenant-a", "investigation_id": "inv-abc12345", "status": "concluded",
                                                             "conclusion": {"outcome": "concluded", "summary": "deploy"}, "evidence": [], "hypotheses": []}
        self.t["chat"].items[("tenant-a#inv-abc12345", "0001#u")] = {"pk": "tenant-a#inv-abc12345", "sk": "0001#u", "role": "user", "content": "why?"}

        class FB:
            def converse(self, **kw):
                self.kw = kw
                return {"output": {"message": {"content": [{"text": "Because of the deploy (E2). See https://evil.example"}]}}, "usage": {"inputTokens": 900, "outputTokens": 80}}
        fb = FB()
        out = self.run_sup(sup_req(task="answer_followup", payload={"message": "why?"}), role="viewer", bedrock=fb)
        self.assertEqual(out["status"], "ok")
        answers = [it for it in self.t["chat"].items.values() if it["role"] == "assistant"]
        self.assertEqual(len(answers), 1)
        self.assertNotIn("evil.example", answers[0]["content"])
        self.assertEqual(fb.kw["messages"][-1], {"role": "user", "content": [{"text": "why?"}]}, "the stored message is not duplicated")

    def test_followup_refused_while_running(self):
        self.t["inv"].items[("tenant-a", "inv-abc12345")] = {"tenant_id": "tenant-a", "investigation_id": "inv-abc12345", "status": "running"}
        self.assertEqual(self.run_sup(sup_req(task="answer_followup", payload={"message": "why?"}), role="viewer")["error"]["code"], "invalid_payload")


if __name__ == "__main__":
    unittest.main()
