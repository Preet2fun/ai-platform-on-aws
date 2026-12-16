"""Supervisor agent: the single start function for both entry paths (alarm trigger and BFF) and the owner of each
investigation (agent-system.md section 1, orchestration-and-workflows.md sections 1 to 6, D30, D31).
Tasks:
  start_investigation   identity and role -> alarm belongs to the tenant -> revocation -> repeat returns the stored
                        record -> model breaker -> tenant daily budget -> concurrency slots (tenant and global) ->
                        record `running` -> investigator over A2A -> terminal record once -> spend and slots released.
                        A concurrency refusal writes no record, so the alarm trigger can retry the same id later.
  answer_followup       answer one chat message from the stored record (chat.py); written to the chat table.
  cancel_investigation  mark a running record timed_out / cancelled. The investigator run is not interrupted; its
                        late result is discarded because the terminal write is conditional on `running`.
The supervisor holds no tools. It reaches tenant data only through the tenant-record role (LeadingKeys = tenant).
"""
import json
import os
import re
import time
from decimal import Decimal
from . import a2a, chat, core, guards, memory

ENV = core.ENV
START_ROLES = ("trigger", "eval", "operator", "tenant-admin")
CHAT_ROLES = ("eval", "viewer", "operator", "tenant-admin")
CANCEL_ROLES = ("operator", "tenant-admin")
TASKS = ("start_investigation", "answer_followup", "cancel_investigation")
INVESTIGATION_TOKENS = 550000          # cost-and-capacity.md section 4: 500k input plus 50k output
INVESTIGATION_TOOL_CALLS = 40
INVESTIGATION_DEADLINE_MS = 540000     # 9 minutes, under the investigator's 10-minute envelope limit
RETENTION_DAYS = 90
VERSIONS = {"supervisor": core.AGENT_VERSION, "release": core.RELEASE_DIGEST}
TERMINAL = {"concluded": ("concluded", "completed"), "abstained": ("abstained", "no_evidence")}


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ddb(obj):
    return json.loads(json.dumps(obj, default=str), parse_float=Decimal)


def _plain(obj):
    return json.loads(json.dumps(obj, default=lambda d: float(d) if isinstance(d, Decimal) else str(d)))


def _cond_failed(e):
    return getattr(e, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def check_payload(p, tenant):
    if not isinstance(p, dict) or set(p) - {"trigger"}:
        raise core.AgentError("schema_violation", "payload has unknown fields")
    t = p.get("trigger")
    if not isinstance(t, dict) or set(t) - {"type", "alarm_name", "service", "question", "lookback_minutes", "requested_by", "incident_start", "symptom"}:
        raise core.AgentError("schema_violation", "trigger has unknown fields")
    if t.get("type") == "alarm":
        name = str(t.get("alarm_name", ""))
        if not (name.startswith(f"sre2-{ENV}-{tenant}-") or name.startswith(f"sre2-{ENV}-shared-")):
            raise core.AgentError("policy_denied", "alarm does not belong to this tenant")
    return p


def tables(tenant, inv):
    s = core.tenant_session(tenant, inv, "TENANT_RECORD_ROLE_ARN")
    if s is None:
        raise core.AgentError("internal", "no tenant record role configured")
    r = s.resource("dynamodb", region_name=core.REGION)
    return {"inv": r.Table(os.environ["INVESTIGATIONS_TABLE"]), "guard": r.Table(os.environ["GUARD_TABLE"]),
            "tenants": r.Table(os.environ["TENANTS_TABLE"]), "chat": r.Table(os.environ["CHAT_TABLE"])}


def revoked(guard, tenant):
    return guard.get_item(Key={"pk": f"REVOKE#{tenant}", "sk": "tenant"}, ConsistentRead=True).get("Item") is not None


def get_record(inv_table, tenant, inv):
    return inv_table.get_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConsistentRead=True).get("Item")


def _base_item(tenant, inv, trigger, status, now):
    return {"tenant_id": tenant, "investigation_id": inv, "trigger": trigger, "status": status, "created_at": now,
            "status_created": f"{status}#{now}", "usage": {"input_tokens": 0, "output_tokens": 0, "tool_calls": 0, "latency_ms": 0},
            "versions": VERSIONS, "schema_version": "1.0", "created_by_agent": "supervisor", "classification": "tenant-confidential",
            "retention_class": "evidence", "ttl_epoch": int(time.time()) + RETENTION_DAYS * 86400, "record_version": 1}


def start_record(inv_table, tenant, inv, trigger):
    """Create the record as running. Returns None when created, or the existing record (idempotent repeat)."""
    now = _now()
    item = {**_base_item(tenant, inv, trigger, "running", now), "started_at": now}
    try:
        inv_table.put_item(Item=_ddb(item), ConditionExpression="attribute_not_exists(investigation_id)")
        return None
    except Exception as e:
        if not _cond_failed(e):
            raise
    existing = get_record(inv_table, tenant, inv) or {}
    if existing.get("status") == "queued":
        inv_table.update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s = :q",
                              UpdateExpression="SET #s = :r, started_at = :t, status_created = :sc",
                              ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":q": "queued", ":r": "running", ":t": now, ":sc": f"running#{now}"})
        return None
    return _plain(existing)


