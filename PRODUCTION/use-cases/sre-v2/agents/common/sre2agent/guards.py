"""Start guards in the guard table (orchestration-and-workflows.md sections 4 and 5). All keys are tenant-scoped
except the global concurrency slots and the model breaker. Every write is conditional, so two starts cannot take
the same slot.
  CONC#<tenant> / slot#<n>    per-tenant running investigations (registry max_concurrent, default 2)
  CONC#global   / slot#<n>    all tenants (4)
  BUDGET#<tenant> / day#YYYYMMDD   spent_usd, investigations (read by the BFF, D40)
  BREAKER#model / min#YYYYMMDDHHMM failures per minute; BREAKER#model / open  until (epoch)
Slots carry an expiry so a crashed supervisor cannot hold one forever."""
import time
from decimal import Decimal

GLOBAL_SLOTS = 1              # one investigation uses about the whole Sonnet 4.6 quota of 10 requests per minute (D34; user kept the quota)
SLOT_SECONDS = 720            # longer than the supervisor's whole run
BREAKER_FAILURES = 5          # per minute
BREAKER_OPEN_SECONDS = 120
PRICE_IN, PRICE_OUT = 3.0 / 1e6, 15.0 / 1e6      # Sonnet 4.6 global (D14); all agents use it today


def _cond_failed(e):
    return getattr(e, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def acquire(guard, tenant, inv, tenant_slots):
    """Take one tenant slot and one global slot. Returns the list of held keys, or None when either is full."""
    now = int(time.time())
    held = []
    for scope, n in ((f"CONC#{tenant}", tenant_slots), ("CONC#global", GLOBAL_SLOTS)):
        got = None
        for i in range(n):
            key = {"pk": scope, "sk": f"slot#{i}"}
            try:
                guard.put_item(Item={**key, "investigation_id": inv, "tenant_id": tenant, "expires": now + SLOT_SECONDS},
                               ConditionExpression="attribute_not_exists(pk) OR expires < :now OR investigation_id = :inv",
                               ExpressionAttributeValues={":now": now, ":inv": inv})
                got = key
                break
            except Exception as e:
                if not _cond_failed(e):
                    raise
        if got is None:
            release(guard, held, inv)
            return None
        held.append(got)
    return held


def release(guard, held, inv):
    for key in held or []:
        try:
            guard.delete_item(Key=key, ConditionExpression="investigation_id = :inv", ExpressionAttributeValues={":inv": inv})
        except Exception as e:
            if not _cond_failed(e):
                raise


def _day():
    return time.strftime("day#%Y%m%d", time.gmtime())


def spent_today(guard, tenant):
    item = guard.get_item(Key={"pk": f"BUDGET#{tenant}", "sk": _day()}, ConsistentRead=True).get("Item") or {}
    return float(item.get("spent_usd", 0))


def cost_usd(usage):
    u = usage or {}
    return int(u.get("input_tokens", 0)) * PRICE_IN + int(u.get("output_tokens", 0)) * PRICE_OUT


def add_spend(guard, tenant, usd, investigations=0):
    guard.update_item(Key={"pk": f"BUDGET#{tenant}", "sk": _day()},
                      UpdateExpression="ADD spent_usd :c, investigations :n SET ttl_epoch = :t",
                      ExpressionAttributeValues={":c": Decimal(str(round(usd, 4))), ":n": investigations, ":t": int(time.time()) + 35 * 86400})


def breaker_open(guard):
    item = guard.get_item(Key={"pk": "BREAKER#model", "sk": "open"}, ConsistentRead=True).get("Item") or {}
    return int(item.get("until", 0)) > time.time()


def record_failure(guard):
    """Count a model-side failure; open the breaker when the minute's count reaches the threshold."""
    minute = time.strftime("min#%Y%m%d%H%M", time.gmtime())
    r = guard.update_item(Key={"pk": "BREAKER#model", "sk": minute}, UpdateExpression="ADD fails :one SET ttl_epoch = :t",
                          ExpressionAttributeValues={":one": 1, ":t": int(time.time()) + 3600}, ReturnValues="UPDATED_NEW")
    if int(r.get("Attributes", {}).get("fails", 0)) >= BREAKER_FAILURES:
        guard.put_item(Item={"pk": "BREAKER#model", "sk": "open", "until": int(time.time()) + BREAKER_OPEN_SECONDS, "ttl_epoch": int(time.time()) + 3600})
        return True
    return False
