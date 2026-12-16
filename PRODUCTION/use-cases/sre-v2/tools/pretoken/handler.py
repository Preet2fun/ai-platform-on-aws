"""Cognito pre token generation (V3_0) for SRE v2.

Adds `tenant_id`, `role` and `registry_version` claims to access and ID tokens.
The tenant comes only from the verified identity: the federated provider name, the Cognito group of a
native user, or the machine client id, each resolved through the tenant registry table (never from a
caller-supplied field). Any doubt raises an exception, which makes Cognito issue no token (fail closed).

Registry item (table sre2-<env>-tenants), see design-and-architecture/system-architecture.md section 6.1:
  tenant_id, idp_name, status ('active' | 'suspended'), group_map {idp group -> role}, machine_client_id,
  machine_role ('trigger' by default, 'eval' for the evaluation pseudo-tenant),
  agent_clients {client id -> agent name} for the per-agent tool clients (D29); those tokens get role 'agent'
  and an `agent` claim that the Gateway's Cedar policies check.
"""
import json
import os
import time

ROLE_ORDER = {"viewer": 1, "operator": 2, "tenant-admin": 3}
PLATFORM_GROUP = "platform"
TOOL_AGENTS = ("telemetry", "change")
CACHE_SECONDS = 30

_cache = {"at": 0.0, "items": []}
_table = None


def _get_table():
    global _table
    if _table is None:
        import boto3  # imported lazily so unit tests can run without AWS
        _table = boto3.resource("dynamodb").Table(os.environ["TENANTS_TABLE"])
    return _table


def load_registry(now=None):
    """Scan the tiny registry (a few rows) with a short cache. Replaceable in tests."""
    now = time.time() if now is None else now
    if now - _cache["at"] < CACHE_SECONDS and _cache["items"]:
        return _cache["items"]
    items, kwargs = [], {}
    table = _get_table()
    while True:
        resp = table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    _cache.update(at=now, items=items)
    return items


def _split_groups(value):
    if not value:
        return []
    value = value.strip()
    if value.startswith("["):
        try:
            return [str(g) for g in json.loads(value)]
        except ValueError:
            return []
    return [g.strip() for g in value.replace(";", ",").split(",") if g.strip()]


def _best_role(group_map, groups):
    roles = [group_map.get(g) for g in groups if group_map.get(g) in ROLE_ORDER]
    return max(roles, key=ROLE_ORDER.get) if roles else None


def resolve(event, registry):
    """Return (tenant_id, role). Raise PermissionError when no tenant or role can be established."""
    return resolve_full(event, registry)[:2]


def resolve_full(event, registry):
    """Return (tenant_id, role, agent or None)."""
    agent = None
    source = event["triggerSource"]
    client_id = event["callerContext"]["clientId"]
    request = event["request"]
    attrs = request.get("userAttributes", {}) or {}
    groups_native = (request.get("groupConfiguration", {}) or {}).get("groupsToOverride", []) or []

    if source == "TokenGeneration_ClientCredentials":
        rows = [r for r in registry if r.get("machine_client_id") == client_id]
        agent_rows = [r for r in registry if client_id in (r.get("agent_clients") or {})]
        if len(rows) + len(agent_rows) != 1:
            raise PermissionError("unknown machine client")
        if rows:
            tenant = rows[0]
            role = tenant.get("machine_role") or "trigger"
            if role not in ("trigger", "eval"):
                raise PermissionError("invalid machine role")
        else:
            tenant, role = agent_rows[0], "agent"
            agent = tenant["agent_clients"][client_id]
            if agent not in TOOL_AGENTS:
                raise PermissionError("invalid agent")
    else:
        if PLATFORM_GROUP in groups_native:
            return "_platform", "platform-operator", None
        if attrs.get("identities"):
            provider = json.loads(attrs["identities"])[0].get("providerName")
            rows = [r for r in registry if r.get("idp_name") == provider]
            groups = _split_groups(attrs.get("custom:groups"))
        else:
            rows = [r for r in registry if r.get("idp_name") == "COGNITO" and any(g in (r.get("group_map") or {}) for g in groups_native)]
            groups = groups_native
        if len(rows) != 1:
            raise PermissionError("no unique tenant for identity")
        tenant = rows[0]
        role = _best_role(tenant.get("group_map") or {}, groups)
        if role is None:
            raise PermissionError("no mapped role")

    if tenant.get("status") != "active":
        raise PermissionError("tenant not active")
    return tenant["tenant_id"], role, agent


def handler(event, context):
    tenant_id, role, agent = resolve_full(event, load_registry())
    claims = {"tenant_id": tenant_id, "role": role}
    if agent:
        claims["agent"] = agent
    event["response"] = {
        "claimsAndScopeOverrideDetails": {
            "accessTokenGeneration": {"claimsToAddOrOverride": claims},
            "idTokenGeneration": {"claimsToAddOrOverride": claims},
        }
    }
    return event
