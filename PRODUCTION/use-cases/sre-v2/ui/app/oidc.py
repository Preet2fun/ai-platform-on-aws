"""OIDC authorization code with PKCE performed by the BFF against the Cognito prefix domain (D28; security/03 section 2)."""
from __future__ import annotations
import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
import jwt

from .config import Settings


class AuthError(Exception):
    """Any login or token failure. The message is for logs only, never shown to the user."""


def make_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)                       # 86 characters, within the 43 to 128 allowed
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize_url(s: Settings, state: str, nonce: str, challenge: str) -> str:
    q = {"response_type": "code", "client_id": s.ui_client_id, "redirect_uri": s.redirect_uri, "scope": " ".join(s.scopes),
         "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
    return f"https://{s.cognito_domain}/oauth2/authorize?{urlencode(q)}"


def logout_url(s: Settings) -> str:
    return f"https://{s.cognito_domain}/logout?{urlencode({'client_id': s.ui_client_id, 'logout_uri': s.logout_uri})}"


class TokenVerifier:
    """Verifies Cognito JWTs against the pool JWKS (cached, one forced refresh on an unknown key id)."""

    def __init__(self, settings: Settings, http: httpx.Client | None = None, jwks: dict | None = None, clock=time.time):
        self.s = settings
        self.http = http or httpx.Client(timeout=5.0)
        self._keys: dict[str, object] = {}
        self._fetched = 0.0
        self._lock = threading.Lock()
        self._clock = clock
        if jwks:
            self._load(jwks)

    def _load(self, jwks: dict) -> None:
        self._keys = {k["kid"]: jwt.PyJWK(k).key for k in jwks.get("keys", []) if k.get("kty") == "RSA"}
        self._fetched = self._clock()

    def _refresh(self) -> None:
        r = self.http.get(f"{self.s.issuer}/.well-known/jwks.json")
        r.raise_for_status()
        self._load(r.json())

    def _key(self, kid: str):
        with self._lock:
            if kid not in self._keys and self._clock() - self._fetched > 30:    # at most one refetch per 30 s
                self._refresh()
            if self._clock() - self._fetched > 3600:
                self._refresh()
            key = self._keys.get(kid)
        if key is None:
            raise AuthError("unknown signing key")
        return key

    def verify(self, token: str, use: str, nonce: str | None = None) -> dict:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise AuthError("unexpected alg")
            claims = jwt.decode(token, self._key(header.get("kid", "")), algorithms=["RS256"], issuer=self.s.issuer,
                                audience=self.s.ui_client_id if use == "id" else None,
                                options={"require": ["exp", "iss", "token_use"], "verify_aud": use == "id"}, leeway=30)
        except AuthError:
            raise
        except Exception as exc:                                # signature, expiry, issuer, audience, malformed
            raise AuthError(f"{type(exc).__name__}") from exc
        if claims.get("token_use") != use:
            raise AuthError("wrong token_use")
        if use == "access" and claims.get("client_id") != self.s.ui_client_id:
            raise AuthError("wrong client")
        if use == "id" and (nonce is None or not secrets.compare_digest(str(claims.get("nonce", "")), nonce)):
            raise AuthError("nonce mismatch")
        return claims


class CognitoClient:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.s = settings
        self.http = http or httpx.Client(timeout=8.0)

    def _post(self, path: str, data: dict) -> dict:
        r = self.http.post(f"https://{self.s.cognito_domain}{path}", data=data, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if r.status_code != 200:
            raise AuthError(f"token endpoint {r.status_code}")
        return r.json()

    def exchange_code(self, code: str, verifier: str) -> dict:
        return self._post("/oauth2/token", {"grant_type": "authorization_code", "client_id": self.s.ui_client_id, "code": code,
                                            "redirect_uri": self.s.redirect_uri, "code_verifier": verifier})

    def refresh(self, refresh_token: str) -> dict:
        return self._post("/oauth2/token", {"grant_type": "refresh_token", "client_id": self.s.ui_client_id, "refresh_token": refresh_token})

    def revoke(self, refresh_token: str) -> None:
        try:
            self.http.post(f"https://{self.s.cognito_domain}/oauth2/revoke", data={"token": refresh_token, "client_id": self.s.ui_client_id})
        except httpx.HTTPError:
            pass                                                  # best effort; the server-side session is deleted regardless
