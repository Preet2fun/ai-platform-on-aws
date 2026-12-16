"""Server-side sessions (ui-and-bff.md section 2). The browser holds only a random id; tokens stay in the sessions table.
The table key is the SHA-256 of the id, so a table read does not reveal usable cookies. Idle 30 min, absolute 8 h."""
from __future__ import annotations
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field, asdict


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class MemoryKV:
    """Test double with the same contract as DynamoKV."""
    def __init__(self):
        self.items: dict[str, tuple[dict, int]] = {}

    def put(self, key: str, data: dict, expires_at: int, if_absent: bool = False) -> bool:
        if if_absent and key in self.items:
            return False
        self.items[key] = (json.loads(json.dumps(data)), expires_at)
        return True

    def get(self, key: str, now: float) -> dict | None:
        row = self.items.get(key)
        if not row or row[1] < now:
            return None
        return json.loads(json.dumps(row[0]))

    def delete(self, key: str) -> None:
        self.items.pop(key, None)


class DynamoKV:
    """One table, string key `session_id`, JSON in `data`, DynamoDB TTL on `ttl_epoch` (deletion lags, so reads check expiry too)."""
    def __init__(self, table_name: str, region: str):
        import boto3
        self.t = boto3.resource("dynamodb", region_name=region).Table(table_name)

    def put(self, key: str, data: dict, expires_at: int, if_absent: bool = False) -> bool:
        from botocore.exceptions import ClientError
        kw = {"ConditionExpression": "attribute_not_exists(session_id)"} if if_absent else {}
        try:
            self.t.put_item(Item={"session_id": key, "data": json.dumps(data), "ttl_epoch": int(expires_at)}, **kw)
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def get(self, key: str, now: float) -> dict | None:
        item = self.t.get_item(Key={"session_id": key}, ConsistentRead=True).get("Item")
        if not item or int(item.get("ttl_epoch", 0)) < now:
            return None
        return json.loads(item["data"])

    def delete(self, key: str) -> None:
        self.t.delete_item(Key={"session_id": key})


@dataclass
class Session:
    sid_hash: str
    tenant: str
    role: str
    sub: str
    csrf: str
    access_token: str
    id_token: str
    refresh_token: str
    access_exp: float
    created: float
    last_seen: float
    abs_exp: float
    meta: dict = field(default_factory=dict)

    @property
    def user_hash(self) -> str:
        return digest("user:" + self.sub)[:12]


class SessionManager:
    TOUCH_EVERY = 60          # write last_seen at most once a minute

    def __init__(self, kv, idle_s: int, abs_s: int, login_ttl_s: int, clock=time.time):
        self.kv, self.idle_s, self.abs_s, self.login_ttl_s, self.clock = kv, idle_s, abs_s, login_ttl_s, clock

    # ----- login state (state, nonce, PKCE verifier), bound to the browser by a cookie holding `bind` -----
    def begin_login(self) -> tuple[str, str, str]:
        return secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)   # state, nonce, browser binding

    def save_login(self, state: str, nonce: str, bind: str, verifier: str) -> None:
        self.kv.put("login#" + digest(state), {"nonce": nonce, "bind": digest(bind), "verifier": verifier}, self.clock() + self.login_ttl_s)

    def take_login(self, state: str, bind: str) -> dict | None:
        """Single use: the item is deleted whether or not the binding matches."""
        key = "login#" + digest(state)
        item = self.kv.get(key, self.clock())
        self.kv.delete(key)
        if not item or not bind or not secrets.compare_digest(item["bind"], digest(bind)):
            return None
        return item

    # ----- sessions -----
    def create(self, tenant: str, role: str, sub: str, access: str, id_token: str, refresh: str, access_exp: float) -> tuple[str, Session]:
        sid = secrets.token_urlsafe(32)                                       # 256 bits; a new id at every login (no fixation)
        now = self.clock()
        s = Session(digest(sid), tenant, role, sub, secrets.token_urlsafe(32), access, id_token, refresh, access_exp, now, now, now + self.abs_s)
        self.kv.put("sess#" + s.sid_hash, asdict(s), s.abs_exp)
        return sid, s

    def load(self, sid: str | None, touch: bool = True) -> Session | None:
        if not sid or len(sid) > 128:
            return None
        key = "sess#" + digest(sid)
        data = self.kv.get(key, self.clock())
        if not data:
            return None
        s = Session(**data)
        now = self.clock()
        if now >= s.abs_exp or now - s.last_seen >= self.idle_s:
            self.kv.delete(key)
            return None
        if touch and now - s.last_seen >= self.TOUCH_EVERY:
            s.last_seen = now
            self.kv.put(key, asdict(s), s.abs_exp)
        return s

    def save(self, s: Session) -> None:
        self.kv.put("sess#" + s.sid_hash, asdict(s), s.abs_exp)

    def destroy(self, s: Session) -> None:
        self.kv.delete("sess#" + s.sid_hash)

    # ----- who started an investigation (the supervisor records only the caller's role) -----
    def set_owner(self, tenant: str, investigation_id: str, sub: str) -> None:
        self.kv.put("own#" + digest(f"{tenant}|{investigation_id}"), {"sub": sub}, self.clock() + 30 * 86400)

    def owner(self, tenant: str, investigation_id: str) -> str | None:
        item = self.kv.get("own#" + digest(f"{tenant}|{investigation_id}"), self.clock())
        return item["sub"] if item else None

    # ----- idempotency claims for POST start -----
    def claim_idempotency(self, tenant: str, user_sub: str, key: str) -> dict | None:
        """None when the claim is new; the stored entry (possibly still without a result) when it exists."""
        k = "idem#" + digest(f"{tenant}|{user_sub}|{key}")
        if self.kv.put(k, {"state": "in_progress"}, self.clock() + 600, if_absent=True):
            return None
        return self.kv.get(k, self.clock()) or {"state": "in_progress"}

    def finish_idempotency(self, tenant: str, user_sub: str, key: str, result: dict | None) -> None:
        k = "idem#" + digest(f"{tenant}|{user_sub}|{key}")
        if result is None:
            self.kv.delete(k)                                                 # failed start: allow a retry with the same key
        else:
            self.kv.put(k, {"state": "done", "result": result}, self.clock() + 600)
