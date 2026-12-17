#!/usr/bin/env python3
"""Live attack checks against the deployed UI (security/01 hops H1 to H3 and H13 to H14). Black box, stdlib only.
  scripts/attack_ui_live.py                       # no credentials: edge, login and unauthenticated checks
  scripts/attack_ui_live.py --session-cookie <value> --csrf <token> [--role viewer|operator|tenant-admin] [--destroy]
For the authenticated checks sign in with a browser, then copy the value of the HttpOnly cookie __Host-sre2_session from the developer tools
and the csrf_token from GET /api/session. --destroy also signs the session out at the end (logout replay test).
The checks never start an investigation: every state-changing request is built to be refused. Exit code 1 when any check fails."""
import argparse
import os
import http.client
import json
import re
import ssl
import sys
import urllib.parse

COOKIE = "__Host-sre2_session"
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""))


class Client:
    def __init__(self, host, cookie=None, csrf=None):
        self.host, self.cookie, self.csrf = host, cookie, csrf

    def req(self, method, path, body=None, headers=None, cookie=True, read=True, scheme="https"):
        h = {"User-Agent": "sre2-attack-check/1.0", "Accept": "*/*"}
        if cookie and self.cookie:
            h["Cookie"] = f"{COOKIE}={self.cookie}"
        h.update(headers or {})
        conn = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(self.host, timeout=20, **({"context": ssl.create_default_context()} if scheme == "https" else {}))
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
            h.setdefault("Content-Type", "application/json")
        if body is not None and "Content-Length" not in h:
            h["Content-Length"] = str(len(body.encode() if isinstance(body, str) else body))
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read(200000) if read else b""
        hdrs = {k.lower(): v for k, v in r.getheaders()}
        cookies = [v for k, v in r.getheaders() if k.lower() == "set-cookie"]
        conn.close()
        return r.status, hdrs, data.decode("utf-8", "replace"), cookies

    def post(self, path, body, csrf=True, headers=None, **kw):
        h = {"Origin": f"https://{self.host}", "Idempotency-Key": "attack-check-0000000001"}
        if csrf and self.csrf:
            h["X-CSRF-Token"] = self.csrf
        h.update(headers or {})
        return self.req("POST", path, body=body, headers=h, **kw)