def reject_record(inv_table, tenant, inv, trigger, reason):
    now = _now()
    item = {**_base_item(tenant, inv, trigger, "rejected", now), "terminal_reason": reason, "ended_at": now}
    try:
        inv_table.put_item(Item=_ddb(item), ConditionExpression="attribute_not_exists(investigation_id)")
        return
    except Exception as e:
        if not _cond_failed(e):
            raise
    try:                                      # the trigger wrote it as queued first
        inv_table.update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s = :q",
                              UpdateExpression="SET #s = :x, terminal_reason = :why, ended_at = :e, status_created = :sc",
                              ExpressionAttributeNames={"#s": "status"},
                              ExpressionAttributeValues={":q": "queued", ":x": "rejected", ":why": reason, ":e": now, ":sc": f"rejected#{now}"})
    except Exception as e:
        if not _cond_failed(e):
            raise


def finish_record(inv_table, tenant, inv, status, reason, result, usage):
    """Terminal write, once, only from running. Returns False when the record was no longer running (cancelled)."""
    now = _now()
    values = {":r": "running", ":s": status, ":why": reason, ":end": now, ":sc": f"{status}#{now}", ":u": usage,
              ":h": result.get("hypotheses", []), ":e": result.get("evidence", []), ":p": result.get("proposals", []), ":one": 1}
    expr = "SET #s = :s, terminal_reason = :why, ended_at = :end, status_created = :sc, #u = :u, hypotheses = :h, evidence = :e, proposals = :p, record_version = record_version + :one"
    if result.get("conclusion"):
        values[":c"] = result["conclusion"]
        expr += ", conclusion = :c"
    if result.get("notes"):
        values[":n"] = result["notes"][:20]
        expr += ", notes = :n"
    try:
        inv_table.update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s = :r", UpdateExpression=expr,
                              ExpressionAttributeNames={"#s": "status", "#u": "usage"}, ExpressionAttributeValues=_ddb(values))
        return True
    except Exception as e:
        if _cond_failed(e):
            return False
        raise


def _result_from_reply(rep):
    if rep.get("status") == "ok":
        result = rep.get("result") or {}
        status, reason = TERMINAL.get((result.get("conclusion") or {}).get("outcome"), ("timed_out", "internal_error"))
    elif rep.get("status") == "abstained":
        result = {"conclusion": {"outcome": "abstained", "root_cause_hypothesis_id": None, "summary": "The investigator stopped early.",
                                 "confidence": 0.0, "timeline": [], "abstention_reason": rep.get("reason", "insufficient_evidence"),
                                 "limitations": rep.get("missing_evidence") or []}}
        status, reason = "abstained", "token_budget" if rep.get("reason") == "budget_exhausted" else "no_evidence"
    else:
        result = {"notes": [f"investigator error: {(rep.get('error') or {}).get('code')}"]}
        status, reason = "timed_out", "wall_clock" if (rep.get("error") or {}).get("code") == "timeout" else "internal_error"
    return result, status, reason


def start(req, headers, claims, t):
    tenant, role, inv = claims["tenant_id"], claims.get("role"), req["investigation_id"]
    if role not in START_ROLES:
        raise core.AgentError("policy_denied", "this role cannot start an investigation")
    p = check_payload(req["payload"], tenant)
    trigger = {**p["trigger"], "requested_by": role}
    budget = core.Budget(INVESTIGATION_TOKENS, INVESTIGATION_TOOL_CALLS, INVESTIGATION_DEADLINE_MS + 45000, INVESTIGATION_TOOL_CALLS)
    if revoked(t["guard"], tenant):
        raise core.AgentError("policy_denied", "tenant is revoked")
    existing = get_record(t["inv"], tenant, inv)
    if existing and existing.get("status") != "queued":
        core.log("duplicate", tenant=tenant, investigation_id=inv, status=existing.get("status"))
        return core.response(req, {"investigation_id": inv, "status": existing.get("status"), "duplicate": True}, 0.0, budget)

    def refuse(reason, persist):
        if persist:
            reject_record(t["inv"], tenant, inv, trigger, reason)
        core.log("rejected", tenant=tenant, investigation_id=inv, reason=reason)
        return core.response(req, {"investigation_id": inv, "status": "rejected", "terminal_reason": reason, "retryable": not persist}, 0.0, budget)

    if guards.breaker_open(t["guard"]):
        return refuse("internal_error", persist=False)
    reg = t["tenants"].get_item(Key={"tenant_id": tenant}).get("Item") or {}
    if guards.spent_today(t["guard"], tenant) >= float(reg.get("daily_budget_usd", 30)):
        return refuse("daily_budget", persist=True)
    held = guards.acquire(t["guard"], tenant, inv, int(reg.get("max_concurrent", 2)))
    if held is None:
        return refuse("concurrency", persist=False)
    status, reason, result = "timed_out", "internal_error", {}
    try:
        if start_record(t["inv"], tenant, inv, trigger) is not None:        # lost a race with an identical start
            return core.response(req, {"investigation_id": inv, "status": "running", "duplicate": True}, 0.0, budget)
        with core.span("investigation", **{"tenant.id": tenant, "investigation.id": inv, "trigger.type": trigger.get("type")}):
            episodes, mem_flag = memory.recall(tenant, inv, trigger)
            body = a2a.request("investigator", "start_investigation", {"trigger": {k: v for k, v in trigger.items() if k != "requested_by"}, "memory": episodes},
                               inv, INVESTIGATION_DEADLINE_MS, INVESTIGATION_TOKENS, INVESTIGATION_TOOL_CALLS)
            rep = a2a.call("investigator", body, headers["authorization"].split(" ", 1)[1], INVESTIGATION_DEADLINE_MS / 1000 + 30)
            budget.spend_usage(rep.get("usage"))
            result, status, reason = _result_from_reply(rep)
            if reason == "internal_error":
                guards.record_failure(t["guard"])
            if mem_flag:
                result.setdefault("notes", []).append(mem_flag)
            if not finish_record(t["inv"], tenant, inv, status, reason, result, budget.as_dict()):
                core.log("finished_after_cancel", tenant=tenant, investigation_id=inv, status=status)
                status, reason = "timed_out", "cancelled"
            elif status == "concluded":
                memory.remember(tenant, inv, trigger, result)
    finally:
        guards.release(t["guard"], held, inv)
        guards.add_spend(t["guard"], tenant, guards.cost_usd(budget.as_dict()), 1)
    core.log("investigation_done", tenant=tenant, investigation_id=inv, status=status, reason=reason, usage=budget.as_dict())
    c = result.get("conclusion") or {}
    return core.response(req, {"investigation_id": inv, "status": status, "terminal_reason": reason,
                               "root_cause_hypothesis_id": c.get("root_cause_hypothesis_id"), "summary": c.get("summary")},
                         c.get("confidence", 0.0) or 0.0, budget)


