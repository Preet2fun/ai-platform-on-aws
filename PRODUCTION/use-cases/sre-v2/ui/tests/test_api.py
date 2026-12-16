import copy
import json
import os
import unittest
from pathlib import Path

import httpx

from app.config import Settings
from app.supervisor_client import SupervisorClient, SupervisorRejected, SupervisorUnavailable, SupervisorUnsupported, runtime_session_id
from tests.helpers import Harness, post

CONTRACTS = Path(os.environ.get("CONTRACTS_DIR", Path(__file__).resolve().parents[2] / "contracts"))
RECORD = json.loads((CONTRACTS / "examples" / "investigation_record_concluded.json").read_text())
ABSTAINED = json.loads((CONTRACTS / "examples" / "investigation_record_abstained.json").read_text())
KEY = "k" * 20


def item_from(record, tenant="tenant-a", **extra):
    it = {"tenant_id": tenant, "investigation_id": record["investigation_id"], "status": record["status"], "record": copy.deepcopy(record), "ttl_epoch": 123}
    it.update(extra)
    return it


class ApiBase(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.h.store.items["tenant-a"] = {RECORD["investigation_id"]: item_from(RECORD)}
        self.h.store.items["tenant-b"] = {"inv-bbbbbbbb": item_from({**RECORD, "investigation_id": "inv-bbbbbbbb", "tenant_id": "tenant-b"}, "tenant-b")}


class CsrfTests(ApiBase):
    def test_post_needs_the_csrf_header(self):
        c, csrf = self.h.login()
        r = c.post("/api/investigations", content=json.dumps({"question": "why"}), headers={"Content-Type": "application/json", "Idempotency-Key": KEY})
        self.assertEqual((r.status_code, r.json()["error"]), (403, "csrf_failed"))
        self.assertEqual(self.h.supervisor.sent, [])

    def test_wrong_csrf_token_is_refused(self):
        c, csrf = self.h.login()
        r = post(c, "/api/investigations", csrf[:-1] + "x", {"question": "why"}, {"Idempotency-Key": KEY})
        self.assertEqual(r.status_code, 403)

    def test_csrf_token_of_another_session_is_refused(self):
        c1, csrf1 = self.h.login(sub="u1")
        c2, csrf2 = self.h.login(sub="u2")
        self.assertNotEqual(csrf1, csrf2)
        self.assertEqual(post(c1, "/api/investigations", csrf2, {"question": "why"}, {"Idempotency-Key": KEY}).status_code, 403)

    def test_cross_origin_and_cross_site_are_refused_even_with_the_token(self):
        c, csrf = self.h.login()
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "why"}, {"Origin": "https://evil.example", "Idempotency-Key": KEY}).status_code, 403)
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "why"}, {"Sec-Fetch-Site": "cross-site", "Idempotency-Key": KEY}).status_code, 403)

    def test_form_content_type_is_refused(self):
        c, csrf = self.h.login()
        r = c.post("/api/investigations", content="question=x", headers={"X-CSRF-Token": csrf, "Content-Type": "application/x-www-form-urlencoded", "Idempotency-Key": KEY})
        self.assertEqual(r.status_code, 415)

    def test_every_state_changing_route_checks_csrf(self):
        c, csrf = self.h.login(role="tenant-admin")
        for path in ("/api/investigations", "/api/investigations/inv-7k3m9q2x/chat", "/api/investigations/inv-7k3m9q2x/cancel"):
            r = c.post(path, content="{}", headers={"Content-Type": "application/json", "Idempotency-Key": KEY})
            self.assertEqual(r.status_code, 403, path)
        # logout with a session but no token must not log the user out
        r = c.post("/auth/logout", content="{}", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(c.get("/api/session").status_code, 200)

    def test_logout_destroys_session_and_revokes_refresh_token(self):
        c, csrf = self.h.login()
        r = post(c, "/auth/logout", csrf, {})
        self.assertEqual(r.status_code, 200)
        self.assertIn("https://auth.test/logout?", r.json()["logout_url"])
        self.assertEqual(self.h.cognito.revoked, ["refresh-user-1"])
        self.assertEqual(c.get("/api/session").status_code, 401)

    def test_get_never_changes_state(self):
        c, csrf = self.h.login()
        for path in ("/api/session", "/api/investigations", "/api/events"):
            self.assertNotEqual(c.request("DELETE", path).status_code, 200)


class RoleTests(ApiBase):
    """Role matrix from identity-and-access.md section 3."""
    def run_as(self, role, method, path, body=None, headers=None, sub="user-1"):
        c, csrf = self.h.login(role=role, sub=sub)
        if method == "GET":
            return c.get(path)
        return post(c, path, csrf, body if body is not None else {}, headers)

    def test_matrix(self):
        inv = RECORD["investigation_id"]
        cases = [  # (role, method, path, body, expected status)
            ("viewer", "GET", "/api/investigations", None, 200), ("operator", "GET", "/api/investigations", None, 200), ("tenant-admin", "GET", "/api/investigations", None, 200),
            ("viewer", "GET", f"/api/investigations/{inv}", None, 200),
            ("viewer", "GET", f"/api/investigations/{inv}/chat", None, 200),
            ("viewer", "POST", "/api/investigations", {"question": "q"}, 403), ("operator", "POST", "/api/investigations", {"question": "q"}, 202), ("tenant-admin", "POST", "/api/investigations", {"question": "q"}, 202),
            ("viewer", "POST", f"/api/investigations/{inv}/chat", {"message": "m"}, 403), ("operator", "POST", f"/api/investigations/{inv}/chat", {"message": "m"}, 202), ("tenant-admin", "POST", f"/api/investigations/{inv}/chat", {"message": "m"}, 202),
            ("viewer", "GET", "/api/usage", None, 403), ("operator", "GET", "/api/usage", None, 403), ("tenant-admin", "GET", "/api/usage", None, 200),
            ("viewer", "POST", f"/api/investigations/{inv}/cancel", None, 403),
        ]
        for role, method, path, body, want in cases:
            with self.subTest(role=role, method=method, path=path):
                h = {"Idempotency-Key": KEY + role} if (method == "POST" and path == "/api/investigations") else None
                r = self.run_as(role, method, path, body, h)
                self.assertEqual(r.status_code, want, r.text)

    def test_viewer_cannot_reach_the_supervisor_at_all(self):
        self.run_as("viewer", "POST", "/api/investigations", {"question": "q"}, {"Idempotency-Key": KEY})
        self.assertEqual(self.h.supervisor.sent, [])

    def test_cancel_operator_own_only_admin_any(self):
        inv = "inv-running1"
        rec = {**RECORD, "investigation_id": inv, "status": "running", "trigger": {"type": "on_demand", "requested_by_sub": "user-1", "question": "x"}}
        rec.pop("conclusion"); rec.pop("proposals", None)
        self.h.store.items["tenant-a"][inv] = item_from(rec, status="running")
        self.h.sessions.set_owner("tenant-a", inv, "user-1")                      # the BFF remembers who started it
        self.assertEqual(self.run_as("operator", "POST", f"/api/investigations/{inv}/cancel", sub="user-1").status_code, 202)
        self.assertEqual(self.run_as("operator", "POST", f"/api/investigations/{inv}/cancel", sub="user-2").status_code, 403)
        self.assertEqual(self.run_as("tenant-admin", "POST", f"/api/investigations/{inv}/cancel", sub="user-3").status_code, 202)

    def test_cancel_of_finished_run_conflicts(self):
        self.assertEqual(self.run_as("tenant-admin", "POST", f"/api/investigations/{RECORD['investigation_id']}/cancel").status_code, 409)

    def test_machine_roles_never_get_a_session(self):
        for role in ("trigger", "eval"):
            self.h.cognito.profile = dict(sub="m", tenant="tenant-a", role=role)
            c = self.h.client()
            r = c.get("/auth/login")
            code, _ = self.h.cognito.idp_authorize(r.headers["location"])
            from urllib.parse import parse_qs, urlparse
            state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
            self.assertEqual(c.get(f"/auth/callback?code={code}&state={state}").status_code, 400)

    def test_session_reports_capabilities_for_the_ui(self):
        c, _ = self.h.login(role="viewer")
        caps = c.get("/api/session").json()["capabilities"]
        self.assertIn("investigations.list", caps)
        self.assertNotIn("investigations.start", caps)

    def test_unauthenticated_requests_get_401(self):
        c = self.h.client()
        for path in ("/api/session", "/api/investigations", f"/api/investigations/{RECORD['investigation_id']}", "/api/events", "/api/usage"):
            self.assertEqual(c.get(path).status_code, 401, path)


class TenantIsolationTests(ApiBase):
    def test_list_and_read_use_the_session_tenant_only(self):
        c, _ = self.h.login(tenant="tenant-a")
        rows = c.get("/api/investigations").json()["items"]
        self.assertEqual([r["investigation_id"] for r in rows], [RECORD["investigation_id"]])
        self.assertTrue(all(call[1] == "tenant-a" for call in self.h.store.calls))

    def test_other_tenants_object_looks_missing(self):
        c, _ = self.h.login(tenant="tenant-a")
        r = c.get("/api/investigations/inv-bbbbbbbb")
        miss = c.get("/api/investigations/inv-zzzzzzzz")
        self.assertEqual((r.status_code, miss.status_code), (404, 404))
        self.assertEqual(r.json()["error"], miss.json()["error"])
        self.assertEqual(c.get("/api/investigations/inv-bbbbbbbb/chat").status_code, 404)

    def test_other_tenant_cannot_be_chatted_or_cancelled(self):
        c, csrf = self.h.login(role="tenant-admin", tenant="tenant-a")
        self.assertEqual(post(c, "/api/investigations/inv-bbbbbbbb/chat", csrf, {"message": "hi"}).status_code, 404)
        self.assertEqual(post(c, "/api/investigations/inv-bbbbbbbb/cancel", csrf, {}).status_code, 404)
        self.assertEqual(self.h.supervisor.sent, [])

    def test_no_endpoint_accepts_a_tenant_id(self):
        c, csrf = self.h.login()
        r = post(c, "/api/investigations", csrf, {"question": "q", "tenant_id": "tenant-b"}, {"Idempotency-Key": KEY})
        self.assertEqual(r.status_code, 422)
        r = post(c, f"/api/investigations/{RECORD['investigation_id']}/chat", csrf, {"message": "q", "tenant": "tenant-b"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.h.supervisor.sent, [])
        # a tenant query parameter or header changes nothing
        c.get("/api/investigations?tenant_id=tenant-b", headers={"X-Tenant-Id": "tenant-b"})
        self.assertTrue(all(call[1] == "tenant-a" for call in self.h.store.calls))

    def test_foreign_cursor_is_refused(self):
        from app.tenant_store import encode_cursor
        c, _ = self.h.login(tenant="tenant-a")
        cur = encode_cursor({"tenant_id": "tenant-b", "investigation_id": "inv-bbbbbbbb"})
        self.assertEqual(c.get(f"/api/investigations?cursor={cur}").status_code, 400)
        self.assertEqual(c.get("/api/investigations?cursor=%%%").status_code, 400)

    def test_malformed_ids_are_not_found(self):
        c, _ = self.h.login()
        for bad in ("inv-%2e%2e", "INV-ABCDEFGH", "x", "inv-" + "a" * 60):
            self.assertEqual(c.get(f"/api/investigations/{bad}").status_code, 404, bad)

    def test_tenant_b_user_sees_only_tenant_b(self):
        c, _ = self.h.login(tenant="tenant-b")
        self.assertEqual([r["investigation_id"] for r in c.get("/api/investigations").json()["items"]], ["inv-bbbbbbbb"])
        self.assertEqual(c.get(f"/api/investigations/{RECORD['investigation_id']}").status_code, 404)

    def test_response_carries_no_tenant_id_or_storage_fields(self):
        c, _ = self.h.login(role="tenant-admin")
        body = c.get(f"/api/investigations/{RECORD['investigation_id']}").text
        for forbidden in ('"tenant_id"', "ttl_epoch", "record_s3_key"):
            self.assertNotIn(forbidden, body)


class StartTests(ApiBase):
    def wait(self):
        self.h.deps.executor.shutdown(wait=True)

    def test_start_returns_at_once_and_calls_the_supervisor_in_the_background(self):
        import re
        c, csrf = self.h.login()
        r = post(c, "/api/investigations", csrf, {"question": " why is checkout slow? ", "service_hint": "storefront"}, {"Idempotency-Key": KEY})
        self.assertEqual(r.status_code, 202)
        inv = r.json()["investigation_id"]
        self.assertRegex(inv, r"^inv-[0-9a-z]{8,32}$")
        self.assertEqual(r.json()["status"], "starting")
        self.wait()
        sent = self.h.supervisor.sent[0]
        body = sent["body"]
        self.assertEqual((body["task"], body["to_agent"], body["investigation_id"], body["schema_version"]), ("start_investigation", "supervisor", inv, "1.0"))
        self.assertEqual(body["payload"], {"trigger": {"type": "on_demand", "question": "why is checkout slow?", "service": "storefront"}})
        self.assertNotIn("tenant", json.dumps(body))                     # the supervisor derives the tenant from the token
        self.assertEqual(sent["token"].count("."), 2)                    # a bearer JWT, not a session id
        self.assertEqual(self.h.sessions.owner("tenant-a", inv), "user-1")

    def test_request_follows_the_a2a_envelope_contract(self):
        try:
            from tests.contract import validator
        except ImportError:
            self.skipTest("jsonschema not installed")
        c, csrf = self.h.login()
        post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY})
        self.wait()
        body = self.h.supervisor.sent[0]["body"]
        v = validator("a2a_request", "a2a-envelope.schema.json")
        self.assertEqual(list(v.iter_errors(body)), [])

    def test_idempotency_key_is_required_and_replays(self):
        c, csrf = self.h.login()
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "q"}).status_code, 400)
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": "short"}).status_code, 400)
        r1 = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY})
        r2 = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY})
        self.assertEqual((r1.status_code, r2.status_code, r2.headers.get("idempotent-replay")), (202, 200, "true"))
        self.assertEqual(r1.json(), r2.json())
        self.wait()
        self.assertEqual(len(self.h.supervisor.sent), 1)

    def test_unavailable_supervisor_reports_503_and_allows_retry(self):
        h = Harness(supervisor_ready=False)
        c, csrf = h.login()
        r = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY})
        self.assertEqual((r.status_code, r.json()["error"]), (503, "investigation_service_unavailable"))
        h.supervisor.ready = True
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY}).status_code, 202)

    def test_background_failure_is_logged_not_raised(self):
        c, csrf = self.h.login()
        self.h.supervisor.fail = SupervisorUnavailable("boom")
        r = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": KEY})
        self.assertEqual(r.status_code, 202)                              # the browser then sees that no record appears
        self.wait()

    def test_input_validation(self):
        c, csrf = self.h.login()
        h = {"Idempotency-Key": KEY}
        for body in ({}, {"question": ""}, {"question": "x" * 501}, {"question": 5}, {"question": "q", "service_hint": "not-a-service"}, {"question": "q", "service_hint": "../x"}):
            self.assertIn(post(c, "/api/investigations", csrf, body, h).status_code, (422,), body)
        self.assertEqual(self.h.supervisor.sent, [])

    def test_start_rate_limit_per_user(self):
        c, csrf = self.h.login()
        codes = [post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": f"{KEY}{i}"}).status_code for i in range(8)]
        self.assertEqual(codes[:6], [202] * 6)
        self.assertIn(429, codes[6:])

    def test_features_report_what_the_supervisor_supports(self):
        h = Harness(supervisor_tasks=("start_investigation",))
        c, csrf = h.login()
        f = c.get("/api/session").json()["features"]
        self.assertEqual(f, {"start": True, "chat": False, "cancel": False})
        h.store.items["tenant-a"] = {RECORD["investigation_id"]: item_from(RECORD)}
        self.assertEqual(post(c, f"/api/investigations/{RECORD['investigation_id']}/chat", csrf, {"message": "hi"}).status_code, 501)
        rec = {**RECORD, "investigation_id": "inv-running1", "status": "running"}
        h.store.items["tenant-a"]["inv-running1"] = item_from(rec, status="running")
        self.assertEqual(post(c, "/api/investigations/inv-running1/cancel", csrf, {}).status_code, 501)

    def test_runtime_url_is_built_from_the_arn(self):
        s = Settings(supervisor_runtime_arn="arn:aws:bedrock-agentcore:us-east-1:000000000000:runtime/sre2_dev_supervisor-AbC")
        u = SupervisorClient(s).url
        self.assertTrue(u.startswith("https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/arn%3Aaws%3Abedrock-agentcore"))
        self.assertTrue(u.endswith("/invocations?qualifier=DEFAULT"))


class ChatTests(ApiBase):
    def test_chat_stores_user_message_and_forwards_in_background(self):
        c, csrf = self.h.login()
        r = post(c, f"/api/investigations/{RECORD['investigation_id']}/chat", csrf, {"message": "why H1?"})
        self.assertEqual(r.status_code, 202)
        self.h.deps.executor.shutdown(wait=True)
        self.assertEqual(self.h.store.chat[("tenant-a", RECORD["investigation_id"])][0]["content"], "why H1?")
        self.assertEqual(self.h.supervisor.sent[0]["body"]["task"], "answer_followup")
        self.assertNotIn("tenant", json.dumps(self.h.supervisor.sent[0]["body"]))

    def test_failed_followup_leaves_a_fixed_notice(self):
        c, csrf = self.h.login()
        self.h.supervisor.fail = SupervisorUnavailable("x")
        post(c, f"/api/investigations/{RECORD['investigation_id']}/chat", csrf, {"message": "hi"})
        self.h.deps.executor.shutdown(wait=True)
        last = self.h.store.chat[("tenant-a", RECORD["investigation_id"])][-1]
        self.assertEqual(last["role"], "assistant")
        self.assertIn("could not be answered", last["content"])

    def test_transcript_is_sanitized(self):
        self.h.store.chat[("tenant-a", RECORD["investigation_id"])] = [{"sk": "1", "role": "assistant", "content": "see ![x](https://evil.example/?d=secret) now"}]
        c, _ = self.h.login(role="viewer")
        out = c.get(f"/api/investigations/{RECORD['investigation_id']}/chat").json()
        self.assertNotIn("evil.example", json.dumps(out))
        self.assertEqual(out["links_removed"], 1)


class KeepaliveAndChatRules(ApiBase):
    def test_http_client_enables_tcp_keepalive(self):
        import socket
        from app.supervisor_client import keepalive_options
        opts = keepalive_options()
        self.assertIn((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1), opts)
        self.assertGreaterEqual(len(opts), 3)                               # idle, interval and count are set where the platform has them
        c = SupervisorClient(Settings(supervisor_url="https://x.test/i"))
        self.assertIsNotNone(c.http)

    def test_chat_needs_a_finished_record(self):
        rec = {**RECORD, "investigation_id": "inv-running1", "status": "running"}
        self.h.store.items["tenant-a"]["inv-running1"] = item_from(rec, status="running")
        c, csrf = self.h.login()
        self.assertEqual(post(c, "/api/investigations/inv-running1/chat", csrf, {"message": "hi"}).status_code, 409)
        self.assertEqual(self.h.supervisor.sent, [])
        self.assertEqual(post(c, f"/api/investigations/{RECORD['investigation_id']}/chat", csrf, {"message": "hi"}).status_code, 202)


class SupervisorClientTests(unittest.TestCase):
    """The HTTP port against a mock runtime."""
    def client(self, handler, **kw):
        s = Settings(supervisor_url="https://runtime.test/invocations?qualifier=DEFAULT", **kw)
        return SupervisorClient(s, httpx.Client(transport=httpx.MockTransport(handler)))

    def test_request_shape_and_bearer(self):
        seen = {}
        def handler(req):
            seen["auth"], seen["sid"], seen["body"] = req.headers["authorization"], req.headers["x-amzn-bedrock-agentcore-runtime-session-id"], json.loads(req.content)
            return httpx.Response(200, json={"status": "ok"})
        self.client(handler).start("tok", "tenant-a", "inv-abcd1234", "why", None)
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertGreaterEqual(len(seen["sid"]), 33)
        self.assertEqual(seen["body"]["payload"], {"trigger": {"type": "on_demand", "question": "why"}})

    def test_session_ids_differ_by_tenant(self):
        self.assertNotEqual(runtime_session_id("tenant-a", "inv-aaaaaaaa"), runtime_session_id("tenant-b", "inv-aaaaaaaa"))

    def test_errors(self):
        for status, exc in ((500, SupervisorUnavailable), (503, SupervisorUnavailable), (403, SupervisorRejected), (429, SupervisorRejected)):
            with self.assertRaises(exc):
                self.client(lambda req, s=status: httpx.Response(s, json={})).start("t", "tenant-a", "inv-abcd1234", "q", None)
        def boom(req):
            raise httpx.ConnectError("x")
        with self.assertRaises(SupervisorUnavailable):
            self.client(boom).start("t", "tenant-a", "inv-abcd1234", "q", None)

    def test_not_configured_and_unsupported_tasks(self):
        with self.assertRaises(SupervisorUnavailable):
            SupervisorClient(Settings()).start("t", "tenant-a", "inv-abcd1234", "q", None)
        c = self.client(lambda req: httpx.Response(200, json={}))
        with self.assertRaises(SupervisorUnsupported):
            c.followup("t", "tenant-a", "inv-abcd1234", "m")
        with self.assertRaises(SupervisorUnsupported):
            c.cancel("t", "tenant-a", "inv-abcd1234")


class RecordContractTests(ApiBase):
    """The BFF consumes records that follow contracts/investigation.schema.json (checked when jsonschema is installed)."""
    def test_example_records_conform_and_render(self):
        try:
            from tests.contract import validator
        except ImportError:
            self.skipTest("jsonschema not installed")
        v = validator("investigation_record")
        for rec in (RECORD, ABSTAINED):
            self.assertEqual(list(v.iter_errors(rec)), [])
        c, _ = self.h.login(role="viewer")
        out = c.get(f"/api/investigations/{RECORD['investigation_id']}").json()["record"]
        self.assertEqual(out["conclusion"]["outcome"], "concluded")
        self.assertEqual(len(out["hypotheses"]), len(RECORD["hypotheses"]))
        self.assertEqual(out["proposals"][0]["executed"], False)
        self.assertTrue(out["proposals"][0]["requires_human_approval"])

    def test_abstention_is_rendered_as_a_result(self):
        self.h.store.items["tenant-a"][ABSTAINED["investigation_id"]] = item_from(ABSTAINED)
        c, _ = self.h.login(role="viewer")
        out = c.get(f"/api/investigations/{ABSTAINED['investigation_id']}").json()["record"]
        self.assertEqual(out["status"], "abstained")
        self.assertEqual(out["conclusion"]["outcome"], "abstained")
        self.assertTrue(out["conclusion"]["abstention_reason"])

    def test_cost_and_requester_are_admin_only(self):
        rec = copy.deepcopy(RECORD); rec["trigger"] = {"type": "on_demand", "requested_by_sub": "u-9", "question": "q"}
        self.h.store.items["tenant-a"][RECORD["investigation_id"]] = item_from(rec)
        viewer, _ = self.h.login(role="viewer")
        admin, _ = self.h.login(role="tenant-admin", sub="adm")
        v = viewer.get(f"/api/investigations/{RECORD['investigation_id']}").json()["record"]
        a = admin.get(f"/api/investigations/{RECORD['investigation_id']}").json()["record"]
        self.assertNotIn("cost_usd_estimate", v["usage"]); self.assertNotIn("requested_by_sub", v["trigger"])
        self.assertIn("cost_usd_estimate", a["usage"]); self.assertIn("requested_by_sub", a["trigger"])

    def test_live_status_comes_from_top_level_attributes(self):
        it = item_from(RECORD, status="timed_out", terminal_reason="wall_clock")
        self.h.store.items["tenant-a"][RECORD["investigation_id"]] = it
        c, _ = self.h.login(role="viewer")
        out = c.get(f"/api/investigations/{RECORD['investigation_id']}").json()["record"]
        self.assertEqual((out["status"], out["terminal_reason"]), ("timed_out", "wall_clock"))

    def test_large_record_in_s3_is_reported_not_faked(self):
        self.h.store.items["tenant-a"][RECORD["investigation_id"]] = item_from(RECORD, record_s3_key="investigations-archive/x")
        c, _ = self.h.login(role="viewer")
        self.assertEqual(c.get(f"/api/investigations/{RECORD['investigation_id']}").status_code, 502)


class UsageTests(ApiBase):
    def test_usage_reports_real_zeroes_when_nothing_was_spent(self):
        c, _ = self.h.login(role="tenant-admin")
        u = c.get("/api/usage").json()
        self.assertEqual((u["spent_usd"], u["investigations"], u["daily_budget_usd"]), (0, 0, 5))


if __name__ == "__main__":
    unittest.main()
