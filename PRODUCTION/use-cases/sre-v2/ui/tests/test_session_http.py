import json
import unittest

from tests.helpers import Harness, post
from tests.test_api import RECORD, item_from


class SessionLifetimeTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.h.store.items["tenant-a"] = {RECORD["investigation_id"]: item_from(RECORD)}
        self.h_clients = []
        real = self.h.login
        def tracked(*a, **k):
            c, csrf = real(*a, **k)
            self.h_clients.append(c)
            return c, csrf
        self.h.login = tracked

    def active_for(self, seconds):
        while seconds > 0:
            step = min(seconds, 20 * 60)
            self.h.clock.advance(step)
            seconds -= step
            for client in self.h_clients:
                client.get("/api/session")

    def test_idle_timeout_30_minutes(self):
        c, _ = self.h.login()
        self.h.clock.advance(29 * 60)
        self.assertEqual(c.get("/api/investigations").status_code, 200)       # activity resets the idle timer
        self.h.clock.advance(29 * 60)
        self.assertEqual(c.get("/api/investigations").status_code, 200)
        self.h.clock.advance(31 * 60)
        self.assertEqual(c.get("/api/investigations").status_code, 401)

    def test_absolute_timeout_8_hours_even_when_active(self):
        c, _ = self.h.login()
        for _ in range(17):                                                    # 17 x 28 min = 7.9 h of steady activity
            self.h.clock.advance(28 * 60)
            self.assertEqual(c.get("/api/investigations").status_code, 200)
        self.h.clock.advance(28 * 60)
        self.assertEqual(c.get("/api/investigations").status_code, 401)

    def test_absolute_limit_is_enforced_at_exactly_8_hours(self):
        c, _ = self.h.login()
        self.h.clock.advance(8 * 3600 - 5)
        # keep idle fresh then cross the limit
        self.h.sessions.load(c.cookies.get("__Host-sre2_session"))
        self.h.clock.advance(10)
        self.assertEqual(c.get("/api/investigations").status_code, 401)

    def test_server_side_session_holds_the_tokens_not_the_browser(self):
        c, _ = self.h.login()
        cookie = c.cookies.get("__Host-sre2_session")
        blob = json.dumps(list(self.h.kv.items.keys()))
        self.assertNotIn(cookie, blob)                                         # table keys are hashes of the cookie
        self.assertEqual(len(cookie), 43)
        stored = [v for k, (v, _) in self.h.kv.items.items() if k.startswith("sess#")][0]
        self.assertTrue(stored["access_token"].count(".") == 2)
        self.assertNotIn(stored["access_token"], json.dumps(c.get("/api/session").json()))

    def test_access_token_refresh_keeps_the_session_and_picks_up_role_changes(self):
        c, csrf = self.h.login(role="operator")
        self.h.supervisor.ready = True
        self.active_for(3500)                                                  # the 60-minute access token is about to expire
        self.h.cognito.profile["role"] = "viewer"
        r = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": "k" * 20})
        self.assertEqual(self.h.cognito.refreshes, 1)
        self.assertEqual(r.status_code, 202)
        self.assertEqual(c.get("/api/session").json()["role"], "viewer")       # role from the refreshed claim; later start is refused
        self.assertEqual(post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": "j" * 20}).status_code, 403)

    def test_refresh_that_changes_tenant_kills_the_session(self):
        c, csrf = self.h.login()
        self.active_for(3500)
        self.h.cognito.profile["tenant"] = "tenant-b"
        r = post(c, "/api/investigations", csrf, {"question": "q"}, {"Idempotency-Key": "k" * 20})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(c.get("/api/session").status_code, 401)

    def test_replayed_old_cookie_after_logout_fails(self):
        c, csrf = self.h.login()
        old = c.cookies.get("__Host-sre2_session")
        post(c, "/auth/logout", csrf, {})
        c2 = self.h.client()
        c2.cookies.set("__Host-sre2_session", old, domain="ui.test")
        self.assertEqual(c2.get("/api/session").status_code, 401)

    def test_oversized_or_junk_cookie_is_rejected_quietly(self):
        c = self.h.client()
        c.cookies.set("__Host-sre2_session", "x" * 500, domain="ui.test")
        self.assertEqual(c.get("/api/session").status_code, 401)


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.h.store.items["tenant-a"] = {"inv-aaaaaaaa": {"tenant_id": "tenant-a", "investigation_id": "inv-aaaaaaaa", "status": "running", "phase": "gathering evidence"}}
        self.h.store.items["tenant-b"] = {"inv-bbbbbbbb": {"tenant_id": "tenant-b", "investigation_id": "inv-bbbbbbbb", "status": "running", "phase": "secret b"}}

    def read(self, c, n=6):
        out = []
        with c.stream("GET", "/api/events") as r:
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
            self.assertIn("no-store", r.headers["cache-control"])
            for line in r.iter_lines():
                out.append(line)
                if len(out) >= n:
                    break
        return out

    def test_stream_emits_status_events_for_own_tenant_only(self):
        c, _ = self.h.login(role="viewer")
        text = "\n".join(self.read(c, 8))
        self.assertIn("event: status", text)
        self.assertIn("inv-aaaaaaaa", text)
        self.assertIn("gathering evidence", text)
        self.assertNotIn("inv-bbbbbbbb", text)
        self.assertNotIn("secret b", text)

    def test_events_carry_ids_and_status_never_evidence(self):
        self.h.store.items["tenant-a"]["inv-aaaaaaaa"]["record"] = {"evidence": [{"observation": "LOG SECRET"}]}
        c, _ = self.h.login(role="viewer")
        self.assertNotIn("LOG SECRET", "\n".join(self.read(c, 8)))

    def test_stream_ends_when_session_expires(self):
        c, _ = self.h.login(role="viewer")
        self.h.clock.advance(31 * 60)
        r = c.get("/api/events")
        self.assertEqual(r.status_code, 401)

    def test_limit_of_streams_per_session(self):
        c, _ = self.h.login(role="viewer")
        sess = self.h.sessions.load(c.cookies.get("__Host-sre2_session"), touch=False)
        self.h.deps.sse_open[sess.sid_hash] = 2
        self.assertEqual(c.get("/api/events").status_code, 429)


if __name__ == "__main__":
    unittest.main()