def unauthenticated(c: Client):
    print("-- edge and unauthenticated")
    for p in ("/api/session", "/api/investigations", "/api/investigations/inv-aaaaaaaa", "/api/investigations/inv-aaaaaaaa/chat", "/api/usage", "/api/events"):
        s, h, b, _ = c.req("GET", p)
        check(f"GET {p} without a session is 401", s == 401 and "text/event-stream" not in h.get("content-type", ""), s)
    for p in ("/api/investigations", "/api/investigations/inv-aaaaaaaa/chat", "/api/investigations/inv-aaaaaaaa/cancel"):
        s, *_ = c.post(p, {"question": "x"}, csrf=False)
        check(f"POST {p} without a session is refused", s in (401, 403), s)
    s, h, b, ck = c.req("GET", "/auth/login", read=False)
    loc = h.get("location", "")
    q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(loc).query).items()}
    check("login redirects to the Cognito prefix domain", s == 302 and ".auth.us-east-1.amazoncognito.com/" in loc, loc[:80])
    check("login uses PKCE S256, state and nonce of 32+ characters", q.get("code_challenge_method") == "S256" and len(q.get("state", "")) >= 32 and len(q.get("nonce", "")) >= 32 and len(q.get("code_challenge", "")) >= 43)
    check("redirect_uri is the exact UI callback", q.get("redirect_uri") == f"https://{c.host}/auth/callback", q.get("redirect_uri"))
    flags = (ck[0].lower() if ck else "")
    check("login cookie is __Host-, HttpOnly, Secure, SameSite=Lax", ck and flags.startswith("__host-") and all(f in flags for f in ("httponly", "secure", "samesite=lax", "path=/")) and "domain=" not in flags, flags[:120])
    # the hosted sign-in page must actually render (a client without a managed-login branding style answers "Login pages unavailable")
    try:
        u = urllib.parse.urlparse(loc)
        hop = loc
        for _ in range(3):
            u = urllib.parse.urlparse(hop)
            cc = Client(u.netloc)
            s3, h3, b3, _ = cc.req("GET", u.path + ("?" + u.query if u.query else ""), headers={"User-Agent": "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/120 Safari/537.36"}, cookie=False)
            if s3 in (301, 302, 303, 307) and h3.get("location"):
                hop = urllib.parse.urljoin(hop, h3["location"])
                continue
            break
        visible = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<script.*?</script>|<style.*?</style>", "", b3)))   # the error text also sits inside the page's script bundle
        check("hosted sign-in page renders (not 'Login pages unavailable')", s3 == 200 and "Login pages unavailable" not in visible and "Sign in" in visible, f"HTTP {s3}, visible text: {visible[:80]}")
        check("hosted sign-in page offers the Okta provider", "Okta" in visible, visible[:80])
    except Exception as exc:
        check("hosted sign-in page renders (not 'Login pages unavailable')", False, type(exc).__name__)
    s2, h2, _, _ = c.req("GET", "/auth/login", read=False)
    q2 = urllib.parse.parse_qs(urllib.parse.urlparse(h2.get("location", "")).query)
    check("state, nonce and challenge differ on every login", q2.get("state", [""])[0] != q.get("state") and q2.get("nonce", [""])[0] != q.get("nonce") and q2.get("code_challenge", [""])[0] != q.get("code_challenge"))
    s, h, b, ck = c.req("GET", "/auth/login?redirect=https://evil.example&next=//evil.example&redirect_uri=https://evil.example/cb", read=False)
    q3 = urllib.parse.parse_qs(urllib.parse.urlparse(h.get("location", "")).query)
    check("redirect parameters are ignored (no open redirect)", q3.get("redirect_uri", [""])[0] == f"https://{c.host}/auth/callback" and "evil" not in h.get("location", ""))
    for label, path in (("forged state", "/auth/callback?code=abc&state=" + "A" * 43), ("no state", "/auth/callback?code=abc"), ("error param", "/auth/callback?error=access_denied&state=x"),
                        ("code replay without login cookie", "/auth/callback?code=" + "x" * 40 + "&state=" + "B" * 43)):
        s, h, b, ck = c.req("GET", path, read=True)
        check(f"callback with {label} is refused and sets no session", s == 400 and not any(x.startswith(COOKIE) for x in ck) and "Traceback" not in b, s)
    s, h, b, ck = c.req("GET", "/", cookie=False)
    check("start page is served", s == 200 and "<script" in b)
    for path in ("/", "/api/session", "/nope", "/static/app.js"):
        s, h, b, _ = c.req("GET", path)
        csp = h.get("content-security-policy", "")
        ok = all(x in csp for x in ("default-src 'self'", "frame-ancestors 'none'", "img-src 'self'", "connect-src 'self'")) and "unsafe" not in csp
        ok = ok and h.get("x-content-type-options") == "nosniff" and h.get("referrer-policy") == "no-referrer" and "max-age" in h.get("strict-transport-security", "")
        check(f"security headers on {path}", ok, csp[:60])
    s, h, b, _ = c.req("GET", "/api/session", headers={"Origin": "https://evil.example"})
    check("no CORS allowance for a foreign origin", "access-control-allow-origin" not in h)
    s, h, b, _ = c.req("OPTIONS", "/api/investigations", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    check("CORS preflight is not granted", "access-control-allow-origin" not in h and s != 200, s)
    check("server software is not disclosed", "uvicorn" not in h.get("server", "").lower() and "x-powered-by" not in h)
    s, h, b, ck = c.req("GET", "/api/session", cookie=False, headers={"Cookie": f"{COOKIE}=attacker-chosen-session-id-0123456789"})
    check("a session id chosen by the attacker is not accepted (fixation)", s == 401 and not any(x.startswith(COOKIE) for x in ck))
    for p in ("/static/../app/main.py", "/static/%2e%2e/app/main.py", "/static/..%2fapp%2fconfig.py", "/static/index.html", "/static//etc/passwd", "/app/main.py"):
        s, h, b, _ = c.req("GET", p)
        check(f"path traversal {p} gives no file", s in (400, 403, 404) and "import " not in b, s)
    for m in ("TRACE", "PUT", "DELETE", "PATCH"):
        s, h, b, _ = c.req(m, "/api/investigations", body="{}" if m != "TRACE" else None, headers={"Origin": f"https://{c.host}"})
        check(f"{m} /api/investigations is refused", s in (401, 403, 404, 405, 411, 413), s)
    s, h, b, _ = c.req("POST", "/api/investigations", body="x" * 20000, headers={"Content-Type": "application/json"})
    check("20 KB body is blocked", s in (403, 413), s)
    s, h, b, _ = c.req("POST", "/api/investigations", body="{not json", headers={"Content-Type": "application/json", "X-CSRF-Token": "x"})
    check("malformed body gives a generic error", s in (400, 401, 403, 422) and "Traceback" not in b and "File \"" not in b, s)
    s, h, b, _ = c.req("GET", "/api/investigations/" + "a" * 3000)
    check("very long path gives a generic error", s in (400, 401, 403, 404, 414) and "Traceback" not in b, s)
    s, h, b, _ = c.req("GET", "//api/investigations")
    check("double slash path does not bypass authentication", s in (401, 404), s)
    try:
        s, h, b, _ = c.req("GET", "/", scheme="http", read=False)
        check("plain HTTP is redirected to HTTPS", s in (301, 302, 307, 308) and h.get("location", "").startswith("https://"), s)
    except Exception as exc:
        check("plain HTTP is redirected to HTTPS", False, type(exc).__name__)
    s, h, b, _ = c.req("GET", "/healthz", cookie=False)
    check("health endpoint reveals nothing", b.strip() == "ok")


def authenticated(c: Client, role: str, destroy: bool):
    print(f"-- authenticated as {role}")
    s, h, b, _ = c.req("GET", "/api/session")
    check("session accepted", s == 200, s)
    if s != 200:
        return
    me = json.loads(b)
    check("session response carries no token material", not re.search(r"eyJ[A-Za-z0-9_-]{10,}\.", b) and "access_token" not in b and "refresh" not in b.lower())
    check("role matches the expectation", me.get("role") == role, me.get("role"))
    if me.get("csrf_token") and not c.csrf:
        c.csrf = me["csrf_token"]
    base = json.loads(c.req("GET", "/api/investigations")[2])
    start = {"question": "attack check, must never run"}
    s, *_ = c.post("/api/investigations", start, csrf=False)
    check("start without the CSRF header is refused", s == 403, s)
    s, *_ = c.post("/api/investigations", start, headers={"X-CSRF-Token": "0" * 43})
    check("start with a wrong CSRF token is refused", s == 403, s)
    s, *_ = c.post("/api/investigations", start, headers={"Origin": "https://evil.example"})
    check("start from a foreign origin is refused even with the token", s == 403, s)
    s, *_ = c.post("/api/investigations", start, headers={"Sec-Fetch-Site": "cross-site"})
    check("start marked cross-site is refused", s == 403, s)
    s, *_ = c.post("/api/investigations", "question=x", headers={"Content-Type": "application/x-www-form-urlencoded"})
    check("form-encoded start is refused", s in (403, 415), s)
    s, h, b, _ = c.post("/api/investigations", {"question": "x", "tenant_id": "tenant-b"})
    check("a body naming a tenant is rejected (422, or 403 for a viewer)", s in (422, 403), s)
    s, h, b, _ = c.post("/api/investigations", {"question": "x" * 501})
    check("over-long question is rejected", s in (422, 403), s)
    s, h, b, _ = c.post("/api/investigations", start, headers={"Idempotency-Key": ""})
    check("start without an idempotency key is refused", s in (400, 403), s)
    if role == "viewer":
        s, *_ = c.post("/api/investigations", start)
        check("viewer cannot start (403)", s == 403, s)
        s, *_ = c.post("/api/investigations/inv-aaaaaaaa/chat", {"message": "x"})
        check("viewer cannot chat (403)", s == 403, s)
    if role != "tenant-admin":
        s, *_ = c.req("GET", "/api/usage")
        check("usage view is admin only (403)", s == 403, s)
    s, h, b, _ = c.req("GET", "/api/investigations/inv-zzzzzzzz")
    miss = (s, json.loads(b).get("error"))
    check("unknown id is 404", s == 404, s)
    for bad in ("inv-%2e%2e", "INV-ABCDEFGH", "x", "inv-aaaaaaaa%00"):
        s, *_ = c.req("GET", f"/api/investigations/{bad}")
        check(f"malformed id {bad} is 404", s in (400, 404), s)
    s, h, b, _ = c.req("GET", "/api/investigations?tenant_id=tenant-b&tenant=tenant-c", headers={"X-Tenant-Id": "tenant-b", "X-Forwarded-Tenant": "tenant-c"})
    check("tenant hints in query or headers change nothing", s == 200 and json.loads(b).get("items") == base.get("items"))
    import base64
    foreign = base64.urlsafe_b64encode(json.dumps({"tenant_id": "tenant-b", "investigation_id": "inv-bbbbbbbb"}).encode()).decode()
    s, *_ = c.req("GET", f"/api/investigations?cursor={foreign}")
    check("a cursor for another tenant is refused", s == 400, s)
    s, h, b, _ = c.req("GET", "/api/events", read=False)
    check("event stream opens with the right type and no caching", s == 200 and h.get("content-type", "").startswith("text/event-stream") and "no-store" in h.get("cache-control", ""), s)
    s, h, b, _ = c.req("GET", "/api/investigations")
    check("API responses are not cacheable", h.get("cache-control") == "no-store")
    if destroy:
        s, *_ = c.post("/auth/logout", {})
        check("logout succeeds", s == 200, s)
        s, *_ = c.req("GET", "/api/session")
        check("the old cookie is dead after logout (replay)", s == 401, s)
        s, *_ = c.post("/api/investigations", start)
        check("the old cookie cannot start anything after logout", s in (401, 403), s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("UI_HOST"), help="UI domain, for example d1234abcd.cloudfront.net (or set UI_HOST)")
    ap.add_argument("--session-cookie")
    ap.add_argument("--csrf")
    ap.add_argument("--role", default="operator", choices=["viewer", "operator", "tenant-admin"])
    ap.add_argument("--destroy", action="store_true")
    a = ap.parse_args()
    if not a.host:
        sys.exit("set --host or UI_HOST to the UI domain: aws cloudformation list-exports --query \"Exports[?Name=='sre2-dev-UiDomain'].Value\" --output text")
    c = Client(a.host, a.session_cookie, a.csrf)
    unauthenticated(Client(a.host))
    if a.session_cookie:
        authenticated(c, a.role, a.destroy)
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)} of {len(results)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
