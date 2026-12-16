"""Tenant-scoped reads and writes (D24). Every call asks STS for credentials tagged with the verified tenant; the role's DynamoDB
LeadingKeys condition then makes any other tenant's rows unreachable even if this code had a bug. The tenant argument always comes
from the session, never from a request."""
from __future__ import annotations
import base64
import json
import re
import threading
import time
import uuid

from .config import Settings

INVESTIGATION_ID = re.compile(r"^inv-[0-9a-z]{8,32}$")
LIST_COLUMNS = ["investigation_id", "#st", "terminal_reason", "phase", "trigger_type", "alarm_name", "created_at", "ended_at", "#rec"]


class TenantCredentials:
    def __init__(self, settings: Settings, sts=None, clock=time.time):
        import boto3
        self.s, self.clock = settings, clock
        self.sts = sts or boto3.client("sts", region_name=settings.region)
        self._cache: dict[str, tuple[object, float]] = {}
        self._lock = threading.Lock()

    def session(self, tenant: str):
        import boto3
        with self._lock:
            hit = self._cache.get(tenant)
            if hit and hit[1] - self.clock() > 300:
                return hit[0]
            r = self.sts.assume_role(RoleArn=self.s.tenant_data_role_arn, RoleSessionName=f"bff-{tenant}"[:64], DurationSeconds=3600,
                                     Tags=[{"Key": "tenant", "Value": tenant}])
            c = r["Credentials"]
            sess = boto3.Session(aws_access_key_id=c["AccessKeyId"], aws_secret_access_key=c["SecretAccessKey"],
                                 aws_session_token=c["SessionToken"], region_name=self.s.region)
            self._cache[tenant] = (sess, c["Expiration"].timestamp())
            return sess


class TenantStore:
    def __init__(self, settings: Settings, creds: TenantCredentials):
        self.s, self.creds = settings, creds

    def _ddb(self, tenant: str):
        return self.creds.session(tenant).resource("dynamodb")

    def tenant_item(self, tenant: str) -> dict | None:
        return self._ddb(tenant).Table(self.s.tenants_table).get_item(Key={"tenant_id": tenant}).get("Item")

    def list_investigations(self, tenant: str, limit: int, cursor: str | None) -> tuple[list[dict], str | None]:
        kw = {"KeyConditionExpression": "tenant_id = :t", "ExpressionAttributeValues": {":t": tenant}, "ScanIndexForward": False,
              "Limit": limit, "ExpressionAttributeNames": {"#st": "status", "#rec": "record"}, "ProjectionExpression": ",".join(LIST_COLUMNS)}
        if cursor:
            kw["ExclusiveStartKey"] = decode_cursor(cursor, tenant)
        r = self._ddb(tenant).Table(self.s.investigations_table).query(**kw)
        nxt = r.get("LastEvaluatedKey")
        return r.get("Items", []), (encode_cursor(nxt) if nxt else None)

    def get_investigation(self, tenant: str, investigation_id: str) -> dict | None:
        if not INVESTIGATION_ID.match(investigation_id):
            return None
        item = self._ddb(tenant).Table(self.s.investigations_table).get_item(Key={"tenant_id": tenant, "investigation_id": investigation_id}).get("Item")
        if item and item.get("tenant_id") != tenant:          # belt and braces next to the key and the IAM condition
            return None
        return item

    def status_snapshot(self, tenant: str, limit: int = 25) -> list[dict]:
        r = self._ddb(tenant).Table(self.s.investigations_table).query(
            KeyConditionExpression="tenant_id = :t", ExpressionAttributeValues={":t": tenant}, ScanIndexForward=False, Limit=limit,
            ExpressionAttributeNames={"#st": "status"}, ProjectionExpression="investigation_id,#st,terminal_reason,phase,ended_at")
        return r.get("Items", [])

    def chat_list(self, tenant: str, investigation_id: str, limit: int = 100) -> list[dict]:
        r = self._ddb(tenant).Table(self.s.chat_table).query(
            KeyConditionExpression="pk = :p", ExpressionAttributeValues={":p": f"{tenant}#{investigation_id}"}, Limit=limit,
            ExpressionAttributeNames={"#r": "role"}, ProjectionExpression="sk,#r,content")
        return r.get("Items", [])

    def chat_append(self, tenant: str, investigation_id: str, content: str) -> str:
        sk = f"{int(time.time() * 1000):013d}#{uuid.uuid4().hex[:8]}"
        self._ddb(tenant).Table(self.s.chat_table).put_item(Item={
            "pk": f"{tenant}#{investigation_id}", "sk": sk, "role": "user", "content": content, "ttl_epoch": int(time.time()) + 90 * 86400})
        return sk

    def chat_append_assistant(self, tenant: str, investigation_id: str, content: str) -> str:
        """Fixed BFF-authored notice when a follow-up fails; never model text."""
        sk = f"{int(time.time() * 1000):013d}#{uuid.uuid4().hex[:8]}"
        self._ddb(tenant).Table(self.s.chat_table).put_item(Item={
            "pk": f"{tenant}#{investigation_id}", "sk": sk, "role": "assistant", "content": content, "ttl_epoch": int(time.time()) + 90 * 86400})
        return sk

    def budget_today(self, tenant: str) -> dict:
        day = time.strftime("day#%Y%m%d", time.gmtime())
        return self._ddb(tenant).Table(self.s.guard_table).get_item(Key={"pk": f"BUDGET#{tenant}", "sk": day}).get("Item") or {}


def encode_cursor(key: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(key, separators=(",", ":")).encode()).decode()


def decode_cursor(cursor: str, tenant: str) -> dict:
    try:
        key = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except Exception as exc:
        raise ValueError("bad cursor") from exc
    if not isinstance(key, dict) or key.get("tenant_id") != tenant or not INVESTIGATION_ID.match(str(key.get("investigation_id", ""))):
        raise ValueError("bad cursor")
    return {"tenant_id": key["tenant_id"], "investigation_id": key["investigation_id"]}

