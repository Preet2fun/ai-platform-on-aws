import unittest
from urllib.parse import parse_qs, urlparse

from tests.helpers import CLIENT, ISSUER, KEY2, Harness, token


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()

    def start(self):
        c = self.h.client()
        r = c.get("/auth/login")
        q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
        return c, r, q

    def test_authorize_request_uses_pkce_state_nonce_and_exact_redirect(self):
        c, r, q = self.start()
        self.assertTrue(r.headers["location"].startswith("https://auth.test/oauth2/authorize?"))
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertEqual(q["redirect_uri"], "https://ui.test/auth/callback")
        self.assertGreaterEqual(len(q["state"]), 32)
        self.assertGreaterEqual(len(q["nonce"]), 32)
        cookie = r.headers["set-cookie"].lower()
        self.assertIn("__host-sre2_login=", cookie)
        for flag in ("httponly", "secure", "samesite=lax", "path=/"):
            self.assertIn(flag, cookie)

    def test_happy_path_sets_hardened_session_cookie_and_fixed_redirect(self):
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        r2 = c.get(f"/auth/callback?code={code}&state={q['state']}")
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(r2.headers["location"], "/")
        cookies = [v.lower() for k, v in r2.headers.multi_items() if k == "set-cookie"]
        sess = [x for x in cookies if x.startswith("__host-sre2_session=")][0]
        for flag in ("httponly", "secure", "samesite=lax", "path=/"):
            self.assertIn(flag, sess)
        self.assertNotIn("domain=", sess)
        me = c.get("/api/session").json()
        self.assertEqual((me["role"], me["tenant_name"]), ("operator", "Tenant A"))
        self.assertNotIn("access_token", json_text(me))

    def test_no_redirect_parameter_is_honoured(self):
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        r2 = c.get(f"/auth/callback?code={code}&state={q['state']}&redirect=https://evil.example&next=//evil.example")
        self.assertEqual(r2.headers["location"], "/")

    def test_state_without_login_cookie_is_refused(self):
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        other = self.h.client()                                           # another browser, same state: login CSRF
        r2 = other.get(f"/auth/callback?code={code}&state={q['state']}")
        self.assertEqual(r2.status_code, 400)
        self.assertEqual(other.get("/api/session").status_code, 401)

    def test_state_is_single_use(self):
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        self.assertEqual(c.get(f"/auth/callback?code={code}&state={q['state']}").status_code, 302)
        self.assertEqual(c.get(f"/auth/callback?code={code}&state={q['state']}").status_code, 400)

    def test_wrong_state_and_missing_code_are_refused(self):
        c, r, q = self.start()
        self.assertEqual(c.get("/auth/callback?code=x&state=wrong").status_code, 400)
        c, r, q = self.start()
        self.assertEqual(c.get(f"/auth/callback?state={q['state']}").status_code, 400)
        c, r, q = self.start()
        self.assertEqual(c.get(f"/auth/callback?error=access_denied&state={q['state']}").status_code, 400)

    def test_failure_page_is_generic(self):
        c = self.h.client()
        r = c.get("/auth/callback?code=x&state=y")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Request id:", r.text)
        for leak in ("Traceback", "AuthError", "nonce", "state mismatch"):
            self.assertNotIn(leak, r.text)

    def login_with(self, **override):
        self.h.cognito.override = override
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        return c, c.get(f"/auth/callback?code={code}&state={q['state']}")

    def test_token_defects_are_refused(self):
        bad = {
            "foreign signing key": {"access": {"key": KEY2}},
            "unknown kid": {"access": {"kid": "zzz"}},
            "wrong issuer": {"id": {"issuer": "https://evil.example/pool"}},
            "wrong client": {"access": {"client": "other"}},
            "expired": {"access": {"exp_in": -600}},
            "no tenant claim": {"access": {"tenant": None}},
            "no role claim": {"access": {"role": None}},
            "malformed tenant": {"access": {"tenant": "Tenant A; drop"}},
            "machine role trigger": {"access": {"role": "trigger"}},
            "machine role eval": {"access": {"role": "eval"}},
            "unknown role": {"access": {"role": "root"}},
            "subject differs": {"access": {"sub": "someone-else"}},
            "id tenant differs": {"id": {"tenant": "tenant-b"}},
        }
        for name, ov in bad.items():
            with self.subTest(name):
                c, r2 = self.login_with(**ov)
                self.assertEqual(r2.status_code, 400, name)
                self.assertEqual(c.get("/api/session").status_code, 401)

    def test_access_token_in_place_of_id_token_is_refused(self):
        h = self.h
        orig = h.cognito.exchange_code
        def swapped(code, verifier):
            t = orig(code, verifier)
            t["id_token"] = t["access_token"]
            return t
        h.cognito.exchange_code = swapped
        c, r, q = self.start()
        code, _ = h.cognito.idp_authorize(r.headers["location"])
        self.assertEqual(c.get(f"/auth/callback?code={code}&state={q['state']}").status_code, 400)

    def test_wrong_nonce_is_refused(self):
        self.h.cognito.override = {"id": {"nonce": "attacker-nonce"}}
        c, r, q = self.start()
        code, _ = self.h.cognito.idp_authorize(r.headers["location"])
        self.assertEqual(c.get(f"/auth/callback?code={code}&state={q['state']}").status_code, 400)

    def test_pkce_verifier_mismatch_is_refused(self):
        h = self.h
        c, r, q = self.start()
        code, _ = h.cognito.idp_authorize(r.headers["location"])
        h.cognito.challenges[code] = "not-the-challenge"
        self.assertEqual(c.get(f"/auth/callback?code={code}&state={q['state']}").status_code, 400)

    def test_suspended_or_unknown_tenant_gets_no_session(self):
        self.h.store.tenants["tenant-a"]["status"] = "suspended"
        c, r2 = self.login_with()
        self.assertEqual(r2.status_code, 400)
        self.h.store.tenants.pop("tenant-a")
        self.h.deps._tenants.clear()
        c, r2 = self.login_with()
        self.assertEqual(r2.status_code, 400)

    def test_every_login_creates_a_new_session_id(self):
        ids = set()
        for _ in range(3):
            c, _csrf = self.h.login()
            ids.add(c.cookies.get("__Host-sre2_session"))
        self.assertEqual(len(ids), 3)
        self.assertTrue(all(len(i) >= 40 for i in ids))

    def test_tenant_suspension_ends_a_live_session(self):
        c, _ = self.h.login()
        self.assertEqual(c.get("/api/investigations").status_code, 200)
        self.h.store.tenants["tenant-a"]["status"] = "suspended"
        self.h.clock.advance(61)                                         # registry cache is 60 s
        self.assertEqual(c.get("/api/investigations").status_code, 401)


def json_text(o):
    import json
    return json.dumps(o)


if __name__ == "__main__":
    unittest.main()