def followup(req, headers, claims, t):
    tenant, inv = claims["tenant_id"], req["investigation_id"]
    if claims.get("role") not in CHAT_ROLES:
        raise core.AgentError("policy_denied", "this role cannot chat")
    p = req["payload"]
    if not isinstance(p, dict) or set(p) != {"message"} or not isinstance(p["message"], str) or not 1 <= len(p["message"].strip()) <= 1000:
        raise core.AgentError("schema_violation", "payload must be {message: 1 to 1000 characters}")
    if revoked(t["guard"], tenant):
        raise core.AgentError("policy_denied", "tenant is revoked")
    rec = get_record(t["inv"], tenant, inv)
    if not rec:
        raise core.AgentError("invalid_payload", "no such investigation")
    if rec.get("status") in ("queued", "running"):
        raise core.AgentError("invalid_payload", "the investigation is still running")
    budget = core.Budget(30000, 0, min(req["deadline_ms"], 60000), 0)
    br = core.Bedrock(os.environ.get("MODEL_ID", "global.anthropic.claude-sonnet-4-6"))
    try:
        sk = chat.answer(br, budget, _plain(rec), t["chat"], tenant, inv, p["message"])
    finally:
        guards.add_spend(t["guard"], tenant, guards.cost_usd(budget.as_dict()))
    core.log("followup_done", tenant=tenant, investigation_id=inv, usage=budget.as_dict())
    return core.response(req, {"investigation_id": inv, "chat_sk": sk}, 0.7, budget)


def cancel(req, headers, claims, t):
    tenant, inv = claims["tenant_id"], req["investigation_id"]
    if claims.get("role") not in CANCEL_ROLES:
        raise core.AgentError("policy_denied", "this role cannot cancel")
    if req["payload"] not in ({}, None):
        raise core.AgentError("schema_violation", "payload must be empty")
    now = _now()
    budget = core.Budget(0, 0, 10000, 0)
    try:
        t["inv"].update_item(Key={"tenant_id": tenant, "investigation_id": inv}, ConditionExpression="#s IN (:r, :q)",
                             UpdateExpression="SET #s = :t, terminal_reason = :c, ended_at = :e, status_created = :sc, cancelled_by_role = :role",
                             ExpressionAttributeNames={"#s": "status"},
                             ExpressionAttributeValues={":r": "running", ":q": "queued", ":t": "timed_out", ":c": "cancelled", ":e": now,
                                                        ":sc": f"timed_out#{now}", ":role": claims.get("role")})
    except Exception as e:
        if not _cond_failed(e):
            raise
        rec = get_record(t["inv"], tenant, inv)
        return core.response(req, {"investigation_id": inv, "cancelled": False, "status": (rec or {}).get("status", "not_found")}, 0.0, budget)
    core.log("cancelled", tenant=tenant, investigation_id=inv, role=claims.get("role"))
    return core.response(req, {"investigation_id": inv, "cancelled": True, "status": "timed_out"}, 0.0, budget)


def handler(req, headers):
    claims = core.claims_from_headers(headers)
    req = core.check_request(req, TASKS)
    t = tables(claims["tenant_id"], req["investigation_id"])
    return {"start_investigation": start, "answer_followup": followup, "cancel_investigation": cancel}[req["task"]](req, headers, claims, t)
