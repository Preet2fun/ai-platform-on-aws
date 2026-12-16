"""Test harness: a fake Cognito (real RS256 signatures, PKCE check), fake tables and a fake supervisor. Nothing here ships in the image's runtime path."""
from __future__ import annotations
import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import Deps, RateLimiter, create_app
from app.oidc import AuthError, TokenVerifier
from app.sessions import MemoryKV, SessionManager
from app.supervisor_client import SupervisorClient

ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TEST"
CLIENT = "testclient123"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KEY2 = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWKS = {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1", "alg": "RS256", "use": "sig"}]}


class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now

    def advance(self, s):
        self.now += s


def token(use: str, sub="user-1", tenant="tenant-a", role="operator", nonce=None, key=KEY, kid="k1", issuer=ISSUER, client=CLIENT, exp_in=3600, extra=None):
    now = int(time.time())
    claims = {"sub": sub, "iss": issuer, "token_use": use, "iat": now, "exp": now + exp_in, "tenant_id": tenant, "role": role}
    if tenant is None:
        claims.pop("tenant_id")
    if role is None:
        claims.pop("role")
    if use == "id":
        claims["aud"] = client
        if nonce:
            claims["nonce"] = nonce
    else:
        claims["client_id"] = client
        claims["scope"] = "openid"
    claims.update(extra or {})
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


class FakeCognito:
    def __init__(self):
        self.challenges, self.next = {}, {}
        self.revoked, self.refreshes = [], 0
        self.profile = dict(sub="user-1", tenant="tenant-a", role="operator")
        self.override = {}

    def idp_authorize(self, url: str) -> tuple[str, str]:
        """What Cognito would do after the user signs in: issue a code bound to the PKCE challenge. Returns (code, nonce)."""
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        assert q["code_challenge_method"] == "S256" and q["response_type"] == "code" and q["client_id"] == CLIENT
        code = "code-" + q["state"][:8]
        self.challenges[code] = q["code_challenge"]
        self.next[code] = (q["nonce"], dict(self.profile), dict(self.override))
        return code, q["nonce"]

    def exchange_code(self, code, verifier):
        if code not in self.challenges:
            raise AuthError("bad code")
        want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        if want != self.challenges.pop(code):
            raise AuthError("pkce mismatch")
        nonce, p, ov = self.next.pop(code)
        idk = dict(nonce=nonce, sub=p["sub"], tenant=p["tenant"], role=p["role"])
        idk.update(ov.get("id", {}))
        ack = dict(sub=p["sub"], tenant=p["tenant"], role=p["role"])
        ack.update(ov.get("access", {}))
        return {"id_token": token("id", **idk), "access_token": token("access", **ack), "refresh_token": "refresh-" + p["sub"]}

    def refresh(self, rt):
        self.refreshes += 1
        p = self.profile
        return {"access_token": token("access", sub=p["sub"], tenant=p["tenant"], role=p["role"]), "id_token": token("id", sub=p["sub"], tenant=p["tenant"], role=p["role"], nonce="x")}

    def revoke(self, rt):
        self.revoked.append(rt)


class FakeStore:
    """Holds items per tenant exactly as the investigations table would; refuses cross-tenant access like the IAM condition does."""
    def __init__(self):
        self.tenants = {"tenant-a": {"tenant_id": "tenant-a", "status": "active", "display_name": "Tenant A", "services": ["storefront", "inventory"], "daily_budget_usd": 5},
                        "tenant-b": {"tenant_id": "tenant-b", "status": "active", "display_name": "Tenant B", "services": ["storefront"]}}
        self.items, self.chat, self.calls = {}, {}, []
        self.budget = {}

    def tenant_item(self, t):
        return self.tenants.get(t)

    def add(self, tenant, inv, **kw):
        self.items.setdefault(tenant, {})[inv] = {"tenant_id": tenant, "investigation_id": inv, **kw}

    def list_investigations(self, tenant, limit, cursor):
        self.calls.append(("list", tenant))
        if cursor:
            from app.tenant_store import decode_cursor
            decode_cursor(cursor, tenant)
        return sorted(self.items.get(tenant, {}).values(), key=lambda i: i["investigation_id"], reverse=True)[:limit], None

    def get_investigation(self, tenant, inv):
        self.calls.append(("get", tenant, inv))
        return self.items.get(tenant, {}).get(inv)

    def status_snapshot(self, tenant):
        return [{k: v for k, v in i.items() if k in ("investigation_id", "status", "terminal_reason", "phase", "ended_at")} for i in self.items.get(tenant, {}).values()]

    def chat_list(self, tenant, inv, limit=100):
        return self.chat.get((tenant, inv), [])

    def chat_append(self, tenant, inv, content):
        self.chat.setdefault((tenant, inv), []).append({"sk": f"{len(self.chat.get((tenant, inv), [])):04d}", "role": "user", "content": content})
        return "m1"

    def chat_append_assistant(self, tenant, inv, content):
        self.chat.setdefault((tenant, inv), []).append({"sk": "zz", "role": "assistant", "content": content})
        return "m2"

    def budget_today(self, tenant):
        return self.budget.get(tenant, {})


class FakeSupervisor(SupervisorClient):
    def __init__(self, settings, ready=True):
        self.s, self.ready, self.sent = settings, ready, []
        self.fail = None

    @property
    def configured(self):
        return self.ready

    def _call(self, access_token, tenant, investigation_id, body, timeout=None):
        self.sent.append({"token": access_token, "tenant": tenant, "investigation_id": investigation_id, "body": body})
        if self.fail:
            raise self.fail
        if body["task"] == "start_investigation":
            return {"investigation_id": investigation_id, "status": "running"}
        return {"status": "cancel_requested"}


class Harness:
    def __init__(self, supervisor_ready=True, **settings_kw):
        kw = dict(public_base_url="https://ui.test", cognito_domain="auth.test", issuer=ISSUER, ui_client_id=CLIENT, sse_poll_seconds=0.01, sse_max_seconds=1,
                  supervisor_tasks=("start_investigation", "answer_followup", "cancel_investigation"))
        kw.update(settings_kw)
        self.settings = Settings(**kw)
        self.clock = Clock()
        self.kv = MemoryKV()
        self.sessions = SessionManager(self.kv, self.settings.idle_timeout_s, self.settings.absolute_timeout_s, self.settings.login_ttl_s, clock=self.clock)
        self.cognito = FakeCognito()
        self.store = FakeStore()
        self.supervisor = FakeSupervisor(self.settings, supervisor_ready)
        verifier = TokenVerifier(self.settings, jwks=JWKS)
        self.deps = Deps(settings=self.settings, sessions=self.sessions, verifier=verifier, cognito=self.cognito, store=self.store,
                         supervisor=self.supervisor, limiter=RateLimiter(self.clock), clock=self.clock)
        self.app = create_app(self.deps)

    def client(self) -> TestClient:
        return TestClient(self.app, base_url="https://ui.test", follow_redirects=False)

    def login(self, role="operator", sub="user-1", tenant="tenant-a"):
        """Full browser login through the BFF with the fake IdP. Returns (client, csrf_token)."""
        self.cognito.profile = dict(sub=sub, tenant=tenant, role=role)
        c = self.client()
        r = c.get("/auth/login")
        assert r.status_code == 302, r.text
        code, _ = self.cognito.idp_authorize(r.headers["location"])
        state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
        r2 = c.get(f"/auth/callback?code={code}&state={state}")
        assert r2.status_code == 302 and r2.headers["location"] == "/", (r2.status_code, r2.text)
        info = c.get("/api/session").json()
        return c, info["csrf_token"]


def post(c, path, csrf, body, headers=None):
    h = {"X-CSRF-Token": csrf, "Content-Type": "application/json", "Origin": "https://ui.test"}
    h.update(headers or {})
    return c.post(path, content=json.dumps(body), headers=h)
